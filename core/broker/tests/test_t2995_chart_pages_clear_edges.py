"""T-2995 (server-chart historical p95 1217 ms in session). Old code: the chart pager asked market-data from ``now``
minus the page cap (and a user range from any instant), seconds included, so market-data's day-piece cache could not
serve any older page or first read (its edges were not clear) and asked Kite each time, a new window key each second.
Now every read starts at the open of the bar holding its ``from`` (market-data's grid, shared.contracts.kite_history)
and a day read ends at 23:59:59.
SIMULATED candles from a fake async client; no Kite call."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from shared.contracts.kite_history import bar_step, last_bar_open
from src.services import chart_history_service as svc

IST = svc.IST


class _Pages:
    def __init__(self):
        self.params: list[dict] = []

    async def get(self, url, headers=None, params=None):
        self.params.append(dict(params))
        return _Answer()

    async def aclose(self):
        pass


class _Answer:
    status_code = 200

    def json(self):
        return {"provider": "KITE", "candles": [["2026-10-06T09:15:00+0530", 1, 1, 1, 1, 1]]}


def _stamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")


def test_every_intraday_page_starts_on_a_bar_open():
    pages = _Pages()
    now = datetime(2026, 11, 5, 11, 23, 17, 400_000, tzinfo=IST)      # in session, mid-bar, with a fraction
    asyncio.run(svc.fetch_kite_pages(pages, 1, "5minute", now - timedelta(days=250), now))
    assert len(pages.params) >= 3
    for p in pages.params:
        start = _stamp(p["from"])
        assert last_bar_open("5minute", start) == start, p   # old: 11:23:17 every page (an exact window)
        assert _stamp(p["to"]) > start


def test_a_day_read_ends_at_the_end_of_its_last_day():
    pages = _Pages()
    now = datetime(2026, 11, 5, 11, 23, 17, tzinfo=IST)
    asyncio.run(svc.fetch_kite_pages(pages, 1, "day", now - timedelta(days=30), now))
    (p,) = pages.params
    assert p["from"] == "2026-10-06 00:00:00" and p["to"] == "2026-11-05 23:59:59"


def test_the_start_moves_back_to_the_open_of_its_bar_and_the_grid_is_the_session_open():
    lo, hi = datetime(2026, 11, 5, 11, 23, 17, 900_000, tzinfo=IST), datetime(2026, 11, 5, 12, 0, 30, tzinfo=IST)
    assert svc.clear_window("15minute", lo, hi) == (datetime(2026, 11, 5, 11, 15, tzinfo=IST), hi)   # keeps that bar
    assert svc.clear_window("60minute", lo, hi)[0] == datetime(2026, 11, 5, 11, 15, tzinfo=IST)     # 09:15 grid
    assert svc.clear_window("minute", lo, hi)[0] == datetime(2026, 11, 5, 11, 23, tzinfo=IST)
    utc = datetime(2026, 11, 5, 5, 53, 17, tzinfo=timezone.utc)                  # 11:23:17 IST
    assert svc.clear_window("5minute", utc, utc + timedelta(hours=1))[0] == datetime(2026, 11, 5, 11, 20, tzinfo=IST)
    assert bar_step("3minute") == timedelta(minutes=3) and bar_step("day") == timedelta(days=1)
