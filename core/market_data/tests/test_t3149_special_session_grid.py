"""T-3149 (audit F5): Kite's 15-minute grid on Muhurat Sun 8 Nov 2026 (open 14:20) is unverified: market-data keeps what Kite
sends. Old code: a Kite bar off the session's grid was stored while still forming and served as final for good. The grid
Kite used is reported (stats session_grid). SIMULATED Kite answers, fixed clock, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from market_data import history_days as hd

IST = timezone(timedelta(hours=5, minutes=30))
OPEN = datetime(2026, 11, 8, 14, 20)
CLOCK_GRID = datetime(2026, 11, 8, 14, 15)   # the old 09:15 grid: Kite may answer on it


def kite_answer(first: datetime, step: int, closes: dict):
    """Kite's 15-minute bars from ``first``: selected by open time; ``closes`` is what each has traded so far."""
    async def fetch(a, b):
        out, t = [], first
        while t <= b:
            if t >= a:
                price = closes.get(t.strftime("%H:%M"), 100.0)
                out.append([t.strftime("%Y-%m-%dT%H:%M:%S+0530"), price, price, price, price, 0])
            t += timedelta(minutes=step)
        return out
    return fetch


def test_bars_on_the_session_open_are_stored_and_reported():
    clock = [datetime(2026, 11, 8, 14, 35, 20, tzinfo=IST)]
    cache = hd.HistoryDays(None, now=lambda: clock[0], quiet=lambda _n: None)
    got = asyncio.run(cache.get(256265, "15minute", OPEN, datetime(2026, 11, 8, 14, 34, 59), False,
                                kite_answer(OPEN, 15, {})))
    assert [row[0][11:16] for row in got] == ["14:20"]
    assert cache.counters["forming_bar_not_stored"] == 0 and cache.counters["stored"] >= 1
    report = cache.stats()["session_grid"]
    assert report == [{"day": "2026-11-08", "interval": "15minute", "session_open": "14:20", "first_bar": "14:20", "bars": 1,
                       "verdict": "ON_SESSION_OPEN"}]


def test_a_forming_bar_off_the_session_grid_is_never_served_as_final():
    """Kite on the 09:15 grid: at 14:35 its 14:30 bar has 10 minutes left. Old code stored its 14:35 price for good."""
    clock = [datetime(2026, 11, 8, 14, 35, 20, tzinfo=IST)]
    cache = hd.HistoryDays(None, now=lambda: clock[0], quiet=lambda _n: None)
    window = (datetime(2026, 11, 8, 14, 0), datetime(2026, 11, 8, 14, 34, 59))

    async def run():
        early = await cache.get(256265, "15minute", *window, False, kite_answer(CLOCK_GRID, 15, {"14:30": 101.0}))
        assert [(row[0][11:16], row[4]) for row in early] == [("14:15", 100.0), ("14:30", 101.0)]   # what Kite sent, as sent
        assert cache.counters["forming_bar_not_stored"] == 1
        clock[0] = datetime(2026, 11, 8, 14, 44, 20, tzinfo=IST)
        later = await cache.get(256265, "15minute", *window, False, kite_answer(CLOCK_GRID, 15, {"14:30": 107.0}))
        assert dict((row[0][11:16], row[4]) for row in later)["14:30"] == 107.0                     # asked again, not frozen
    asyncio.run(run())
    assert cache.stats()["session_grid"][0]["verdict"] == "OFF_SESSION_OPEN"
    assert cache.stats()["session_grid"][0]["first_bar"] == "14:15"


def test_a_normal_day_stores_as_before_and_reports_nothing():
    clock = [datetime(2026, 11, 6, 10, 0, 20, tzinfo=IST)]
    cache = hd.HistoryDays(None, now=lambda: clock[0], quiet=lambda _n: None)
    first = datetime(2026, 11, 6, 9, 15)
    got = asyncio.run(cache.get(256265, "15minute", first, datetime(2026, 11, 6, 9, 59, 59), False,
                                kite_answer(first, 15, {})))
    assert [row[0][11:16] for row in got] == ["09:15", "09:30", "09:45"]
    assert cache.counters["forming_bar_not_stored"] == 0 and cache.counters["stored"] >= 1
    assert cache.stats()["session_grid"] == []
