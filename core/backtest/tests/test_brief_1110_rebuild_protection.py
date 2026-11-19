"""Owner incident brief 10 Nov 2026 (P0 rebuild resource protection), regression tests 13-15 and the guard around them.

10 Nov (a holiday): a deploy's stale-cache rebuild ran 10 workers in the 6 GB jobs container, filled it (watchdog
memory.jsonl 6144/6144 MB), thrashed through ~4 GB of swap (~1.2 TB of disk I/O) and stalled at 1 of 224 symbols;
rebuild_progress.json still said RUNNING on 11 Nov. On the old code: ``rebuild_running`` read the gate store's
unfinished run row (written only at the cli's end) so it never saw a running rebuild, nothing owned the rebuild, a
killed rebuild's RUNNING progress stayed, and nothing watched memory or a stall. Temp folders, fake memory readers and
clocks; no real rebuild, no Docker."""
from __future__ import annotations

import gzip
import json
import os
import signal
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backtest.core import gate_store, incremental, run_wait, stale_check

CORE = Path(__file__).resolve().parents[2]
T0 = datetime(2026, 11, 10, 9, 22, tzinfo=timezone.utc)


class Sink:
    def __init__(self):
        self.text = ""

    def write(self, text):
        self.text += text

    def flush(self):
        pass


class Clock:
    def __init__(self, at=T0):
        self.at = at

    def __call__(self):
        return self.at


def _stale(monkeypatch, root):
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "STALE", "reason": "code changed", "version": "v-new",
                                                        "built_for": "v-old"})
    monkeypatch.setattr(stale_check, "rebuild_on_deploy", lambda: True)   # owner 19 Nov 2026: these test the rebuild itself
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setattr(stale_check, "seconds_until_live_window", lambda: None)
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(root))   # T-4136: never a stand-in a lazily imported module copies


# 13 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_13_the_rebuild_lock_prevents_a_second_rebuild(tmp_path, monkeypatch, capsys):
    _stale(monkeypatch, tmp_path)
    ran = []
    monkeypatch.setattr(run_wait, "run", lambda *a, **k: ran.append(a) or 0)
    first = stale_check.rebuild_lock(tmp_path)
    try:
        assert stale_check.main(["--rebuild"]) == 0
    finally:
        first.close()
    out = capsys.readouterr().out
    assert ran == [] and f"already running (process {os.getpid()}" in out
    assert stale_check.rebuild_running(tmp_path) is False                  # released: the next one may start


# 14 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_14_a_killed_rebuild_releases_its_lock_and_its_progress_is_recovered(tmp_path):
    code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from backtest.core import stale_check as s; "
            "h = s.rebuild_lock(sys.argv[2]); print('held', flush=True); time.sleep(60)")
    proc = subprocess.Popen([sys.executable, "-c", code, str(CORE), str(tmp_path)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "held"
        assert stale_check.rebuild_lock_holder(tmp_path)["pid"] == proc.pid
        progress = stale_check.progress_path(tmp_path)
        progress.parent.mkdir(parents=True, exist_ok=True)
        progress.write_text(json.dumps({"state": "RUNNING", "version": "v-new", "started_at": T0.isoformat(),
                                        "updated_at": (T0 + timedelta(minutes=7)).isoformat(),
                                        "fo": {"done": 1, "total": 224}}), encoding="utf-8")
        assert stale_check.recover_interrupted(tmp_path) is None          # its owner still runs: not touched
        proc.send_signal(signal.SIGKILL)                                   # the OOM killer / a container stop
        proc.wait(timeout=10)
    finally:
        if proc.poll() is None:
            proc.kill()
    assert stale_check.rebuild_lock_holder(tmp_path) is None              # the OS released it
    old = stale_check.recover_interrupted(tmp_path, clock=Clock(T0 + timedelta(days=1)))
    assert old["state"] == "RUNNING"
    fixed = json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))
    assert fixed["state"] == "INTERRUPTED" and fixed["fo"] == {"done": 1, "total": 224} and "resumes" in fixed["reason"]
    assert stale_check.rebuild_progress(tmp_path, T0) is None             # readers no longer show it as running


def test_14b_the_next_rebuild_recovers_and_says_so(tmp_path, monkeypatch, capsys):
    _stale(monkeypatch, tmp_path)
    progress = stale_check.progress_path(tmp_path)
    progress.parent.mkdir(parents=True, exist_ok=True)
    progress.write_text(json.dumps({"state": "RUNNING", "version": "v-new", "started_at": T0.isoformat(),
                                    "updated_at": T0.isoformat(), "fo": {"done": 1, "total": 224}}), encoding="utf-8")

    def fake_run(args, session, budget, root=None, main=None, **kw):
        print("1/2 NIFTY: 3 trades")
        print("2/2 BANKNIFTY: 1 trades")
        return 0
    monkeypatch.setattr(run_wait, "run", fake_run)
    monkeypatch.setattr(run_wait, "lock_free", lambda root: True)
    assert stale_check._rebuild(tmp_path, stale_check.status(), ["run", "--gate"], stop=lambda: None,
                                watch_start=False) == 0
    assert "marked INTERRUPTED" in capsys.readouterr().out
    assert json.loads(progress.read_text(encoding="utf-8"))["state"] == "FINISHED"


# 15 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _gate(tmp_path):
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run = store.begin_run("v-old", None, inputs={})
    store.finish_run(run, "v-old", [], [], 0)
    return store


def test_15_memory_pressure_stops_the_rebuild_cleanly_and_leaves_the_cache_as_it_was(tmp_path):
    store = _gate(tmp_path)
    clock, stops, events = Clock(), [], []
    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=clock)
    mem = [(3000.0, 6144.0)]
    watch = stale_check.RebuildWatch(writer, lambda: stops.append(clock()), memory=lambda: mem[0], clock=clock,
                                     log=lambda e, **f: events.append((e, f)))
    print("1/224 NIFTY: 12 trades", file=writer)
    clock.at += timedelta(minutes=2)
    assert watch.beat() is None and stops == []
    beat = json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))["heartbeat"]
    assert beat["memory_mb"] == 3000 and beat["memory_limit_mb"] == 6144 and beat["symbols_per_minute"] == 0.5
    mem[0] = (5900.0, 6144.0)                                  # above 92 %: one high beat is not enough
    clock.at += timedelta(seconds=30)
    assert watch.beat() is None and stops == []
    clock.at += timedelta(seconds=30)
    why = watch.beat()
    assert why.startswith("memory pressure: 5900 of 6144 MB") and len(stops) == 1
    assert watch.beat() == why and len(stops) == 1             # stopped once
    saved = json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))
    assert saved["state"] == "STOPPED" and saved["reason"] == why
    writer.finish("FAILED")                                     # the run's own end never hides why it stopped
    assert json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))["state"] == "STOPPED"
    assert [e for e, _ in events].count("backtest_rebuild_stopped") == 1
    # the gate cache: still the old complete run (cells and COMPLETE are written only by a finished run)
    assert store.latest_run("COMPLETE")["config_version"] == "v-old"
    assert store.latest_run(None)["config_version"] == "v-old"


def test_15b_a_killed_worker_leaves_no_half_record_and_a_torn_checkpoint_is_recomputed(tmp_path):
    key = {"key": "k1", "gate_config_version": "v", "shared": "k1", "parts": {}, "part_layers": {}, "part_symbols": {}}
    store = incremental.UnitStore(tmp_path / "inc", key)
    record = {"resume_from": None, "digest": None, "last_session": None, "computed_at": "x", "trades": [],
              "trade_days": [], "rejected": [], "rejected_days": [], "gaps": [], "spans": []}
    store.save("MODELLED", "5minute", "NIFTY", record)
    path = store.path("MODELLED", "5minute", "NIFTY")
    # a worker killed mid-write leaves only its own temp file: the record it would have replaced still loads
    path.with_name(f"{path.name}.99999.tmp").write_bytes(b"\x1f\x8b torn")
    assert store.load("MODELLED", "5minute", "NIFTY")[1] == "OK"
    cp = incremental.RunCheckpoint(tmp_path / "inc", "run1")
    cp.save(0, {"task": ("FO", "NIFTY", ["5minute"], ["MODELLED"]), "trades": [], "rejected": [], "gaps": []})
    cp.path(1).parent.mkdir(parents=True, exist_ok=True)
    cp.path(1).write_bytes(gzip.compress(b'{"key": "run1", "task": [')[:20])   # torn by a kill
    assert cp.load(0, ("FO", "NIFTY", ["5minute"], ["MODELLED"])) is not None
    assert cp.load(1, ("FO", "BANKNIFTY", ["5minute"], ["MODELLED"])) is None   # computed again, never an error


def test_a_rebuild_that_stops_advancing_is_stopped(tmp_path):
    clock, stops = Clock(), []
    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=clock)
    watch = stale_check.RebuildWatch(writer, lambda: stops.append(1), memory=lambda: None, clock=clock,
                                     stall_minutes=30, log=lambda e, **f: None)
    print("1/224 NIFTY: 12 trades", file=writer)
    clock.at += timedelta(minutes=29)
    assert watch.beat() is None
    clock.at += timedelta(minutes=1)
    assert watch.beat() == "stalled: no symbol finished for 30 min" and stops == [1]


def test_a_rebuild_still_waiting_for_the_run_lock_is_never_stopped(tmp_path):
    clock, stops = Clock(), []
    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=clock)
    watch = stale_check.RebuildWatch(writer, lambda: stops.append(1), memory=lambda: (6100.0, 6144.0), clock=clock,
                                     log=lambda e, **f: None)
    for _ in range(3):
        clock.at += timedelta(hours=1)
        assert watch.beat() is None
    assert stops == [] and not stale_check.progress_path(tmp_path).exists()   # never claimed the file


@pytest.mark.parametrize("v2", [True, False])
def test_the_container_memory_is_read_without_the_page_cache(tmp_path, v2):
    gib = 1 << 30
    if v2:
        (tmp_path / "memory.max").write_text(f"{6 * gib}\n")
        (tmp_path / "memory.current").write_text(f"{5 * gib}\n")
        (tmp_path / "memory.stat").write_text(f"anon 123\ninactive_file {2 * gib}\n")
    else:
        (tmp_path / "memory").mkdir()
        (tmp_path / "memory" / "memory.limit_in_bytes").write_text(f"{6 * gib}\n")
        (tmp_path / "memory" / "memory.usage_in_bytes").write_text(f"{5 * gib}\n")
        (tmp_path / "memory" / "memory.stat").write_text(f"total_inactive_file {2 * gib}\n")
    assert stale_check.cgroup_memory_mb(tmp_path) == (3072.0, 6144.0)


def test_no_limit_means_no_memory_guard(tmp_path):
    (tmp_path / "memory.max").write_text("max\n")
    (tmp_path / "memory.current").write_text("123\n")
    assert stale_check.cgroup_memory_mb(tmp_path) is None
    assert stale_check.cgroup_memory_mb(tmp_path / "missing") is None


def test_the_jobs_container_has_no_swap_and_the_workers_fit_its_memory(monkeypatch):
    """10 Nov: 10 workers and Docker's default swap (as much again as the memory) thrashed for hours."""
    monkeypatch.delenv(incremental.WORKERS_ENV, raising=False)
    import yaml
    root = CORE.parent
    compose = yaml.safe_load((root / "deploy" / "docker" / "compose.yaml").read_text(encoding="utf-8"))
    jobs = compose["services"]["jobs"]
    assert jobs["memswap_limit"] == jobs["mem_limit"] and str(jobs["mem_limit"])[-1] in "mg"   # size: tests/ops/test_memory_budget.py (T-3379)
    limit_mb = float(str(jobs["mem_limit"])[:-1]) * (1024 if str(jobs["mem_limit"]).endswith("g") else 1)
    parallel = yaml.safe_load((CORE / "config" / "backtest.yaml").read_text(encoding="utf-8"))["parallel"]
    # T-3480 (13 Nov 2026): a worker measured at ~656 MB (backtest.tools.worker_memory), budgeted at worker_memory_mb;
    # the workers plus the parent's merge must stay under the rebuild's 92 % memory stop of the jobs limit
    # owner 14 Nov 2026 night: the limit is dynamic, so the pool reads it (here the compose start size)
    workers = incremental.worker_count({"parallel": parallel}, now=T0, cpus=16, memory_limit_mb=limit_mb)
    assert workers * parallel["worker_memory_mb"] + parallel["memory_headroom_mb"] <= 0.92 * limit_mb
    assert parallel["worker_memory_mb"] >= 656   # never budgeted below the measured peak


def test_the_heartbeat_asks_for_the_worker_count_every_beat(tmp_path):
    # 18 Nov 2026: the label said "3 workers" for the whole rebuild (counted once, in the idle-sized container) while the
    # pool had grown to 12: the heartbeat now asks again every beat, so it follows the pool.
    clock, lines, workers = Clock(), [], [3]
    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=clock)
    watch = stale_check.RebuildWatch(writer, lambda: None, memory=lambda: None, clock=clock, workers=lambda: workers[0],
                                     log=lambda e, line=None, **f: lines.append(line))
    print("1/224 NIFTY: 12 trades", file=writer)
    watch.beat()
    workers[0] = 12
    clock.at += timedelta(minutes=1)
    print("2/224 BANKNIFTY: 9 trades", file=writer)
    watch.beat()
    assert "3 workers" in lines[0] and "12 workers" in lines[1]


def test_t4088_the_heartbeat_reads_the_worker_count_the_pool_wrote(tmp_path):
    """T-4088 (owner 18 Nov 2026 06:50: "3 workers" while the pool ran 12): the count in the heartbeat was the watch's
    own estimate from the limits; the pool sizes itself, grows when the memory limit grows and shrinks when workers are
    lost. Its own lines pass the progress writer, which keeps the count in the progress file. Old code: 'workers' was
    never in the file and the line said the estimate (3)."""
    clock, lines = Clock(), []
    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=clock)
    watch = stale_check.RebuildWatch(writer, lambda: None, memory=lambda: None, clock=clock, workers=lambda: 3,
                                     log=lambda e, line=None, **f: lines.append(line))
    saved = lambda: json.loads(stale_check.progress_path(tmp_path).read_text(encoding="utf-8"))   # noqa: E731
    watch.beat()
    assert "3 workers" in lines[-1]                       # before the pool has said its size: the estimate, as before
    print("backtest pool: 12 workers, about 768 MB a worker, memory limit 12.0 GB", file=writer)
    print("1/224 NIFTY: 12 trades", file=writer)
    clock.at += timedelta(minutes=1)
    watch.beat()
    assert "12 workers" in lines[-1] and "3 workers" not in lines[-1] and saved()["workers"] == 12
    # the pool grows with the memory limit, loses workers, shrinks: each of its lines moves the count
    for said, count in (
            ("backtest pool: the memory limit grew to 12.0 GB: the units left go on with 14 workers (was 12)", 14),
            ("backtest pool: 2 of 14 workers lost (killed, most likely for memory) at unit 9 of 224 while computing "
             "FO NIFTY; the 215 units left go on with 11 workers", 11),
            ("backtest pool: 1 worker, about 900 MB a worker, memory limit 1.0 GB (was 11: the memory limit or the "
             "measured worker memory holds fewer now)", 1)):
        print(said, file=writer)
        watch.beat()
        assert saved()["workers"] == count and f"{count} worker" in lines[-1], said
    assert "1 worker," in lines[-1] and "1 workers" not in lines[-1]


def test_t4088_the_lines_say_the_stop_at_the_session_start_and_the_first_line_does_not_promise_a_count():
    progress = {"fo": {"done": 172, "total": 224}, "equity": None}
    fields = {"symbols_per_minute": 5.8, "memory_mb": 6554, "memory_limit_mb": 12288}
    assert stale_check.heartbeat_line(progress, fields, 12, "08:15") == (
        "Backtest rebuild: 172 of 224 F&O symbols, 5.8 a minute, 12 workers, memory 6.4 of 12 GB, about 9 min left, "
        "stops at 08:15 IST for the market session and carries on after it from where it stopped")
    assert "stops at" not in stale_check.heartbeat_line(progress, fields, 12)          # no session ahead today
    line = stale_check.started_line("72bfc1da01bc", 3, None, "08:15")
    assert line == ("Backtest rebuild started for version 72bfc1da01bc (room for 3 workers right now; the pool takes more "
                    "when the jobs service gets more memory, each progress line says how many run); it stops at 08:15 IST "
                    "for the market session and carries on after it from where it stopped")
    assert "with 3 workers" not in line                   # old: "started ... with 3 workers", read as the run's size
    assert stale_check.started_line("v", None, "two families changed") == "Backtest rebuild started for version v: two families changed"


def test_t4088_the_stop_time_is_the_session_start_of_the_one_session_owner():
    import shared.session
    ist = shared.session.IST
    early = datetime(2026, 11, 13, 7, 0, tzinfo=ist)      # a Friday session, before the change freeze
    seconds = stale_check.seconds_until_live_window(early)
    start = shared.session.change_freeze(early)["start"]
    assert seconds is not None and stale_check.live_window_clock(seconds, early) == start
    assert stale_check.live_window_clock(None, early) is None                         # no session ahead: nothing said
    assert stale_check.seconds_until_live_window(datetime(2026, 11, 14, 7, 0, tzinfo=ist)) is None   # a Saturday
