"""T-4025 (owner 17 Nov 2026 14:01, Charts, NIFTY 1m 1D in session: no candle of today, "last candle 15:29 · 22 h 32 min
ago"; the broker logged "Chart stream unavailable: reason no answer in time [ReadTimeout]" at 14:01:05).

Root cause, failing on the old code: the display cache never stores the stream's bars of today (T-3051), so while the
stream could not answer, a 1D read whose cache ended in the previous session took the T-1928 tail-only path (the 1D
window starts the day before, so the cache's newest bar was "inside the window"), waited 0.25 s for the top-up and
answered with the previous session only, tail_pending and no error. The read now waits for its top-up when the cache
holds no bar of the current session (shared.session.session_of). Every candle is SIMULATED; no Kite, no network; a
fixed clock; the stream reader is off (as when it is backing off)."""
from __future__ import annotations

import asyncio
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


def _read(base, kite):
    start = datetime.combine(THU, datetime.min.time(), IST).astimezone(timezone.utc)   # 1D: from the day before
    return svc.get_candles("NIFTY", "minute", start, NOW.astimezone(timezone.utc), client_factory=lambda: kite,
                           cache_base=base, now=NOW.astimezone(timezone.utc), tail_wait_seconds=svc.TAIL_WAIT_SECONDS,
                           stream_reader=_NoStream())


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

