"""SIMULATED snapshots: the computed Insight analytics (confluence, trade guide, smart money). No network, no Kite.

Formula tests use hand-computed numbers; contract tests use fixture snapshots and cover the edge cases the live
service meets: too few snapshots, closed market, missing expiry, zero OI, unknown symbol.
"""
import math
from datetime import datetime, timedelta

import pytest

from market_data import signals as sg
from market_data import signals_api as api
from market_data.options import IST, RISK_FREE_RATE
from shared.contracts.option_facts import bs_price
from market_data.snapshots import SnapshotStore

CFG = sg.load_config()
DAY = datetime(2026, 10, 5, 9, 15, tzinfo=IST)
STRIKES = [22300.0 + 50 * i for i in range(11)]          # 22300 .. 22800, ATM 22550


# ── formulas, hand-computed ──────────────────────────────────────────────────────────────────────────────────
def test_bars_are_built_per_bucket_from_minute_samples():
    pts = [(DAY + timedelta(minutes=i), v) for i, v in enumerate([1, 3, 2, 5, 4, 10, 9, 8, 7, 6])]
    assert sg.make_bars(pts, 5) == [[1, 5, 1, 4], [10, 10, 6, 6]]
    assert sg.make_bars([(DAY, None)], 5) == []


def test_atr_is_the_sma_of_true_range():
    bars = [[10, 12, 9, 11], [11, 13, 10, 12], [12, 12, 8, 9]]      # TR 3, 3 (|13-11|=2 < 3), 4 (|8-12|)
    assert sg.atr_series(bars, 2) == [None, 3.0, 3.5]


def test_trend_strength_is_tanh_of_atr_normalised_distance():
    bars = [[1, 2, 0, 1], [2, 3, 1, 2], [3, 4, 2, 3]]               # EMA2 = 2.5, ATR2 = 2, dist 0.5
    assert sg.trend_strength(bars, 2, 2)["strength"] == round(math.tanh(0.25), 3)
    assert sg.trend_strength(bars, 5, 2)["strength"] is None and sg.trend_strength(bars, 5, 2)["needed"] == 5


def test_alphatrend_follows_the_published_definition():
    up = [[10, 11, 9, 10], [10, 12, 10, 12], [12, 13, 11, 13], [13, 14, 12, 14], [14, 15, 13, 13]]
    # period 2: ATR 2 on every bar, RSI >= 50 from bar 2, so the line is low - ATR and ratchets up: 9, 10, 11
    assert sg.alphatrend_line(up, 2, 1.0) == [None, None, 9, 10, 11]
    res = sg.alphatrend(up, 2, 1.0)
    assert (res["state"], res["value"], res["position"]) == ("BULLISH", 11, "ABOVE")
    down = [[14, 15, 13, 14], [14, 14, 12, 12], [12, 13, 11, 11], [11, 12, 10, 10], [10, 11, 9, 9]]
    assert sg.alphatrend_line(down, 2, 1.0) == [None, None, 15, 14, 13]      # RSI < 50: high + ATR ratchets down
    assert sg.alphatrend(down, 2, 1.0)["state"] == "BEARISH" and sg.alphatrend(down, 2, 1.0)["position"] == "BELOW"
    short = sg.alphatrend(up[:4], 2, 1.0)
    assert short["state"] is None and short["needed"] == 5            # period + 3 bars, never guessed


def test_max_pain_walls_pcr_and_flows():
    rows = {k: {"CE": {"oi": ce}, "PE": {"oi": pe}} for k, ce, pe in ((100, 10, 500), (110, 100, 100), (120, 500, 10))}
    assert sg.max_pain_strike(rows) == 110
    assert sg.max_pain_strike({100: {"CE": {"oi": None}, "PE": {"oi": 5}}}) is None
    w = sg.walls(rows)
    assert (w["support_strike"], w["resistance_strike"], w["wall_range_pts"]) == (100, 120, 20)
    assert sg.walls({100: {"CE": {"oi": 0}, "PE": {"oi": 0}}})["support_strike"] is None       # zero OI is no wall
    assert sg._ratio(300, 400) == 0.75 and sg._ratio(300, 0) is None and sg._ratio(None, 4) is None


def test_side_change_classifies_buildup_by_price_and_oi():
    first, last = {"ltp": 100.0, "oi": 1000}, {"ltp": 110.0, "oi": 1500, "volume": 5, "iv": 12.0}
    c = sg.side_change(first, last)
    assert (c["price_chg"], c["price_pct"], c["oi_chg"], c["buildup"]) == (10.0, 10.0, 500, "LONG_BUILDUP")
    assert sg.side_change(first, {"ltp": 90.0, "oi": 1500})["buildup"] == "SHORT_BUILDUP"
    assert sg.side_change(first, {"ltp": 90.0, "oi": 500})["buildup"] == "LONG_UNWINDING"
    assert sg.side_change(first, {"ltp": 110.0, "oi": 500})["buildup"] == "SHORT_COVERING"
    assert sg.side_change(first, {"ltp": 110.0, "oi": 1000})["buildup"] is None        # no OI change: no class
    none = sg.side_change(None, last)
    assert none["oi_chg"] is None and none["price_chg"] is None and none["buildup"] is None


def test_balance_votes_and_formatting():
    assert sg.balance(30, 10) == 0.5 and sg.balance(10, 30) == -0.5
    assert sg.balance(None, 1) is None and sg.balance(0, 0) is None
    assert [sg.vote_band(x, 0.2, -0.2) for x in (0.2, 0.19, -0.2, None)] == [1, 0, -1, None]
    assert sg.fmt_qty(1250000) == "12.50L" and sg.fmt_qty(-45000, True) == "-45.00K" and sg.fmt_qty(None) == "n/a"
    assert sg.fmt_qty(12) == "12" and sg.fmt_qty(25_000_000, True) == "+2.50Cr"


def test_combine_is_a_transparent_weighted_mean_of_group_scores():
    comps = [sg._comp("pcr_oi", "positioning", "a", 1.3, 1, ""), sg._comp("pcr_volume", "positioning", "b", 0.7, -1, ""),
             sg._comp("underlying_alphatrend", "price_action", "c", "BULLISH", 1, ""),
             sg._comp("wall_position", "wall_proximity", "d", None, None, "", reason="no walls")]
    out = sg.combine(comps, CFG)
    assert out["groups"] == {"positioning": 50.0, "price_action": 100.0, "wall_proximity": None}
    assert out["score"] == round((35 * 50 + 30 * 100) / 65, 1)         # 73.1: the missing group drops out
    assert comps[0]["weight_pct"] == round(35 / 65 * 0.5 * 100, 1) and comps[2]["weight_pct"] == round(30 / 65 * 100, 1)
    assert comps[3]["weight_pct"] is None and comps[3]["status"] == "INSUFFICIENT_DATA"
    assert sg.combine([], CFG)["score"] is None


def test_bias_bands_probability_delta_and_theta():
    b = CFG["bias_bands"]
    assert [sg.bias_label(x, b)[0] for x in (70, 60, 50, 40, 30, None)] == \
        ["STRONG BULLISH", "BULLISH", "NEUTRAL", "BEARISH", "STRONG BEARISH", "INSUFFICIENT_DATA"]
    assert sg.pop_between(100, 50, 200, 1.0, 0.1) == pytest.approx(1.0, abs=1e-6)
    assert sg.pop_between(100, 120, 110, 20, 0.1) is None and sg.pop_between(100, 90, 110, None, 0.1) is None
    assert sg.delta_of(100, 100, 0.25, 20, True, rate=0.0) == pytest.approx(0.5199, abs=1e-4)   # N(d1), d1 = 0.05
    assert sg.theta_per_day(100, 100, 5 / 365, 20, True) == pytest.approx(
        bs_price(100, 100, 5 / 365, 0.2, RISK_FREE_RATE, "CE") - bs_price(100, 100, 4 / 365, 0.2, RISK_FREE_RATE, "CE"))
    assert sg.theta_per_day(100, 100, 5 / 365, None, True) is None


# ── fixtures ─────────────────────────────────────────────────────────────────────────────────────────────────
def build_store(tmp_path, n, expiry="2026-10-06", symbol="NIFTY", zero_atm_ce_oi=False, expiry_for_rows=None, name="s.db"):
    """n minute snapshots from 09:15: spot drifts up, puts are written (OI up, price down), calls are covered."""
    store = SnapshotStore(tmp_path / name)
    with store.connect() as conn:
        for i in range(n):
            at = (DAY + timedelta(minutes=i)).isoformat()
            spot = 22540.0 + 0.1 * i + (2.0 if i % 2 else 0.0)
            years = (1.0 - i / 1500.0) / 365.0
            cur = conn.execute(
                "INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, pcr_atm_5, max_pain,"
                " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, at, symbol, expiry_for_rows if expiry_for_rows is not None else expiry, "KITE_LIVE", spot, 22550.0, 1.0, 1.0, 22550.0, 1, 1))
            for k in STRIKES:
                for side in ("CE", "PE"):
                    ltp = bs_price(spot, k, years, 0.18, RISK_FREE_RATE, side)
                    drift = (1 - 0.0008 * i) if side == "PE" else (1 + 0.0008 * i)
                    base = 400000 - 4000 * abs(k - 22550) / 50 * 10
                    walls_boost = 3.0 if (side == "PE" and k == 22400) or (side == "CE" and k == 22700) else 1.0
                    oi = int(max(base, 50000) * walls_boost * (1 + (0.004 * i if side == "PE" else -0.002 * i)))
                    if zero_atm_ce_oi and side == "CE" and k == 22550:
                        oi = 0
                    conn.execute("INSERT INTO chain_rows (snapshot_id,strike,side,ltp,bid,ask,oi,oi_change,volume,iv) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (cur.lastrowid, k, side, round(ltp * drift, 2), round(ltp * drift - 0.2, 2), round(ltp * drift + 0.2, 2),
                                  oi, 0, 1000.0 + 10 * i, 18.0))
    return store


LATE = datetime(2026, 10, 5, 23, 0, tzinfo=IST)


def model(store, **kw):
    return sg.compute(store, "NIFTY", CFG, now=kw.pop("now", LATE), lot_size=65, lot_source="test", **kw)


# ── contract: exactly what the original UI components read ───────────────────────────────────────────────────
ROW_KEYS = {"strike", "step_tag", "distance_pts", "moneyness_ce", "moneyness_pe", "ce", "pe", "oi_diff", "oi_diff_formatted",
            "pcr", "indicators", "confluence"}
SIDE_KEYS = {"oi_formatted", "oi_chg", "oi_chg_formatted", "ltp", "pchange", "volume_formatted", "iv", "buildup", "bias",
             "interpretation"}
SUMMARY_KEYS = {"confluence_score", "overall_bias", "overall_bias_class", "indicator_1", "indicator_2", "indicator_3", "indicator_4",
                "strong_support", "strong_resistance", "corridor_pcr", "corridor_oi_chg_diff_formatted", "ce_positioning",
                "pe_positioning"}
LABELS = {"provider", "source", "computed", "status", "snapshot_first", "snapshot_last", "snapshots_used", "timestamp"}


def test_confluence_contract_with_a_full_session(tmp_path):
    store = build_store(tmp_path, 150)
    m = model(store)
    assert m["status"] == "OK" and m["snapshots_used"] == 150 and m["source"] == "KITE_CLOSED"
    p = api.confluence_payload(m, CFG, 2)
    assert p["success"] is True and p["range"] == 2 and p["provider"] == "KITE" and p["computed"] is True
    assert LABELS <= set(p) and p["source"] == "KITE_CLOSED" and "last recorded session" in p["note"]
    assert p["snapshot_first"].startswith("2026-10-05T09:15") and p["snapshot_last"].startswith("2026-10-05T11:44")
    assert SUMMARY_KEYS <= set(p["summary"]) and p["summary"]["strong_support"] == 22400.0
    assert p["summary"]["strong_resistance"] == 22700.0
    assert [r["step_tag"] for r in p["strikes"]] == ["ATM-2", "ATM-1", "ATM", "ATM+1", "ATM+2"]
    for r in p["strikes"]:
        assert ROW_KEYS <= set(r) and SIDE_KEYS <= set(r["ce"]) and SIDE_KEYS <= set(r["pe"])
        for side in (r["ce"], r["pe"]):                       # numbers the UI calls .toFixed() on are real numbers
            assert isinstance(side["ltp"], float) and isinstance(side["pchange"], float)
        assert isinstance(r["pcr"], float) and 0 <= r["confluence"]["score"] <= 100
        assert r["confluence"]["final_bias"] in ("STRONG BULLISH", "BULLISH", "NEUTRAL", "BEARISH", "STRONG BEARISH")
        assert isinstance(r["indicators"]["ind2"]["strength"], float) and set(r["indicators"]) == {"ind1", "ind2", "ind3", "ind4"}
        assert all(c["status"] == "OK" for c in r["confluence"]["components"])
    assert m["agreement_index"] == round(abs(m["score"] - 50) * 2, 1) and "certainty_pct" not in m and m["direction"] in ("BULLISH", "BEARISH", "NEUTRAL")
    # every component lists value, vote and weight; effective weights add up to 100
    assert abs(sum(c["weight_pct"] for c in m["components"] if c["weight_pct"] is not None) - 100) < 0.6   # T-372: buildup_flow is display-only
    assert p["weights"]["groups"]["positioning"] == 35 and p["uncalibrated"] is True
    assert api.confluence_payload(m, CFG, 1)["strikes"][0]["step_tag"] == "ATM-1"


def test_decision_and_smart_money_contract(tmp_path):
    m = model(build_store(tmp_path, 150))
    d = api.decision_payload(m, CFG)
    for key in ("confluence_score", "direction", "operational_state", "active_regime", "market_certainty_pct", "regime_title",
                "regime_description", "lot_size", "top_recommendation", "seller_strategy", "buyer_strategy", "factors", "timestamp"):
        assert key in d
    assert set(d["factors"]) == {"positioning_score", "price_action_score", "wall_proximity_score", "straddle_decay_score"}
    assert d["operational_state"] == "MARKET_CLOSED" and d["provider"] == "KITE" and d["computed"] is True
    # T-898 (audit M25b): the iron condor and the buyer card (advice verbs, targets, stops, model POP) were removed; the
    # keys stay empty for the read-only reference frontend. Was: the condor's legs, credit, risk and POP were asserted here.
    assert d["seller_strategy"] == {} and d["buyer_strategy"] == {}
    assert d["seller_strategy_status"] == d["buyer_strategy_status"] == api.STRATEGY_REMOVED
    sm = api.smart_money_payload(m, CFG)
    assert {"conviction_score", "net_flow_cr", "pe_flow_cr", "ce_flow_cr", "bias", "label", "timestamp"} <= set(sm)
    assert sm["bias"] in ("BULLISH", "BEARISH", "NEUTRAL") and 0 <= sm["conviction_score"] <= 100
    assert sm["net_flow_cr"] == round(sm["bullish_flow_cr"] - sm["bearish_flow_cr"], 1) or abs(
        sm["net_flow_cr"] - (sm["bullish_flow_cr"] - sm["bearish_flow_cr"])) < 0.02
    assert m["flows"]["classified"] > 0 and sm["status"] == "OK"


# ── edge cases ───────────────────────────────────────────────────────────────────────────────────────────────
def test_too_few_snapshots_is_insufficient_not_invented(tmp_path):
    m = model(build_store(tmp_path, 1))
    assert m["has_history"] is False and m["snapshots_used"] == 1
    sm = api.smart_money_payload(m, CFG)
    assert sm["status"] == "INSUFFICIENT_DATA" and sm["conviction_score"] is None and sm["net_flow_cr"] is None
    assert sm["bias"] == "INSUFFICIENT_DATA" and "INSUFFICIENT DATA" in sm["label"] and sm["provider"] == "KITE"
    c = api.confluence_payload(m, CFG, 2)
    assert c["success"] is True and c["strikes"] == [] and len(c["excluded_strikes"]) == 5
    assert c["summary"]["ce_positioning"].startswith("INSUFFICIENT_DATA") and c["summary"]["indicator_1"]["state"] == "INSUFFICIENT_DATA"
    assert "strength" not in c["summary"]["indicator_2"]               # the UI would print a missing number as 0.00
    d = api.decision_payload(m, CFG)
    assert d["seller_strategy_status"] == api.STRATEGY_REMOVED and d["status"] in ("PARTIAL", "INSUFFICIENT_DATA")
    unavailable = {c["id"]: c for c in d["components"] if c["status"] == "INSUFFICIENT_DATA"}
    assert {"writer_pressure", "buildup_flow", "underlying_alphatrend", "underlying_trenddir", "option_trend"} <= set(unavailable)
    assert "snapshots" in unavailable["writer_pressure"]["reason"] and all(c["vote"] is None for c in unavailable.values())


def test_partial_history_reports_which_component_is_missing(tmp_path):
    m = model(build_store(tmp_path, 100))                              # 20 five-minute bars: AlphaTrend yes, TrendDir (21) no
    assert m["status"] == "PARTIAL"
    by = {c["id"]: c for c in m["components"]}
    assert by["underlying_alphatrend"]["vote"] is not None and by["underlying_trenddir"]["vote"] is None
    assert "needs 21" in by["underlying_trenddir"]["reason"] and "underlying_trenddir" in m["reason"]
    p = api.confluence_payload(m, CFG, 2)
    assert p["strikes"] and "strength" not in p["strikes"][0]["indicators"]["ind2"]
    assert p["strikes"][0]["indicators"]["ind2"]["state"] == "INSUFFICIENT_DATA"


def test_open_market_fresh_snapshot_is_live_and_old_one_is_stale_not_closed(tmp_path):
    """T-1767 G3 item 3: in session an old snapshot is KITE_STALE (old code: KITE_CLOSED "Kite is closed" while the
    market was open); CLOSED only in a quiet spell (shared.session.quiet_since). Mon 5 Oct 2026 is a session day."""
    store = build_store(tmp_path, 150)
    last = DAY + timedelta(minutes=149)
    assert model(store, now=last + timedelta(seconds=30))["source"] == "KITE_LIVE"
    stale = model(store, now=last + timedelta(minutes=10))
    assert stale["source"] == "KITE_STALE" and stale["data_age_seconds"] == 600 and "Not live" in stale["note"]
    assert api.decision_payload(stale, CFG)["operational_state"] == "STALE"
    closed = model(store, now=datetime(2026, 10, 5, 15, 41, tzinfo=IST))      # after the F&O close: quiet
    assert closed["source"] == "KITE_CLOSED" and "Kite is closed" in closed["note"]
    assert api.decision_payload(closed, CFG)["operational_state"] == "MARKET_CLOSED"


def test_missing_expiry_and_missing_symbol(tmp_path):
    m = model(build_store(tmp_path, 10, expiry_for_rows=""))
    assert m["status"] == "INSUFFICIENT_DATA" and "expiry" in m["reason"]
    for payload in (api.confluence_payload(m, CFG, 2), api.decision_payload(m, CFG), api.smart_money_payload(m, CFG)):
        assert payload["provider"] == "KITE" and payload["computed"] is True and payload["source"] == "KITE_CLOSED"
        assert payload["status"] == "INSUFFICIENT_DATA"
    other = sg.compute(build_store(tmp_path, 5, name="o.db"), "FINNIFTY", CFG, now=LATE)
    assert other["status"] == "INSUFFICIENT_DATA" and "FINNIFTY" in other["reason"]


def test_newest_snapshot_without_option_rows_is_insufficient_not_an_error(tmp_path):
    """T-1668: meta carries the symbol too; passing both raised 'multiple values for argument symbol' (HTTP 500)."""
    store = build_store(tmp_path, 5)
    with store.connect() as conn:
        at = (DAY + timedelta(minutes=10)).isoformat()
        conn.execute(
            "INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, pcr_atm_5, max_pain,"
            " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (at, at, "NIFTY", "2026-10-06", "KITE_LIVE", 22545.0, 22550.0, 1.0, 1.0, 22550.0, 1, 1))
    m = model(store)
    assert m["status"] == "INSUFFICIENT_DATA" and "option rows" in m["reason"] and m["symbol"] == "NIFTY"


def test_zero_oi_strike_is_excluded_not_zero_filled(tmp_path):
    m = model(build_store(tmp_path, 150, zero_atm_ce_oi=True))
    p = api.confluence_payload(m, CFG, 2)
    assert [r["strike"] for r in p["strikes"]] == [22450.0, 22500.0, 22600.0, 22650.0]
    assert p["excluded_strikes"][0]["strike"] == 22550.0 and "call OI > 0" in p["excluded_strikes"][0]["reason"]
    assert all(isinstance(r["pcr"], float) for r in p["strikes"])


def test_walls_ignore_a_strike_with_no_open_interest(tmp_path):
    m = model(build_store(tmp_path, 20))
    assert m["walls"]["support_strike"] == 22400.0 and m["max_pain"] in STRIKES


# ── HTTP: the three views no longer answer 501 ───────────────────────────────────────────────────────────────
def test_routes_answer_200_with_computed_json(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from market_data.api import create_app
    from market_data.chain import InsightData
    from market_data.tests.test_insight_data import FakeKite
    monkeypatch.setattr(api, "market_session", lambda now=None: {"is_market_open": False})
    # fixed clock (T-1767): the label reads shared.session.quiet_since of the read time; here a quiet spell
    monkeypatch.setattr(sg.shared.session, "quiet_since", lambda now, schedule=None: LATE - timedelta(hours=7))
    app = create_app(data=InsightData(FakeKite(), ttl=0), store=build_store(tmp_path, 150), record=False)
    client = TestClient(app)
    for path in ("/api/confluence/NIFTY?range=2", "/api/signals/decision/NIFTY", "/api/signals/smart-money/NIFTY"):
        r = client.get(path)
        assert r.status_code == 200, path
        body = r.json()
        assert body["provider"] == "KITE" and body["computed"] is True and body["source"] == "KITE_CLOSED"
        assert body["snapshot_last"].startswith("2026-10-05T11:44") and body["status"] in ("OK", "PARTIAL")
    empty = client.get("/api/confluence/BANKNIFTY?range=2").json()      # nothing recorded for it: still success=true so the UI
    assert empty["status"] == "INSUFFICIENT_DATA" and empty["success"] is True and empty["strikes"] == []   # prints the reason
    assert empty["spot_price"] is None and empty["strike_step"] == 100 and "BANKNIFTY" in empty["summary"]["ce_positioning"]
    assert client.get("/api/confluence/NOPE").status_code == 400
    assert client.get("/api/confluence/NIFTY?range=99").status_code == 422
    assert client.get("/api/signals/atm-signals").status_code == 200

def test_option_bar_history_reads_only_prices_without_changing_model(tmp_path, monkeypatch):
    optimized_store = build_store(tmp_path, 20, name="prices.db")
    full_store = build_store(tmp_path, 20, name="full.db")
    read = SnapshotStore.chain_rows
    modes = []

    def observed(self, *args, **kwargs):
        if kwargs.get("days"):
            modes.append(kwargs.get("prices_only", False))
        if self is full_store:
            kwargs.pop("prices_only", None)
        return read(self, *args, **kwargs)

    monkeypatch.setattr(SnapshotStore, "chain_rows", observed)
    cfg = sg.load_config()
    assert sg.compute(optimized_store, "NIFTY", cfg, now=LATE) == sg.compute(full_store, "NIFTY", cfg, now=LATE)
    assert modes == [True, True]
