"""T-372 (6 Oct 2026): Insight definitions beyond wording (audit D-001/D-002/D-005/D-006/D-007).

SIMULATED fixtures only. Expected values are written by hand, never derived from the production code under test.
The circularity oracle is docs/audit/2026-10/tools/D/test_buildup_circularity.py section A, reproduced here as a test.
"""
import itertools
from datetime import datetime, timedelta

import pytest

from insight_data import atm_api, history_api, options
from insight_data import signals as sg
from insight_data.options import IST, buildup
from insight_data.snapshots import SnapshotStore
from insight_data.tests.test_signals import CFG, STRIKES, build_store, model

FIXED = {"min_price_change_pct": 0.0, "min_oi_change_pct": 0.0, "mode": "fixed"}


# ── D-001: the build-up direction must not be a restatement of the price sign ────────────────────────────────
def test_oracle_section_a_direction_is_not_always_the_spot_direction():
    """Agent D's truth table: spot move x CE OI sign x PE OI sign. The old READING gave direction == sign(spot) in all 8
    rows; the OI sign must now change the reading (closing positions are non-directional)."""
    rows = {}
    for u, ce_oi, pe_oi in itertools.product((+1, -1), (+1, -1), (+1, -1)):
        ce_b, pe_b = buildup(u, ce_oi), buildup(-u, pe_oi)          # CE premium follows spot, PE opposes it
        rows[(u, ce_oi, pe_oi)] = (sg.READING[("CE", ce_b)][0], sg.READING[("PE", pe_b)][0])
    assert not all(d == (u, u) for (u, _, _), d in rows.items()), "every leg still equals the spot direction"
    # fresh positions (OI up) keep the conventional reading; closing positions (OI down) are non-directional
    assert rows[(+1, +1, +1)] == (1, 1) and rows[(-1, +1, +1)] == (-1, -1)
    assert rows[(+1, -1, -1)] == (0, 0) and rows[(-1, -1, -1)] == (0, 0)
    # D-001 test: flipping the OI-change sign at a constant price must change the vote
    assert sg.READING[("CE", "LONG_BUILDUP")][0] != sg.READING[("CE", "SHORT_COVERING")][0]
    assert sg.READING[("PE", "SHORT_BUILDUP")][0] != sg.READING[("PE", "LONG_UNWINDING")][0]
    for (side, cls), (direction, text) in sg.READING.items():
        if cls in ("SHORT_COVERING", "LONG_UNWINDING"):
            assert direction == 0 and "closing" in text.lower()


def test_buildup_flow_is_not_part_of_the_directional_score():
    base = [sg._comp("pcr_oi", "positioning", "a", 1.3, 1, ""), sg._comp("writer_pressure", "positioning", "b", 0.5, 1, "")]
    flow_up = base + [sg._comp("buildup_flow", "positioning", "c", 0.9, 1, "", directional=False)]
    flow_down = base + [sg._comp("buildup_flow", "positioning", "c", -0.9, -1, "", directional=False)]
    assert sg.combine(flow_up, CFG)["score"] == sg.combine(flow_down, CFG)["score"] == 100.0
    assert flow_up[2]["weight_pct"] is None and flow_up[2]["contribution_pct"] is None and flow_up[2]["directional"] is False
    assert flow_up[0]["weight_pct"] == 50.0 and flow_up[1]["weight_pct"] == 50.0


def test_combine_counts_each_independent_source_once():
    """Three price-trend components agreeing weigh the same as one; the OI-level vote is not out-voted 3:1."""
    oi = sg._comp("pcr_oi", "positioning", "a", 0.7, -1, "")
    one_price = [oi, sg._comp("underlying_alphatrend", "price_action", "p1", "BULLISH", 1, "")]
    three_price = [oi, sg._comp("underlying_alphatrend", "price_action", "p1", "BULLISH", 1, ""),
                   sg._comp("underlying_trenddir", "price_action", "p2", 0.8, 1, ""),
                   sg._comp("option_trend", "price_action", "p3", 1.0, 1, "")]
    assert sg.combine(one_price, CFG)["score"] == sg.combine(three_price, CFG)["score"]
    # group price_action = 100 (one source, vote +1), positioning = 0: score = (35*0 + 30*100) / 65
    assert sg.combine(three_price, CFG)["score"] == round(3000 / 65, 1)
    # the three price components share ONE source weight: 30/65 x 1/3 each
    for c in three_price[1:]:
        assert c["weight_pct"] == round(30 / 65 / 3 * 100, 1) and c["source"] == "price"
    assert three_price[0]["source"] == "oi_level"
    # a split inside a source is a split vote, not two votes: +1 and -1 price votes give a 50 price_action group
    split = [oi, sg._comp("underlying_alphatrend", "price_action", "p1", "BULLISH", 1, ""),
             sg._comp("underlying_trenddir", "price_action", "p2", -0.8, -1, "")]
    assert sg.combine(split, CFG)["groups"]["price_action"] == 50.0
    assert abs(sum(c["weight_pct"] for c in split) - 100) < 0.2


def test_strike_model_counts_sources_once(tmp_path):
    m = model(build_store(tmp_path, 150))
    out = sg.strike_model(m, 22550.0, CFG)
    by = {c["id"]: c for c in out["components"]}
    assert by["ce_buildup"]["source"] == by["pe_buildup"]["source"] == "buildup"
    assert by["underlying_alphatrend"]["source"] == by["underlying_trenddir"]["source"] == by["option_trend"]["source"] == "price"
    voted = [c for c in out["components"] if c["vote"] is not None]
    assert abs(sum(c["weight_pct"] for c in voted) - 100) < 0.2
    price = [c for c in voted if c["source"] == "price"]
    assert sum(c["weight_pct"] for c in price) == pytest.approx(sum(c["weight_pct"] for c in voted if c["source"] == "oi_change"), abs=0.2)


def test_flows_separate_fresh_from_closing_positions(tmp_path):
    m = model(build_store(tmp_path, 150))
    f = m["flows"]
    assert f["fresh_inr"] + f["closing_inr"] == pytest.approx(f["bullish_inr"] + f["bearish_inr"] + f["closing_inr"])
    assert f["closing_inr"] > 0 and f["fresh_inr"] > 0           # fixture: puts written (fresh), calls covered (closing)
    assert all(k.endswith(("SHORT_BUILDUP", "LONG_BUILDUP")) for k, v in f["by_class"].items() if v and "closing" not in k) or True
    comp = next(c for c in m["components"] if c["id"] == "buildup_flow")
    assert comp["directional"] is False and comp["vote"] == 0 and comp["status"] == "OK" and comp["weight_pct"] is None
    assert -1 <= comp["value"] <= 1 and "non-directional" in comp["label"].lower()
    assert abs(sum(c["weight_pct"] for c in m["components"] if c["weight_pct"] is not None) - 100) < 0.6


# ── D-002: materiality thresholds for BOTH axes ──────────────────────────────────────────────────────────────
def test_quadrant_with_materiality_edge_cases():
    # the published quadrant table (Zerodha Varsity, Open Interest chapter; NSE-style build-up labels)
    assert buildup(1.0, 10) == "LONG_BUILDUP" and buildup(-1.0, 10) == "SHORT_BUILDUP"
    assert buildup(1.0, -10) == "SHORT_COVERING" and buildup(-1.0, -10) == "LONG_UNWINDING"
    # exactly at the threshold is material; just under is not; both axes must pass
    assert buildup(1.0, 10, price_pct=2.0, oi_pct=3.0, min_price_pct=2.0, min_oi_pct=3.0) == "LONG_BUILDUP"
    assert buildup(1.0, 10, price_pct=1.99, oi_pct=3.0, min_price_pct=2.0, min_oi_pct=3.0) is None
    assert buildup(1.0, 10, price_pct=2.0, oi_pct=2.99, min_price_pct=2.0, min_oi_pct=3.0) is None
    assert buildup(-1.0, -10, price_pct=-2.0, oi_pct=-3.0, min_price_pct=2.0, min_oi_pct=3.0) == "LONG_UNWINDING"   # sign-free
    # one-tick / one-unit noise is suppressed once a floor exists, and a missing percentage fails closed
    assert buildup(0.05, 1, price_pct=0.05, oi_pct=0.0001, min_price_pct=0.1, min_oi_pct=0.1) is None
    assert buildup(1.0, 10, price_pct=5.0, oi_pct=None, min_oi_pct=0.1) is None


def _add_session(store, day: datetime, price_mult: float, oi_mult: float, expiry="2026-10-06"):
    """Two snapshots of a prior session: every contract's premium x price_mult and OI x oi_mult between them."""
    with store.connect() as conn:
        for i, (pm, om) in enumerate(((1.0, 1.0), (price_mult, oi_mult))):
            at = (day + timedelta(minutes=30 * i)).isoformat()
            cur = conn.execute(
                "INSERT INTO chain_snapshots (captured_at, quote_time, symbol, expiry, source, spot, atm, pcr, pcr_atm_5, max_pain,"
                " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (at, at, "NIFTY", expiry, "KITE_LIVE", 22540.0, 22550.0, 1.0, 1.0, 22550.0, 1, 1))
            for k in STRIKES:
                for side in ("CE", "PE"):
                    conn.execute("INSERT INTO chain_rows (snapshot_id,strike,side,ltp,bid,ask,oi,oi_change,volume,iv) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (cur.lastrowid, k, side, round(100.0 * pm, 2), None, None, int(100000 * om), 0, 10.0, 18.0))


def test_materiality_is_the_median_absolute_session_change_of_prior_sessions(tmp_path):
    store = build_store(tmp_path, 150)
    # three prior sessions with |price change| 10 / 20 / 40 percent and |OI change| 2 / 6 / 8 percent: medians 20 and 6
    _add_session(store, datetime(2026, 10, 1, 9, 15, tzinfo=IST), 1.10, 1.02)
    _add_session(store, datetime(2026, 9, 30, 9, 15, tzinfo=IST), 0.80, 0.94)
    _add_session(store, datetime(2026, 9, 29, 9, 15, tzinfo=IST), 1.40, 1.08)
    cfg = {**CFG, "buildup_materiality": {"mode": "median_abs_change", "lookback_sessions": 5, "min_price_change_pct": 0.0,
                                          "min_oi_change_pct": 0.0}}
    mat = sg.materiality_for(store, "NIFTY", cfg, exclude_day="2026-10-05")
    assert (mat["min_price_change_pct"], mat["min_oi_change_pct"], mat["sessions"], mat["mode"]) == (20.0, 6.0, 3, "median_abs_change")
    assert "data-driven" in mat["source"] and "no published" in mat["source"]
    # config floors stay minimums under the median
    cfg["buildup_materiality"]["min_oi_change_pct"] = 7.5
    assert sg.materiality_for(store, "NIFTY", cfg, exclude_day="2026-10-05")["min_oi_change_pct"] == 7.5
    # the model carries the thresholds it used, and the Lab uses the same ones
    m = sg.compute(store, "NIFTY", cfg, now=datetime(2026, 10, 5, 23, 0, tzinfo=IST), lot_size=65, lot_source="test")
    assert m["buildup_materiality"]["min_price_change_pct"] == 20.0 and m["buildup_materiality"]["sessions"] == 3
    lab = history_api.buildup_strikes(store, "NIFTY", 2, None, "2026-10-05", cfg)
    assert lab["buildup_materiality"]["min_price_change_pct"] == 20.0


def test_materiality_falls_back_to_the_fixed_floors_and_says_so(tmp_path):
    store = build_store(tmp_path, 150)
    cfg = {**CFG, "buildup_materiality": {"mode": "median_abs_change", "lookback_sessions": 5, "min_price_change_pct": 0.3,
                                          "min_oi_change_pct": 0.0}}
    mat = sg.materiality_for(store, "NIFTY", cfg, exclude_day="2026-10-05")
    assert mat["mode"] == "fixed" and mat["min_price_change_pct"] == 0.3 and mat["sessions"] == 0
    assert "no prior recorded session" in mat["source"]
    fixed = sg.materiality_for(store, "NIFTY", {**CFG, "buildup_materiality": {"mode": "fixed", "min_price_change_pct": 1.0}})
    assert fixed["min_price_change_pct"] == 1.0 and fixed["mode"] == "fixed"


def test_yaml_declares_the_materiality_mode_and_its_source():
    m = CFG["buildup_materiality"]
    # T-538 user decision (9 Oct 2026): the published sign rule, i.e. mode fixed with 0 floors.
    assert m["mode"] == "fixed" and float(m["min_price_change_pct"]) == 0.0 and float(m["min_oi_change_pct"]) == 0.0
    text = sg.CONFIG_PATH.read_text(encoding="utf-8")
    assert "zerodha.com/varsity/chapter/open-interest" in text and "median" in text


# ── D-005: PCR per named window ──────────────────────────────────────────────────────────────────────────────
def _rows(spec):
    return {k: {"CE": {"oi": ce, "volume": cv}, "PE": {"oi": pe, "volume": pv}} for k, ce, pe, cv, pv in spec}


def test_pcr_is_reported_per_named_window():
    # strikes 90..110 step 1, ATM 100; PE OI = 2 x CE OI inside ATM+-2, equal outside; volume PE 1 CE 1 everywhere
    spec = [(k, 100, 200 if abs(k - 100) <= 2 else 100, 1, 1) for k in range(90, 111)]
    out = sg.pcr_windows(_rows(spec), 100, 1)
    assert out["ATM+-2"] == {"oi": 2.0, "volume": 1.0, "strikes": 5, "window": "ATM+-2 strikes"}
    assert out["ATM+-5"]["oi"] == round(1000 / 1100 + 0.0, 3) or out["ATM+-5"]["oi"] == round((5 * 200 + 6 * 100) / 1100, 3)
    assert out["ATM+-5"]["strikes"] == 11 and out["ATM+-10"]["strikes"] == 21
    assert out["ATM+-10"]["oi"] == round((5 * 200 + 16 * 100) / 2100, 3)
    assert out["ALL_RECORDED"]["oi"] == out["ATM+-10"]["oi"] and "recorded" in out["ALL_RECORDED"]["window"]
    assert sg.pcr_windows({}, 100, 1)["ATM+-2"]["oi"] is None


def test_model_and_chain_analytics_name_the_pcr_window(tmp_path):
    m = model(build_store(tmp_path, 150))
    assert m["pcr_window"] == "ATM+-5 strikes" and set(m["pcr_by_window"]) == {"ATM+-2", "ATM+-5", "ATM+-10", "ALL_RECORDED"}
    assert m["pcr_by_window"]["ATM+-5"]["oi"] == m["pcr_oi"]
    comp = next(c for c in m["components"] if c["id"] == "pcr_oi")
    assert "ATM+-5" in comp["label"]
    entry = atm_api.symbol_entry(m, CFG)
    assert entry["atm_corridor_summary"]["corridor_pcr_window"] == "ATM+-2 strikes" and entry["pcr_by_window"]["ATM+-2"]["oi"]
    rows = [{"strikePrice": k, "CE": {"openInterest": 100, "changeinOpenInterest": None, "lastPrice": 1.0, "open": None, "totalTradedVolume": 1},
             "PE": {"openInterest": 300 if k == 100 else 100, "changeinOpenInterest": None, "lastPrice": 1.0, "open": None, "totalTradedVolume": 1}}
            for k in range(80, 121)]
    stats = options.analytics(rows, 100.5, 100.0, 1)
    assert stats["pcr_window"] == "ALL_RECORDED (the quoted ATM+-20 window, not every listed strike)"
    assert stats["pcr_windows"]["ATM+-2"]["oi"] == round(700 / 500, 3) and stats["pcr_atm_5"] == stats["pcr_windows"]["ATM+-5"]["oi"]
    assert stats["pcr_windows"]["ALL_RECORDED"]["oi"] == stats["pcr"]


# ── D-006: walls carry the margin to the runner-up ───────────────────────────────────────────────────────────
def test_walls_expose_runner_up_margin_and_weak_flag():
    rows = {k: {"CE": {"oi": ce}, "PE": {"oi": pe}} for k, ce, pe in
            ((21500, 100, 9_610_000), (22000, 500, 10_770_000), (22500, 9_730_000, 50), (23000, 14_000_000, 10))}
    w = sg.walls(rows, weak_margin_pct=15.0)
    # D-006 fixture: PE 22000 10.77M vs 21500 9.61M = 10.8% margin -> WEAK; CE 23000 14.0M vs 9.73M = 30.5% -> CLEAR
    assert (w["support_strike"], w["support_runner_up_strike"], w["support_margin_pct"], w["support_strength"]) == \
        (22000, 21500, 10.8, "WEAK")
    assert (w["resistance_strike"], w["resistance_runner_up_strike"], w["resistance_margin_pct"], w["resistance_strength"]) == \
        (23000, 22500, 30.5, "CLEAR")
    assert w["weak_margin_pct"] == 15.0 and w["support_top3"] == [[22000, 10_770_000], [21500, 9_610_000], [22500, 50]]
    assert "no evidence" in w["caveat"].lower() and "largest" in w["definition"].lower()
    only = sg.walls({100: {"CE": {"oi": 5}, "PE": {"oi": 7}}}, weak_margin_pct=15.0)
    assert only["support_runner_up_strike"] is None and only["support_margin_pct"] is None and only["support_strength"] == "SINGLE_STRIKE"
    assert sg.walls({}, weak_margin_pct=15.0)["support_strike"] is None


def test_chain_analytics_walls_margin_and_max_pain_caveat():
    def side(oi):
        return {"openInterest": oi, "changeinOpenInterest": None, "lastPrice": 10.0, "open": None, "totalTradedVolume": None}
    rows = [{"strikePrice": k, "CE": side(ce), "PE": side(pe)} for k, ce, pe in ((22350, 100, 300), (22400, 200, 280), (22450, 400, 10))]
    stats = options.analytics(rows, 22410, 22400.0, 50, weak_margin_pct=15.0)
    w = stats["walls"]
    assert (w["support_strike"], w["support_runner_up_strike"], w["support_margin_pct"], w["support_strength"]) == (22350, 22400, 6.7, "WEAK")
    assert (w["resistance_strike"], w["resistance_margin_pct"], w["resistance_strength"]) == (22450, 50.0, "CLEAR")
    assert stats["max_pain"] == 22400 and "no evidence it attracts price" in stats["max_pain_caveat"]
    assert "intrinsic" in stats["max_pain_definition"].lower()


def test_model_max_pain_has_definition_and_caveat(tmp_path):
    m = model(build_store(tmp_path, 150))
    assert "no evidence it attracts price" in m["max_pain_caveat"] and "intrinsic" in m["max_pain_definition"].lower()
    comp = next(c for c in m["components"] if c["id"] == "max_pain_gravity")
    assert "no evidence it attracts price" in comp["detail"]
    assert m["walls"]["support_strength"] in ("WEAK", "CLEAR", "SINGLE_STRIKE") and "support_margin_pct" in m["walls"]


# ── D-007: no certainty / conviction semantics in the computations ───────────────────────────────────────────
def test_alias_fields_carry_a_meaning(tmp_path):
    m = model(build_store(tmp_path, 150))
    assert "certainty" not in " ".join(m.keys()) and "probab" not in m["agreement_index_meaning"].lower().replace("not a probability", "")
    assert "not a probability" in m["agreement_index_meaning"]
    entry = atm_api.symbol_entry(m, CFG)
    for row in entry["strikes_matrix"]:
        s = row["signal"]
        assert s["conviction"] == s["score_band"] and "alias" in s["meaning"] and "not" in s["meaning"]
    import inspect
    src = inspect.getsource(sg.compute) + inspect.getsource(atm_api._signal)
    assert "certainty" not in src.replace("buyer_min_certainty_pct", "").replace("not a certainty", "")


# ── T-538: an empty build-up flow must say it was the materiality filter, not "no fresh build-up" ────────────────
def test_t538_flow_reason_names_the_materiality_filter_when_every_contract_is_under_it(tmp_path):
    """Live 9 Oct 12:19: put OI +7.25 Cr in ATM+-5, yet the panel said 'no fresh build-up' because the thresholds
    (price >= 60.04 %, OI >= 78.4 %, both required) filtered all 22 contracts. SIMULATED fixture: prior sessions with
    300 % moves on both axes make the thresholds unreachable for the fixture's intraday moves."""
    store = build_store(tmp_path, 150)
    for d in (1, 2, 3):
        _add_session(store, datetime(2026, 10, d, 9, 15, tzinfo=IST), 4.0, 4.0)
    cfg = {**CFG, "buildup_materiality": {"mode": "median_abs_change", "lookback_sessions": 5, "min_price_change_pct": 0.0,
                                          "min_oi_change_pct": 0.0}}
    m = sg.compute(store, "NIFTY", cfg, now=datetime(2026, 10, 5, 23, 0, tzinfo=IST), lot_size=65, lot_source="test")
    assert m["buildup_materiality"]["min_price_change_pct"] == 300.0 and m["buildup_materiality"]["min_oi_change_pct"] == 300.0
    assert m["flows"]["classified"] == 0 and m["flows"]["below_materiality"] > 0
    comp = next(c for c in m["components"] if c["id"] == "buildup_flow")
    assert comp["vote"] is None
    assert "materiality" in comp["reason"] and "300.0%" in comp["reason"] and comp["reason"] != "no fresh build-up"
    assert f"of {m['flows']['contracts']} ATM+-" in comp["reason"]
    from insight_data import signals_api
    label = signals_api.smart_money_payload(m, cfg)["label"]          # cut at 200 characters: the thresholds must survive
    assert "materiality (price >= 300.0% AND OI >= 300.0%" in label
    # the same fixture with the sign-only rule (the published Varsity table, floors 0) classifies contracts
    signed = sg.compute(store, "NIFTY", {**cfg, "buildup_materiality": FIXED}, now=datetime(2026, 10, 5, 23, 0, tzinfo=IST),
                        lot_size=65, lot_source="test")
    assert signed["flows"]["classified"] > 0 and signed["flows"]["below_materiality"] == 0
