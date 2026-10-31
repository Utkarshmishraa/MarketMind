"""T-1665 (owner 24 Oct 2026: "again memory is throttling ... we should cleanup this automatically"; "make it 20%").
Measured: Windows 25.9 / 31.4 GB used, WSL 12.1 GB of its 14 GB cap, one Playwright run with ~12 headless Chromium and an
orphan next-server from a deleted /var/tmp copy running for 5.7 h. Dev tooling with one switch (DEV_MEMORY_GUARD):
  1. scripts/heavy-run.sh: at most HEAVY_RUN_SLOTS (2) heavy runs; a third waits (printing why), the gate takes both,
     nested callers never wait for themselves, Playwright workers sized from free memory;
  2. scripts/agent-scratch-cleanup.sh --processes: stops leftover test processes (folder deleted / older than 90 min),
     never one below a held slot or a live gate;
  3. deploy/docker/watchdog.py: below 20 % Windows free memory it holds new heavy runs (and drops the WSL cache), lifts
     the hold above 30 %, and publishes one plain line for System > Health."""
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from gate_harness import NM_SCRIPTS, fake_repo, job_table, nm_cached_install

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

ROOT = Path(__file__).resolve().parents[2]
HEAVY = ROOT / "scripts" / "heavy-run.sh"
REAPER = ROOT / "scripts" / "agent-scratch-cleanup.sh"
bash_only = pytest.mark.skipif(os.name == "nt", reason="needs Linux bash and flock")


def _watchdog():
    spec = importlib.util.spec_from_file_location("mm_watchdog_t1665", ROOT / "deploy" / "docker" / "watchdog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


WD = _watchdog()


# ── 1. the limiter ────────────────────────────────────────────────────────────────────────────────────────────────
@pytest.fixture
def lim(tmp_path):
    conf = tmp_path / "ops.conf"
    conf.write_text("DEV_MEMORY_GUARD=1\nHEAVY_RUN_SLOTS=2\nHOLD_MAX_MIN=15\nPW_GB_PER_WORKER=1.5\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_HEAVY", "MM_DEV"))}
    env.update(MM_HEAVY_LOCK_DIR=str(tmp_path / "lock"), MM_OPS_CONF=str(conf), MM_HEAVY_POLL_S="0.1")
    procs = []

    def start(name: str, slots: int = 1, **extra):
        script = (f'source "{HEAVY}"; heavy_run_acquire {slots} "{name}"; touch "{tmp_path}/{name}.got"; '
                  f'while [ ! -f "{tmp_path}/{name}.stop" ]; do sleep 0.1; done')
        p = subprocess.Popen(["bash", "-c", script], env={**env, **extra}, stderr=subprocess.PIPE, text=True)
        procs.append(p)
        return p

    def got(name: str, within: float = 6.0) -> bool:
        end = time.time() + within
        while time.time() < end:
            if (tmp_path / f"{name}.got").exists():
                return True
            time.sleep(0.05)
        return False

    def stop(name: str):
        (tmp_path / f"{name}.stop").touch()

    yield type("L", (), {"start": start, "got": got, "stop": stop, "env": env, "tmp": tmp_path,
                         "lock": tmp_path / "lock"})
    for f in tmp_path.glob("*.got"):
        stop(f.stem)
    for p in procs:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()


@bash_only
def test_two_holders_run_and_a_third_waits_with_the_reason(lim):
    lim.start("A"); lim.start("B")
    assert lim.got("A") and lim.got("B")
    c = lim.start("C")
    assert not lim.got("C", within=1.5)
    lim.stop("A")
    assert lim.got("C", within=8)          # A's holder notices its caller left within 2 s
    lim.stop("B"); lim.stop("C")
    c.wait(timeout=10)
    assert "all 2 heavy-run slots are busy" in c.stderr.read()


@bash_only
def test_the_gate_takes_both_slots_and_waits_for_a_running_one(lim):
    lim.start("A")
    assert lim.got("A")
    lim.start("gate", slots=2)
    assert not lim.got("gate", within=1.5)
    lim.stop("A")
    assert lim.got("gate", within=8)
    lim.start("D")
    assert not lim.got("D", within=1.5)    # the gate holds both
    lim.stop("gate")
    assert lim.got("D", within=8)


@bash_only
def test_a_nested_caller_and_the_off_switch_never_wait(lim):
    lim.start("A"); lim.start("B")
    assert lim.got("A") and lim.got("B")
    lim.start("nested", MM_HEAVY_SLOT_HELD="1")
    lim.start("off", MM_DEV_MEMORY_GUARD="0")
    assert lim.got("nested", within=3) and lim.got("off", within=3)


@bash_only
def test_a_memory_hold_makes_new_runs_wait_until_released_and_a_stale_hold_is_ignored(lim):
    subprocess.run(["bash", str(HEAVY), "hold", "17% free"], env=lim.env, check=True, capture_output=True)
    p = lim.start("A")
    assert not lim.got("A", within=1.5)
    subprocess.run(["bash", str(HEAVY), "release"], env=lim.env, check=True, capture_output=True)
    assert lim.got("A", within=5)
    lim.stop("A"); p.wait(timeout=10)
    assert "memory is low (17% free" in p.stderr.read()
    subprocess.run(["bash", str(HEAVY), "hold", "old"], env=lim.env, check=True, capture_output=True)
    old = time.time() - 20 * 60
    os.utime(lim.lock / "hold", (old, old))
    lim.start("B")
    assert lim.got("B", within=3)          # the watchdog stopped refreshing it: expired after HOLD_MAX_MIN


@bash_only
@pytest.mark.parametrize("avail_kb, default, want", [(3 * 1048576, 4, 2), (512 * 1024, 4, 1), (20 * 1048576, 4, 4),
                                                     (20 * 1048576, 8, 8)])
def test_playwright_workers_are_sized_from_free_memory(lim, avail_kb, default, want):
    meminfo = lim.tmp / "meminfo"
    meminfo.write_text(f"MemTotal: 14000000 kB\nMemAvailable: {avail_kb} kB\n", encoding="utf-8")
    out = subprocess.run(["bash", "-c", f'source "{HEAVY}"; heavy_pw_workers {default}'],
                         env={**lim.env, "MM_MEMINFO": str(meminfo)}, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == str(want)


# T-1496: the callers are RUN (real script, a heavy-run.sh stub that records the request and stops the script there)
# instead of grepped for their acquire line; precheck.sh's 1 / 2 slots: tests/ops/test_t1531_precheck_is_the_gate.py
ACQUIRE_STUB = 'heavy_run_acquire() { echo "acquire $1 $2" >>"$LOG"; exit 0; }\n'


def _caller(tmp_path, script, *args, stubs=None, env=None):
    repo = fake_repo(tmp_path, real=(f"scripts/{script}",), stubs={"scripts/heavy-run.sh": ACQUIRE_STUB, **(stubs or {})})
    log = tmp_path / "acquire.log"
    out = subprocess.run(["bash", str(repo / "scripts" / script), *args], capture_output=True, text=True, timeout=60,
                         env={**os.environ, "LOG": str(log), **(env or {})})
    return out, (log.read_text(encoding="utf-8").splitlines() if log.exists() else [])


def _client(tmp_path):
    client = tmp_path / "client"
    for tool in ("next", "playwright"):
        bin_ = client / "node_modules" / ".bin" / tool
        bin_.parent.mkdir(parents=True, exist_ok=True)
        bin_.write_text("#!/bin/sh\n", encoding="utf-8")
        bin_.chmod(0o755)
    (client / "node_modules" / "@playwright" / "test").mkdir(parents=True)
    (client / ".next").mkdir()
    (client / ".next" / "BUILD_ID").write_text("x", encoding="utf-8")
    (client / "tests" / "e2e").mkdir(parents=True)
    (client / "tests" / "e2e" / "x.spec.ts").write_text("", encoding="utf-8")
    (tmp_path / "browsers" / "chromium-1").mkdir(parents=True)
    return client.resolve(), {"PLAYWRIGHT_BROWSERS_PATH": str(tmp_path / "browsers")}


@bash_only
def test_every_browser_run_takes_one_slot_before_it_starts(tmp_path):
    client, env = _client(tmp_path)
    out, calls = _caller(tmp_path / "e2e", "client-e2e.sh", str(client), env=env)
    assert calls == [f"acquire 1 client e2e ({client})"], out.stdout + out.stderr
    nm = client / "node_modules"
    out, calls = _caller(tmp_path / "targeted", "collaboration-targeted-playwright.sh", str(client),
                         "tests/e2e/x.spec.ts", env=env,
                         stubs={"scripts/nm-cache.sh": f'nm_for() {{ echo "{nm}"; }}\n',
                                "scripts/e2e-orchestrator-stub.sh": ""})
    assert calls == [f"acquire 1 targeted Playwright ({client})"], out.stdout + out.stderr


@bash_only
def test_the_gate_takes_both_slots_and_a_second_gate_fails_fast_on_the_gate_lock(tmp_path):
    import fcntl
    runs = tmp_path / "runs"
    stubs = {"scripts/market_hours_guard.py": ""}
    out, calls = _caller(tmp_path / "free", "run-gate.sh", stubs=stubs, env={"GATE_RUNS": str(runs)})
    assert calls == ["acquire 2 release gate"], out.stdout + out.stderr
    runs.mkdir(exist_ok=True)
    with open(runs / "run-gate.lock", "w") as held:      # another gate is running
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        out, calls = _caller(tmp_path / "busy", "run-gate.sh", stubs=stubs, env={"GATE_RUNS": str(runs)})
    assert out.returncode == 3 and "another release gate is running" in out.stdout
    assert calls == []                                   # refused at once, never queued for the heavy-run slots


@bash_only
@pytest.mark.parametrize("avail_kb, want", [(3 * 1048576, "2"), (512 * 1024, "1"), (20 * 1048576, "4")])
def test_the_release_gate_sizes_its_playwright_workers_from_free_memory(tmp_path, avail_kb, want):
    conf = tmp_path / "ops.conf"
    conf.write_text("DEV_MEMORY_GUARD=1\nPW_GB_PER_WORKER=1.5\n", encoding="utf-8")
    table = job_table(tmp_path, meminfo_kb=avail_kb, env_extra={"MM_OPS_CONF": str(conf), "MM_DEV_MEMORY_GUARD": "1"})
    assert table.env["PW_WORKERS"] == want               # at most 4 in the gate, one per 1.5 GB free



@bash_only
@pytest.mark.parametrize("market_hours, gate_jobs, want", [(True, 9, "4"), (False, 9, "6"), (False, 6, "4"), (False, 16, "6")])
def test_t1132_the_gate_runs_6_playwright_workers_off_market_and_4_in_market_hours(tmp_path, market_hours, gate_jobs,
                                                                                    want):
    # T-1132 (owner 25 Oct): off-market cap 6 (measured: 8 workers left too little of the 6G cap), market hours stay 4
    conf = tmp_path / "ops.conf"
    conf.write_text("DEV_MEMORY_GUARD=1\nPW_GB_PER_WORKER=1.5\n", encoding="utf-8")
    table = job_table(tmp_path, meminfo_kb=20 * 1048576, market_hours=market_hours, gate_jobs=gate_jobs,
                      env_extra={"MM_OPS_CONF": str(conf), "MM_DEV_MEMORY_GUARD": "1"})
    assert table.env["PW_WORKERS"] == want

def _probe_copy(tmp_path):
    """A fake repo with the real perf-probe.sh and heavy-run.sh; its 'browser' only records that it ran."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "deploy").mkdir()
    for n in ("perf-probe.sh", "heavy-run.sh", *(Path(r).name for r in NM_SCRIPTS)):
        (repo / "scripts" / n).write_bytes((ROOT / "scripts" / n).read_bytes().replace(b"\r\n", b"\n"))
    nm_cached_install(repo, repo / "nmcache")                       # T-2290: the probe takes node_modules from nm_for
    (repo / "scripts" / "post-deploy-smoke.cjs").write_text(
        "require('fs').writeFileSync(require('path').join(__dirname, 'ran'), process.argv.slice(2).join(' ')"
        " + '\\nNODE_PATH=' + process.env.NODE_PATH)\n",
        encoding="utf-8")
    (repo / "deploy" / "ops.conf").write_text("DEV_MEMORY_GUARD=1\nHEAVY_RUN_SLOTS=2\nHOLD_MAX_MIN=15\nPERF_PROBE_KEEP=7\n",
                                              encoding="utf-8")
    return repo


@bash_only
def test_the_perf_probe_skips_at_once_while_memory_is_held(lim):
    repo = _probe_copy(lim.tmp)
    lim.lock.mkdir(parents=True, exist_ok=True)
    (lim.lock / "hold").write_text("Windows free 12%\n", encoding="utf-8")
    env = {**lim.env, "MM_OPS_CONF": str(repo / "deploy" / "ops.conf"), "NM_CACHE_ROOT": str(repo / "nmcache")}
    t0 = time.time()
    r = subprocess.run(["bash", str(repo / "scripts" / "perf-probe.sh")], env=env, capture_output=True, text=True,
                       timeout=20)
    assert r.returncode == 0 and "skipped: memory hold is on (Windows free 12%" in r.stdout
    assert time.time() - t0 < 5                                     # skips, never queues behind the hold
    assert not (repo / "scripts" / "ran").exists()                  # no browser started
    assert not list(lim.lock.glob("slot.*.owner"))                  # no slot taken


@bash_only
def test_the_perf_probe_waits_for_a_slot_like_every_browser_run(lim):
    repo = _probe_copy(lim.tmp)
    env = {**lim.env, "MM_OPS_CONF": str(repo / "deploy" / "ops.conf"), "NM_CACHE_ROOT": str(repo / "nmcache")}
    lim.start("A"); lim.start("B")
    assert lim.got("A") and lim.got("B")
    p = subprocess.Popen(["bash", str(repo / "scripts" / "perf-probe.sh")], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(1.5)                                             # both slots busy: the probe has not started
        assert p.poll() is None and not (repo / "scripts" / "ran").exists()
        lim.stop("A")
        p.wait(timeout=20)
    finally:
        if p.poll() is None:
            p.kill()
    assert "perf probe waits: all 2 heavy-run slots are busy" in p.stderr.read()
    ran = repo / "scripts" / "ran"
    if not Path("/opt/node/bin/node").exists() and not Path("/usr/bin/node").exists():
        pytest.skip("no node on this machine: the slot wait is proven, the browser start is not")
    assert ran.exists() and "--probe --keep 7" in ran.read_text(encoding="utf-8")
    # T-2290: Playwright comes from nm_for's install of the lock, never the shared /opt folder
    assert f"NODE_PATH={repo / 'nmcache'}/web-" in ran.read_text(encoding="utf-8")


# ── 2. the orphan reaper ──────────────────────────────────────────────────────────────────────────────────────────
@bash_only
def test_the_reaper_stops_orphans_and_spares_protected_runs(tmp_path):
    hz = int(subprocess.run(["getconf", "CLK_TCK"], capture_output=True, text=True).stdout.strip() or 100)
    up = 100_000
    proc, lock, gates = tmp_path / "proc", tmp_path / "lock", tmp_path / "gate-runs"
    proc.mkdir(); lock.mkdir(); (gates / "run.x").mkdir(parents=True)
    (proc / "uptime").write_text(f"{up}.5 1.0\n")
    live_dir = tmp_path / "copy"; live_dir.mkdir()

    def ps(pid, ppid, age_min, cmd, cwd):
        d = proc / str(pid); d.mkdir()
        start = (up - age_min * 60) * hz
        fields = ["S", str(ppid)] + ["0"] * 17 + [str(start)]
        (d / "stat").write_text(f"{pid} (x y) {' '.join(fields)} 0 0\n")
        (d / "cmdline").write_bytes(cmd.replace(" ", "\0").encode())
        os.symlink(cwd, d / "cwd")

    ps(10, 1, 340, "node /x/node_modules/.bin/next-server (v14)", "/var/tmp/gone (deleted)")   # the 5.7 h orphan
    ps(11, 1, 120, "/root/.cache/ms-playwright/chromium_headless_shell-1/headless_shell --x", str(live_dir))
    ps(12, 1, 10, "node playwright test --reporter=list", str(live_dir))                       # young: kept
    ps(20, 1, 300, "bash scripts/precheck.sh client", str(live_dir))                           # slot holder, no match
    ps(21, 20, 300, "node next start -p 1234", str(live_dir))                                  # below a held slot
    ps(30, 1, 300, "bash scripts/release-gate.sh HEAD", str(gates / "run.x"))
    ps(31, 1, 300, "node vitest run", str(gates / "run.x" / "web"))                            # in a live gate folder
    ps(40, 1, 400, "node next start -p 4000", "/opt/marketmind/mia/web")                       # deployed: never
    ps(50, 1, 400, "python -m http.server", str(live_dir))                                     # not a test process
    (lock / "slot.0.owner").write_text("20 1700000000 precheck client\n")
    (gates / "run.x" / "gate.pid").write_text("30\n")
    (gates / "run.x" / "web").mkdir()
    env = {**os.environ, "REAP_PROC": str(proc), "MM_HEAVY_LOCK_DIR": str(lock), "GATE_RUNS": str(gates),
           "MM_DEV_MEMORY_GUARD": "1", "ORPHAN_MAX_AGE_MIN": "90", "REAP_LOG": str(tmp_path / "reap.log")}
    out = subprocess.run(["bash", str(REAPER), "--processes"], env=env, capture_output=True, text=True, timeout=60)
    lines = [ln for ln in out.stdout.splitlines() if ln.startswith("would stop")]
    stopped = {int(ln.split(" pid ")[1].split(",")[0]) for ln in lines}
    assert stopped == {10, 11}, out.stdout + out.stderr
    assert any("pid 10, its folder was deleted" in ln for ln in lines)
    assert any("pid 11, running 120 min (limit 90)" in ln for ln in lines)
    assert not (tmp_path / "reap.log").exists()   # a fixture table is never signalled or logged
    off = subprocess.run(["bash", str(REAPER), "--processes"], env={**env, "MM_DEV_MEMORY_GUARD": "0"},
                         capture_output=True, text=True, timeout=60)
    assert "orphan reaper: off" in off.stdout and "would stop" not in off.stdout


# ── 3. the memory guard ───────────────────────────────────────────────────────────────────────────────────────────
def test_the_thresholds_are_one_config_20_and_30():
    conf = WD.POLICY.load_conf()
    cfg = WD.memory_conf(conf)
    assert (cfg["free_pct"], cfg["resume_pct"], cfg["enabled"]) == (20.0, 30.0, True)
    assert WD.memory_conf({"MEMORY_GUARD_FREE_PCT": "25", "MEMORY_GUARD_RESUME_PCT": "20"})["resume_pct"] == 30.0
    registry = (ROOT / "core" / "config" / "settings_registry.yaml").read_text(encoding="utf-8")
    for key in ("DEV_MEMORY_GUARD", "HEAVY_RUN_SLOTS", "PW_GB_PER_WORKER", "MEMORY_GUARD_FREE_PCT",
                "MEMORY_GUARD_RESUME_PCT", "HOLD_MAX_MIN", "ORPHAN_MAX_AGE_MIN", "REAPER_EVERY_MINUTES"):
        assert f"key: {key}\n" in registry


@pytest.mark.parametrize("free, held, refresh_age, action, hold", [
    (19.9, False, 0, "hold", True), (20.0, False, 0, "none", False), (15, True, 60, "none", True),
    (15, True, 301, "refresh", True), (25, True, 0, "none", True), (30.0, True, 0, "none", True),
    (30.1, True, 0, "release", False), (None, True, 0, "none", True), (50, False, 0, "none", False)])
def test_guard_thresholds(free, held, refresh_age, action, hold):
    cfg = WD.memory_conf({"MEMORY_GUARD_FREE_PCT": "20", "MEMORY_GUARD_RESUME_PCT": "30"})
    now = 10_000.0
    d = WD.memory_decision(free, {"hold": held, "refresh_at": now - refresh_age}, now, cfg)
    assert (d["action"], d["hold"]) == (action, hold)


def test_the_off_switch_lifts_a_hold():
    cfg = WD.memory_conf({"DEV_MEMORY_GUARD": "0"})
    assert WD.memory_decision(5, {"hold": True}, 0, cfg) == {"action": "release", "hold": False}
    assert WD.memory_decision(5, {}, 0, cfg)["action"] == "off"


class _Res:
    def __init__(self, out="", code=0):
        self.stdout, self.stderr, self.returncode = out, "", code


def test_memory_step_holds_through_wsl_run_then_releases_and_reaps():
    calls = []

    def runner(script, *args, keep_cache):
        calls.append((script, args, keep_cache))
        if script == "scripts/agent-scratch-cleanup.sh":
            return _Res("stopped 2026-10-24T04:00:00Z pid 10, its folder was deleted: next-server\n"
                        "orphan reaper: stopped 1 leftover test process(es)\n")
        return _Res()

    conf = {"MEMORY_GUARD_FREE_PCT": "20", "MEMORY_GUARD_RESUME_PCT": "30", "REAPER_EVERY_MINUTES": "15"}
    state, new = {}, {}
    out = WD.memory_step(conf, state, new, 1_000_000.0, dry_run=False, free_fn=lambda: 17.4, runner=runner,
                         running_fn=lambda: True)
    assert calls[0][0] == "scripts/heavy-run.sh" and calls[0][1][0] == "hold" and calls[0][2] is False   # cache dropped
    assert calls[1] == ("scripts/agent-scratch-cleanup.sh", ("--processes",), True)
    assert calls[2] == ("deploy/docker/wsl-cache-drop.sh", (), True)          # the 30-minute cache drop, no --always
    assert new["memory"]["cache_drop_at"] == 1_000_000.0 and out["cache_drop"] == "done"
    assert out["hold"] and out["stopped"] and new["memory"]["reaped"] == 1
    assert out["line"].startswith("Memory low: 17% free. New test runs wait until it is above 30%")
    assert "Leftover test processes stopped at" in out["line"]
    calls.clear()
    out = WD.memory_step(conf, new, {}, 1_000_060.0, dry_run=False, free_fn=lambda: 26, runner=runner,
                         running_fn=lambda: True)
    assert calls == [] and out["hold"]                                       # between 20 and 30: still held
    later = {}
    out = WD.memory_step(conf, new, later, 1_000_120.0, dry_run=False, free_fn=lambda: 31, runner=runner,
                         running_fn=lambda: True)
    assert calls == [("scripts/heavy-run.sh", ("release",), True)] and not out["hold"]
    assert out["line"].startswith("Memory: 31% free. Test runs are not held")


def test_a_failed_hold_is_retried_and_no_runner_changes_nothing():
    state, new = {}, {}
    out = WD.memory_step({}, state, new, 0.0, dry_run=False, free_fn=lambda: 10, runner=lambda *a, **k: _Res(code=1),
                         running_fn=lambda: False)
    assert out["result"].startswith("failed") and not new["memory"].get("hold")
    out = WD.memory_step({}, {}, {}, 0.0, dry_run=False, free_fn=lambda: 10, runner=None)
    assert out["action"] == "hold" and "result" not in out


def test_the_cache_drop_runs_every_30_minutes_with_the_guard_off_and_never_wakes_wsl():
    """T-1279: the 30-minute WSL cache drop (once the 'MarketMind WSL cache drop' scheduled task) is the watchdog's."""
    calls = []

    def runner(script, *args, keep_cache):
        calls.append((script, args, keep_cache))
        return _Res()

    off = {"DEV_MEMORY_GUARD": "0"}
    new = {}
    out = WD.memory_step(off, {}, new, 5_000.0, dry_run=False, free_fn=lambda: 50, runner=runner, running_fn=lambda: True)
    assert calls == [("deploy/docker/wsl-cache-drop.sh", (), True)] and out["cache_drop"] == "done"
    calls.clear()
    WD.memory_step(off, new, {}, 5_000.0 + 1_799, dry_run=False, free_fn=lambda: 50, runner=runner,
                   running_fn=lambda: True)
    assert calls == []                                                       # not due yet
    later = {}
    WD.memory_step(off, new, later, 5_000.0 + 1_800, dry_run=False, free_fn=lambda: 50, runner=runner,
                   running_fn=lambda: False)
    assert calls == [] and later["memory"]["cache_drop_at"] == 6_800.0       # distro down: skipped, not started
    assert later["memory"]["cache_drop"] == "skipped"                        # never an old 'done' left standing
    WD.memory_step(off, {}, {}, 0.0, dry_run=True, free_fn=lambda: 50, runner=runner, running_fn=lambda: True)
    assert calls == []                                                       # a dry run runs nothing
    assert not (ROOT / "deploy" / "docker" / "Install-StartupCacheDrop.ps1").exists()


def test_t2504_with_ubuntu_stopped_the_drop_runs_in_dockers_distro_never_starting_ubuntu():
    """Owner 31 Oct: VmmemWSL 11.6 GB while the app used ~3 GB. Ubuntu had stopped itself, Docker's distro kept the VM and
    its 7.7 GB page cache alive, and the old step skipped every drop (and kept an old 'done')."""
    calls, vm = [], []

    def runner(script, *args, keep_cache):
        calls.append(script)
        return _Res()

    def vm_dropper():
        vm.append(1)
        return _Res()
    out = WD.memory_step({}, {}, {}, 9_000.0, dry_run=False, free_fn=lambda: 50, runner=runner,
                         running_fn=lambda: False, vm_dropper=vm_dropper)
    assert vm == [1] and "deploy/docker/wsl-cache-drop.sh" not in calls and out["cache_drop"] == "done"
    vm.clear()
    WD.memory_step({}, {}, {}, 9_000.0, dry_run=False, free_fn=lambda: 50, runner=runner, running_fn=lambda: True,
                   vm_dropper=vm_dropper)
    assert vm == [] and "deploy/docker/wsl-cache-drop.sh" in calls          # Ubuntu up: the drop runs there, once
    gone = {}
    WD.memory_step({}, {}, gone, 9_000.0, dry_run=False, free_fn=lambda: 50, runner=runner, running_fn=lambda: False,
                   vm_dropper=lambda: None)
    assert gone["memory"]["cache_drop"] == "skipped"                         # no distro running: nothing started


def test_t2504_dockers_distro_gets_the_same_script_with_lf_ends_and_is_never_started(monkeypatch):
    seen = []
    monkeypatch.setattr(WD, "running_distros", lambda timeout=15: {"Ubuntu-22.04"})
    monkeypatch.setattr(WD, "hidden_run", lambda *a, **k: seen.append((a, k)) or _Res())
    assert WD.docker_vm_cache_drop() is None and seen == []                  # Docker's distro down: not started
    monkeypatch.setattr(WD, "running_distros", lambda timeout=15: {"docker-desktop"})
    assert WD.docker_vm_cache_drop().returncode == 0
    (cmd,), kw = seen[0]
    assert cmd == ["wsl.exe", "-d", "docker-desktop", "-u", "root", "--", "sh", "-s"]
    script = (ROOT / "deploy" / "docker" / "wsl-cache-drop.sh").read_bytes().replace(b"\r\n", b"\n")
    assert kw["input"] == script and b"\r" not in kw["input"] and b"drop_caches" in kw["input"]


def test_the_line_reaches_system_health():
    report = {"at": "20261024T040000Z", "actions": [], "disk": {"level": "ok"}, "storage": {}, "kernel": {},
              "memory": {"line": "Memory: 40% free. Test runs are not held (they wait below 20%)."}}
    body = WD.status_body(report, interval_seconds=60)
    assert body["memory"].startswith("Memory: 40% free")
    sys.path.insert(0, str(ROOT / "core"))
    try:
        from ideas import ops_board, system_status   # noqa: PLC0415
        from ideas.operations import Operations   # noqa: PLC0415
        from ideas.storage import Repository   # noqa: PLC0415
        from shared.observability import sqlite_pool   # noqa: PLC0415
    finally:
        sys.path.pop(0)
    import asyncio
    import json
    import tempfile
    from datetime import datetime, timezone
    now = datetime(2026, 10, 24, 4, 0, 30, tzinfo=timezone.utc)
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "status.json"
        f.write_text(json.dumps({**body, "platform": "ok"}), encoding="utf-8")
        got = system_status.watchdog_source(f, lambda: now)()
        assert got["memory"] == body["memory"]

        # T-1496: the System > Health board header carries it (was a grep for the key list in ops_board.py)
        async def status_get():
            return {"overall": "OK", "sources": {"watchdog": got}}

        async def no_http(url, headers, timeout):
            raise OSError("no AI service in this test")
        board = ops_board.OpsBoard(status_get=status_get, summary=lambda: {},
                                   store=Operations(Repository(Path(d) / "ops.db"), {}).store,
                                   aiad_cfg=lambda: ("http://ai.invalid", "t"), http_get=no_http,
                                   now=lambda: now, jobs=lambda at: {})
        header = asyncio.run(board.get())["header"]
        sqlite_pool.close_all()   # the pool keeps this thread's connections open; Windows cannot delete an open file
    assert header["watchdog"]["memory"] == body["memory"]


def test_wsl_path():
    assert WD.wsl_path(Path("D:/MarketMind/scripts/heavy-run.sh")) in ("/mnt/d/MarketMind/scripts/heavy-run.sh",
                                                                       "D:/MarketMind/scripts/heavy-run.sh")
    if os.name == "nt":
        assert WD.wsl_path(Path(r"D:\MarketMind\scripts\x.sh")) == "/mnt/d/MarketMind/scripts/x.sh"
