"""SIMULATED Kite payloads — tests of the Kite-built Insight data (T-143). No network."""
import asyncio
from datetime import date, datetime

import pytest

from market_data import chain as chain_mod
from market_data.chain import InsightData, market_session
from market_data.domain.chain_view import kite_time
from market_data.kite import KiteError
from market_data.options import IST, RISK_FREE_RATE, analytics, buildup, chain_iv, max_pain, option_side
from shared.contracts.option_facts import bs_price

NOW = datetime(2026, 10, 5, 11, 0, tzinfo=IST)


def test_implied_volatility_round_trips_black_scholes():
    price = bs_price(22400, 22400, 3 / 365, 0.13, RISK_FREE_RATE, "CE")
    assert chain_iv(price, 22400, 22400, 3 / 365, True) == pytest.approx(13.0, abs=0.05)
    assert chain_iv(0.01, 22400, 20000, 3 / 365, True) is None   # below intrinsic: no IV, no guess
    assert chain_iv(None, 22400, 22400, 3 / 365, True) is None


def test_option_side_never_guesses_missing_values():
    side = option_side({}, strike=22400, expiry=date(2026, 10, 6), spot=22421.95, now=NOW, call=True, index=True)
    assert all(side[k] is None for k in ("lastPrice", "change", "openInterest", "changeinOpenInterest",
                                         "bidprice", "askPrice", "impliedVolatility", "buildup"))
    q = {"last_price": 150.0, "ohlc": {"close": 120.0, "open": 125.0}, "oi": 1000, "volume": 50,
         "depth": {"buy": [{"price": 0, "quantity": 0}, {"price": 149.5, "quantity": 65}], "sell": [{"price": 150.5, "quantity": 65}]}}
    side = option_side(q, strike=22400, expiry=date(2026, 10, 6), spot=22421.95, now=NOW, call=True, index=True, prev_oi=800)
    assert (side["change"], side["pChange"], side["changeinOpenInterest"]) == (30.0, 25.0, 200)
    assert (side["bidprice"], side["askPrice"], side["buildup"]) == (149.5, 150.5, "LONG_BUILDUP")


def test_buildup_and_max_pain():
    assert [buildup(1, 1), buildup(-1, 1), buildup(1, -1), buildup(-1, -1), buildup(0, 5)] == \
        ["LONG_BUILDUP", "SHORT_BUILDUP", "SHORT_COVERING", "LONG_UNWINDING", None]
    rows = [{"strikePrice": k, "CE": {"openInterest": ce}, "PE": {"openInterest": pe}}
            for k, ce, pe in ((100, 10, 500), (110, 100, 100), (120, 500, 10))]
    assert max_pain(rows) == 110


def test_analytics_pcr_walls_and_missing_oi():
    def side(oi, ltp=10.0):
        return {"openInterest": oi, "changeinOpenInterest": None, "lastPrice": ltp, "open": None}
    rows = [{"strikePrice": k, "CE": side(ce), "PE": side(pe)} for k, ce, pe in ((22350, 100, 300), (22400, 200, 200), (22450, 400, None))]
    stats = analytics(rows, 22410, 22400.0, 50)
    assert stats["pcr"] == round(500 / 700, 3)
    assert stats["walls"]["support_strike"] == 22350 and stats["walls"]["resistance_strike"] == 22400
    assert stats["straddle"]["combined_premium"] == 20.0 and stats["straddle"]["estimated_open"] is None


def test_kite_timestamps_and_session():
    assert kite_time("2026-10-01T09:15:00+0530").isoformat() == "2026-10-01T09:15:00+05:30"
    assert kite_time("2026-10-01 15:29:59").isoformat() == "2026-10-01T15:29:59+05:30"
    assert kite_time("garbage") is None
    assert kite_time(datetime(1970, 1, 1, 5, 30, tzinfo=IST)) is None  # epoch 0 is a missing Kite timestamp
    assert market_session(datetime(2026, 10, 4, 12, 0, tzinfo=IST))["session_state"] == "WEEKEND CLOSED"
    assert market_session(datetime(2026, 10, 5, 10, 0, tzinfo=IST))["is_market_open"] is True
    assert market_session(datetime(2026, 10, 2, 10, 0, tzinfo=IST))["session_state"] == "HOLIDAY CLOSED"


class FakeKite:
    """SIMULATED Kite: two NIFTY strikes, one expiry."""
    last_error = None
    timestamp = "2026-10-05 10:59:59"

    async def instruments(self, exchange="NFO"):
        return [{"name": "NIFTY", "instrument_type": t, "segment": "NFO-OPT", "expiry": "2026-10-06", "strike": str(k),
                 "tradingsymbol": f"NIFTY26O06{k}{t}", "instrument_token": f"{k}{t}", "lot_size": "65"}
                for k in (22400, 22450) for t in ("CE", "PE")]

    async def quote(self, names):
        out = {}
        for n in names:
            if n == "NSE:NIFTY 50":
                out[n] = {"last_price": 22421.95, "timestamp": "2026-10-05 10:59:58"}
            elif n.startswith("NFO:"):
                out[n] = {"last_price": 100.0, "ohlc": {"close": 90.0, "open": 95.0}, "oi": 5000, "volume": 10,
                          "timestamp": self.timestamp, "depth": {"buy": [{"price": 99.5, "quantity": 65}],
                                                                         "sell": [{"price": 100.5, "quantity": 65}]}}
        return out

    async def historical(self, token, interval, start, end, oi=True):
        return [["2026-10-01T00:00:00+0530", 1, 1, 1, 1, 0, 4000]]


def test_chain_from_simulated_kite(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    data = InsightData(FakeKite(), ttl=0)

    async def run():
        first = await data.option_chain("NIFTY")
        await asyncio.sleep(0)            # let the previous-session OI loader run
        await data._prev_oi_tasks["2026-10-05"]
        return first, await data.option_chain("NIFTY")

    first, second = asyncio.run(run())
    assert first["expiry"] == "2026-10-06" and first["lot_size"] == 65 and first["atm_strike"] == 22400.0
    assert first["oi_change_status"].startswith("LOADING")
    atm = next(r for r in second["strikes"] if r["strikePrice"] == 22400.0)
    assert second["oi_change_status"] == "READY" and atm["CE"]["changeinOpenInterest"] == 1000
    assert atm["CE"]["bidprice"] == 99.5 and second["provider"] == "KITE"
    with pytest.raises(KiteError):
        asyncio.run(data.option_chain("NOPE"))


def test_epoch_zero_option_timestamps_leave_as_of_and_iv_unknown(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    kite = FakeKite()
    kite.timestamp = datetime(1970, 1, 1, 5, 30, tzinfo=IST)
    data = InsightData(kite, ttl=0)

    chain = asyncio.run(data.option_chain("NIFTY"))

    assert chain["timestamp"] is None
    assert all(side["impliedVolatility"] is None for row in chain["strikes"] for side in (row["CE"], row["PE"]))


def test_instrument_facts_come_from_kite_and_report_config_drift(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    data = InsightData(FakeKite(), ttl=0)
    data.symbols["NIFTY"] = {**data.symbols["NIFTY"], "lot_size": 25}        # stale config value
    facts = asyncio.run(data.instrument_facts("NIFTY"))
    assert facts["source"] == "KITE" and facts["lot_size"] == 65 and facts["strike_step"] == 50.0
    assert facts["nearest_expiry"] == "2026-10-06" and facts["expiry_weekdays"] == ["Tuesday"]
    assert facts["config_mismatch"]["lot_size"] == {"kite": 65, "config": 25}


def test_recorder_stores_one_snapshot_per_minute_only_in_session(monkeypatch, tmp_path):
    """T-164: SIMULATED Kite; Monday 11:00 IST is in session, Sunday is not."""
    from market_data import snapshots
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY",))
    store = snapshots.SnapshotStore(tmp_path / "snapshots.db")
    recorder = snapshots.Recorder(InsightData(FakeKite(), ttl=0), store)

    async def indices():
        return {"source": "KITE_LIVE", "indices": [{"symbol": "NIFTY", "last": 22421.95, "change": 1.0, "percent_change": 0.1}]}
    recorder.data.indices = indices

    assert asyncio.run(recorder.record_once(NOW)) == 1
    assert asyncio.run(recorder.record_once(NOW.replace(second=40))) == 0          # same minute: not duplicated
    assert asyncio.run(recorder.record_once(datetime(2026, 10, 4, 11, 0, tzinfo=IST))) == 0   # Sunday
    summary = store.summary("2026-10-05")
    assert summary["symbols"]["NIFTY"]["snapshots"] == 1
    line = store.timeline("NIFTY", "2026-10-05")
    assert len(line) == 1 and line[0]["time"] == "11:00" and line[0]["ce_oi"] == 10000 and line[0]["pcr"] == 1.0
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM chain_rows").fetchone()[0] == 4
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_t599_recorder_stores_two_nearest_expiries_without_mixing_history(monkeypatch, tmp_path):
    """The extra weekly chain must be queryable while default analytics remain on the front expiry."""
    from market_data import snapshots
    from market_data.history_api import _load

    class TwoExpiryKite(FakeKite):
        async def instruments(self, exchange="NFO"):
            return [
                {"name": "NIFTY", "instrument_type": side, "segment": "NFO-OPT", "expiry": expiry,
                 "strike": str(strike), "tradingsymbol": f"NIFTY{expiry}{strike}{side}",
                 "instrument_token": f"{expiry}{strike}{side}", "lot_size": "65"}
                for expiry in ("2026-10-06", "2026-10-13")
                for strike in (22400, 22450)
                for side in ("CE", "PE")
            ]

    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(snapshots, "SYMBOLS", ("NIFTY",))
    store = snapshots.SnapshotStore(tmp_path / "snapshots.db")
    recorder = snapshots.Recorder(InsightData(TwoExpiryKite(), ttl=0), store)

    async def indices():
        return {"source": "KITE_LIVE", "indices": [{"symbol": "NIFTY", "last": 22421.95}]}

    recorder.data.indices = indices
    assert asyncio.run(recorder.record_once(NOW)) == 2
    assert asyncio.run(recorder.record_once(NOW.replace(second=40))) == 0
    with store.connect() as conn:
        rows = conn.execute("SELECT symbol, expiry FROM chain_snapshots ORDER BY expiry").fetchall()
        assert rows == [("NIFTY", "2026-10-06"), ("NIFTY", "2026-10-13")]
        assert conn.execute("SELECT COUNT(*) FROM chain_rows").fetchone()[0] == 8
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    day, heads, by_id, expiry, _ = _load(store, "NIFTY", "2026-10-05")
    assert day == "2026-10-05" and expiry == "2026-10-06"
    assert len(heads) == 1 and len(by_id) == 1
    # live 23 Oct (Options OI timeline drawn as a flat block with spikes): the timeline is ONE expiry per minute, never
    # both recorded chains interleaved; the default is the front expiry, and the page's expiry can be asked for.
    line = store.timeline("NIFTY", "2026-10-05")
    assert [(p["time"], p["expiry"]) for p in line] == [("11:00", "2026-10-06")]
    assert [p["expiry"] for p in store.timeline("NIFTY", "2026-10-05", "2026-10-13")] == ["2026-10-13"]
    assert store.timeline("NIFTY", "2026-10-04") == []


def test_t599_migrates_existing_snapshot_key_without_losing_rows(tmp_path):
    import sqlite3
    from market_data.snapshots import SnapshotStore

    path = tmp_path / "existing.db"
    with sqlite3.connect(path) as conn:
        conn.executescript("""
            PRAGMA foreign_keys=ON;
            CREATE TABLE chain_snapshots (
                id INTEGER PRIMARY KEY AUTOINCREMENT, captured_at TEXT NOT NULL, quote_time TEXT,
                symbol TEXT NOT NULL, expiry TEXT NOT NULL, source TEXT NOT NULL, spot REAL, atm REAL,
                pcr REAL, pcr_atm_5 REAL, max_pain REAL, total_ce_oi INTEGER, total_pe_oi INTEGER,
                UNIQUE(symbol, captured_at));
            CREATE TABLE chain_rows (
                snapshot_id INTEGER NOT NULL REFERENCES chain_snapshots(id) ON DELETE CASCADE,
                strike REAL NOT NULL, side TEXT NOT NULL, ltp REAL, bid REAL, ask REAL, oi INTEGER,
                oi_change INTEGER, volume REAL, iv REAL, PRIMARY KEY(snapshot_id, strike, side));
            CREATE INDEX chain_snapshots_day ON chain_snapshots(symbol, captured_at);
            INSERT INTO chain_snapshots (captured_at, symbol, expiry, source) VALUES
                ('2026-10-05T11:00:00+05:30', 'NIFTY', '2026-10-06', 'KITE_LIVE');
            INSERT INTO chain_rows (snapshot_id, strike, side, ltp) VALUES (1, 22400, 'CE', 100);
        """)

    store = SnapshotStore(path)
    with store.connect() as conn:
        conn.execute("INSERT INTO chain_snapshots (captured_at, symbol, expiry, source) VALUES (?, ?, ?, ?)",
                     ("2026-10-05T11:00:00+05:30", "NIFTY", "2026-10-13", "KITE_LIVE"))
        assert conn.execute("SELECT id, expiry FROM chain_snapshots ORDER BY id").fetchall() == [
            (1, "2026-10-06"), (2, "2026-10-13")]
        assert conn.execute("SELECT ltp FROM chain_rows WHERE snapshot_id=1").fetchone()[0] == 100
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_snapshot_status_route(tmp_path):
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.snapshots import SnapshotStore
    app = create_app(data=InsightData(FakeKite(), ttl=0), store=SnapshotStore(tmp_path / "s.db"), record=False)
    body = TestClient(app).get("/api/snapshots/status?date=2026-10-05").json()
    assert body["recording"] is False and body["symbols"] == {} and body["keep_days"] == 5   # T-3028: 5 sessions


def test_t1566_option_chain_symbols_route_lists_exactly_what_the_chain_route_serves(tmp_path):
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.snapshots import SnapshotStore
    data = InsightData(FakeKite(), ttl=0)
    client = TestClient(create_app(data=data, store=SnapshotStore(tmp_path / "s.db"), record=False))
    body = client.get("/api/market/option-chain-symbols").json()
    assert body == {"symbols": sorted(data.symbols), "provider": "KITE"}
    assert "NIFTY" in body["symbols"] and "BANKNIFTY" in body["symbols"] and "RELIANCE" not in body["symbols"]
    refused = client.get("/api/market/option-chain/RELIANCE")
    assert refused.status_code == 400 and refused.json()["detail"].startswith("Unknown symbol")   # chain_symbols reads this


def test_per_strike_timestamp_carries_the_ist_offset():
    """F12 (committee 5 Oct): naive exchange stamps are labelled +05:30, empty and odd values are not invented."""
    from market_data.options import _ist_stamp
    assert _ist_stamp("2026-10-01 17:17:53") == "2026-10-01T17:17:53+05:30"
    assert _ist_stamp("2026-10-01T17:17:53+05:30") == "2026-10-01T17:17:53+05:30"
    assert _ist_stamp(None) is None and _ist_stamp("") == ""
    assert _ist_stamp("not a time") == "not a time"
