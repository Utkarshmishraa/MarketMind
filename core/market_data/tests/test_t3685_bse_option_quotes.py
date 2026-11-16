"""T-3685: a BSE index option contract (SENSEX/BANKEX/SENSEX50) is looked up in the Kite BFO list and quoted as
"BFO:<symbol>"; before, option-quotes checked only the NFO list and answered every one of them INVALID. SIMULATED Kite,
fixed clock (Monday 16 Nov 2026, in session)."""
from datetime import datetime

from fastapi.testclient import TestClient

from market_data import chain as chain_mod
from market_data.api import create_app
from market_data.chain import InsightData
from market_data.options import IST
from market_data.snapshots import SnapshotStore

NOW = datetime(2026, 11, 16, 11, 0, tzinfo=IST)


class BseKite:
    """SIMULATED Kite: one NIFTY contract on NFO, one SENSEX contract on BFO; records every quote call."""
    last_error = None

    def __init__(self):
        self.quotes: list[list[str]] = []

    async def instruments(self, exchange="NFO"):
        if exchange == "BFO":
            return [{"name": "SENSEX", "instrument_type": "CE", "segment": "BFO-OPT", "exchange": "BFO",
                     "expiry": "2026-11-19", "strike": "85000.0", "tradingsymbol": "SENSEX26N1985000CE",
                     "instrument_token": "11", "lot_size": "20"}]
        return [{"name": "NIFTY", "instrument_type": "CE", "segment": "NFO-OPT", "exchange": "NFO",
                 "expiry": "2026-11-17", "strike": "26000.0", "tradingsymbol": "NIFTY26N1726000CE",
                 "instrument_token": "1", "lot_size": "75"}]

    async def quote(self, names):
        self.quotes.append(list(names))
        return {n: {"last_price": 210.0, "ohlc": {"close": 200.0}, "oi": 50_000, "volume": 900_000,
                    "timestamp": "2026-11-16 10:59:58",
                    "depth": {"buy": [{"price": 209.5, "quantity": 100}], "sell": [{"price": 210.5, "quantity": 80}]}}
                for n in names if n in ("BFO:SENSEX26N1985000CE", "NFO:NIFTY26N1726000CE")}


async def _no_stream(self, valid):
    return {}


def _client(monkeypatch, tmp_path, kite):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(InsightData, "_ws_option_quotes", _no_stream)   # REST path only
    return TestClient(create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False))


def test_sensex_contract_is_quoted_from_bfo(monkeypatch, tmp_path):
    kite = BseKite()
    body = _client(monkeypatch, tmp_path, kite).get(
        "/api/market/option-quotes?ts=SENSEX26N1985000CE,NIFTY26N1726000CE").json()
    assert body["invalid"] == []
    assert set(body["quotes"]) == {"SENSEX26N1985000CE", "NIFTY26N1726000CE"}
    assert body["quotes"]["SENSEX26N1985000CE"]["leg"]["askPrice"] == 210.5
    assert sorted(n for call in kite.quotes for n in call) == ["BFO:SENSEX26N1985000CE", "NFO:NIFTY26N1726000CE"]


def test_unknown_bse_symbol_is_still_invalid(monkeypatch, tmp_path):
    kite = BseKite()
    body = _client(monkeypatch, tmp_path, kite).get("/api/market/option-quotes?ts=SENSEX26N1999999CE").json()
    assert [i["tradingsymbol"] for i in body["invalid"]] == ["SENSEX26N1999999CE"]
    assert kite.quotes == []
