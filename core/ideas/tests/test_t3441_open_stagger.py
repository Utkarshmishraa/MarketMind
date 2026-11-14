"""T-3441 (12 Nov 2026 09:15 open, HTTP 429; 29 Oct: 149 Kite history calls in the first minute): the day's first pass
reads every series (~765) from an empty cache at the open, and every series asks again the moment its first bar closes,
all in the same second. Those reads are now held a fixed per-series share of a few seconds (a hash of token and
interval), only right after today's continuous open and the close of today's first bar (times from the session owner,
shared.session). Old code: every read went at once (no hold). Fixed clock, real session schedule, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, time
from types import SimpleNamespace

import pytest

from ideas import clock as clk
from ideas.ideas import barcache
from ideas.ideas.bar_reads import BarReads
from ideas.ideas.barcache import BarCache, open_stagger
from ideas.ideas.series import IST

DAY = datetime(2026, 10, 22).date()          # a Thursday session (config/market_calendar.json)
HOLIDAY = datetime(2026, 10, 20).date()      # Dussehra: no session


def at(day, hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm, ss), IST)


@pytest.fixture(autouse=True)
def _fresh_memo():
    barcache._QUIET_MEMO.clear()
    yield
    barcache._QUIET_MEMO.clear()


def test_the_opens_reads_are_spread_over_a_few_seconds_per_series():
    holds = [open_stagger(token, "15m", at(DAY, 9, 15, 5)) for token in range(1000, 1765)]
    assert all(0 <= h < barcache.OPEN_STAGGER_S for h in holds)
    assert len(set(holds)) > 500                                       # spread, not one instant
    assert max(holds) - min(holds) > 0.9 * barcache.OPEN_STAGGER_S
    # the same series is held the same on every pass and in every process
    assert open_stagger(1234, "15m", at(DAY, 9, 15, 5)) == open_stagger(1234, "15m", at(DAY, 9, 15, 40))


@pytest.mark.parametrize("interval, first_close", [("1m", (9, 16, 5)), ("5m", (9, 20, 5)), ("15m", (9, 30, 5)),
                                                   ("60m", (10, 15, 5))])
def test_the_first_bar_close_reads_are_spread_too(interval, first_close):
    holds = {open_stagger(token, interval, at(DAY, *first_close)) for token in range(1000, 1100)}
    assert len(holds) > 50 and max(holds) > 0


@pytest.mark.parametrize("hh, mm, ss", [(9, 21, 5), (9, 31, 5), (11, 0, 5), (15, 29, 5), (9, 14, 0)])
def test_every_other_read_is_never_held(hh, mm, ss):
    assert all(open_stagger(token, interval, at(DAY, hh, mm, ss)) == 0.0
               for token in range(1000, 1050) for interval in ("5m", "15m"))


def test_a_day_without_a_session_holds_nothing():
    assert all(open_stagger(token, "15m", at(HOLIDAY, 9, 15, 5)) == 0.0 for token in range(1000, 1050))


def test_prefetch_holds_each_series_its_share_before_the_read():
    """The pass (BarReads._prefetch) waits each series' hold on the clock seam before its concurrency slot; a series
    with nothing left to ask is never held."""
    now = at(DAY, 9, 15, 5)
    slept, read = [], []

    class Clock(clk.ManualClock):                                      # SIMULATED: a sleep is recorded, never waited
        async def sleep(self, seconds):
            slept.append(round(seconds, 3))
            await super().sleep(seconds)

    async def bars(token, interval, start, now_, urgent, deadline):
        read.append(token)
    svc = SimpleNamespace(cache=BarCache(), tuning=SimpleNamespace(concurrency=4), _bars=bars)
    start = at(datetime(2026, 10, 1).date(), 9, 15)                    # a 21-day 15m series
    tokens = list(range(2000, 2010))
    with clk.use(Clock(now)):
        done = asyncio.run(BarReads._prefetch(svc, [(t, "15m", start) for t in tokens], now, False))
    assert done == [True] * 10 and sorted(read) == tokens
    assert sorted(slept) == sorted(h for h in (open_stagger(t, "15m", now) for t in tokens) if h > 0)
    assert len(slept) >= 8

    # an hour later nothing is held
    slept.clear()
    barcache._QUIET_MEMO.clear()
    with clk.use(Clock(now)):
        asyncio.run(BarReads._prefetch(svc, [(t, "15m", start) for t in tokens], at(DAY, 10, 30, 5), False))
    assert slept == []
