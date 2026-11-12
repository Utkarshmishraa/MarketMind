"""T-3239 (8 Nov 2026 rebuild log: a second request logged "waited 0 min ... running now" and ran its own full pass).
A backtest run is single flight: a request that finds a stale-cache rebuild in progress (its rebuild lock held) joins it
and never starts a replay beside it, even in the moments the rebuild does not hold the run lock; a lock free at the first
probe is not a wait (no "waited ... running now" line, no currency check). Each test fails on the old code. Fake clocks,
tmp folders, real flocks."""
from __future__ import annotations

from datetime import date

from backtest.core import run_wait, stale_check

SESSION = date(2026, 11, 8)


class TickingClock:
    """A monotonic clock that moves a little on every read, like the real one."""

    def __init__(self, on_wait=None):
        self.t, self.on_wait = 0.0, on_wait

    def now(self) -> float:
        self.t += 0.001
        return self.t

    def wait(self, seconds: float) -> None:
        self.t += seconds
        if self.on_wait:
            self.on_wait(self.t)


def test_a_request_joins_a_rebuild_holding_the_rebuild_lock_and_never_starts_a_second_run(tmp_path, monkeypatch, capsys):
    rebuild = stale_check.rebuild_lock(tmp_path)          # a rebuild in progress, between its steps (run lock free)
    assert rebuild is not None

    def release(t: float) -> None:
        nonlocal rebuild
        if t >= 600 and rebuild is not None:
            rebuild.close()
            rebuild = None

    clock = TickingClock(on_wait=release)
    monkeypatch.setattr(run_wait, "current_for", lambda root, config, session: (True, "current", {"cells": 3}))
    reported = []
    import shared.contracts.batch_result
    monkeypatch.setattr(shared.contracts.batch_result, "report", lambda *a, **k: reported.append(k))
    started = []
    try:
        code = run_wait.run(["run", "--gate"], SESSION, 3600.0, root=tmp_path, config={}, now=clock.now,
                            wait=clock.wait, main=lambda argv: started.append(argv) or 0)
    finally:
        if rebuild is not None:
            rebuild.close()
    assert code == 0 and started == []                    # joined the rebuild, found it current: no second replay
    assert clock.t >= 600
    assert "joining it, not starting a second one" in capsys.readouterr().out


def test_a_lock_free_at_the_first_probe_is_not_a_wait(tmp_path, monkeypatch, capsys):
    clock = TickingClock()
    checked = []
    monkeypatch.setattr(run_wait, "current_for", lambda *a: checked.append(a) or (False, "x", {}))
    started = []
    code = run_wait.run(["run", "--gate"], SESSION, 3600.0, root=tmp_path, config={}, now=clock.now, wait=clock.wait,
                        main=lambda argv: started.append(argv) or 0)
    assert code == 0 and started == [["run", "--gate"]] and checked == []
    assert "waited" not in capsys.readouterr().out
    assert run_wait.wait_until_free(tmp_path, 0.0, now=clock.now) == 0.0


def test_the_rebuild_itself_does_not_wait_for_its_own_rebuild_lock(tmp_path):
    own = stale_check.rebuild_lock(tmp_path)
    clock = TickingClock()
    started = []
    try:
        code = run_wait.run(["run", "--gate"], None, 3600.0, root=tmp_path, config={}, now=clock.now,
                            wait=clock.wait, main=lambda argv: started.append(argv) or 0, rebuild_owned=True)
    finally:
        own.close()
    assert code == 0 and started == [["run", "--gate"]] and clock.t < 1


def test_a_rebuild_still_held_after_the_budget_exits_retryable_without_a_run(tmp_path, monkeypatch):
    rebuild = stale_check.rebuild_lock(tmp_path)
    monkeypatch.setattr(run_wait, "rebuild_advancing", lambda root: False)
    clock = TickingClock()
    started = []
    try:
        code = run_wait.run(["run", "--gate"], SESSION, 600.0, root=tmp_path, config={}, now=clock.now,
                            wait=clock.wait, main=lambda argv: started.append(argv) or 0)
    finally:
        rebuild.close()
    assert code == run_wait.EXIT_LOCK_BUSY and started == []


def test_the_stale_rebuild_passes_that_it_owns_the_rebuild_lock():
    import inspect
    assert "rebuild_owned=True" in inspect.getsource(stale_check._rebuild)
