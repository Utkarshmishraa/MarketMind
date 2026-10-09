"""T-526: single-contract option quote for underlyings without a configured chain (F&O stocks). SIMULATED Kite."""
from datetime import datetime

from fastapi.testclient import TestClient

from insight_data import chain as chain_mod
from insight_data.api import create_app
from insight_data.chain import InsightData
from insight_data.options import IST
from insight_data.snapshots import SnapshotStore

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)   # Monday, in session


class StockKite:
    """SIMULATED Kite: one stock option contract (RELIANCE) and one stock future; counts quote calls."""
    last_error = None

    def __init__(self):
        self.quotes: list[list[str]] = []

    async def instruments(self, exchange="NFO"):
        return [{"name": "RELIANCE", "instrument_type": "CE", "segment": "NFO-OPT", "expiry": "2026-10-27",
                 "strike": "1400.0", "tradingsymbol": "RELIANCE26OCT1400CE", "instrument_token": "1", "lot_size": "500"},
                {"name": "RELIANCE", "instrument_type": "FUT", "segment": "NFO-FUT", "expiry": "2026-10-27",
                 "strike": "0", "tradingsymbol": "RELIANCE26OCTFUT", "instrument_token": "2", "lot_size": "500"}]

    async def quote(self, names):
        self.quotes.append(list(names))
        return {n: {"last_price": 21.5, "ohlc": {"close": 20.0, "open": 20.5}, "oi": 1_250_000, "volume": 3_400_000,
                    "timestamp": "2026-10-05 10:59:58",
                    "depth": {"buy": [{"price": 21.4, "quantity": 500}], "sell": [{"price": 21.6, "quantity": 1000}]}}
                for n in names if n == "NFO:RELIANCE26OCT1400CE"}


def test_stock_option_quote_has_chain_leg_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = StockKite()
    app = create_app(data=InsightData(kite, ttl=3.0), store=SnapshotStore(tmp_path / "s.db"), record=False)
    client = TestClient(app)
    body = client.get("/api/market/option-quote/RELIANCE26OCT1400CE").json()
    assert body["source"] == "KITE_LIVE" and body["provider"] == "KITE"
    assert body["timestamp"] == "2026-10-05T10:59:58+05:30"
    assert (body["tradingsymbol"], body["strike"], body["option_type"], body["expiry"], body["lot_size"]) == \
        ("RELIANCE26OCT1400CE", 1400.0, "CE", "2026-10-27", 500)
    leg = body["leg"]
    # the same field names orchestrator/ideas/liquidity.build_quote reads from a chain leg
    assert (leg["bidprice"], leg["askPrice"], leg["lastPrice"]) == (21.4, 21.6, 21.5)
    assert (leg["totalTradedVolume"], leg["openInterest"], leg["tradingsymbol"]) == (3_400_000, 1_250_000,
                                                                                      "RELIANCE26OCT1400CE")
    assert kite.quotes == [["NFO:RELIANCE26OCT1400CE"]]              # one instrument per Kite call
    client.get("/api/market/option-quote/RELIANCE26OCT1400CE")
    assert len(kite.quotes) == 1                                      # cached for the chain TTL


def test_unknown_or_non_option_symbol_is_400_without_a_kite_quote(monkeypatch, tmp_path):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = StockKite()
    client = TestClient(create_app(data=InsightData(kite, ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False))
    for bad in ("NOPE26OCT100CE", "RELIANCE26OCTFUT", "bad symbol!"):
        response = client.get(f"/api/market/option-quote/{bad}")
        assert response.status_code == 400, bad
    assert kite.quotes == []


def test_quote_after_hours_is_labelled_closed(monkeypatch, tmp_path):
    evening = datetime(2026, 10, 5, 18, 0, tzinfo=IST)
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: evening)}))
    client = TestClient(create_app(data=InsightData(StockKite(), ttl=0), store=SnapshotStore(tmp_path / "s.db"),
                                   record=False))
    assert client.get("/api/market/option-quote/RELIANCE26OCT1400CE").json()["source"] == "KITE_CLOSED"
