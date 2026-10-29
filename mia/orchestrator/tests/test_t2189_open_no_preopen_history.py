"""T-2189: at the open, decisions asked market-data (and so Kite) for today's pre-open, where no bar can exist.

Live 29 Oct 09:15-09:30: market-data /api/market/historical p95 12.6 s (p50 ~100 ms), orchestrator-candles 506 of
532 requests in 15 min, 149 Kite history calls in the minute after the open. The decisions bar cache starts empty each
trading day, and the first slow pass (09:15:05) read every series (21-day 15m, 7-day 5m: 765 today) up to the grid's
"last completed" bar, which before today's first bar has closed opens BEFORE the open (09:00 for 15m). market-data held
every earlier day, but today's part [00:00, 09:14:59] was not held, so each of those reads cost one Kite call for no
bar, and the same series asked again once its first real bar closed. Now the last bar that can exist before today's
first bar closes is the previous session's last bar: the open's first read is served from the held days (no Kite call)
and today's first Kite read asks for today's first real bar. The bars decisions holds are identical.

Decisions' real bar read (IdeasService._bars + BarCache) over market-data's real day-piece cache (HistoryDays) and the
real session schedule, one fixed clock, a fake Kite history endpoint (SIMULATED: no network, never Kite, no sleeps)."""
from __future__ import annotations

import asyncio
from datetime import datetime, time, timedelta
from types import SimpleNamespace

import pytest

import market_schedule
from insight_data import history_days as hd
from orchestrator.ideas import barcache
from orchestrator.ideas.barcache import BarCache
from orchestrator.ideas.series import IST, Bar
from orchestrator.ideas.service import IdeasService

DAY = datetime(2026, 10, 22).date()          # a Thursday session (config/market_calendar.json); 20 Oct a holiday
TOKEN = 7
KITE_INTERVAL = {"5m": "5minute", "15m": "15minute"}


def at(day, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), IST)


def session_bars(day, minutes: int, until: time = time(15, 30)) -> set[datetime]:
    out, ts = set(), at(day, 9, 15)
    while ts.time() < until:
        out.add(ts)
        ts += timedelta(minutes=minutes)
    return out


class Stack:
    """Decisions' bar read on market-data's day-piece cache with one clock; ``kite`` lists every SIMULATED Kite call."""

    def __init__(self, traded: set[datetime]) -> None:
        self.now = at(DAY, 9, 15)
        self.traded, self.kite = traded, []
        self.market_data = hd.HistoryDays(None, now=lambda: self.now, wall=lambda: self.now.timestamp())
        self.decisions = SimpleNamespace(cache=BarCache(), _history=self._history)

    async def _fetch(self, start: datetime, end: datetime) -> list:
        self.kite.append((start, end))
        return [[ts.isoformat(), 1, 2, 0.5, 1.5, 10] for ts in sorted(self.traded)
                if start <= ts.replace(tzinfo=None) <= end and ts <= self.now]

    async def _history(self, token, interval, start, end, urgent=True, deadline=None):
        rows = await self.market_data.get(TOKEN, KITE_INTERVAL[interval], start, end, False, self._fetch,
                                          caller="orchestrator-candles")
        return [Bar(datetime.fromisoformat(r[0]), *r[1:]) for r in rows]

    def bars(self, interval: str, start: datetime, now: datetime) -> list[Bar]:
        self.now = now
        return asyncio.run(IdeasService._bars(self.decisions, TOKEN, interval, start, now))


@pytest.fixture(autouse=True)
def _fresh_memo():
    barcache._QUIET_MEMO.clear()
    yield
    barcache._QUIET_MEMO.clear()


@pytest.mark.parametrize("interval, minutes, first_close", [("15m", 15, (9, 30, 5)), ("5m", 5, (9, 20, 5))])
def test_t2189_the_opens_first_read_asks_kite_nothing_for_the_pre_open(interval, minutes, first_close):
    prev = market_schedule.previous_session(DAY)
    start = market_schedule.fetch_start(prev)                 # the series window starts on the previous session
    stack = Stack(session_bars(prev, minutes) | session_bars(DAY, minutes))
    # yesterday evening: decisions read the previous session up to its last possible bar, so market-data holds it
    stack.now = at(prev, 18, 0)
    evening_end = barcache.last_possible_open(interval, stack.now) + timedelta(minutes=minutes, seconds=-1)
    asyncio.run(stack._history(TOKEN, interval, start, evening_end))
    assert len(stack.kite) == 1
    stack.kite.clear()

    # 09:15:05, the day's first pass with a cold decisions cache: served from the held day, no Kite call
    # (old: [prev 09:15, today 09:14:59] -> Kite asked for today's [00:00, 09:14:59], where no bar can exist)
    first = stack.bars(interval, start, at(DAY, 9, 15, 5))
    assert stack.kite == []
    assert [b.ts for b in first] == sorted(session_bars(prev, minutes))

    # the first bar of today closes: ONE Kite call, and it holds today's first bar
    second = stack.bars(interval, start, at(DAY, *first_close))
    assert len(stack.kite) == 1
    assert at(DAY, 9, 15).replace(tzinfo=None) <= stack.kite[0][1]
    assert [b.ts for b in second] == sorted(session_bars(prev, minutes) | {at(DAY, 9, 15)})


def test_t2189_last_possible_open_before_the_first_bar_is_the_previous_sessions_last_bar():
    prev = market_schedule.previous_session(DAY)
    evening = at(prev, 18, 0)                   # off-market: the T-1976 rule (bars closed by the F&O close)
    assert barcache.last_possible_open("15m", at(DAY, 9, 15, 5)) == barcache.last_possible_open("15m", evening)
    assert barcache.last_possible_open("5m", at(DAY, 9, 5)) == barcache.last_possible_open("5m", evening)  # pre-open
    assert barcache.last_possible_open("5m", evening).date() == prev
    # once today's first bar has closed, the in-session rule is unchanged
    assert barcache.last_possible_open("15m", at(DAY, 9, 30, 5)) == at(DAY, 9, 15)
    assert barcache.last_possible_open("5m", at(DAY, 9, 20, 5)) == at(DAY, 9, 15)
    assert barcache.last_possible_open("1m", at(DAY, 9, 16, 5)) == at(DAY, 9, 15)


def test_t2189_an_unverified_day_keeps_asking(monkeypatch):
    """Fail closed: when the calendar cannot say (no open for today), the grid rule applies as before."""
    monkeypatch.setattr(barcache.market_schedule, "session_open_at", lambda *a, **k: None)
    monkeypatch.setattr(barcache.market_schedule, "quiet_since", lambda *a, **k: None)
    assert barcache.last_possible_open("15m", at(DAY, 9, 15, 5)) == at(DAY, 9, 0)
