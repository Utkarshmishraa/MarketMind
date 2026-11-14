"""T-3255: a backtest run's worker pool stops on one SIGTERM, never respawns into a hung run, and is sized from memory.

8 Nov 2026 13:00-13:17: a SIGTERM to ``backtest.core.cli run --gate --workers N`` did not end the run (the Pool
replaced killed workers and the parent waited for ever on the lost unit); orphans of earlier attempts stacked to
9.3-9.4 GB of the 10 GB jobs cap; each worker peaked ~1.5 GB on 10-year data. The pool runs here in a child process
with a fake unit (sleeps, writes its pid), so no data and no backtest are needed.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
import time
from pathlib import Path

from backtest.core import incremental as inc

CORE = Path(__file__).resolve().parents[2]

CHILD = textwrap.dedent("""
    import os, sys, time
    from pathlib import Path
    from backtest.core import incremental as inc
    marks = Path(sys.argv[1]); seconds = float(sys.argv[2]); units = int(sys.argv[3])

    def fake_unit(task):
        (marks / f"worker-{os.getpid()}").write_text("x")
        time.sleep(seconds)
        return {"task": task, "pid": os.getpid()}

    inc.run_unit = fake_unit
    inc.init_worker = lambda *a, **k: None
    got = []
    inc._compute({"parallel": {}}, marks, [(i, ("u", i)) for i in range(units)], 2, None, False,
                 lambda i, r: got.append(i))
    print("DONE", got, flush=True)
""")


def start(tmp_path: Path, seconds: float, units: int) -> subprocess.Popen:
    env = {**os.environ, "PYTHONPATH": str(CORE)}
    return subprocess.Popen([sys.executable, "-c", CHILD, str(tmp_path), str(seconds), str(units)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, start_new_session=True)


def workers(tmp_path: Path, n: int, timeout: float = 30.0) -> list[int]:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        pids = [int(p.name.split("-")[1]) for p in tmp_path.glob("worker-*")]
        if len(pids) >= n:
            return pids
        time.sleep(0.1)
    raise AssertionError(f"the pool did not start {n} workers")


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:   # a zombie (exited, not yet reaped by init) is gone for our purpose
        return Path(f"/proc/{pid}/stat").read_text().split(") ")[1][0] != "Z"
    except OSError:
        return False


def wait_gone(pids: list[int], timeout: float) -> list[int]:
    end = time.monotonic() + timeout
    while time.monotonic() < end and any(alive(p) for p in pids):
        time.sleep(0.1)
    return [p for p in pids if alive(p)]


def finish(proc: subprocess.Popen, timeout: float) -> int:
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()
        raise AssertionError("the run did not stop")


def test_one_sigterm_to_the_parent_stops_the_run_and_every_worker(tmp_path):
    proc = start(tmp_path, seconds=60, units=6)
    pids = workers(tmp_path, 2)
    os.kill(proc.pid, signal.SIGTERM)
    code = finish(proc, 15)
    assert code == 128 + signal.SIGTERM, proc.stdout.read()
    assert wait_gone(pids, 10) == []          # no orphan keeps computing a unit nobody reads


def test_a_sigterm_to_one_worker_stops_the_run_instead_of_a_respawned_pool_waiting_for_ever(tmp_path):
    proc = start(tmp_path, seconds=60, units=6)
    pids = workers(tmp_path, 2)
    os.kill(pids[0], signal.SIGTERM)
    code = finish(proc, 15)
    assert code == 128 + signal.SIGTERM, proc.stdout.read()
    assert wait_gone(pids, 10) == []


def test_workers_of_a_killed_parent_stop_instead_of_running_on_as_orphans(tmp_path):
    proc = start(tmp_path, seconds=60, units=6)
    pids = workers(tmp_path, 2)
    os.kill(proc.pid, signal.SIGKILL)   # kill -9: no handler runs in the parent
    proc.wait(timeout=15)
    assert wait_gone(pids, 10) == []


STOP_BITS = (1 << (signal.SIGTERM - 1)) | (1 << (signal.SIGHUP - 1))


def blocked(pid: int, tid: int) -> bool:
    for line in Path(f"/proc/{pid}/task/{tid}/status").read_text().splitlines():
        if line.startswith("SigBlk:"):
            return int(line.split()[1], 16) & STOP_BITS == STOP_BITS
    raise AssertionError("no SigBlk line")


def test_only_the_main_thread_takes_a_stop_signal_in_the_parent_and_in_every_worker(tmp_path):
    # T-3437 (13 Nov nightly under load: "the run did not stop"): a SIGTERM the kernel gave to a Pool helper thread (or
    # a worker's orphan watch) left the main thread asleep in its lock, so the run went on. Every thread but the main
    # one must block the stop signals; each main thread must take them. Fails on the old pool (nothing blocked).
    proc = start(tmp_path, seconds=60, units=6)
    try:
        pids = workers(tmp_path, 2)
        for pid in [proc.pid, *pids]:
            tids = sorted(int(t.name) for t in Path(f"/proc/{pid}/task").iterdir())
            assert len(tids) > 1, f"{pid}: expected helper threads"
            assert not blocked(pid, pid), f"{pid}: the main thread blocks the stop signals"
            assert [t for t in tids if t != pid and not blocked(pid, t)] == [], f"{pid}: a helper thread takes them"
    finally:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.wait()


def test_a_finished_run_ends_cleanly_with_every_unit_in_order(tmp_path):
    proc = start(tmp_path, seconds=0.05, units=8)
    code = finish(proc, 60)
    out = proc.stdout.read()
    assert code == 0, out
    assert "DONE [0, 1, 2, 3, 4, 5, 6, 7]" in out


def test_the_signal_handlers_are_put_back_after_the_pool():
    before = signal.getsignal(signal.SIGTERM)
    with inc.stop_on_term():
        assert signal.getsignal(signal.SIGTERM) is not before
    assert signal.getsignal(signal.SIGTERM) is before


def test_workers_are_sized_from_the_memory_limit_too():
    cfg = {"parallel": {"max_workers": 12}}
    weekend = inc.datetime(2026, 11, 7, 6, 0, tzinfo=inc.timezone.utc)
    # 8 Nov: 12 workers asked under a 10 GB cap -> (10240 - 1024) / 1536 = 6
    assert inc.worker_count(cfg, weekend, cpus=16, requested=12, memory_limit_mb=10240) == 6
    # the 4.5 GB jobs limit of 11 Nov holds 2, whatever the CPUs or the request
    assert inc.worker_count(cfg, weekend, cpus=16, memory_limit_mb=4608) == 2
    assert inc.worker_count(cfg, weekend, cpus=16, requested=6, memory_limit_mb=4608) == 2
    assert inc.worker_count(cfg, weekend, cpus=16, memory_limit_mb=1024) == 1     # never below one
    assert inc.worker_count(cfg, weekend, cpus=16, memory_limit_mb=None) == 12    # no limit: the CPU rule alone
    own = {"parallel": {"max_workers": 12, "worker_memory_mb": 1000, "memory_headroom_mb": 0}}
    assert inc.worker_count(own, weekend, cpus=16, memory_limit_mb=4608) == 4
