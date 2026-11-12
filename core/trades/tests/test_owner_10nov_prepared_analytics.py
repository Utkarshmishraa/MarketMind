"""Owner 10 Nov 2026 (Slow pages: Trades analytics 744 ms against the 500 ms budget). The analytics report is a prepared
part, as the Trades view: kept in memory per period, rebuilt when a trade closes (never for a price tick), a kept report
older than REFRESH_SECONDS served at once and refreshed behind it. Old behaviour: every read built the whole report on
the request path. A fake tracker, a fixed clock, a counting builder."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from trades import analytics_router as ar

NOW = datetime(2026, 11, 9, 10, 0, tzinfo=timezone.utc)


class Tracker:
    def __init__(self):
        self.marker = 1
        self.on_change = []

    def _closed_marker(self):
        return self.marker


def test_reads_are_served_from_memory_and_rebuilt_only_when_trades_close():
    async def scenario():
        tracker, built, t = Tracker(), [], [0.0]

        async def builder(trk, period, basis, now, account):
            built.append((period, trk.marker))
            return {"period": period, "marker": trk.marker}
        prepared = ar.PreparedAnalytics(tracker, clock=lambda: NOW, monotonic=lambda: t[0], builder=builder)
        prepared.attach(asyncio.get_running_loop())
        first = await prepared.get("month", "net")
        again = await prepared.get("month", "net")
        assert first == again == {"period": "month", "marker": 1} and len(built) == 1   # the second read: memory
        for fn in tracker.on_change:
            fn("tick")                                   # a price tick: the closed trades did not move
        await asyncio.sleep(0.01)
        assert len(built) == 1
        tracker.marker = 2                               # a trade closed
        for fn in tracker.on_change:
            fn("close")
        await asyncio.sleep(0.01)
        assert built[-1] == ("month", 2)                 # rebuilt behind the change, before anyone reads
        assert (await prepared.get("month", "net"))["marker"] == 2 and len(built) == 2
        t[0] += ar.REFRESH_SECONDS + 1                   # old: served at once, refreshed behind it
        assert (await prepared.get("month", "net"))["marker"] == 2
        await asyncio.sleep(0.01)
        assert len(built) == 3
    asyncio.run(scenario())


def test_the_route_reads_the_prepared_part():
    import inspect
    src = inspect.getsource(ar.analytics_router)
    assert "prepared.get(" in src and "booked_fills" not in src
