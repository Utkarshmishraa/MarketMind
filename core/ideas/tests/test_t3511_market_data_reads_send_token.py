"""T-3511: market-data's Kite API test and order-margin routes now need the service token (also on GET), so the ideas
service's two callers attach it server-side (service_headers): the owner's Kite API Test button (system_view/kite_api.py
run_test_call) and the sizing's one-lot margin (risk_budget_router.fetch_order_margin). Old code sent only the caller
tag, so both reads would now be refused. Mocked market-data (httpx.MockTransport); no Kite, no network, no order."""
from __future__ import annotations

import asyncio

import httpx

from ideas import risk_budget_router as rbr
from ideas.system_view import kite_api
from shared.observability import service_token
from shared.observability.tests.service_token_setup import TEST_SERVICE_TOKEN


def test_the_kite_api_test_read_sends_the_service_token():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"row_id": "alerts", "status": "ok", "ms": 1, "summary": "SIMULATED"})
    got = asyncio.run(kite_api.run_test_call("alerts", transport=httpx.MockTransport(handler)))
    assert got["status"] == "ok"
    assert seen[0].headers.get(service_token.HEADER) == TEST_SERVICE_TOKEN
    assert seen[0].headers.get("x-marketmind-caller") == "ideas-kite-api-test"


def test_the_order_margin_read_sends_the_service_token(monkeypatch):
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(200, json={"total": 1000.0, "fetched_at": "2026-11-13T10:00:00+05:30",
                                         "source": "KITE_ORDER_MARGINS"})
    monkeypatch.setattr(rbr, "service_client", lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    monkeypatch.setitem(rbr._state, "market_data_url", "http://market-data:8004")
    asyncio.run(rbr.fetch_order_margin({}, exchange="NFO", tradingsymbol="NIFTY26NOV24000PE", side="SELL",
                                       quantity=75, kind="OPTION", price=120.0))
    assert len(seen) == 1 and seen[0].headers.get(service_token.HEADER) == TEST_SERVICE_TOKEN
    assert seen[0].headers.get("x-marketmind-caller") == "orchestrator"
