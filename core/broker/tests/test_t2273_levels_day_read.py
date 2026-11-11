"""T-2273 / T-3184 (in-app timing 7-11 Nov 2026: market-data GET /api/market/historical p95 0.8 s, the server's chart
reads its biggest caller; GET /zerodha/candles/history with day_candles 251 ms on reads in session).

Root cause: the chart's levels read COMPLETE prior days only (compute_levels drops the chart's own session), but their
day read asked market-data up to now. In session, once per LEVELS_DAY_TAIL_SECONDS per symbol, that asked for today's
forming day candle, which market-data never holds: one Kite call through the shared limiter each time, and the chart
read waited up to TAIL_WAIT_SECONDS for it. Now the day read ends the second before today (IST).

Counted market-data reads on SIMULATED candles and a fixed clock; no Kite, no network, no timing assertion."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from src.services import chart_history_service as svc
from tests.test_t1660_chart_history_read_budget import _Resp, _seed
from tests.test_t1675_chart_tail_final import _seed_day

SESSION_READS = [datetime(2026, 10, 23, 4 + k // 12, (k % 12) * 5, tzinfo=timezone.utc) for k in range(12)]
# Fri 23 Oct 09:30-10:25 IST, every 5 minutes, in session


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(svc, "resolve_index_token", lambda *a, **k: (256265, ""))
    for kept in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS):
        kept.clear()
    yield
    for kept in (svc._PARSED, svc._TAIL_FETCHED, svc._TAIL_STATE, svc._READJUST_CHECKED, svc._TAIL_TASKS):
        kept.clear()


class MarketData:
    """market-data in session: counts the day reads; the chart's tail answers with its last bar."""

    def __init__(self, last_row):
        self.last_row, self.day_reads = last_row, []

    async def get(self, url, headers=None, params=None):
        if url.endswith("/day"):
            self.day_reads.append(dict(params or {}))
            return _Resp({"provider": "KITE", "candles": []})
        return _Resp({"provider": "KITE", "candles": [self.last_row]})

    async def aclose(self):
        pass


def test_an_hour_of_chart_reads_in_session_never_asks_for_the_forming_day(tmp_path):
    last = _seed(tmp_path)
    _seed_day(tmp_path)                     # day file to Fri 23 Oct: every day before the chart's session is held
    market = MarketData(last)

    async def hour():
        for now in SESSION_READS:
            svc._TAIL_FETCHED.clear()       # LEVELS_DAY_TAIL_SECONDS passed since the last read
            body = await svc.chart_history("NIFTY", "5minute", "1D", now=now, client_factory=lambda: market,
                                           cache_base=tmp_path)
            assert body["levels"]["prev_session"] == "2026-10-22"
            await asyncio.sleep(0)
    asyncio.run(hour())
    assert market.day_reads == [], market.day_reads   # old code: one read of the forming day per read here (12)


def test_a_new_session_reads_the_previous_day_once_and_never_today(tmp_path):
    last = _seed(tmp_path)
    _seed_day(tmp_path)
    market = MarketData(last)
    monday = datetime(2026, 10, 26, 4, 30, tzinfo=timezone.utc)   # Mon 10:00 IST: Friday is the newest held day
    asyncio.run(svc.chart_history("NIFTY", "5minute", "1D", now=monday, client_factory=lambda: market,
                                  cache_base=tmp_path))
    assert len(market.day_reads) == 1
    asked_to = market.day_reads[0]["to"]
    assert asked_to.startswith("2026-10-25") and asked_to.endswith("23:59:59"), asked_to   # never Monday's forming day
