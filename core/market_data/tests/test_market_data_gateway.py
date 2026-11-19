"""T-287: loopback market-data gateway for downstream core services."""
from fastapi.testclient import TestClient

from market_data.api import create_app
from market_data.chain import InsightData
from market_data.snapshots import SnapshotStore


class GatewayKite:
    last_error = None

    def __init__(self):
        self.instrument_calls = []
        self.quote_calls = []
        self.historical_calls = []

    async def instruments(self, exchange="NFO"):
        self.instrument_calls.append(exchange)
        return [
            {"instrument_token": "1", "tradingsymbol": "NIFTY 50", "name": "NIFTY 50", "segment": "INDICES"},
            {"instrument_token": "2", "tradingsymbol": "EXAMPLE", "name": "Example Ltd", "segment": "NSE"},
        ]

    async def quote(self, instruments):
        self.quote_calls.append(list(instruments))
        return {
            "NSE:EXAMPLE": {"last_price": 105.0, "timestamp": "2026-10-09 15:30:00",
                            "ohlc": {"close": 100.0}},
        }

    async def historical(self, token, interval, start, end, oi=True):
        self.historical_calls.append((token, interval, start, end, oi))
        return [["2026-10-09T09:15:00+05:30", 100, 105, 99, 104, 2000]]


def test_market_instrument_and_nse_quote_routes_share_insight_kite_client(tmp_path):
    kite = GatewayKite()
    data = InsightData(kite, ttl=0)
    data.engine_ticks = None                    # no engine stream: every instrument goes to Kite REST (T-1148)
    app = create_app(data=data, store=SnapshotStore(tmp_path / "snapshots.db"), record=False)
    client = TestClient(app)

    instruments = client.get("/api/market/instruments/NSE")
    assert instruments.status_code == 200
    assert instruments.json() == {"exchange": "NSE", "instruments": [
        {"instrument_token": "1", "tradingsymbol": "NIFTY 50", "name": "NIFTY 50", "segment": "INDICES"},
        {"instrument_token": "2", "tradingsymbol": "EXAMPLE", "name": "Example Ltd", "segment": "NSE"},
    ], "provider": "KITE", "mode": "MONITOR_ONLY"}

    quotes = client.get("/api/market/quotes", params=[("symbols", "NSE:EXAMPLE"), ("symbols", "NSE:MISSING")])
    assert quotes.status_code == 200
    body = quotes.json()
    age = body["quotes"]["NSE:EXAMPLE"].pop("cache_age_seconds")   # T-1716: how old the held REST read is
    assert isinstance(age, float) and 0.0 <= age < 5.0
    assert body == {"quotes": {"NSE:EXAMPLE": {"last_price": 105.0,
            "timestamp": "2026-10-09 15:30:00", "ohlc": {"close": 100.0}, "feed": "KITE_REST"}},
        "feeds": {"NSE:EXAMPLE": "KITE_REST"}, "pending": [],   # T-1148: who answered
        "missing": ["NSE:MISSING"],                              # T-2194: what Kite has no quote for (not "pending")
        "provider": "KITE", "mode": "MONITOR_ONLY"}
    assert kite.instrument_calls == ["NSE", "NSE"]                         # T-1148: /quotes maps names to tokens
    assert kite.quote_calls == [["NSE:EXAMPLE", "NSE:MISSING"]]


def test_market_quote_route_rejects_non_nse_and_oversize_batches_before_kite(tmp_path):
    kite = GatewayKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=0),
                                   store=SnapshotStore(tmp_path / "snapshots.db"), record=False))
    assert client.get("/api/market/quotes", params={"symbols": "NFO:NIFTY26OCT25000CE"}).status_code == 400
    large = [("symbols", f"NSE:S{i}") for i in range(51)]
    assert client.get("/api/market/quotes", params=large).status_code == 422
    assert kite.quote_calls == []


def test_historical_route_uses_shared_kite_client_and_rejects_invalid_range(tmp_path):
    kite = GatewayKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=0),
                                   store=SnapshotStore(tmp_path / "snapshots.db"), record=False))
    response = client.get("/api/market/historical/123/day", params={
        "from": "2026-10-09 09:15:00", "to": "2026-10-09 15:30:00"})
    assert response.status_code == 200
    assert response.json() == {"candles": [["2026-10-09T09:15:00+05:30", 100, 105, 99, 104, 2000]],
                               "provider": "KITE", "mode": "MONITOR_ONLY",
                               "read": {"outcome": "unknown", "partial": False, "kite_calls": 0}}   # a fake: no cache
    assert kite.historical_calls[0][0:2] == (123, "day")
    assert kite.historical_calls[0][-1] is False
    assert client.get("/api/market/historical/123/orders", params={
        "from": "2026-10-09 09:15:00", "to": "2026-10-09 15:30:00"}).status_code == 400
    assert kite.historical_calls[0][0:2] == (123, "day")


def test_t2273_historical_body_is_encoded_without_walking_every_candle(tmp_path, monkeypatch):
    """T-2273: FastAPI's jsonable_encoder walked every candle value on the event loop (old code: called here)."""
    import fastapi.routing
    walked = []
    real = fastapi.routing.jsonable_encoder
    monkeypatch.setattr(fastapi.routing, "jsonable_encoder", lambda obj, *a, **k: walked.append(obj) or real(obj, *a, **k))
    client = TestClient(create_app(data=InsightData(GatewayKite(), ttl=0),
                                   store=SnapshotStore(tmp_path / "snapshots.db"), record=False))
    response = client.get("/api/market/historical/123/day", params={
        "from": "2026-10-09 09:15:00", "to": "2026-10-09 15:30:00"})
    assert response.status_code == 200 and response.headers["content-type"] == "application/json"
    assert response.json() == {"candles": [["2026-10-09T09:15:00+05:30", 100, 105, 99, 104, 2000]],
                               "provider": "KITE", "mode": "MONITOR_ONLY",
                               "read": {"outcome": "unknown", "partial": False, "kite_calls": 0}}   # a fake: no cache
    assert not [obj for obj in walked if isinstance(obj, dict) and "candles" in obj]


def test_app_wires_metadata_only_kite_usage_into_operations_telemetry(monkeypatch, tmp_path):
    class Sink:
        def __init__(self):
            self.events = []
        def emit(self, event, **fields):
            self.events.append((event, fields))

    sink = Sink()
    monkeypatch.setattr('shared.observability.client.configure', lambda _service: sink)
    kite = GatewayKite()
    app = create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / 'snapshots.db'), record=False)
    kite.request_observer(family='quote', status=200, duration_ms=1.5)
    assert sink.events == []                 # T-3872: an answered call is counted, not written as its own row
    app.state.kite_use.flush()
    (event, fields), = sink.events
    assert event == 'kite_market_request_window' and fields['window_seconds'] >= 0
    assert {k: v for k, v in fields.items() if k != 'window_seconds'} == {
        'endpoint_family': 'quote', 'caller': 'unknown', 'lane': None,   # T-1313: no tag given
        'calls': 1, 'statuses': {'200': 1}, 'duration_ms_avg': 1.5, 'duration_ms_max': 1.5}
    kite.request_observer(family='quote', status=403, duration_ms=2.0, error_type='PermissionException')
    assert sink.events[-1] == ('kite_market_request', {     # a refusal keeps its own row, at once (T-2064)
        'endpoint_family': 'quote', 'status': 403, 'duration_ms': 2.0, 'caller': 'unknown',
        'error_type': 'PermissionException'})


def test_owner_5nov_the_gift_exchange_dump_is_served_and_others_stay_refused(tmp_path):
    """Owner 5 Nov 18:50: `gift_gap_study fetch` stopped on 409 for /api/market/instruments/NSEIX (old code allowed
    NSE / NFO / BSE / BFO only), while the live GIFT reader reads the same dump in-process."""
    kite = GatewayKite()
    app = create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "snapshots.db"), record=False)
    client = TestClient(app)
    assert client.get("/api/market/instruments/NSEIX").status_code == 200
    assert client.get("/api/market/instruments/MCX").status_code == 409
