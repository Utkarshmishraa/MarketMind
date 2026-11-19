"""T-3109: GET /api/market/recorded answers only from what market-data already holds: no Kite call in the read, an index by its
spot name, an unknown stock as empty lists. MOCKED cache and instrument master; fails on the old code: no such route."""
from fastapi.testclient import TestClient

from market_data.api import create_app
from market_data.chain import InsightData
from market_data.snapshots import SnapshotStore


class Master:
    def __init__(self):
        self.asked = []

    def as_of(self, exchange, day, symbol=None):
        self.asked.append((exchange, day.isoformat(), symbol))
        return [{"instrument_token": {"SBIN": 779521, "NIFTY 50": 256265}[symbol]}] if symbol in ("SBIN", "NIFTY 50") else []

    def latest(self, exchange, symbol, day):
        return []


class Cache:
    def __init__(self):
        self.asked = []

    async def held(self, token, interval, start, end, oi):
        self.asked.append((token, interval, oi))
        return [["2026-11-05T11:01:00+0530", 1, 1, 1, 100.0, 5]] if interval == "minute" else []


class Kite:
    last_error = None

    def __init__(self):
        self._master, self.candle_cache, self.master_error = Master(), Cache(), None

    async def historical(self, *a, **k):
        raise AssertionError("a recorded read asked Kite for history")

    async def quote(self, *a, **k):
        raise AssertionError("a recorded read asked Kite for a quote")

    async def instruments(self, *a, **k):
        raise AssertionError("a recorded read asked Kite for its instruments")


def client(tmp_path):
    kite = Kite()
    data = InsightData(kite, ttl=0)
    data.engine_ticks = None
    app = create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False)
    return TestClient(app), kite


RANGE = {"from": "2026-10-29 00:00:00", "to": "2026-11-05 20:00:00"}


def test_a_stock_answers_its_held_bars_with_no_kite_call(tmp_path):
    http, kite = client(tmp_path)
    body = http.get("/api/market/recorded", params={"symbol": "sbin", **RANGE}).json()
    assert body["provider"] == "RECORDED" and body["kite_calls"] == 0 and body["token"] == 779521
    assert body["bars"]["minute"][0][4] == 100.0 and body["bars"]["day"] == []
    assert kite._master.asked[0] == ("NSE", "2026-11-05", "SBIN")
    assert {a[1] for a in kite.candle_cache.asked} == {"minute", "5minute", "day"}


def test_an_index_is_read_by_its_spot_name(tmp_path):
    http, kite = client(tmp_path)
    assert http.get("/api/market/recorded", params={"symbol": "NIFTY", **RANGE}).json()["token"] == 256265
    assert kite._master.asked[0][2] == "NIFTY 50"


def test_a_stock_nothing_is_known_of_answers_empty(tmp_path):
    http, kite = client(tmp_path)
    body = http.get("/api/market/recorded", params={"symbol": "NOPE", **RANGE}).json()
    assert body["token"] is None and body["bars"] == {"minute": [], "5minute": [], "day": []} and not kite.candle_cache.asked


def test_t4119_one_interval_reads_only_that_interval(tmp_path):
    """T-4119: the News page's Drishti view asks day closes only; the old route sent a month of minute bars per name."""
    http, kite = client(tmp_path)
    body = http.get("/api/market/recorded", params={"symbol": "SBIN", "interval": "day", **RANGE}).json()
    assert body["bars"] == {"day": []} and {a[1] for a in kite.candle_cache.asked} == {"day"}
    assert http.get("/api/market/recorded", params={"symbol": "SBIN", "interval": "week", **RANGE}).status_code == 422
