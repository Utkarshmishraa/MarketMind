"""T-3264 (Charts, Muhurat Sun 8 Nov 2026: "No candles in this window for ITC. Try a longer range." on the 5-minute
view; the broker answered the FIRST read of a symbol with candles [], source "cache", tail_pending true, and the read
right after it with the bars).

Root cause, failing on the old code: an intraday display cache whose newest bar is older than the window's start (ITC's
5-minute file ended days before the 1D window) took the T-1928 tail-only path: the tail top-up was waited for 0.25 s and
then the read answered with the cached bars, none of them inside the window. The read now waits for its top-up when the
cache holds nothing of the window, as a read with no cache always did. A cache that does hold bars of the window keeps
the tail-only answer (test_t2416_chart_session_gaps). Every candle is SIMULATED; no Kite, no network; a fixed clock."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import _Resp
from tests.test_t2416_chart_session_gaps import _clean, _hhmm, _session, _write  # noqa: F401 - the shared fixture

IST = svc.IST
WED, THU, FRI = date(2026, 10, 28), date(2026, 10, 29), date(2026, 10, 30)
NOW = datetime(2026, 10, 30, 14, 46, 30, tzinfo=IST)


class SlowKite:
    """market-data's history answer from a SIMULATED truth, later than the read's tail wait (Kite queued)."""

    def __init__(self, truth: list[dict], delay: float):
        self.truth, self.delay, self.asked = truth, delay, []

    async def get(self, url, headers=None, params=None):
        self.asked.append((params["from"], params["to"]))
        await asyncio.sleep(self.delay)
        lo = datetime.fromisoformat(params["from"]).replace(tzinfo=IST).timestamp()
        hi = datetime.fromisoformat(params["to"]).replace(tzinfo=IST).timestamp()
        return _Resp({"provider": "KITE", "candles": [[c["date"], c["open"], c["high"], c["low"], c["close"], c["volume"]]
                                                      for c in self.truth if lo <= c["time"] <= hi]})

    async def aclose(self):
        pass


def _read(base, kite, since: date):
    start = datetime.combine(since, datetime.min.time(), IST).astimezone(timezone.utc)
    return svc.get_candles("NIFTY", "5minute", start, NOW.astimezone(timezone.utc), client_factory=lambda: kite,
                           cache_base=base, now=NOW.astimezone(timezone.utc), tail_wait_seconds=svc.TAIL_WAIT_SECONDS)


def test_a_cache_older_than_the_window_waits_for_its_top_up(tmp_path):
    truth = _session(WED, step=5) + _session(THU, step=5) + _session(FRI, step=5, until=(14, 40))
    _write(tmp_path, "5minute", _session(WED, step=5))          # the stored bars end before the window
    kite = SlowKite(truth, delay=svc.TAIL_WAIT_SECONDS * 2)
    body = asyncio.run(_read(tmp_path, kite, since=THU))
    # old code: candles [] with source "cache" and tail_pending (the page: "No candles in this window")
    assert body["candles"], body
    assert body["tail_pending"] is False
    assert body["source"] == "kite+cache" and body["fetched"] > 0
    assert _hhmm(body["candles"], THU) == _hhmm(_session(THU, step=5), THU)
    assert _hhmm(body["candles"]) == _hhmm(_session(FRI, step=5, until=(14, 40)))


def test_a_cache_inside_the_window_still_answers_without_waiting(tmp_path):
    truth = _session(THU, step=5) + _session(FRI, step=5, until=(14, 40))
    _write(tmp_path, "5minute", _session(THU, step=5) + _session(FRI, step=5, until=(14, 20)))
    kite = SlowKite(truth, delay=svc.TAIL_WAIT_SECONDS * 4)

    async def scenario():
        body = await _read(tmp_path, kite, since=THU)
        assert body["tail_pending"] is True and body["candles"]
        await svc._TAIL_TASKS[(str(tmp_path), "NIFTY", "5minute")]

    asyncio.run(scenario())   # the T-1928 bound stays: the answer did not wait for Kite (tail_pending)
