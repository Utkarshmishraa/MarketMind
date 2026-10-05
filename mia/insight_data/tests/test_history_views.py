"""SIMULATED snapshots: ATM signals, Smart OI, Strike Buildup Lab, Price vs OI, OTT/ADX formulas. No network, no Kite."""
import pytest

from insight_data import signals as sg
from insight_data import signals_api as api
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_signals import STRIKES, build_store


# ── OTT and ADX, hand-computed ───────────────────────────────────────────────────────────────────────────────
def test_ott_on_a_flat_series_is_the_percent_band():
    r = sg.ott_series([10.0] * 6, 2, 1.4)
    assert r["mavg"] == [10.0] * 6                                  # no CMO movement: the VIDYA stays at its seed
    assert r["ott"][-1] == pytest.approx(9.86 * (200 + 1.4) / 200)     # long stop 9.86, line = 9.86 x 1.007
    st = sg.ott_state([10.0] * 14, 2, 1.4, 12)
    assert st["state"] == "BULLISH" and st["above"] is True and st["distance"] == round(10 - 9.86 * 1.007, 2)
    assert sg.ott_state([10.0] * 5, 2, 1.4, 12)["state"] is None     # too few bars: no state, never a guess


def test_ott_turns_bearish_after_a_sustained_fall():
    st = sg.ott_state([100.0 - i for i in range(30)], 2, 1.4, 12)
    assert st["state"] == "BEARISH" and st["above"] is False


def test_adx_is_100_for_a_pure_trend_and_0_when_flat():
    rising = [[i, i + 2, i, i + 1] for i in range(40)]
    assert sg.adx_value(rising, 14) == 100.0
    assert sg.adx_value([[5, 6, 4, 5]] * 40, 14) == 0.0
    assert sg.adx_value(rising[:28], 14) is None                      # needs 2n + 1 bars


# ── endpoints ────────────────────────────────────────────────────────────────────────────────────────────────
def _raw(store, strike, side, first=True):
    with store.connect() as conn:
        order = "ASC" if first else "DESC"
        return conn.execute("SELECT r.ltp, r.oi FROM chain_rows r JOIN chain_snapshots s ON s.id=r.snapshot_id "
                            "WHERE s.symbol='NIFTY' AND r.strike=? AND r.side=? "
                            f"ORDER BY s.captured_at {order} LIMIT 1", (strike, side)).fetchone()


@pytest.fixture()
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from insight_data.api import create_app
    from insight_data.chain import InsightData
    from insight_data.tests.test_insight_data import FakeKite
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    c = TestClient(create_app(data=InsightData(FakeKite(), ttl=0), store=build_store(tmp_path, 150), record=False))
    c.store = SnapshotStore(tmp_path / "s.db")
    return c


def test_atm_signals_contract(client):
    body = client.get("/api/signals/atm-signals").json()
    assert body["success"] is True and body["provider"] == "KITE" and body["status"] == "PARTIAL"
    by = {e["symbol"]: e for e in body["data"]}
    assert set(by) == {"NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"}
    n = by["NIFTY"]
    assert [r["step_tag"] for r in n["strikes_matrix"]] == ["ATM-2", "ATM-1", "ATM", "ATM+1", "ATM+2"]
    tech = n["technical_indicators"]
    assert tech["ott_state"] in ("BULLISH", "BEARISH", "NEUTRAL") and isinstance(tech["adx"], float)
    assert {"total_corridor_oi_formatted", "corridor_pcr", "corridor_oi_diff_formatted",
            "corridor_oi_chg_diff_formatted"} <= set(n["atm_corridor_summary"])
    for r in n["strikes_matrix"]:
        assert {"call", "put", "signal", "oi_diff_formatted", "strike_pcr", "dist_from_spot", "writer_bias"} <= set(r)
        assert r["signal"]["action"] in ("NEUTRAL", "BUY_CE", "BUY_PE", "SELL_CE", "SELL_PE")
        assert isinstance(r["signal"]["tqs_score"], float)
        assert isinstance(r["call"]["ltp"], float) and isinstance(r["put"]["pchange"], float)
    for other in ("BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"):             # nothing recorded: empty, with the reason
        assert by[other]["strikes_matrix"] == [] and by[other]["status"] == "INSUFFICIENT_DATA" and by[other]["reason"]
    for key, role in (("best_buyer_trade", "BUYER"), ("best_seller_trade", "SELLER")):
        if n[key]:                                                    # best trades come from rows carrying that role
            assert any(r["signal"].get("role") == role and f"{r['strike']:g}" in n[key]["strike_label"] for r in n["strikes_matrix"])


def test_smart_oi_trend_is_the_aggregate_of_recorded_rows(client):
    body = client.get("/api/smart-oi/trend/NIFTY?interval=5&range_mode=ALL").json()
    assert body["status"] == "OK" and len(body["candles"]) == 30 == len(body["oi_trend"]) == len(body["pcr_trend"])
    assert body["candles"][0]["time"] == "09:15" and body["candles"][-1]["time"] == "11:40" and body["trade_date"] == "2026-10-05"
    assert body["expiries"] == ["2026-10-06"] and body["available_dates"] == ["2026-10-05"] and body["current_spot"] > 22500
    store = client.store
    ce_first, pe_first = (sum(_raw(store, k, s)[1] for k in STRIKES) for s in ("CE", "PE"))
    ce_last, pe_last = (sum(_raw(store, k, s, first=False)[1] for k in STRIKES) for s in ("CE", "PE"))
    assert body["oi_trend"][-1]["call_oi_chg"] == round((ce_last - ce_first) / 1e7, 3)
    assert body["oi_trend"][-1]["pe_minus_ce"] == round(((pe_last - pe_first) - (ce_last - ce_first)) / 1e7, 3)
    assert body["pcr_trend"][-1]["oi_pcr"] == round(pe_last / ce_last, 3)
    assert sum(c["smart_oi"] for c in body["candles"]) == (pe_last - ce_last) - (pe_first - ce_first)    # candle deltas add up
    assert all(isinstance(c["close"], float) and c["volume"] is not None for c in body["candles"])
    narrow = client.get("/api/smart-oi/trend/NIFTY?interval=15&range_mode=5").json()
    assert len(narrow["candles"]) == 10 and narrow["strike_bounds"]["label"].startswith("Strikes ")
    assert client.get("/api/smart-oi/dates/NIFTY").json()["dates"] == ["2026-10-05"]
    empty = client.get("/api/smart-oi/trend/BANKNIFTY").json()
    assert empty["status"] == "INSUFFICIENT_DATA" and empty["candles"] == [] and "BANKNIFTY" in empty["reason"]
    assert client.get("/api/smart-oi/trend/NIFTY?date=2026-09-01").json()["status"] == "INSUFFICIENT_DATA"


def test_buildup_lab_strikes_and_timeline(client):
    body = client.get("/api/buildup-lab/strikes/NIFTY?range=2&time_str=11:00").json()
    assert body["status"] == "OK" and body["time"] == "11:00" and len(body["strikes"]) == 10
    pe = next(s for s in body["strikes"] if s["strike"] == 22550.0 and s["option_type"] == "PE")
    assert pe["is_atm"] is True and pe["buildup_type"] in ("LONG_BUILDUP", "SHORT_BUILDUP", "SHORT_COVERING", "LONG_UNWINDING")
    sql = ("SELECT r.ltp, r.oi FROM chain_rows r JOIN chain_snapshots s ON s.id=r.snapshot_id "
           "WHERE s.captured_at LIKE ? AND r.strike=22550 AND r.side='PE'")
    with client.store.connect() as conn:
        f, n = conn.execute(sql, ("2026-10-05T09:15%",)).fetchone(), conn.execute(sql, ("2026-10-05T11:00%",)).fetchone()
    assert pe["price_pchange"] == round((n[0] - f[0]) / f[0] * 100, 2) and pe["oi_pchange"] == round((n[1] - f[1]) / f[1] * 100, 2)
    assert pe["oi_chg"] == n[1] - f[1] and pe["ltp"] == n[0]
    first = client.get("/api/buildup-lab/strikes/NIFTY?time_str=09:15").json()
    assert first["status"] == "INSUFFICIENT_DATA" and first["strikes"] == []          # the first snapshot is the reference
    tl = client.get("/api/buildup-lab/timeline/NIFTY?range=1").json()
    assert tl["status"] == "OK" and tl["timeline"][0]["time"] == "09:20" and all(len(t["strikes"]) == 6 for t in tl["timeline"])
    assert tl["timeline"][-1]["time"] == "11:44"                                      # the last snapshot is always included
    assert client.get("/api/buildup-lab/dates/NIFTY").json()["dates"] == ["2026-10-05"]


def test_price_vs_oi_series(client):
    body = client.get("/api/price-vs-oi/data/NIFTY?interval=5&mode=AUTO&strike=22500").json()
    assert body["status"] == "OK" and body["strike"] == 22500.0 and len(body["series"]) == 30 and body["atm_strike"] == 22550.0
    first, last = _raw(client.store, 22500.0, "CE"), _raw(client.store, 22500.0, "CE", first=False)
    s = body["series"][-1]
    assert s["ce_oi"] == last[1] and s["ce_oi_chg"] == last[1] - first[1] and s["ce_price"] == last[0]
    assert s["straddle_price"] == round(s["ce_price"] + s["pe_price"], 2) and s["pcr"] == round(s["pe_oi"] / s["ce_oi"], 3)
    assert body["latest"] == {"straddle_price": s["straddle_price"], "pcr": s["pcr"]}
    assert {"strike": 22550.0, "is_atm": True} in body["available_strikes"] and body["expiry_dates"] == ["2026-10-06"]
    default = client.get("/api/price-vs-oi/data/NIFTY").json()
    assert default["strike"] == 22550.0 and len(default["series"]) == 150
    missing = client.get("/api/price-vs-oi/data/NIFTY?strike=99999").json()
    assert missing["status"] == "INSUFFICIENT_DATA" and missing["series"] == [] and "99999" in missing["reason"]
    assert client.get("/api/price-vs-oi/dates/NIFTY").json()["dates"] == ["2026-10-05"]


def test_tracker_paths_say_not_applicable_and_never_trade(client):
    for path in ("/api/tracker/dashboard", "/api/tracker/history"):
        body = client.get(path).json()
        assert body["status"] == "NOT_APPLICABLE" and "Trade Tracker" in body["reason"]
    assert client.get("/api/tracker/dashboard").json()["data"]["is_active"] is False
    for path in ("/api/tracker/toggle", "/api/tracker/squareoff/T1"):
        r = client.post(path, json={})
        assert r.status_code == 409 and r.json()["status"] == "NOT_APPLICABLE"


def test_recorder_default_symbols_cover_all_four_indices(monkeypatch):
    import importlib

    from insight_data import snapshots
    monkeypatch.delenv("INSIGHT_SNAPSHOT_SYMBOLS", raising=False)
    try:
        assert importlib.reload(snapshots).SYMBOLS == ("NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY")
    finally:
        importlib.reload(snapshots)
