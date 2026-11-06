"""T-3033 (incident 6 Nov 09:12 IST): market-data history p95 929 ms, 58 reads in 15 min of the pre-open; Kite itself took
50-80 ms, the rest was the wait for a Kite history slot (up to 796 ms), for bars that cannot have changed since the close.

shared.session.quiet_since is None from the earliest pre-open on (quotes move from then), and market-data's history used
that answer for bars too, though no bar opens before the first continuous open. So from the pre-open until the open:
today's piece was never held and every read ending today went to Kite (historical:260105:day miss, data age 33 h: the
answer was still yesterday's candle), and a poll whose ``to`` fell on a grid bar (09:05:00, 09:10:00) was an exact window,
never stored, a Kite call each time. shared.session.no_bar_since now says when no bar can open; such a read is answered
from what is stored, outcome ``hit_closed``. SIMULATED Kite only, fixed clocks, the real session schedule, no network."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, time, timedelta

import pytest

import shared.session
from market_data import history_days as hd

IST = shared.session.IST
PREV, DAY = date(2026, 11, 5), date(2026, 11, 6)    # Thursday and Friday sessions
SATURDAY = date(2026, 11, 7)
MUHURAT = date(2026, 11, 8)                         # a Sunday special session
UNVERIFIED = date(2031, 1, 6)                       # a Monday no verified calendar covers
OPEN = shared.session.session_open_at(DAY)
PREV_CLOSE = shared.session.quiet_since(datetime.combine(DAY, time.min, IST))
PRE_OPEN = OPEN - timedelta(minutes=3)              # inside the pre-open
FIVE_MINUTES = timedelta(minutes=5)


def _midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day)


class Kite:
    """SIMULATED Kite history: the bars of PREV's whole session and of DAY up to the clock, every call listed."""

    def __init__(self, interval: str, now: datetime):
        self.interval, self.now, self.calls = interval, now, []

    def _bars(self) -> list[datetime]:
        clock = self.now.replace(tzinfo=None)
        if self.interval == "day":
            return [o for o in (_midnight(PREV), _midnight(DAY)) if o + timedelta(hours=9, minutes=15) <= clock]
        step, out = hd.bar_step(self.interval), []
        for opened, closed in ((shared.session.session_open_at(PREV), PREV_CLOSE), (OPEN, None)):
            t = opened.replace(tzinfo=None)
            while t <= clock and (closed is None or t < closed.replace(tzinfo=None)):
                out.append(t)
                t += step
        return out

    async def fetch(self, start: datetime, end: datetime) -> list:
        self.calls.append((start, end))
        return [[o.strftime("%Y-%m-%dT%H:%M:%S+0530"), 100, 101, 99, 100.5, 10] for o in self._bars() if start <= o <= end]


def _held(interval: str):
    """A cache that holds PREV's whole session, read after midnight (a day candle counts as complete only then)."""
    kite = Kite(interval, datetime.combine(DAY, time(0, 30, 5), IST))
    cache = hd.HistoryDays(None, now=lambda: kite.now, wall=lambda: kite.now.timestamp())
    asyncio.run(cache.get(1, interval, _midnight(PREV), kite.now, False, kite.fetch))
    assert len(kite.calls) == 1
    kite.calls.clear()
    return cache, kite


def _read(cache, kite, interval, start, at, end=None):
    kite.now, record = at, {}
    bars = asyncio.run(cache.get(1, interval, start, end or at, False, kite.fetch, caller="server-chart", record=record))
    return [row[0][:16] for row in bars], record["outcome"]


def _prev_bars(interval: str) -> list[str]:
    kite = Kite(interval, PREV_CLOSE + timedelta(hours=2))
    return [o.strftime("%Y-%m-%dT%H:%M") for o in kite._bars()]


@pytest.mark.parametrize("interval", ["minute", "5minute", "15minute", "day"])
@pytest.mark.parametrize("at", [PRE_OPEN, OPEN - timedelta(seconds=1)])
def test_a_pre_open_read_ending_today_is_answered_from_the_stored_bars_with_no_kite_call(interval, at):
    """Old code: one Kite call per read, for today's piece that holds no bar yet (the incident)."""
    cache, kite = _held(interval)
    bars, outcome = _read(cache, kite, interval, _midnight(PREV), at)
    assert kite.calls == []
    assert bars == _prev_bars(interval) and bars
    assert outcome == "hit_closed"
    assert cache.counters["upstream_calls"] == 1 and cache.counters["closed_hits"] == 1     # only the seed read


def test_a_chart_day_read_to_the_end_of_today_makes_no_kite_call_before_the_open():
    """The server chart's day read (clear_window: ``to`` 23:59:59 of today), the 260105 row of the incident."""
    cache, kite = _held("day")
    end = _midnight(DAY) + timedelta(days=1) - hd.ONE_S
    bars, outcome = _read(cache, kite, "day", _midnight(PREV), PRE_OPEN, end)
    assert (kite.calls, bars, outcome) == ([], _prev_bars("day"), "hit_closed")


def test_a_pre_open_poll_on_a_grid_bar_is_not_an_exact_window_kite_call():
    """Old code: ``to`` 09:10:00 lies on a 5-minute grid bar, so the edges were not clear: an exact window, never stored."""
    cache, kite = _held("5minute")
    at = OPEN - FIVE_MINUTES
    assert hd.last_bar_open("5minute", at) == at.replace(tzinfo=None)
    bars, outcome = _read(cache, kite, "5minute", _midnight(PREV), at)
    assert (kite.calls, bars, outcome) == ([], _prev_bars("5minute"), "hit_closed")
    assert cache.counters["exact_window"] == 0


def test_a_tail_read_after_the_last_bar_answers_no_bars_with_no_kite_call():
    """The NIFTY context's incremental read: ``from`` = the bar after its last closed one (a data age of none live)."""
    cache, kite = _held("5minute")
    after_last = PREV_CLOSE.replace(tzinfo=None)
    assert _read(cache, kite, "5minute", after_last, PRE_OPEN) == ([], "hit_closed")
    assert kite.calls == []


@pytest.mark.parametrize("at", [datetime.combine(SATURDAY, time(11, 0), IST),
                                datetime.combine(DAY, time(6, 30), IST)])
@pytest.mark.parametrize("interval", ["5minute", "day"])
def test_weekend_and_early_morning_reads_stay_at_no_kite_call_and_say_so(interval, at):
    """A weekend or a morning before the pre-open: already no Kite call (T-1716), now labelled."""
    cache, kite = _held(interval)
    if at.date() == SATURDAY:                       # the last session is DAY: it must be held for this read
        kite.now = datetime.combine(SATURDAY, time(0, 30, 5), IST)
        asyncio.run(cache.get(1, interval, _midnight(PREV), kite.now, False, kite.fetch))
        kite.calls.clear()
    bars, outcome = _read(cache, kite, interval, _midnight(PREV), at)
    assert (kite.calls, outcome) == ([], "hit_closed") and bars[:1] == _prev_bars(interval)[:1]


def test_an_answer_from_stored_bars_only_is_labelled_closed_when_the_range_was_cut():
    """A range wholly inside the stored session cut nothing: a plain hit, as before."""
    cache, kite = _held("5minute")
    end = PREV_CLOSE.replace(tzinfo=None) - timedelta(minutes=2)
    bars, outcome = _read(cache, kite, "5minute", _midnight(PREV), PRE_OPEN, end)
    assert outcome == "hit" and kite.calls == [] and bars


def test_a_pre_open_read_of_a_session_not_held_still_asks_kite_once():
    """Never an answer from nothing: yesterday's bars not stored are read (only up to its last bar), then held."""
    kite = Kite("5minute", PRE_OPEN)
    cache = hd.HistoryDays(None, now=lambda: kite.now, wall=lambda: kite.now.timestamp())
    bars, outcome = _read(cache, kite, "5minute", _midnight(PREV), PRE_OPEN)
    assert outcome == "miss" and bars == _prev_bars("5minute")
    assert len(kite.calls) == 1 and kite.calls[0][1].date() == PREV
    assert _read(cache, kite, "5minute", _midnight(PREV), PRE_OPEN + timedelta(minutes=1))[1] == "hit_closed"
    assert len(kite.calls) == 1


def test_an_owed_empty_day_candle_is_still_asked_again_before_the_open():
    """The 5 Nov rule stays: the previous session's empty day piece is re-read after its fresh time."""
    kite = Kite("day", PREV_CLOSE + timedelta(hours=2))
    answers = [[], [["2026-11-05T00:00:00+0530", 100, 101, 99, 100.5, 10]]]
    known = [["2026-11-04T00:00:00+0530", 100, 101, 99, 100.5, 10]]

    async def fetch(start, end):
        kite.calls.append((start, end))
        return known if start.date() < PREV else answers.pop(0)

    cache = hd.HistoryDays(None, now=lambda: kite.now, wall=lambda: kite.now.timestamp())
    asyncio.run(cache.get(1, "day", _midnight(date(2026, 11, 4)), _midnight(PREV) - hd.ONE_S, False, fetch))
    asyncio.run(cache.get(1, "day", _midnight(PREV), _midnight(PREV) + timedelta(hours=23, minutes=59), False, fetch))
    kite.now, record = PRE_OPEN, {}
    bars = asyncio.run(cache.get(1, "day", _midnight(PREV), PRE_OPEN, False, fetch, record=record))
    assert record["outcome"] == "miss" and [b[0][:10] for b in bars] == ["2026-11-05"]


# -- from the open on: exactly as before ----------------------------------------------------------------------------
@pytest.mark.parametrize("interval, after", [("5minute", FIVE_MINUTES + timedelta(seconds=30)),
                                             ("minute", timedelta(minutes=1, seconds=30)),
                                             ("day", timedelta(seconds=1))])
def test_the_first_bar_after_the_open_goes_to_kite(interval, after):
    cache, kite = _held(interval)
    at = OPEN + after
    end = _midnight(DAY) + timedelta(days=1) - hd.ONE_S if interval == "day" else at.replace(tzinfo=None)   # as the chart
    bars, outcome = _read(cache, kite, interval, _midnight(PREV), at, end)
    assert outcome == "miss" and len(kite.calls) == 1
    # only what is not held: from yesterday's last held bar on (its empty rest is filled once by this one call)
    assert kite.calls[0][0] > PREV_CLOSE.replace(tzinfo=None) - timedelta(minutes=1) and kite.calls[0][1] == end
    assert bars[0].startswith(PREV.isoformat()) and bars[-1].startswith(DAY.isoformat())


def test_at_the_open_itself_a_read_goes_to_kite():
    cache, kite = _held("minute")
    _bars, outcome = _read(cache, kite, "minute", _midnight(PREV), OPEN)
    assert outcome == "miss" and len(kite.calls) == 1


def test_in_session_stale_data_is_not_widened_the_tail_is_asked_at_every_new_bar():
    cache, kite = _held("minute")
    first = OPEN + timedelta(minutes=10, seconds=30)
    _read(cache, kite, "minute", _midnight(PREV), first)
    bars, outcome = _read(cache, kite, "minute", _midnight(PREV), first + timedelta(minutes=2))
    assert outcome == "miss" and len(kite.calls) == 2
    assert bars[-1] == (first + timedelta(minutes=2)).strftime("%Y-%m-%dT%H:%M")


def test_in_session_a_read_on_a_grid_bar_keeps_the_exact_window_behaviour():
    cache, kite = _held("5minute")
    at = OPEN + 2 * FIVE_MINUTES
    _bars, outcome = _read(cache, kite, "5minute", _midnight(PREV), at)
    assert outcome == "miss" and cache.counters["exact_window"] == 1 and kite.calls == [(_midnight(PREV), at.replace(tzinfo=None))]


# -- an unverified calendar: fails closed to asking Kite ---------------------------------------------------------------
def test_an_unverified_day_still_asks_kite_on_every_read():
    assert shared.session.load().day_state(UNVERIFIED) == shared.session.UNKNOWN
    at = datetime.combine(UNVERIFIED, time(9, 5), IST)
    assert shared.session.no_bar_since(at) is None
    calls = []

    async def fetch(start, end):
        calls.append((start, end))
        return []

    cache = hd.HistoryDays(None, now=lambda: at, wall=lambda: at.timestamp())
    for k in range(2):
        record = {}
        asyncio.run(cache.get(1, "5minute", _midnight(UNVERIFIED), at + timedelta(seconds=k + 1), False, fetch, record=record))
        assert record["outcome"] == "miss"
    assert len(calls) == 2


def test_an_unverified_day_before_today_fails_closed(monkeypatch):
    real = shared.session.Schedule.day_state
    monkeypatch.setattr(shared.session.Schedule, "day_state",
                        lambda self, day: shared.session.UNKNOWN if day == PREV else real(self, day))
    assert shared.session.no_bar_since(PRE_OPEN) is None


# -- the one rule, shared.session ----------------------------------------------------------------------------------------
def test_no_bar_since_on_the_clock_of_a_session_day():
    assert shared.session.no_bar_since(datetime.combine(DAY, time(6, 30), IST)) == PREV_CLOSE     # before the pre-open
    assert shared.session.quiet_since(PRE_OPEN) is None                                           # quotes can move
    assert shared.session.no_bar_since(PRE_OPEN) == PREV_CLOSE                                    # no bar can open
    assert shared.session.no_bar_since(OPEN - timedelta(seconds=1)) == PREV_CLOSE
    assert shared.session.no_bar_since(OPEN) is None
    close = shared.session.quiet_since(datetime.combine(SATURDAY, time(11, 0), IST))
    assert close.date() == DAY
    assert shared.session.no_bar_since(close - timedelta(seconds=1)) is None
    assert shared.session.no_bar_since(close) == close
    assert shared.session.no_bar_since(datetime.combine(SATURDAY, time(11, 0), IST)) == close


def test_no_bar_since_reads_a_special_session_own_open():
    """The Muhurat session's first bar is its own, never the regular day's time."""
    opened = shared.session.session_open_at(MUHURAT)
    assert opened is not None and opened.time() != OPEN.time()
    friday_close = shared.session.quiet_since(datetime.combine(SATURDAY, time(11, 0), IST))
    assert shared.session.no_bar_since(opened - timedelta(minutes=1)) == friday_close
    assert shared.session.no_bar_since(opened) is None
