"""T-3792 (live 17 Nov 03:45, after the deploy restart): /api/market/recorded found the token only in data.kite._master,
which stays None after every restart until the first instruments(exchange) call, so every interval answered [] and the
Trades recovery card said the recorded day bars "could not be read". The route now opens the stored instrument list
(a disk read, no Kite call) and says NOT_LOADED when there is none. Fails on the old code: token None, no state."""
from datetime import date

from fastapi.testclient import TestClient

from market_data.api import create_app
from market_data.chain import InsightData
from market_data.instrument_master import MASTER_FILE, InstrumentMaster
from market_data.snapshots import SnapshotStore
from market_data.tests.test_t3109_recorded import RANGE, Cache, Kite


class RestartedKite(Kite):
    """A fresh process: no list folded in yet (``_master`` None), its cache folder on disk."""

    def __init__(self, cache_dir):
        super().__init__()
        self._master, self.cache_dir = None, cache_dir


def client(tmp_path, kite):
    data = InsightData(kite, ttl=0)
    data.engine_ticks = None
    return TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))


def test_after_a_restart_the_stored_list_gives_the_token_with_no_kite_call(tmp_path):
    cache = tmp_path / "cache"
    # the list stored by the last session before the restart (16 Nov); the read asks up to 17 Nov 00:00
    InstrumentMaster(cache / MASTER_FILE).ingest("NSE", date(2026, 11, 16), [
        {"instrument_token": 256265, "tradingsymbol": "NIFTY 50", "segment": "INDICES"}], "2026-11-16T08:00:00")
    kite = RestartedKite(cache)
    body = client(tmp_path, kite).get("/api/market/recorded", params={
        "symbol": "NIFTY", "from": "2026-10-18 00:00:00", "to": "2026-11-17 00:00:00"}).json()
    assert body["token"] == 256265 and body["state"] == "RECORDED" and body["kite_calls"] == 0
    assert {a[0] for a in kite.candle_cache.asked} == {256265}
    assert kite._master is not None   # opened once, kept for the next read


def test_with_no_stored_list_the_answer_says_not_loaded_yet(tmp_path):
    kite = RestartedKite(tmp_path / "empty")
    body = client(tmp_path, kite).get("/api/market/recorded", params={"symbol": "NIFTY", **RANGE}).json()
    assert body["token"] is None and body["state"] == "NOT_LOADED" and "no instrument list" in body["reason"]
    assert body["bars"] == {"minute": [], "5minute": [], "day": []} and kite._master is None
    assert not (tmp_path / "empty").exists()   # nothing created by a read


def test_a_symbol_the_list_does_not_hold_is_not_listed(tmp_path):
    kite = Kite()
    kite.candle_cache = Cache()
    body = client(tmp_path, kite).get("/api/market/recorded", params={"symbol": "NOPE", **RANGE}).json()
    assert body["state"] == "NOT_LISTED" and body["token"] is None
