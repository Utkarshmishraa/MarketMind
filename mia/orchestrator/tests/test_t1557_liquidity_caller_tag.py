"""T-1557 (23 Oct: ~3,560 liquidity option-quote reads reached market-data with caller "unknown"): every market-data
request of orchestrator/ideas/liquidity.py carries the X-MarketMind-Caller tag, and market-data's own tag rule keeps
it (not "unknown"). SIMULATED market-data (httpx MockTransport); no Kite, no network."""
from __future__ import annotations

import asyncio

import httpx

from insight_data.kite import CALLER_HEADER, caller_tag
from orchestrator import loopback_url
from orchestrator.ideas import liquidity


def _tagging_transport(seen: list):
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get(CALLER_HEADER)))
        if request.url.path == "/api/market/option-quotes":
            return httpx.Response(200, json={"quotes": {}, "invalid": [], "pending": []})
        if request.url.path == "/health":
            return httpx.Response(200, json={"kite_token_state": "VALID"})
        return httpx.Response(404, json={"detail": "SIMULATED"})
    return httpx.MockTransport(handler)


def test_every_liquidity_market_data_read_carries_its_caller_tag(monkeypatch):
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004")
    seen: list = []
    real = loopback_url.service_client
    monkeypatch.setattr(loopback_url, "service_client",
                        lambda timeout, **kw: real(timeout, transport=_tagging_transport(seen), **kw))
    liquidity.CACHE.clear()
    liquidity.reset_quote_state()
    try:
        asyncio.run(liquidity._load_batch(["X26OCT100CE"], None))   # the default client, as every reader uses it
        asyncio.run(liquidity.quote_feed_state())
    finally:
        liquidity.CACHE.clear()
        liquidity.reset_quote_state()
    assert [p for p, _ in seen] == ["/api/market/option-quotes", "/health"]
    assert all(tag == "orchestrator-liquidity" for _, tag in seen), seen   # old code: no header -> "unknown"
    assert caller_tag(liquidity.CALLER_HEADERS[CALLER_HEADER]) == "orchestrator-liquidity"


def test_the_default_client_is_tagged():
    client = liquidity._client(1.0)
    try:
        assert client.headers.get(CALLER_HEADER) == "orchestrator-liquidity"
    finally:
        asyncio.run(client.aclose())
