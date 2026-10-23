"""T-1620 (from T-1557): the remaining decisions -> market-data reads name their caller in X-MarketMind-Caller, so the
System "Kite API use" table stops counting them as "unknown": market_context (option chain, OI analytics, indices,
confluence), the option guide route (option chain) and candles (history, quote batch). Each uses the one helper,
loopback_url.caller_headers, and market-data's own tag rule keeps the tag. SIMULATED market-data (httpx
MockTransport); no Kite, no network."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from insight_data.kite import CALLER_HEADER, caller_tag
from orchestrator import candles, loopback_url
from orchestrator import market_context as mc
from orchestrator.option_guide_router import build_router

BASE = "http://127.0.0.1:8004"


def _recording(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get(CALLER_HEADER)))
        return httpx.Response(404, json={"detail": "SIMULATED"})
    return httpx.MockTransport(handler)


def _default_client_records(monkeypatch, seen: list) -> None:
    """The modules' own default client (service_client) with a recording transport: what each reader really sends."""
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", BASE)
    real = loopback_url.service_client
    monkeypatch.setattr(loopback_url, "service_client",
                        lambda timeout, **kw: real(timeout, transport=_recording(seen), **kw))


def test_the_one_helper_makes_a_tag_market_data_keeps():
    assert loopback_url.CALLER_HEADER == CALLER_HEADER
    for tag in (mc.CALLER, "orchestrator-option-guide", "orchestrator-candles"):
        assert caller_tag(loopback_url.caller_headers(tag)[CALLER_HEADER]) == tag


def test_market_context_reads_carry_their_caller(monkeypatch):
    seen: list = []
    _default_client_records(monkeypatch, seen)
    context = mc.MarketContext(dict(mc.load_config(), insight_url=BASE))
    asyncio.run(context._fetch("NIFTY"))
    paths = {p for p, _ in seen}
    assert {"/api/market/option-chain/NIFTY", "/api/market/indices", "/api/oi/analytics/NIFTY"} <= paths
    market_data = [tag for p, tag in seen if p.startswith("/api/")]
    assert market_data and all(tag == "orchestrator-market-context" for tag in market_data), seen   # old: no header


def test_option_guide_chain_read_carries_its_caller(monkeypatch):
    seen: list = []
    _default_client_records(monkeypatch, seen)
    app = FastAPI()
    app.include_router(build_router(BASE, day_source=None))
    body = TestClient(app).get("/api/orchestrator/option-guide", params={"symbol": "NIFTY", "side": "BUY",
                                                                        "stop": 10}).json()
    assert body["available"] is False                                   # SIMULATED 404: no chain, still an answer
    assert seen == [("/api/market/option-chain/NIFTY", "orchestrator-option-guide")]   # old code: no header


def test_candle_reads_carry_their_caller_over_the_clients_own_tag():
    seen: list = []
    to = datetime(2026, 10, 23, 6, 0, tzinfo=timezone.utc)

    async def run():
        async with httpx.AsyncClient(transport=_recording(seen),
                                     headers=loopback_url.caller_headers("orchestrator")) as client:
            assert await candles.fetch_zerodha_candles(client, 256265, "5m", to - timedelta(hours=1), to) == []
            assert await candles.fetch_zerodha_batch_quotes(client, "", "", "", ["NSE:INFY"]) == []
    asyncio.run(run())
    assert seen == [("/api/market/historical/256265/5minute", "orchestrator-candles"),
                    ("/api/market/quotes", "orchestrator-candles")]
