"""T-4336 stage 3: the shared study pieces (paired spread, decision rule), the registry record writer, the regime / market-now labels,
the modelled-premium decision and the stock-idea comparison. SIMULATED numbers with a fixed seed; each fails on the old code (no such
tool). The pinned holdout is never read."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest
import yaml

from backtest.tools import calibration_common as cc
from backtest.tools import calibration_model as cm
from backtest.tools import calibration_record as rec
from backtest.tools import calibration_regime as cr
from backtest.tools import calibration_stock as cst


def weekdays(start="2018-01-01", n=300):
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def trades_two_groups(gap_sel, gap_conf, variant_gain=0.0, n_sessions=1450, seed=3):
    """Variant 0 puts the trades with k even in group 1; variant 1 moves ``variant_gain`` of R to group 1 trades as well."""
    rng = np.random.default_rng(seed)
    out = []
    for s in weekdays(n=n_sessions):
        for k in range(20):
            late = s >= cc.CONFIRM_START
            g1 = k % 2 == 0
            r = float(rng.normal((gap_conf if late else gap_sel) if g1 else 0.0, 0.3))
            out.append({"session": s, "r": r, "k": k, "g1": g1, "late": late, "bonus": variant_gain if g1 else 0.0})
    return out


def test_spread_stats_measures_the_gap_of_the_two_groups():
    trades = trades_two_groups(0.2, 0.2)
    sessions = sorted({t["session"] for t in trades})
    out = cc.spread_stats(trades, lambda v, t: 1 if t["g1"] else 0, sessions, 1, boot=400)
    row = out["variants"][0]
    assert 0.15 < row["spread"] < 0.25 and row["spread_ci95"][0] < row["spread"] < row["spread_ci95"][1]
    assert row["n_group1"] == row["n_group0"] == len(trades) // 2


def test_a_variant_that_sharpens_the_label_on_both_spans_is_proposed_and_a_selection_only_gain_is_kept():
    trades = trades_two_groups(0.0, 0.0)
    sel = [t for t in trades if t["session"] <= cc.SELECTION_END]
    conf = [t for t in trades if t["session"] >= cc.CONFIRM_START]
    # variant 1 labels every trade whose r is above 0.1 as group 1 (it peeks at the outcome: a spread far above the current k-parity label)
    group_both = lambda v, t: (1 if t["g1"] else 0) if v == 0 else (1 if t["r"] > 0.1 else 0)
    s = cc.spread_stats(sel, group_both, sorted({t["session"] for t in sel}), 2, boot=400)
    c = cc.spread_stats(conf, group_both, sorted({t["session"] for t in conf}), 2, boot=400)
    assert cc.decide(s, c, ["current", "peek"])["verdict"] == "CHANGE_PROPOSED"
    # a variant that is better on the selection span only is not proposed
    group_sel = lambda v, t: (1 if t["g1"] else 0) if v == 0 or t["late"] else (1 if t["r"] > 0.1 else 0)
    s2 = cc.spread_stats(sel, group_sel, sorted({t["session"] for t in sel}), 2, boot=400)
    c2 = cc.spread_stats(conf, group_sel, sorted({t["session"] for t in conf}), 2, boot=400)
    assert cc.decide(s2, c2, ["current", "peek"])["verdict"] in ("KEPT", "FLAT")


def test_the_same_label_twice_is_flat_and_thin_groups_are_insufficient():
    trades = trades_two_groups(0.1, 0.1)
    sel = [t for t in trades if t["session"] <= cc.SELECTION_END]
    conf = [t for t in trades if t["session"] >= cc.CONFIRM_START]
    same = lambda v, t: 1 if t["g1"] else 0
    s = cc.spread_stats(sel, same, sorted({t["session"] for t in sel}), 2, boot=400)
    c = cc.spread_stats(conf, same, sorted({t["session"] for t in conf}), 2, boot=400)
    assert cc.decide(s, c, ["current", "same"])["verdict"] == "FLAT"
    few = [t for t in sel[:150]]
    s3 = cc.spread_stats(few, same, sorted({t["session"] for t in few}), 2, boot=400)
    assert cc.decide(s3, c, ["current", "same"])["verdict"] == "INSUFFICIENT"


def test_the_regime_group_follows_the_trade_direction():
    assert cr.regime_group("TREND_UP", 1) == 1 and cr.regime_group("TREND_UP", -1) == 0
    assert cr.regime_group("TREND_DOWN", -1) == 1 and cr.regime_group("TREND_DOWN", 1) == 0
    assert cr.regime_group("RANGE", 1) is None and cr.regime_group("unknown", -1) is None


def test_the_policy_file_of_a_variant_is_a_valid_regime_policy():
    from ideas.ideas import regime
    for name, v in cr.REGIME_VARIANTS:
        pol = regime.parse_policy(cr.policy_text(v).encode())
        assert (pol.rsi_bull_band, pol.rsi_bear_band) == v["rsi"] and pol.vwap_band == v["vwap"], name
    assert cr.REGIME_VARIANTS[0][1] == cr.CURRENT


def test_the_current_regime_variant_is_the_live_policy_file():
    live = yaml.safe_load(open(cr.CORE / "config" / "regime_policy.yaml", encoding="utf-8"))
    assert (live["rsi_momentum"]["bull_band"], live["rsi_momentum"]["bear_band"]) == cr.CURRENT["rsi"]
    assert tuple(live["atr_pct"][k] for k in ("low", "normal", "high")) == cr.CURRENT["atr"] and live["vwap_band"] == cr.CURRENT["vwap"]


def test_the_market_now_current_variants_are_the_live_values():
    live = yaml.safe_load(open(cr.CORE / "config" / "ideas.yaml", encoding="utf-8"))["market_now"]
    assert (cr.SLOPE_VARIANTS[0][1], cr.SLOPE_VARIANTS[0][2]) == (live["slope_window_minutes"], live["swing_bar_minutes"])
    assert (cr.DAY_VARIANTS[0][1], cr.DAY_VARIANTS[0][2]) == (live["with_day_since_open_pct"], live["with_day_m60_against_max_pct"])


def test_model_variants_change_one_value_in_a_copy_and_never_the_original():
    base = {"iv_floor": 0.1, "iv_cap": 1.2, "realised_vol_multiplier": 1.15, "iv_model": {"kind": "VIX_PATH", "spot_elasticity": 2.47, "ratio_floor": 0.8, "ratio_cap": 2.5}}
    out = cm.variant_model(base, "spot_elasticity", 0.0)
    assert out["iv_model"]["spot_elasticity"] == 0.0 and base["iv_model"]["spot_elasticity"] == 2.47
    assert cm.variant_model(base, "iv_floor", 0.12)["iv_floor"] == 0.12 and base["iv_floor"] == 0.1
    assert cm.variant_model(base, None, None) == base
    live = yaml.safe_load(open(cm.CORE / "config" / "backtest.yaml", encoding="utf-8"))["engine"]["modelled"]
    assert live["iv_model"]["spot_elasticity"] == 2.47 and live["iv_floor"] == 0.1 and live["iv_cap"] == 1.2   # the current value of each variant family


def test_the_modelled_premium_rule_needs_both_spans_and_the_margin():
    names = ["current", "a", "b"]
    mk = lambda diffs, ps: {"dates": 100, "variants": [{"mean_abs_log_error": 0.5}] + [
        {"mean_abs_log_error": 0.5 + d, "diff": d, "diff_ci95": [d - 0.002, d + 0.002], "p": p} for d, p in zip(diffs, ps)]}
    good = cm.decide_mae(mk([-0.05, 0.0], [0.0003, 1.0]), mk([-0.02, 0.0], [0.0003, 1.0]), names)
    assert good["verdict"] == "CHANGE_PROPOSED" and good["variant"] == "a"
    assert cm.decide_mae(mk([-0.05, 0.0], [0.0003, 1.0]), mk([0.01, 0.0], [0.4, 1.0]), names)["verdict"] == "KEPT"
    assert cm.decide_mae(mk([0.003, 0.0], [0.3, 1.0]), mk([0.002, 0.0], [0.3, 1.0]), names)["verdict"] == "FLAT"
    assert cm.decide_mae({"dates": 10, "variants": []}, mk([0.0, 0.0], [1, 1]), names)["verdict"] == "INSUFFICIENT"


def test_the_stock_comparison_scores_a_variant_against_the_baseline_by_block():
    sessions = weekdays(n=500)
    rng = np.random.default_rng(5)
    base = [{"session": s, "r": float(rng.normal(-0.1, 0.3))} for s in sessions for _ in range(6)]
    better = [{"session": s, "r": float(rng.normal(0.1, 0.3))} for s in sessions for _ in range(6)]
    out = cst.compare(base, better, sessions, boot=400)
    assert 0.1 < out["diff"] < 0.3 and out["p"] < 0.05 and out["share"] == 1.0 and out["total_r_variant"] > out["total_r_base"]
    assert cst.compare(base, [], sessions, boot=400)["diff"] is None


def test_the_stock_rule_proposes_only_a_variant_that_confirms_with_enough_trades():
    n = 1500
    mk = lambda diff, p, share=1.0, total=10.0: {"n_base": n, "n_variant": int(n * share), "share": share, "diff": diff, "ci95": [diff - 0.01, diff + 0.01],
                                                  "p": p, "total_r_base": 0.0, "total_r_variant": total}
    names = ["x=1", "x=2"]
    assert cst.decide([mk(0.06, 0.0003), mk(0.0, 1.0)], [mk(0.03, 0.01), mk(0.0, 1.0)], names)["variant"] == "x=1"
    assert cst.decide([mk(0.06, 0.0003, share=0.5), mk(0.0, 1.0)], [mk(0.03, 0.01), mk(0.0, 1.0)], names)["verdict"] == "KEPT"   # too few alerts left
    assert cst.decide([mk(0.06, 0.0003), mk(0.0, 1.0)], [mk(0.03, 0.01, total=-5.0), mk(0.0, 1.0)], names)["verdict"] == "KEPT"   # less total R
    assert cst.decide([mk(0.0, 1.0)], [mk(0.0, 1.0)], ["x=1"])["verdict"] == "FLAT"
    assert cst.decide([{**mk(0.0, 1.0), "n_base": 10}], [mk(0.0, 1.0)], ["x=1"])["verdict"] == "INSUFFICIENT"


def test_the_variants_the_runner_script_runs_are_those_the_module_scores():
    assert cst.VARIANTS[0] == "base" and len(cst.VARIANTS) == 24 and len(cst.LEVEL_VARIANTS) == 21 and len(cst.UNIVERSE_RELAXED) == 2


REGISTRY_SNIPPET = """settings:
- id: a.one
  group: rules
  calibration:
    class: MARKET
    state: DUE_STUDY
    data: exists
    why: "old"
    next: "old next"
  enforcement: ENFORCED
  evidence:
  - url: https://example.org/one
    title: 'one'
    retrieved: '2026-01-01'
  note: 'keep'
- id: a.two
  group: rules
  enforcement: ENFORCED
  note: 'no block yet'
"""


def test_the_record_writer_replaces_a_block_adds_evidence_once_and_leaves_the_rest():
    cal = {"class": "MARKET", "state": "STUDIED", "data": "exists", "why": "w", "next": "n",
           "study": {"id": "S", "verdict": "KEPT", "record": "x.json", "span": "s", "n": 5, "metric": "m", "range": "r", "date": "2026-11-21"}}
    ev = [{"url": "https://example.org/one", "title": "dup", "retrieved": "2026-11-21"}, {"url": "https://example.org/two", "title": "two", "retrieved": "2026-11-21"}]
    text = rec.apply(REGISTRY_SNIPPET, {"a.one": {"calibration": cal, "evidence": ev}, "a.two": {"calibration": cal}})
    doc = yaml.safe_load(text)
    one, two = doc["settings"]
    assert one["calibration"]["state"] == "STUDIED" and one["calibration"]["study"]["n"] == 5 and one["note"] == "keep"
    assert [e["url"] for e in one["evidence"]] == ["https://example.org/one", "https://example.org/two"]
    assert two["calibration"]["class"] == "MARKET" and two["note"] == "no block yet"
    assert text.count("https://example.org/one") == 1


def test_the_record_writer_refuses_an_unknown_setting():
    with pytest.raises(KeyError):
        rec.apply(REGISTRY_SNIPPET, {"a.missing": {"calibration": {"class": "MARKET", "state": "DUE_STUDY"}}})
