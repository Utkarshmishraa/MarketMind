"""T-4025 (owner 17 Nov 2026 14:01, Charts, NIFTY 1m 1D in session: no candle of today, "last candle 15:29 · 22 h 32 min
ago"; the broker logged "Chart stream unavailable: reason no answer in time [ReadTimeout]" at 14:01:05).

Root cause, failing on the old code: the display cache never stores the stream's bars of today (T-3051), so while the
stream could not answer, a 1D read whose cache ended in the previous session took the T-1928 tail-only path (the 1D
window starts the day before, so the cache's newest bar was "inside the window"), waited 0.25 s for the top-up and
answered with the previous session only, tail_pending and no error. Inside an open session (shared.session through
market_state_service) such a read now waits a bounded TODAY_WAIT_SECONDS for its top-up; when that is not enough it
answers the last session marked tail_pending and today_missing. Before the open, after the close and on a day without a
session it never waits (the gate of 17 Nov hung on a first version whose wait had no bound). Every candle is
SIMULATED; no Kite, no network; a fixed clock; the stream reader is off (as when it is backing off)."""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone

from src.services import chart_history_service as svc
from tests.test_t2416_chart_session_gaps import _clean, _session, _write  # noqa: F401 - the shared fixture
from tests.test_t3264_chart_stale_cache_first_read import SlowKite

IST = svc.IST
THU, FRI = date(2026, 10, 29), date(2026, 10, 30)
NOW = datetime(2026, 10, 30, 14, 1, 30, tzinfo=IST)


class _NoStream:
    def enabled(self) -> bool:
        return False


class NeverKite:
    """market-data that never answers (Kite stuck behind the shared limiter): the read must not wait for it."""

    async def get(self, url, headers=None, params=None):
        await asyncio.Event().wait()

    async def aclose(self):
        pass


def _read(base, kite, now=NOW, since=THU):
    start = datetime.combine(since, datetime.min.time(), IST).astimezone(timezone.utc)   # 1D: from the day before
    return svc.get_candles("NIFTY", "minute", start, now.astimezone(timezone.utc), client_factory=lambda: kite,
                           cache_base=base, now=now.astimezone(timezone.utc), tail_wait_seconds=svc.TAIL_WAIT_SECONDS,
                           stream_reader=_NoStream())


def _timed(base, now, since=THU):
    async def scenario():
        began = time.monotonic()
        body = await _read(base, NeverKite(), now=now, since=since)
        return body, time.monotonic() - began
    return asyncio.run(scenario())   # the top-up left running is cancelled with the loop


def _day(rows, day):
    return [c for c in rows if datetime.fromtimestamp(c["time"], IST).date() == day]


def test_a_cache_without_a_bar_of_today_waits_for_its_top_up(tmp_path):
    truth = _session(THU, step=1, until=(15, 29)) + _session(FRI, step=1, until=(14, 0))
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)))   # the stored bars end in the last session
    kite = SlowKite(truth, delay=svc.TAIL_WAIT_SECONDS * 2)
    body = asyncio.run(_read(tmp_path, kite))
    # old code: only Thursday's bars, source "cache", tail_pending true, no error (the page: yesterday as if today)
    assert _day(body["candles"], FRI), body["source"]
    assert body["tail_pending"] is False and body["fetched"] > 0
    assert datetime.fromtimestamp(body["candles"][-1]["time"], IST).strftime("%H:%M") == "14:00"


def test_a_cache_with_bars_of_today_keeps_the_quick_answer(tmp_path):
    truth = _session(THU, step=1, until=(15, 29)) + _session(FRI, step=1, until=(14, 0))
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)) + _session(FRI, step=1, until=(13, 50)))
    kite = SlowKite(truth, delay=svc.TAIL_WAIT_SECONDS * 4)

    async def scenario():
        body = await _read(tmp_path, kite)
        assert body["tail_pending"] is True and _day(body["candles"], FRI)   # the T-1928 bound stays
        await svc._TAIL_TASKS[(str(tmp_path), "NIFTY", "minute")]

    asyncio.run(scenario())


def test_a_top_up_that_never_completes_gives_up_and_says_today_is_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "TODAY_WAIT_SECONDS", 1.0)
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)))
    body, took = _timed(tmp_path, NOW)
    assert 0.9 <= took < 3.0, took                                     # bounded: the wait, never the top-up
    assert body["tail_pending"] is True and body["today_missing"] is True
    assert _day(body["candles"], THU) and not _day(body["candles"], FRI)


def test_after_the_close_the_read_never_waits_for_today(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "TODAY_WAIT_SECONDS", 2.0)
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)))
    body, took = _timed(tmp_path, datetime(2026, 10, 30, 16, 30, tzinfo=IST))
    assert took < 1.0, took
    assert body["tail_pending"] is True and body["today_missing"] is True   # a session day: today's bars are owed


def test_a_day_without_a_session_never_waits_and_is_not_missing_anything(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "TODAY_WAIT_SECONDS", 2.0)
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)) + _session(FRI, step=1, until=(15, 29)))
    body, took = _timed(tmp_path, datetime(2026, 10, 31, 11, 0, tzinfo=IST), since=FRI)   # Saturday
    assert took < 1.0, took
    assert body["today_missing"] is False and _day(body["candles"], FRI)


def test_before_the_open_the_read_never_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(svc, "TODAY_WAIT_SECONDS", 2.0)
    _write(tmp_path, "minute", _session(THU, step=1, until=(15, 29)))
    body, took = _timed(tmp_path, datetime(2026, 10, 30, 9, 5, tzinfo=IST))   # the pre-open
    assert took < 1.0, took
    assert body["today_missing"] is False and _day(body["candles"], THU)
