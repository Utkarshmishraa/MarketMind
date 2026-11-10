"""T-3289 (live 10 Nov: market-data's /api/market/historical p95 796 ms against its 500 ms budget, median 65 ms; 1,552
reads in 15 min at 07:30 IST, ~13,000 of the day's 13,545 from the ideas service's candle refreshes and replay-lab).

Root cause: the background readers already queue in Kite's bulk lane, but the slow list and the restart measure judged
their queue wait behind Kite's history limit as a user's wait. Now every bulk-lane caller tag (kite_limits.yaml
``lanes``) is left out like the start-up warm (T-2985); a slow page read of the same route is still listed.
SIMULATED rows only; fixed clock; no network, no Kite."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx

import kite_limiter
from ideas import bar_source
from ideas.tests.test_t2443_reliability_day import ops_store
from shared.contracts import market_data_client
from shared.observability import page_timing
from shared.observability.client import STARTUP_WARM_CALLER, unjudged_callers

NOW = datetime(2026, 11, 10, 2, 15, tzinfo=timezone.utc)          # 07:45 IST
ROUTE = "/api/market/historical/{instrument_token}/{interval}"
CAPTURE = {"apiMinSamples": 3, "apiReads": [], "defaults": {"readMs": 500}}


def test_the_background_candle_reads_are_tagged_bulk():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("X-MarketMind-Caller"))
        return httpx.Response(200, json={"provider": "KITE", "candles": []})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            at = datetime(2026, 11, 9, 9, 15, tzinfo=timezone(timedelta(hours=5, minutes=30)))
            await bar_source.insight_history(client, strict=False)(1, "5m", at, at)        # the ideas candle refresh
            await market_data_client.historical(client, 1, "minute", at, at)              # the jobs' replay-lab
    asyncio.run(go())
    assert seen == ["orchestrator-candles", "replay-lab"]
    assert [kite_limiter.lane_for(tag) for tag in seen] == ["bulk", "bulk"]
    assert set(seen) <= set(unjudged_callers()) and STARTUP_WARM_CALLER in unjudged_callers()


def _rows(store, rows):
    with store.connect() as conn:
        for i, (ms, caller) in enumerate(rows):
            payload = {"data": {"duration_ms": ms, "status": 200, "method": "GET", "route": ROUTE, "caller": caller}}
            at = (NOW - timedelta(minutes=5, seconds=-i)).isoformat()
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"h{i}", at, "INSIGHT_DATA", "http_request", json.dumps(payload)))


def _listed(tmp_path, rows):
    store = ops_store(tmp_path, [], [])
    _rows(store, rows)
    with store.connect() as conn:
        api = page_timing.api_rows_since(conn, NOW - timedelta(hours=1))
    return [i["id"] for i in page_timing.slow_model([], CAPTURE, NOW, api)["items"]]


def test_bulk_reads_queued_behind_the_limit_are_not_on_the_slow_list(tmp_path):
    bulk = [(800.0, "orchestrator-candles")] * 15 + [(800.0, "replay-lab")] * 10
    fast_page = [(40.0, "server-chart")] * 5
    # old code: 25 of 30 reads at 800 ms put the route's p95 at 800 ms, over its 500 ms budget
    assert _listed(tmp_path, bulk + fast_page) == []


def test_a_slow_page_read_of_the_route_is_still_listed(tmp_path):
    bulk = [(40.0, "orchestrator-candles")] * 20
    slow_page = [(1500.0, "server-chart")] * 5
    assert _listed(tmp_path, bulk + slow_page) == [f"INSIGHT_DATA {ROUTE}"]
