from datetime import datetime

from insight_data.snapshots import SnapshotStore


def test_t1086_previous_session_index_and_chain_rows(tmp_path):
    store = SnapshotStore(tmp_path / "snapshots.db")
    friday = datetime.fromisoformat("2026-10-16T15:30:00+05:30")
    store.save_indices(friday, {"source": "KITE", "indices": [
        {"symbol": "NIFTY", "last": 23148.8, "change": 148.8, "percent_change": 0.65},
    ]})
    side = {"lastPrice": 10, "bidprice": 9, "askPrice": 11, "openInterest": 200,
            "changeinOpenInterest": 25, "totalTradedVolume": 100, "impliedVolatility": 12}
    store.save_chain(friday, {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE",
                              "spot_price": 23148.8, "atm_strike": 23150,
                              "strikes": [{"strikePrice": 23150, "CE": side, "PE": {**side, "changeinOpenInterest": -12}}]})

    indices = store.previous_indices("2026-10-19")
    assert indices["NIFTY"] == {"date": "2026-10-16", "last": 23148.8, "change": 148.8,
                                "percent_change": 0.65, "timestamp": "2026-10-16T15:30:00+05:30"}
    chain = store.previous_chain_oi("NIFTY", "2026-10-19", "2026-10-27")
    assert chain["date"] == "2026-10-16" and chain["atm_strike"] == 23150
    assert chain["strike_comparison"] == [{"strike": 23150, "ce_oi": 200, "ce_oi_chg": 25,
                                           "pe_oi": 200, "pe_oi_chg": -12}]
    assert store.previous_chain_oi("BANKNIFTY", "2026-10-19") is None


def test_t1086_api_attaches_kite_last_session_only(tmp_path):
    from fastapi.testclient import TestClient

    from insight_data.api import create_app
    from insight_data.chain import InsightData
    from insight_data.providers import KITE

    class KiteStub:
        request_observer = None

    class Sources:
        async def indices(self):
            return {"source": KITE, "indices": [{"symbol": "NIFTY", "last": 23_148.8, "change": 0, "percent_change": 0}]}

        async def oi_analytics(self, _symbol):
            return {"provider": KITE, "expiry": "2026-10-27", "timestamp": "2026-10-19T06:30:00+05:30"}

    store = SnapshotStore(tmp_path / "snapshots.db")
    friday = datetime.fromisoformat("2026-10-16T15:30:00+05:30")
    store.save_indices(friday, {"source": "KITE", "indices": [
        {"symbol": "NIFTY", "last": 23148.8, "change": 148.8, "percent_change": 0.65},
    ]})
    side = {"lastPrice": 10, "bidprice": 9, "askPrice": 11, "openInterest": 200,
            "changeinOpenInterest": 25, "totalTradedVolume": 100, "impliedVolatility": 12}
    store.save_chain(friday, {"symbol": "NIFTY", "expiry": "2026-10-27", "source": "KITE",
                              "spot_price": 23148.8, "atm_strike": 23150,
                              "strikes": [{"strikePrice": 23150, "CE": side, "PE": side}]})
    app = create_app(data=InsightData(KiteStub()), store=store, record=False, sources=Sources())
    client = TestClient(app)

    indices = client.get("/api/market/indices").json()
    assert indices["indices"][0]["last_session"] == {"date": "2026-10-16", "last": 23148.8,
        "change": 148.8, "percent_change": 0.65, "timestamp": "2026-10-16T15:30:00+05:30"}
    oi = client.get("/api/oi/analytics/NIFTY").json()
    assert oi["last_session"]["date"] == "2026-10-16"
    assert oi["last_session"]["strike_comparison"][0]["ce_oi_chg"] == 25
