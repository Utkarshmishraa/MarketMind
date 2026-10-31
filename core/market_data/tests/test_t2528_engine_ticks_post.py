"""T-2528: market-data's engine tick read leases the tokens on the collector's Kite WebSocket, so it is a POST that
carries the machine's service token (the collector refuses a GET and a write without the token). SIMULATED engine,
answered in memory: no network, no Kite, no orders."""
import asyncio

import httpx

from market_data.chain import InsightData
from shared.observability.service_token import HEADER, read_token


class Kite:
    last_error = None


def test_the_engine_tick_read_is_a_post_with_the_service_token(monkeypatch):
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://127.0.0.1:8005")
    seen = []

    async def answer(self, request):
        seen.append(request)
        return httpx.Response(200, json={"ws": {"connected": True}, "ticks": {}})
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", answer)

    data = InsightData(Kite(), ttl=3.0)
    assert asyncio.run(data.engine_ticks([7, 8], "V")) == {"ws": {"connected": True}, "ticks": {}}
    (request,) = seen
    assert request.method == "POST" and request.url.path == "/ticks/latest"
    assert dict(request.url.params) == {"tokens": "7,8", "tier": "V"}
    assert read_token() and request.headers.get(HEADER) == read_token()
