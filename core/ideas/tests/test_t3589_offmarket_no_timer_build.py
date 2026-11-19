"""T-3589 (RECURRING after T-1501): Desk refresh 3.5-7.1 s off-market, slowest part 'building the list'.

Root cause (owner log Sat 14 Nov 2026; live Server-Timing the same day: one build 97 ms idle): since T-2252 / T-3280 an
off-market read is served the kept build at once, but EVERY read after the 30 s idle window still started one background
build, so an open screen rebuilt the list on a ~30 s timer all day although off-market nothing in it can change. When a
manual jobs batch loaded the PC (jobs log 09:56-11:02 IST 'another jobs run holds the lock') those timer builds took
3.5-5.8 s and each logged 'Ideas refresh took'. Now a kept build of the current quiet spell younger than
QUIET_REBUILD_SECONDS is served with no build at all; a change hint or a write still rebuilds, and in the session nothing
changes. Counted, never timed: builds over an off-market hour of polls, on a fixed clock. Every row is SIMULATED."""
from __future__ import annotations

import asyncio

from ideas.ideas import desk_snapshot
from ideas.tests.test_t1380_monitor_snapshot import FakeClock
from ideas.tests.test_t2252_offmarket_reads import EVENING, IN_SESSION, _snapshot, _spin

KEY = ("live", None)


class FrozenClock(FakeClock):
    """T-4081 (RECURRING check, 18 Nov: 6 builds against 5 in a large run, never alone): FakeClock adds the REAL monotonic clock
    to its offset, so a slow run (many tests at once) drifts the steps: the 119th poll sits 870 s after the third kept build
    plus however many real seconds the run took, and a drift of 30 s crosses the 900 s bound once more. These counts are
    about the fixed 30 s steps only, so the real part is frozen."""
    def __init__(self) -> None:
        super().__init__()
        self.real = lambda: 0.0


def _hour_of_polls(wall, monkeypatch, hint_at: int | None = None) -> dict:
    """One screen reading every 30 s for an hour; returns the builds made and the stats."""
    from ideas.events import DecisionEvents
    bus = DecisionEvents()
    clock = FrozenClock()
    monkeypatch.setattr(desk_snapshot, "monotonic", clock)
    state = {"version": "v1", "builds": 0}
    snap, _writes = _snapshot(bus, lambda: wall, state, {})

    async def scenario():
        for i in range(120):
            clock.offset = i * 30.0
            if hint_at is not None and i == hint_at:
                bus.change("inbox_changed", ["e1"])
            await snap.serve(KEY, "alerts")
            await _spin()
    asyncio.run(scenario())
    return {"builds": state["builds"], "stats": snap.stats}


def test_t3589_off_market_an_hour_of_polls_builds_at_most_once_per_bound(monkeypatch):
    """Old code: 120 reads 30 s apart off-market made ~60 background builds (one per idle window)."""
    out = _hour_of_polls(EVENING, monkeypatch)
    budget = 1 + int(3600 // desk_snapshot.QUIET_REBUILD_SECONDS)   # the first build + one per bound
    assert out["builds"] <= budget, out
    assert out["stats"]["quiet_skipped"] >= 100


def test_t3589_off_market_a_change_hint_still_rebuilds(monkeypatch):
    quiet = _hour_of_polls(EVENING, monkeypatch)["builds"]
    hinted = _hour_of_polls(EVENING, monkeypatch, hint_at=10)["builds"]
    assert hinted == quiet + 1


def test_t3589_in_session_the_aged_rule_keeps_rebuilding(monkeypatch):
    """In the session the bound does not apply: an aged idle build is replaced in the background as before (T-3280)."""
    out = _hour_of_polls(IN_SESSION, monkeypatch)
    assert out["builds"] >= 50 and out["stats"]["quiet_skipped"] == 0
