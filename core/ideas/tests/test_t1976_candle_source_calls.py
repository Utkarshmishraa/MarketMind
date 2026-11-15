"""T-1976: decisions' candle reads asked Kite again for closed bars it had already been answered on.

Live 26 Oct: Kite history pinned at the limiter target (150/min) all session, driven by decisions candles. In the
decisions bar cache (ideas/barcache.BarCache) the next window started at the last CACHED bar, so a series whose newest
minutes had no trade (Kite returns no bar for them: illiquid option contracts and stocks) asked for the same closed,
already-answered range on every pass, a series with no bar today asked from the window start every pass, an identical
window was sent twice in one pass (option lane top-up, then the stale-premium round), and after the close the bar grid
kept advancing, so every series asked for bars that cannot exist. Fake history and fixed clocks only: never Kite.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

from ideas.ideas.barcache import BarCache
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.service import IdeasService

DAY = (2026, 10, 22)          # a Thursday session (config/market_calendar.json)
TOKEN = 7


def ist(hh: int, mm: int, ss: int = 0) -> datetime:
    return datetime(*DAY, hh, mm, ss, tzinfo=IST)


class FakeHistory:
    """Kite as the history endpoint answers it: one bar per minute that traded, none for a minute without a trade."""

    def __init__(self, traded: set[datetime], minutes: int = 1) -> None:
        self.traded, self.minutes, self.calls = traded, minutes, []

    async def __call__(self, token, interval, start, end, urgent=True, deadline=None):
        self.calls.append((interval, start, end))
        return [Bar(ts, 1, 2, 0.5, 1.5, 10) for ts in sorted(self.traded) if start <= ts <= end]


def _reader(history: FakeHistory) -> SimpleNamespace:
    """The ideas service's one cached bar read (``IdeasService._bars``) on a fake history."""
    return SimpleNamespace(cache=BarCache(), _history=history)


def _read(reader, interval: str, start: datetime, now: datetime) -> list[Bar]:
    return asyncio.run(IdeasService._bars(reader, TOKEN, interval, start, now))


def test_t1976_candle_source_an_untraded_contract_is_not_asked_for_the_same_closed_bars_every_pass():
    """15m series read by every 5-minute slow pass (5 s after each close); traded only to the 10:00 bar. Old: every
    pass from 10:30 asked [10:15 .. last closed] again, because the last CACHED bar never moved (10:20, 10:30, 10:35,
    10:40, 10:45, 10:50, 10:55, 11:00, 11:05: 9 calls). New: a bar is answered by the first read made 10 s after its end,
    so each closed bar is asked for at most twice (just after its close, once more on the next pass)."""
    session = ist(9, 15)
    history = FakeHistory({session + timedelta(minutes=15 * i) for i in range(4)}, 15)    # 09:15 .. 10:00 traded
    reader = _reader(history)
    for hhmm in ((10, 20), (10, 25), (10, 30), (10, 35), (10, 40), (10, 45), (10, 50), (10, 55), (11, 0), (11, 5)):
        bars = _read(reader, "15m", session, ist(*hhmm, 5))
        assert [b.ts for b in bars] == sorted(history.traded)
    assert [(start.time().isoformat(), end.time().isoformat()) for _, start, end in history.calls] == [
        ("09:15:00", "10:14:59"),           # 10:20 first read
        ("10:15:00", "10:29:59"),           # 10:30 the 10:15 bar just closed
        ("10:15:00", "10:29:59"),           # 10:35 one more look: now answered (absent)
        ("10:30:00", "10:44:59"),           # 10:45
        ("10:30:00", "10:44:59"),           # 10:50
        ("10:45:00", "10:59:59"),           # 11:00
        ("10:45:00", "10:59:59"),           # 11:05
    ]                                       # 7 calls; old rule 9 (10:40 and 10:55 re-asked answered bars)


def test_t1976_candle_source_a_series_with_no_bar_today_asks_only_new_minutes_and_one_window_once_per_pass():
    session = ist(9, 15)
    history = FakeHistory(set())                         # not traded today
    reader = _reader(history)
    assert _read(reader, "1m", session, ist(10, 0, 5)) == []
    assert _read(reader, "1m", session, ist(10, 0, 5)) == []     # the same window again in the same pass: not sent
    assert len(history.calls) == 1
    assert _read(reader, "1m", session, ist(10, 1, 5)) == []
    # old: (09:15, 10:00:59) again; new: only what was not complete at 10:00:05 (the 09:59 bar) and the new minute
    assert history.calls[1][1] == ist(9, 59) and history.calls[1][2] == ist(10, 0, 59)


def test_t1976_candle_source_a_late_bar_is_still_seen_on_the_next_pass():
    """The bar that closed just before a pass (asked 5 s after its end) is asked for again on the next pass, so a bar
    Kite publishes a few seconds late is never lost (the old behaviour kept)."""
    session = ist(9, 15)
    history = FakeHistory({session + timedelta(minutes=i) for i in range(44)})   # through 09:58; 09:59 published late
    reader = _reader(history)
    _read(reader, "1m", session, ist(10, 0, 5))
    history.traded.add(ist(9, 59))
    bars = _read(reader, "1m", session, ist(10, 1, 5))
    assert bars[-1].ts == ist(9, 59)


def test_t1976_candle_source_off_market_no_bar_after_the_last_one_that_can_exist_is_asked():
    """After the close (shared.session.quiet_since) the grid kept advancing: every pass asked every series for bars
    that cannot exist. Now a series holding the session's last bar asks nothing."""
    session = ist(9, 15)
    history = FakeHistory({session + timedelta(minutes=5 * i) for i in range(200)}, 5)
    reader = _reader(history)
    _read(reader, "5m", session, ist(16, 30))
    first = len(history.calls)
    for hhmm in ((16, 35), (16, 40), (17, 0), (20, 0)):
        _read(reader, "5m", session, ist(*hhmm))
    assert len(history.calls) == first == 1
