"""Portfolio live-price SSE is fed by the shared KiteTicker, never by REST quote polling."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.app_factory import create_app  # noqa: E402
from src.controllers import news_controller, prices_controller  # noqa: E402
from src.services import broker_positions  # noqa: E402  (T-963: the one instrument-list reader)
from shared.observability.service_token import service_headers  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _in_session(monkeypatch):
    """These cases are the in-session stream (prices can move); the off-market snapshot is tested in
    test_g2_market_data_time_awareness.py."""
    monkeypatch.setattr(prices_controller, "_quiet_since", lambda: None)


def test_prices_stream_maps_ticker_sse_and_never_calls_rest_quotes(monkeypatch):
    class StreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def aiter_lines(self):
            packet = {"ws": {"state": "connected", "connected": True}, "ticks": {
                "738561": {"ltp": 25123.5, "exchange_ts": "2026-10-13T04:00:00+00:00",
                           "recv_ts": "2026-10-13T04:00:00.1+00:00", "age_s": 0.1}}}
            yield "data: " + json.dumps(packet)

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def stream(self, method, url, *, params, headers):
            assert method == "POST" and headers == service_headers() != {}   # T-2528: the lease read needs the token
            assert url == "http://collector:8005/ticks/stream"
            assert params == {"tokens": "738561", "tier": "V"}   # T-1314: chart prices are tier V, below Desk contracts
            return StreamResponse()

    rest_calls = []
    monkeypatch.setenv("SIGNAL_ENGINE_URL", "http://collector:8005")
    monkeypatch.setattr(broker_positions, "_fetch_catalogue", lambda exchange, client=None: [
        {"tradingsymbol": "NIFTY 50", "instrument_token": 256265},
        {"tradingsymbol": "RELIANCE", "instrument_token": 738561},
    ])
    monkeypatch.setattr(prices_controller.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(news_controller, "get_live_prices", lambda *_: rest_calls.append("REST quote") or {})

    response = TestClient(create_app()).get("/zerodha/prices/stream?symbols=NSE:RELIANCE")

    assert response.status_code == 200
    # T-1651: the web app's Next proxy gzips (and so holds to the end) any stream without no-transform
    assert response.headers["cache-control"] == "no-cache, no-transform"
    payload = json.loads(next(line[6:] for line in response.text.splitlines() if line.startswith("data: ")))
    assert payload["source"] == "KITE_WEBSOCKET"
    assert payload["ws"]["connected"] is True
    assert payload["prices"] == [{"symbol": "RELIANCE", "exchange": "NSE", "ltp": 25123.5,
                                   "open": None, "high": None, "low": None, "close": None, "volume": None,
                                   "ohlcFresh": True, "isSnapshot": False,
                                   "priceAt": "2026-10-13T04:00:00+00:00",
                                   "receivedAt": "2026-10-13T04:00:00.1+00:00", "ageSeconds": 0.1}]
    assert rest_calls == []


def test_an_index_name_with_a_space_is_accepted(monkeypatch):
    """T-1314 / T-1308 (live 22 Oct): 'NSE:NIFTY 50' was refused as invalid_symbols because of the space."""
    asked = []

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def stream(self, method, url, *, params, headers):
            asked.append(params)
            raise prices_controller.httpx.ConnectError("SIMULATED: engine not running")

    monkeypatch.setattr(broker_positions, "_fetch_catalogue", lambda exchange, client=None: [
        {"tradingsymbol": "NIFTY 50", "instrument_token": 256265}])
    monkeypatch.setattr(prices_controller.httpx, "AsyncClient", FakeAsyncClient)
    client = TestClient(create_app())
    response = client.get("/zerodha/prices/stream", params={"symbols": "NSE:NIFTY 50"})
    assert response.status_code == 200 and asked == [{"tokens": "256265", "tier": "V"}]
    assert client.get("/zerodha/prices/stream", params={"symbols": "NSE:NIFTY  50"}).status_code == 400


def test_prices_stream_rejects_unbounded_symbol_list(monkeypatch):
    touched = []
    monkeypatch.setattr(broker_positions, "_fetch_catalogue", lambda *_: touched.append(True) or [])
    response = TestClient(create_app()).get("/zerodha/prices/stream?symbols=" + ",".join(f"S{i}" for i in range(51)))
    assert response.status_code == 400
    assert "no-transform" in response.headers["cache-control"]
    assert touched == []


def test_prices_stream_resolves_nfo_option_and_nse_index_alias(monkeypatch):
    class StreamResponse:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def aiter_lines(self):
            yield "data: " + json.dumps({"ticks": {
                "111": {"ltp": 25.5, "exchange_ts": "2026-10-13T04:00:00+00:00"},
                "222": {"ltp": 22450.0, "exchange_ts": "2026-10-13T04:00:00+00:00"},
            }})

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def stream(self, method, url, *, params, headers):
            assert params == {"tokens": "111,222", "tier": "V"}
            return StreamResponse()

    monkeypatch.setattr(broker_positions, "_fetch_catalogue", lambda exchange, client=None: [
        # Kite's CSV catalogue exposes instrument tokens as strings.
        {"tradingsymbol": "SBILIFE26OCT1660PE", "instrument_token": "111"},
    ] if exchange == "NFO" else [
        {"tradingsymbol": "NIFTY 50", "instrument_token": "222"},
    ])
    monkeypatch.setattr(prices_controller.httpx, "AsyncClient", FakeAsyncClient)
    response = TestClient(create_app()).get(
        "/zerodha/prices/stream?symbols=" + "NFO:SBILIFE26OCT1660PE,NSE:NIFTY"
    )
    payload = json.loads(next(line[6:] for line in response.text.splitlines() if line.startswith("data: ")))
    assert [(row["symbol"], row["exchange"]) for row in payload["prices"]] == [
        ("SBILIFE26OCT1660PE", "NFO"), ("NIFTY", "NSE"),
    ]
