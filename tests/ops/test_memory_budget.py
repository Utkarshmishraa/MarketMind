"""Owner, 11 Nov 2026: "make the heavy processes lighter going forward so they do not break our system at run time".
23:30 that night the Docker engine answered 500s: jobs at its 6 GB limit with a ~10-worker backtest, ~1 GB free in the
12 GB WSL VM, swap 3 of 4 GB, agents' Vitest and Playwright copies in /dev/shm (RAM).

1. The memory budget (docs/OPERATIONS.md "Memory budget"): live-service peaks + jobs + Docker reserve + test headroom fit
   the VM; no live service limit is lowered; the backtest workers fit the jobs limit.
2. The shared heavy-work lock (scripts/heavy-run.sh heavy_work_why / heavy_run_acquire): a test runner waits, then refuses
   with one line (exit 75), while a backtest runs in the jobs container or the VM is short of memory; the watchdog writes
   the file it reads; the backtest rebuild yields when the VM is short of memory.
3. Test copies on disk (/var/tmp), only the tests' temp files in /dev/shm.
4. The watchdog writes an incident row below VM_FREE_INCIDENT_MB (OWNER_CHOICE: an operations bound, in config; T-1023).
Each test fails on the old behaviour. No Docker or WSL is called; fixed inputs."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from gate_harness import BASH
from stack_compose import stack_services

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ROOT / "scripts" / "heavy-run.sh"
CONF = (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8")

# watchdog memory.jsonl, the highest sample per container in market hours 1-10 Dec 2026
# (one service per line: the service list itself lives only in services.json / compose.yaml, T-1495)
LIVE_PEAKS_MB = {
    "ideas": 2883,
    "broker": 442,
    "collector": 1094,
    "market-data": 534,
    "ai": 910,
    "trades": 347,
    "web": 197,
}
# the live limits: none may be lowered (a session must never be starved). One reasoned exception, 19 Nov 2026 (lead, on
# the watchdog's record): ideas 4096 -> 3584, the room the collector's 1024 -> 2048 needs inside the night VM. ideas'
# recorded peak is 1,830 MB (367 samples, 5-19 Nov), so its limit stays 1.96x that peak; every other limit is as before
# or higher.
LIVE_LIMITS_MB = {
    "ideas": 3584,
    "broker": 1024,
    "collector": 2048,
    "market-data": 640,
    "ai": 1024,
    "trades": 352,
    "web": 512,
}
STOP_RATIO = 0.92   # the rebuild stops at 92 % of its limit
MEASURED_WORKER_MB = 656   # T-3480 (13 Nov 2026): backtest.tools.worker_memory peak of one worker; was ~1.5 GB (8 Nov)


def _mb(value) -> float:
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([mg])", str(value).lower())
    assert m, value
    return float(m.group(1)) * (1024 if m.group(2) == "g" else 1)


def _conf(key: str) -> str:
    m = re.search(rf'^{key}="?([^"\n]*)"?\s*$', CONF, re.M)
    return m.group(1) if m else ""


# ── 1. the budget ─────────────────────────────────────────────────────────────────────────────────────────────────
# T-3379 (board review 12 Nov 2026: the limits summed ~13 GB in a 12 GB VM): the VM size and Docker's reserve live in
# deploy/ops.conf only (one config); the limits live in compose.yaml only
# owner 10 Dec 2026: one size, day and night
VM_MB = int(_conf("WSL_VM_MEMORY_MB"))
# owner 14 Nov 2026 night ("make power dynamic instead of fixed"): compose.yaml holds the small start size and the
# watchdog raises jobs to JOBS_MEMORY_HEAVY_MB for a heavy job; the budget is checked at that ceiling
JOBS_HEAVY_MB = float(_conf("JOBS_MEMORY_HEAVY_MB"))
DOCKER_RESERVE_MB = int(_conf("VM_DOCKER_RESERVE_MB"))


def test_off_market_the_heavy_jobs_limit_fits_beside_the_services_and_docker():
    # owner 10 Dec 2026: 12 GB all the time. The watchdog grants jobs only what is free (T-3863); the heavy ceiling fits
    # beside what the other services used after the close (docker stats, 10 Dec 20:19 IST: 2,468 MB, rounded up)
    svc = stack_services()
    small = _mb(svc["jobs"]["mem_limit"])
    assert _mb(svc["jobs"]["memswap_limit"]) == small, "no swap for jobs (owner incident brief 10 Nov)"
    assert small == float(_conf("JOBS_MEMORY_MB")) and small <= JOBS_HEAVY_MB
    assert JOBS_HEAVY_MB + DOCKER_RESERVE_MB + 3072 <= VM_MB


def test_in_session_the_live_peaks_the_session_jobs_limit_and_docker_fit_the_vm():
    # the peaks include droppable file cache; test runs wait on the heavy-run guard instead of a reserved share
    svc = stack_services()
    assert set(LIVE_PEAKS_MB) == set(svc) - {"jobs"}, "a new service needs its measured peak in the budget"
    assert sum(LIVE_PEAKS_MB.values()) + float(_conf("JOBS_MEMORY_MB")) + DOCKER_RESERVE_MB <= VM_MB


def test_the_watchdog_warns_when_the_live_vm_is_not_the_configured_size():
    conf = {"WSL_VM_MEMORY_MB": str(VM_MB), "VM_FREE_INCIDENT_MB": "1024"}
    other = WD.vm_memory_state(8000.0, 20480 * 0.975, conf)
    assert other["level"] == "ok" and f"WSL_VM_MEMORY_MB={VM_MB}" in other["size_warning"]
    assert not WD.vm_low({"heavy_work": {"vm": other}}), "a warning, never an incident"
    assert "size_warning" not in WD.vm_memory_state(8000.0, VM_MB * 0.975, conf)   # the kernel shows a little less
    assert "size_warning" not in WD.vm_memory_state(8000.0, None, conf)
    assert "size_warning" not in WD.vm_memory_state(8000.0, 1000.0, {})          # no budget set: nothing to say


def test_the_ai_is_not_started_and_the_ideas_service_is_restarted_once_on_a_session_morning():
    from datetime import datetime, timezone
    assert _conf("LOCAL_AI_START") == "0" and _conf("AI_ON_USE") == "0"
    now = datetime(2026, 12, 11, 2, 31, tzinfo=timezone.utc).timestamp()
    ideas = [{"Name": "/marketmind-prod-ideas", "Config": {"Labels": {"com.docker.compose.service": "ideas"}},
              "State": {"Status": "running", "StartedAt": "2026-12-10T14:00:00.1Z"}}]
    window = {"session": True, "day": "2026-12-11", "clock": "08:01", "start": "08:00"}
    calls, state = [], {}
    step = lambda **kw: WD.ideas_daily_restart(ideas, state, state, now, docker=lambda *a: calls.append(a),
                                               **{"window": window, "blocked": "", "dry_run": False, **kw})
    assert step(window={**window, "clock": "09:30"})["action"] == "none" and step(blocked="deploy")["action"] == "none"
    assert step()["action"] == "restart" and step()["action"] == "none"
    assert calls == [("restart", "marketmind-prod-ideas")]


def test_no_live_service_limit_is_lowered():
    svc = stack_services()
    for name, before in LIVE_LIMITS_MB.items():
        assert _mb(svc[name]["mem_limit"]) >= before, name


def test_the_backtest_workers_fit_the_jobs_limit_below_the_rebuild_stop():
    jobs = JOBS_HEAVY_MB   # the full pool runs only in the heavy profile; smaller limits cap it (worker_count)
    parallel = yaml.safe_load((ROOT / "core" / "config" / "backtest.yaml").read_text(encoding="utf-8"))["parallel"]
    assert parallel["worker_memory_mb"] >= MEASURED_WORKER_MB   # never budgeted below the measured peak
    # owner 10 Dec 2026 (12 GB VM): max_workers is the cap, the pool takes workers by free memory; 8 fit the heavy limit
    assert 8 * parallel["worker_memory_mb"] + parallel["memory_headroom_mb"] <= STOP_RATIO * jobs
    assert float(parallel["vm_free_min_mb"]) > 0


def test_the_thresholds_are_in_config_and_marked_owner_choice():
    registry = yaml.safe_load((ROOT / "core" / "config" / "settings_registry.yaml").read_text(encoding="utf-8"))
    rows = {r.get("source", {}).get("key"): r for r in registry["settings"] if isinstance(r, dict)}
    for key in ("VM_FREE_HOLD_MB", "VM_FREE_INCIDENT_MB"):
        assert _conf(key).isdigit(), key
        assert rows[key]["status"] == "OWNER_CHOICE", key   # T-1023: an operations bound, no market claim
    assert int(_conf("VM_FREE_INCIDENT_MB")) < int(_conf("VM_FREE_HOLD_MB")), "tests stop before the incident level"
    assert _conf("HEAVY_WORK_WAIT_MINUTES").isdigit() and _conf("HEAVY_WORK_FILE").endswith("heavy-work.json")


# ── 2. the shared heavy-work lock ─────────────────────────────────────────────────────────────────────────────────
def _lock_env(tmp_path, *, busy: bool | None = None, age_s: int = 0, free_mb: int = 8000, wait_min: int = 30,
              **extra) -> dict:
    conf = tmp_path / "ops.conf"
    conf.write_text(f"DEV_MEMORY_GUARD=1\nHEAVY_RUN_SLOTS=2\nHOLD_MAX_MIN=15\nVM_FREE_HOLD_MB=2048\nVM_FREE_HOLD_WITH_BACKTEST_MB=3072\n"
                    f"HEAVY_WORK_WAIT_MINUTES={wait_min}\nHEAVY_WORK_FILE={tmp_path / 'heavy-work.json'}\n",
                    encoding="utf-8")
    if busy is not None:
        now = int(time.time()) - age_s
        (tmp_path / "heavy-work.json").write_text(json.dumps(
            {"at": "x", "at_epoch": now, "backtest": busy, "why": "41 backtest.core.cli", "vm": {"level": "ok"}}),
            encoding="utf-8")
    (tmp_path / "meminfo").write_text(f"MemTotal: 12000000 kB\nMemAvailable: {free_mb * 1024} kB\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_HEAVY", "MM_DEV"))}
    env.update(MM_OPS_CONF=str(conf), MM_HEAVY_LOCK_DIR=str(tmp_path / "lock"), MM_MEMINFO=str(tmp_path / "meminfo"),
               MM_HEAVY_POLL_S="0.1", **extra)
    return env


def _why(env) -> subprocess.CompletedProcess:
    return subprocess.run([BASH, "-c", f'source "{HEAVY}"; heavy_work_why'], env=env, capture_output=True, text=True,
                          timeout=30)


def test_a_running_backtest_or_a_short_vm_holds_test_runs_and_a_stale_file_does_not(tmp_path):
    # owner 12 Nov: a backtest holds test runs only while the VM is also below VM_FREE_HOLD_WITH_BACKTEST_MB
    busy = _why(_lock_env(tmp_path, busy=True, free_mb=2500))
    assert busy.returncode == 0 and "a backtest is running (41 backtest.core.cli)" in busy.stdout
    assert _why(_lock_env(tmp_path, busy=True, free_mb=8000)).returncode == 1, "enough memory: tests run beside it"
    assert _why(_lock_env(tmp_path, busy=False)).returncode == 1
    assert _why(_lock_env(tmp_path, busy=True, age_s=16 * 60)).returncode == 1, "a stopped watchdog never holds forever"
    low = _why(_lock_env(tmp_path, busy=False, free_mb=1500))
    assert low.returncode == 0 and "1500 MB free, below VM_FREE_HOLD_MB 2048" in low.stdout
    assert _why(_lock_env(tmp_path)).returncode == 1   # no file at all


def test_acquire_refuses_with_one_line_and_75_and_runs_when_idle(tmp_path):
    script = f'source "{HEAVY}"; heavy_run_acquire 1 "unit test"; echo "rc=$?"'
    r = subprocess.run([BASH, "-c", script], env=_lock_env(tmp_path, busy=True, free_mb=2500, MM_HEAVY_NO_WAIT="1"),
                       capture_output=True, text=True, timeout=30)
    assert "rc=75" in r.stdout and "[heavy-run] REFUSED unit test: a backtest is running" in r.stderr
    r = subprocess.run([BASH, "-c", script], env=_lock_env(tmp_path, busy=True, free_mb=2500, wait_min=0), capture_output=True,
                       text=True, timeout=30)
    assert "rc=75" in r.stdout, "HEAVY_WORK_WAIT_MINUTES bounds the wait"
    r = subprocess.run([BASH, "-c", script], env=_lock_env(tmp_path, busy=False), capture_output=True, text=True,
                       timeout=30)
    assert "rc=0" in r.stdout, r.stderr


def test_the_targeted_vitest_runner_refuses_before_it_touches_node_modules(tmp_path):
    env = _lock_env(tmp_path, busy=True, free_mb=2500, MM_HEAVY_NO_WAIT="1")
    r = subprocess.run([BASH, str(ROOT / "scripts" / "collaboration-targeted.sh"), str(tmp_path / "app"), "x.test.js"],
                       env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 75 and "REFUSED" in r.stderr, r.stdout + r.stderr
    assert not (tmp_path / "app").exists()


def test_every_test_runner_takes_the_lock_and_stops_on_a_refusal():
    for rel, marker in (("scripts/run-gate.sh", "exit 75"), ("scripts/precheck.sh", "exit 75"),
                        ("scripts/guards.sh", "exit 75"), ("scripts/collaboration-targeted.sh", "exit 75"),
                        ("scripts/collaboration-targeted-playwright.sh", "set -euo pipefail"),
                        ("scripts/client-e2e.sh", "heavy_run_acquire")):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "heavy_run_acquire" in text and marker in text, rel


# ── the watchdog side ─────────────────────────────────────────────────────────────────────────────────────────────
def _watchdog():
    spec = importlib.util.spec_from_file_location("mm_watchdog_budget", ROOT / "deploy" / "docker" / "watchdog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WD = _watchdog()
TOP = """PID                 COMMAND
1                   python -m jobs.cli loop
41                  /usr/local/bin/python -m backtest.core.cli run --gate
57                  python -m backtest.core.incremental worker
"""
MEMINFO = "MemTotal:       12245000 kB\nMemFree:  100 kB\nMemAvailable:    819200 kB\n"


class _Done:
    def __init__(self, out: str, rc: int = 0):
        self.stdout, self.returncode = out, rc


def test_the_watchdog_names_the_backtest_and_writes_the_file_test_runs_read(tmp_path):
    assert WD.backtest_processes(TOP) == ["41 backtest.core.cli"]
    assert WD.backtest_processes("PID COMMAND\n1 python -m jobs.cli loop\n") == []
    # T-3302 / T-3303: the raw retention job and the option band fetches hold the heavy-work lock too
    assert WD.backtest_processes("PID COMMAND\n7 python -m backtest.tools.raw_retention --session 2026-11-26\n"
                                 "8 python -m backtest.tools.fetch_watch_band --session 2026-11-26 --scope fno\n") == \
        ["7 backtest.tools.raw_retention", "8 backtest.tools.fetch_watch_band"]
    inspect = [{"Name": "/marketmind-prod-jobs", "State": {"Status": "running"},
                "Config": {"Labels": {"com.docker.compose.service": "jobs", "com.docker.compose.project": "marketmind-prod"}}}]
    calls = []

    def docker(*args, timeout=60):
        calls.append(args)
        return _Done(TOP)
    body = WD.heavy_work_step(inspect, {"VM_FREE_INCIDENT_MB": "1024"}, 1_000_000.0, dry_run=False, state_dir=tmp_path,
                              docker=docker, meminfo_fn=lambda: MEMINFO)
    assert WD.jobs_container(inspect) is not None   # the inspect shape the watchdog reads
    assert calls and calls[0][:2] == ("top", WD.JOBS_CPU_CONTAINER) and body["backtest"] is True
    assert body["vm"]["level"] == "low" and body["vm"]["free_mb"] == 800
    written = (tmp_path / WD.HEAVY_WORK_FILE).read_text(encoding="utf-8")
    assert '"at_epoch": 1000000' in written and json.loads(written)["vm"]["incident_mb"] == 1024.0
    # the file in the exact form scripts/heavy-run.sh greps
    env = _lock_env(tmp_path, free_mb=2500)
    env["MM_HEAVY_WORK_FILE"] = str(tmp_path / WD.HEAVY_WORK_FILE)
    fresh = json.loads(written)
    fresh.update(at_epoch=int(time.time()), backtest=True)
    (tmp_path / WD.HEAVY_WORK_FILE).write_text(json.dumps(fresh), encoding="utf-8")
    assert _why(env).returncode == 0


def test_a_short_vm_is_an_incident_row_and_its_own_condition():
    ok = {"heavy_work": {"vm": WD.vm_memory_state(*WD.meminfo_mb(MEMINFO.replace("819200", "4000000")), {})}}
    low = {"heavy_work": {"vm": WD.vm_memory_state(*WD.meminfo_mb(MEMINFO), {"VM_FREE_INCIDENT_MB": "1024"})}}
    assert not WD.vm_low(ok) and WD.vm_low(low)
    assert WD.incident_key(ok) != WD.incident_key(low)
    assert WD.vm_memory_state(None, None, {})["level"] == "unknown"   # not measured is never an incident
    run_src = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    call = 'write_incident(state_dir / "incidents.jsonl", report)'   # the run's row (T-3304 writes the rest row before it)
    condition = run_src[run_src.index(call) - 400:run_src.index(call)]
    assert "vm_low(report)" in condition


# ── the backtest yields ──────────────────────────────────────────────────────────────────────────────────────────
def test_the_rebuild_stops_cleanly_when_the_vm_is_short_on_two_beats(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    from backtest.core import stale_check

    class Writer:
        claimed, units = True, 1

        def __init__(self):
            self.data = {"started_at": datetime(2026, 11, 11, 18, tzinfo=timezone.utc).isoformat()}
            self.advanced_at, self.finished = datetime(2026, 11, 11, 18, 5, tzinfo=timezone.utc), None

        def heartbeat(self, fields):
            self.data["heartbeat"] = fields

        def finish(self, state, reason=None):
            self.finished = (state, reason)

    free = [600.0]
    stops = []
    clock = lambda: datetime(2026, 11, 11, 18, 10, tzinfo=timezone.utc)   # noqa: E731
    w = Writer()
    watch = stale_check.RebuildWatch(w, lambda: stops.append(1), memory=lambda: (1000.0, 4608.0), clock=clock,
                                     log=lambda *a, **k: None, vm_free=lambda: free[0], vm_free_min_mb=768)
    assert watch.beat() is None and w.data["heartbeat"]["vm_free_mb"] == 600   # one low beat is not enough
    why = watch.beat()
    assert why.startswith("the WSL VM is short of memory: 600 MB free") and stops == [1] and w.finished[0] == "STOPPED"
    calm = stale_check.RebuildWatch(Writer(), lambda: stops.append(2), memory=lambda: (1000.0, 4608.0), clock=clock,
                                    log=lambda *a, **k: None, vm_free=lambda: 600.0, vm_free_min_mb=None)
    assert calm.beat() is None and calm.beat() is None and stops == [1], "no floor: no VM check"
    assert stale_check.vm_free_floor_mb({"parallel": {"vm_free_min_mb": 768}}) == 768
    assert stale_check.vm_free_floor_mb({"parallel": {}}) is None


# ── 3. copies on disk ─────────────────────────────────────────────────────────────────────────────────────────────
def test_test_copies_go_to_disk_and_only_temp_files_to_ram():
    guards = (ROOT / "scripts" / "guards.sh").read_text(encoding="utf-8")
    assert 'copy_base="${GUARDS_SHM:-/var/tmp}"' in guards and 'mktemp -d "$copy_base/mm-guards.' in guards
    impact = (ROOT / "scripts" / "impact-gate.sh").read_text(encoding="utf-8")
    assert 'WB="${IMPACT_WORK_BASE:-/var/tmp}"' in impact and 'W="$(mktemp -d "$WB/impact-gate.' in impact
    commands = (ROOT / "docs" / "COMMANDS.md").read_text(encoding="utf-8")
    assert "/dev/shm/vt" not in commands and "/var/tmp/vt/core/web" in commands
