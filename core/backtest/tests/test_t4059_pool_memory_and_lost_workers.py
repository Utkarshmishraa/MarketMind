"""T-4059: the backtest pool is sized by the container's memory as it is NOW and never waits for ever on a lost worker.

17 Nov 2026 evening: 12 workers of about 1 GB each in a jobs container the watchdog had clamped to 8.5 GB; the kernel
killed one for memory, multiprocessing.Pool replaced it, the unit it held never came back and the run sat at
`equity 329/758` until its 2-hour timeout. The fake pool below runs units in process and lets a test kill a "worker"
or let units never finish; time is a fake clock (nothing sleeps). One real-process test kills a real worker with SIGKILL.
"""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from backtest.core import incremental as inc
from backtest.tools import study_resources as sr

CORE = Path(__file__).resolve().parents[2]


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


class Proc:
    def __init__(self, pid: int) -> None:
        self.pid, self.exitcode = pid, None


class Result:
    def __init__(self, pool: "FakePool", task: tuple) -> None:
        self.pool, self.task, self.value, self.done = pool, task, None, False

    def ready(self) -> bool:
        return self.done

    def wait(self, timeout: float) -> None:
        if not self.done:
            self.pool.step(timeout)

    def get(self):
        return self.value


class FakePool:
    """``workers`` fake processes; each wait() finishes up to ``workers`` started units, unless ``plan`` says
    otherwise: plan(pool, result) -> "ok" | "kill" (its worker dies, the unit never returns) | "hang"."""

    def __init__(self, world: "World", workers: int) -> None:
        self.world, self.workers = world, workers
        self._pool = [Proc(world.next_pid()) for _ in range(workers)]
        self.pending: list[Result] = []
        self.terminated = self.closed = False

    def apply_async(self, func, args):
        res = Result(self, args[0])
        self.pending.append(res)
        return res

    def step(self, timeout: float) -> None:
        self.world.clock.t += timeout
        self.world.waits += 1
        for res in [r for r in self.pending if not r.done][: self.workers]:
            what = self.world.plan(self, res)
            if what == "ok":
                res.value, res.done = {"task": res.task}, True
                self.world.ran.append(res.task)
            elif what == "kill":
                self._pool[0].exitcode = -signal.SIGKILL
                self._pool[0] = Proc(self.world.next_pid())   # what Pool does: a fresh worker, the unit is lost
                self.pending.remove(res)

    def terminate(self) -> None:
        self.terminated = True

    def close(self) -> None:
        self.closed = True

    def join(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if not self.closed:
            self.terminate()
        return False


class World:
    def __init__(self, monkeypatch, plan, limit_mb=None, peak_mb=None) -> None:
        self.clock, self.plan, self.limit_mb, self.peak_mb = Clock(), plan, limit_mb, peak_mb
        self.pools: list[FakePool] = []
        self.ran: list[tuple] = []
        self.waits = 0
        self.pid = 100
        monkeypatch.setattr(inc, "clock", self.clock)
        monkeypatch.setattr(inc, "_start_pool", self.start)
        monkeypatch.setattr(inc, "container_memory_limit_mb", lambda: self.limit_mb)
        monkeypatch.setattr(inc, "worker_peak_mb", lambda pid: self.peak_mb)

    def next_pid(self) -> int:
        self.pid += 1
        return self.pid

    def start(self, mp, workers, config, root, store, full):
        pool = FakePool(self, workers)
        self.pools.append(pool)
        pool.retire = Flag()
        return pool, None, pool.retire


class Flag:
    value = 0


def run(units: int, workers: int, config: dict | None = None) -> tuple[list[int], list[str]]:
    got, said = [], []
    inc._compute(config or {"parallel": {}}, Path("."), [(i, ("EQ", f"S{i}")) for i in range(units)], workers, None,
                 False, lambda i, r: got.append(i), say=said.append)
    return got, said


def test_a_killed_worker_is_seen_and_its_units_go_again_on_fewer_workers(monkeypatch):
    killed = []

    def plan(pool, res):
        if res.task == ("EQ", "S5") and not killed:
            killed.append(res.task)
            return "kill"
        return "ok"
    world = World(monkeypatch, plan)
    got, said = run(units=12, workers=4)
    assert got == list(range(12))                          # every unit merged once, in task order
    assert [p.workers for p in world.pools] == [4, 3]      # the lost worker is not replaced
    assert world.pools[0].terminated and world.pools[0].retire.value == 1   # its workers must not stop the run
    lost = [line for line in said if "lost" in line]
    assert len(lost) == 1 and "1 of 4 workers lost (killed, most likely for memory)" in lost[0]
    assert "equity S5" in lost[0] and "go on with 3 workers" in lost[0]
    assert world.waits < 20                                # seconds of fake time, never the job's 2-hour timeout


def test_workers_lost_again_and_again_stop_the_run_quickly(monkeypatch):
    world = World(monkeypatch, lambda pool, res: "kill" if res.task == ("EQ", "S2") else "ok")
    with pytest.raises(inc.WorkerPoolFailed, match="lost 4 times"):
        run(units=6, workers=4)
    assert len(world.pools) == inc.MAX_POOL_RESTARTS + 1
    assert world.clock.t - 1000.0 < 600                    # minutes at most, not the 2-hour timeout


def test_no_unit_finishing_stops_the_run_after_the_stall_bound(monkeypatch):
    world = World(monkeypatch, lambda pool, res: "hang")
    with pytest.raises(inc.WorkerPoolFailed, match="no unit finished for 30 minutes"):
        run(units=4, workers=2)
    assert world.clock.t - 1000.0 <= inc.STALL_MINUTES * 60 + 2 * inc.POOL_POLL_SECONDS


def test_the_pool_starts_with_what_the_memory_limit_holds_and_says_so(monkeypatch):
    world = World(monkeypatch, lambda pool, res: "ok", limit_mb=4608)
    got, said = run(units=10, workers=12, config={"parallel": {"worker_memory_mb": 1536}})
    assert got == list(range(10))
    assert [p.workers for p in world.pools] == [2]         # (4608 - 1024) / 1536
    assert said[0] == "backtest pool: 2 workers, about 1536 MB a worker, memory limit 4.5 GB (was 10: the memory limit holds no more)"


def test_heavier_workers_than_the_setting_shrink_the_pool_without_losing_a_unit(monkeypatch):
    # 17 Nov: 768 MB set, ~1 GB measured, 8.5 GB limit: 9 workers start, the measurement says 7 fit
    world = World(monkeypatch, lambda pool, res: "ok", limit_mb=8682, peak_mb=1040)
    config = {"parallel": {"worker_memory_mb": 768, "memory_check_seconds": 5}}
    got, said = run(units=60, workers=12, config=config)
    assert got == list(range(60))
    assert [p.workers for p in world.pools] == [9, 7]
    assert world.pools[0].closed and not world.pools[0].terminated   # drained: the running units finished first
    assert any("7 workers, about 1040 MB a worker, memory limit 8.5 GB (was 9" in line for line in said)


def test_a_limit_lowered_while_the_run_goes_shrinks_the_pool(monkeypatch):
    world = World(monkeypatch, lambda pool, res: "ok", limit_mb=12288)
    config = {"parallel": {"worker_memory_mb": 1024, "memory_check_seconds": 5}}

    def lower(pool, res):
        if res.task == ("EQ", "S20"):
            world.limit_mb = 6144                          # the watchdog's clamp, mid-run
        return "ok"
    world.plan = lower
    got, _ = run(units=60, workers=12, config=config)
    assert got == list(range(60))
    assert [p.workers for p in world.pools] == [11, 5]     # (12288-1024)/1024 = 11, then (6144-1024)/1024 = 5


def test_a_limit_raised_while_the_run_goes_grows_the_pool(monkeypatch):
    # 18 Nov 2026 04:19: the stale rebuild started in the idle-sized 4.5 GB container (3 workers); the watchdog raised the
    # limit to 12 GB a minute later and the run stayed at 3 workers for 200 minutes. Now the pool grows with the limit.
    world = World(monkeypatch, lambda pool, res: "ok", limit_mb=4608)
    monkeypatch.setattr(inc, "worker_count", lambda config, *a, **k: 12)
    config = {"parallel": {"worker_memory_mb": 1024, "memory_check_seconds": 5}}

    def raise_limit(pool, res):
        if res.task == ("EQ", "S10"):
            world.limit_mb = 12288                         # the watchdog's heavy profile, mid-run
        return "ok"
    world.plan = raise_limit
    got, said = run(units=80, workers=12, config=config)
    assert got == list(range(80))                          # every unit merged once, in task order
    assert [p.workers for p in world.pools] == [3, 11]     # (4608-1024)/1024 = 3, then (12288-1024)/1024 = 11
    assert world.pools[0].closed and not world.pools[0].terminated   # drained: the running units finished first
    assert any("memory limit grew to 12.0 GB: the units left go on with 11 workers (was 3)" in line for line in said)


def test_a_limit_that_does_not_grow_never_restarts_the_pool(monkeypatch):
    world = World(monkeypatch, lambda pool, res: "ok", limit_mb=12288)
    monkeypatch.setattr(inc, "worker_count", lambda config, *a, **k: 12)
    got, _ = run(units=60, workers=4, config={"parallel": {"worker_memory_mb": 1024, "memory_check_seconds": 5}})
    assert got == list(range(60)) and [p.workers for p in world.pools] == [4]


def test_memory_cap_counts_the_measured_worker_memory_when_higher():
    cfg = {"parallel": {"worker_memory_mb": 768}}
    assert inc.memory_worker_cap(cfg, 8682) == 9
    assert inc.memory_worker_cap(cfg, 8682, measured_mb=1040) == 7
    assert inc.memory_worker_cap(cfg, 8682, measured_mb=500) == 9    # never below the setting


def test_a_study_pool_is_capped_by_the_container_limit_too():
    n, why = sr.study_workers(8, cpus=16, free_mb=64000, limit_mb=4608)
    assert n == 2 and "container memory limit 4608 MB" in why        # (4608 - 1024) / 1536
    assert sr.study_workers(8, cpus=16, free_mb=64000, limit_mb=None)[0] == 8


CHILD = textwrap.dedent("""
    import os, signal, sys
    from pathlib import Path
    from backtest.core import incremental as inc
    marks = Path(sys.argv[1])

    def fake_unit(task):
        if task[1] == 3 and not (marks / "killed").exists():
            (marks / "killed").write_text("x")
            os.kill(os.getpid(), signal.SIGKILL)   # what the kernel's OOM killer does
        return {"task": task}

    inc.run_unit = fake_unit
    inc.init_worker = lambda *a, **k: None
    got = []
    inc._compute({"parallel": {"pool_poll_seconds": 0.2}}, marks, [(i, ("u", i)) for i in range(8)], 3, None, False,
                 lambda i, r: got.append(i))
    print("DONE", got, flush=True)
""")


def test_a_real_worker_killed_with_sigkill_does_not_hang_the_run(tmp_path):
    env = {**os.environ, "PYTHONPATH": str(CORE)}
    proc = subprocess.Popen([sys.executable, "-c", CHILD, str(tmp_path)], env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise AssertionError("the run waited for the killed worker's unit")
    assert proc.returncode == 0, out
    assert (tmp_path / "killed").exists()
    assert "DONE [0, 1, 2, 3, 4, 5, 6, 7]" in out
    assert "lost (killed, most likely for memory)" in out
