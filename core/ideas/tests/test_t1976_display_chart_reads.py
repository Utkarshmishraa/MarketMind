"""T-1976: decisions' display reads of closed bars (the Desk chart, the idea review fallback, the watch chart) on the
bar grid.

Live 26 Oct: Kite history sat at the limiter target all session and decisions ("orchestrator-candles") made most of the
calls. The idea passes already read each closed bar once (BarCache, T-1976 / T-2166 / T-2189), but the display reads
asked market-data for ``[now - N days, now]``: a ``from`` inside a bar and a ``to`` inside the forming bar. market-data
cannot split such a window into its day pieces (history_days.edges_are_clear), so it was an exact window, never stored
(it holds the forming bar), and EVERY read was a whole multi-day Kite call; the Desk chart polls every 30 s in session.
Now the window starts at the first bar opening at or after ``from`` and ends inside the last closed bar
(barcache.read_closed): the same closed bars, and market-data serves every bar it holds.

Decisions' real read (the idea chart's ``idea_bars``) over market-data's real day-piece cache (HistoryDays), one fixed
clock (ideas.clock ManualClock), a fake Kite history endpoint that counts its calls (SIMULATED: no network, never
Kite, no sleeps)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import APIRouter

from market_data import history_days as hd
from ideas import clock as clk
from ideas.ideas.barcache import first_open_from, read_closed
from ideas.ideas.router import idea_lists
from shared.session import IST
from shared.contracts.bar import Bar

DAY = (2026, 10, 22)          # a Thursday session (config/market_calendar.json)
TOKEN = 12345678              # an option contract (the Desk chart of an option idea opens on its contract)
STEP = timedelta(minutes=5)
KITE_INTERVAL = {"1m": "minute", "3m": "3minute", "5m": "5minute", "15m": "15minute", "60m": "60minute"}


def ist(hh: int, mm: int, ss: int = 0, day: tuple = DAY) -> datetime:
    return datetime(*day, hh, mm, ss, tzinfo=IST)


def _traded() -> list[datetime]:
    """Every 5-minute bar of every weekday from 21 Sep to the test day (naive IST, Kite's bar opens)."""
    out, d = [], datetime(2026, 9, 21)
    while d.date() <= datetime(*DAY).date():
        if d.weekday() < 5:
            at = d.replace(hour=9, minute=15)
            while at < d.replace(hour=15, minute=30):
                out.append(at)
                at += STEP
        d += timedelta(days=1)
    return out


class Stack:
    """market-data's day-piece cache on the fixed clock, a Kite that counts calls, and decisions' ``_history`` as the
    service gives it (closed bars only, ``service.to_bars``)."""

    def __init__(self, clock: clk.ManualClock) -> None:
        self.clock, self.kite = clock, []
        self.traded = _traded()
        self.market_data = hd.HistoryDays(None, now=lambda: clock.now(), wall=lambda: clock.now().timestamp(),
                                          quiet=lambda _now: None)

    async def _fetch(self, start: datetime, end: datetime) -> list:
        self.kite.append((start, end))
        now = self.clock.now().astimezone(IST).replace(tzinfo=None)
        return [[ts.isoformat() + "+05:30", 100.0, 101.0, 99.0, 100.5, 10] for ts in self.traded
                if start <= ts <= end and ts <= now]       # Kite answers the forming bar too

    async def history(self, token: int, interval: str, start: datetime, end: datetime, urgent: bool = True,
                      deadline: float | None = None) -> list[Bar]:
        assert interval == "5m"
        rows = await self.market_data.get(token, "5minute", start, end, False, self._fetch,
                                          caller="orchestrator-candles")
        now = self.clock.now()
        return [Bar(hd.bar_open(r[0]).replace(tzinfo=IST), *r[1:]) for r in rows
                if hd.bar_open(r[0]).replace(tzinfo=IST) + STEP <= now]


def _idea_bars(stack: Stack):
    ctx = SimpleNamespace(live=None, service=SimpleNamespace(_history=stack.history), catalogue_snapshot=None,
                          store_for=None)
    idea_lists.register(APIRouter(), ctx)
    return ctx.idea_bars


IDEA = {"idea_id": "i1", "symbol": "NIFTY", "kind": "OPTION", "contract": {"instrument_token": TOKEN}}


def _desk_chart_session(read_as_before: bool) -> tuple[Stack, list[list[Bar]]]:
    """The Desk chart of one option idea open from 10:00 to 11:00, polled every 30 s (DeskChart sessionPeriod)."""
    clock = clk.ManualClock(ist(10, 0, 7))
    stack = Stack(clock)
    idea_bars = _idea_bars(stack)
    seen: list[list[Bar]] = []

    async def run() -> None:
        while clock.now() <= ist(11, 0, 7):
            if read_as_before:   # the read before T-1976: [now - 20 days, now] as asked
                now = clk.now()
                seen.append(await stack.history(TOKEN, "5m", now - timedelta(days=20), now))
            else:
                seen.append((await idea_bars(IDEA, "live", True, "5m"))[0])
            clock.advance(30)
    with clk.use(clock):
        asyncio.run(run())
    return stack, seen


def test_t1976_the_desk_chart_poll_reads_the_same_closed_bars_with_kite_asked_only_for_new_ones():
    old_stack, old = _desk_chart_session(read_as_before=True)
    new_stack, new = _desk_chart_session(read_as_before=False)
    assert len(new) == len(old) == 121
    assert new == old                                  # the same closed bars on every poll, byte for byte
    assert all(bars and bars[-1].ts + STEP <= ist(10, 0, 7) + timedelta(seconds=30 * i)
               for i, bars in enumerate(new))          # never the forming bar
    # before: every poll was an exact window (never stored) -> one whole 20-day Kite read per poll
    assert len(old_stack.kite) == 121
    assert old_stack.market_data.stats()["exact_window"] == 121
    # now: one 20-day read, then only today's newest bars (12 new 5-minute bars in the hour, each read once when it
    # closes and once more after market-data's late-correction re-check, TODAY_TTL_SECONDS)
    kite = new_stack.kite
    assert new_stack.market_data.stats()["exact_window"] == 0
    assert len(kite) == 2 * 12 + 1, kite
    assert kite[0][0] < datetime(*DAY) - timedelta(days=19)            # the first read covers the 20 days
    assert all(start.date() == datetime(*DAY).date() for start, _ in kite[1:])   # later reads: today's tail only


def test_t1976_read_closed_sends_a_window_market_data_can_split_and_keeps_day_as_asked():
    sent = []

    async def read(token, interval, start, end):
        sent.append((interval, start, end))
        return ["bars"]

    now = ist(14, 23, 47)
    start = now - timedelta(days=20)
    for interval in ("1m", "3m", "5m", "15m", "60m"):
        assert asyncio.run(read_closed(read, TOKEN, interval, start, now)) == ["bars"]
        _, first, end = sent[-1]
        assert first >= start and first - start < timedelta(minutes=int(interval[:-1]))   # the first bar at/after
        assert end < now and hd.edges_are_clear(KITE_INTERVAL[interval], hd.naive_ist(first), hd.naive_ist(end))
    assert sent[2][1:] == (ist(14, 25, 0, (2026, 10, 2)), ist(14, 19, 59))   # 5m: 14:25 twenty days back .. 14:19:59
    assert sent[4][2] == ist(14, 14, 59)                                       # 60m bars open at :15
    assert first_open_from("5m", ist(14, 25)) == ist(14, 25)                   # already on the grid
    assert first_open_from("15m", ist(8, 3)) == ist(8, 15)                     # before the open: grid kept
    asyncio.run(read_closed(read, TOKEN, "day", start, now))
    assert sent[-1] == ("day", start, now)                                     # day bars: the window as asked


def test_t1976_no_closed_bar_in_the_window_means_no_read():
    async def read(*_args):
        raise AssertionError("no read expected")

    assert asyncio.run(read_closed(read, TOKEN, "5m", ist(10, 1, 30), ist(10, 4, 50))) == []


@pytest.mark.parametrize("timeframe", ["5m", "15m"])
def test_t1976_the_review_fallback_window_from_an_entry_time_is_on_the_grid(timeframe):
    """The idea review's fallback read (idea_bars with ``since`` = entry - one bar) goes through the same window."""
    sent = []

    async def history(token, interval, start, end, urgent=True, deadline=None):
        sent.append((start, end))
        return []

    ctx = SimpleNamespace(live=None, service=SimpleNamespace(_history=history), catalogue_snapshot=None,
                          store_for=None)
    idea_lists.register(APIRouter(), ctx)
    with clk.use(clk.ManualClock(ist(11, 7, 12))):
        asyncio.run(ctx.idea_bars(IDEA, "live", True, timeframe, ist(10, 2, 41)))
    (start, end), = sent
    minutes = int(timeframe[:-1])
    assert start == first_open_from(timeframe, ist(10, 2, 41)) and (start.minute - 15) % minutes == 0
    assert hd.edges_are_clear(KITE_INTERVAL[timeframe], hd.naive_ist(start), hd.naive_ist(end))
