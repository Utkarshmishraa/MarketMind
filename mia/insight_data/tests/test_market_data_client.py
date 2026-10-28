"""Shared market-data consumer client contract (T-287)."""
import asyncio
from datetime import datetime

import httpx

from market_contracts import market_data_client


def test_market_data_client_uses_only_bounded_loopback_read_routes(monkeypatch):
    monkeypatch.setenv("INSIGHT_DATA_BASE_URL", "http://127.0.0.1:8004/")
    seen = []

    def respond(request):
        seen.append(request)
        if request.url.path == "/api/market/instruments/NFO":
            return httpx.Response(200, json={"provider": "KITE", "exchange": "NFO", "instruments": []})
        return httpx.Response(200, json={"provider": "KITE", "candles": [["2026-10-09T09:15:00+0530", 1, 2, 0, 1, 10]]})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            rows = await market_data_client.instruments(client, "NFO")
            candles = await market_data_client.historical(client, 123, "day",
                datetime(2026, 10, 9, 9, 15), datetime(2026, 10, 9, 15, 30))
            return rows, candles

    rows, candles = asyncio.run(run())
    assert rows == [] and len(candles) == 1
    assert [request.url.path for request in seen] == [
        "/api/market/instruments/NFO", "/api/market/historical/123/day"]
    assert all(request.url.host == "127.0.0.1" and "authorization" not in request.headers for request in seen)
