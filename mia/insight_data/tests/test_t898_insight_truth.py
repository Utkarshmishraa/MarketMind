"""T-898 (Market Insight correctness, audit docs/reviews/2026-10/insight-audit-and-redesign-2026-10-17.md Part A).

SIMULATED snapshots (test_signals.build_store); no network, no Kite. Each test fails on the code before T-898:
- M18  the change window is the first snapshot of the SAME day and every payload says so ("since 09:15 today");
- M11 / M16  max pain and the spot's place between the largest-OI strikes are shown, never voted;
- M33  delta and POP use the one dated rate IV is solved at (market_rates), not a hard-coded 6.5 %;
- M4   one PCR band, UNCALIBRATED, shared by the service, its config and the page;
- M25b no BUY / SELL verbs, no iron condor, no target / stop / POP in the payloads.
"""
import json
import re
from datetime import datetime
from pathlib import Path

import pytest
import yaml

import market_rates
from insight_data import atm_api, options
from insight_data import signals as sg
from insight_data import signals_api as api
from insight_data.options import IST
from insight_data.tests.test_signals import CFG, build_store, model

MIA = Path(__file__).resolve().parents[2]
CLIENT_LABELS = MIA / "athena" / "app" / "client" / "components" / "market-insight" / "lib" / "labels.js"
ADVICE = re.compile(r"\b(BUY|SELL)\b (CE|PE)|\b(Buy|Sell) \d", re.I)


def _text(payload) -> str:
    return json.dumps(payload, default=str)


# ── M18: the window is named ─────────────────────────────────────────────────────────────────────────────────
def test_t898_change_window_is_the_same_day_first_snapshot(tmp_path):
    m = model(build_store(tmp_path, 150))                         # 09:15 .. 11:44 on 5 Oct, read at 23:00 the same day
    assert m["window_start"].startswith("2026-10-05T09:15")
    assert m["change_window"] == "since 09:15 today"
    assert "same session day" in m["change_basis"] and "not vs the previous session" in m["change_basis"]
    nxt = model(build_store(tmp_path, 150, name="n.db"), now=datetime(2026, 10, 6, 8, 0, tzinfo=IST))
    assert nxt["change_window"] == "since 09:15 on 05 Oct"    # read the next morning: the day is named, never "today"
    entry = atm_api.symbol_entry(m, CFG)
    for p in (entry, api.confluence_payload(m, CFG, 2), api.decision_payload(m, CFG), api.smart_money_payload(m, CFG)):
        assert p["change_window"] == "since 09:15 today" and p["change_basis"] == sg.CHANGE_BASIS
        assert "previous session" not in _text(p).replace("not vs the previous session", "")


def test_t898_no_baseline_is_said_when_there_is_one_snapshot(tmp_path):
    m = model(build_store(tmp_path, 1))
    assert m["change_window"].startswith("no same-day baseline yet")


# ── M11 / M16: disclaimed effects are shown, not voted ───────────────────────────────────────────────────────
def test_t898_score_has_no_max_pain_or_wall_position_vote(tmp_path):
    m = model(build_store(tmp_path, 150))
    by = {c["id"]: c for c in m["components"]}
    for cid in ("max_pain_gravity", "wall_position"):
        c = by[cid]
        assert c["value"] is not None and c["directional"] is False and c["vote"] == 0
        assert c["weight_pct"] is None and c["contribution_pct"] is None and "not voted" in c["label"]
    assert m["groups"]["wall_proximity"] is None                  # the group no longer moves the score
    voters = [dict(c) for c in m["components"] if c["id"] not in ("max_pain_gravity", "wall_position")]
    assert sg.combine(voters, CFG)["score"] == m["score"]         # the score is exactly the score without the two
    assert "near support = bullish" not in _text(m["components"])


# ── M33 / M31: one rate ──────────────────────────────────────────────────────────────────────────────────────
def test_t898_delta_and_pop_use_the_dated_rate_iv_uses():
    r = market_rates.risk_free_rate()
    assert options.RISK_FREE_RATE == r and r != 0.065
    assert sg.delta_of(25000, 25000, 30 / 365, 12.0, True) == pytest.approx(sg.delta_of(25000, 25000, 30 / 365, 12.0, True, rate=r))
    assert sg.delta_of(25000, 25000, 30 / 365, 12.0, True) != pytest.approx(sg.delta_of(25000, 25000, 30 / 365, 12.0, True, rate=0.065), abs=1e-6)
    pop = sg.pop_between(25000, 24600, 25400, 12.0, 30 / 365)
    assert pop == pytest.approx(sg.pop_between(25000, 24600, 25400, 12.0, 30 / 365, rate=r))
    assert pop != pytest.approx(sg.pop_between(25000, 24600, 25400, 12.0, 30 / 365, rate=0.065), abs=1e-9)


def test_t898_iv_is_labelled_a_model_value_with_its_rate():
    assert options.IV_BASIS["label"] == "model IV (spot, no dividend)"
    assert options.IV_BASIS["risk_free_rate"] == market_rates.risk_free_rate()
    assert "NSE" in options.IV_BASIS["note"] and "differ" in options.IV_BASIS["note"]


# ── M4: one PCR band ─────────────────────────────────────────────────────────────────────────────────────────
def test_t898_one_pcr_band_in_service_config_and_page():
    band = sg.PCR_BAND
    assert band["calibrated"] is False and (band["bullish_above"], band["bearish_below"]) == (1.2, 0.8)
    votes = yaml.safe_load((MIA / "config" / "insight_signals.yaml").read_text(encoding="utf-8"))["votes"]
    assert (votes["pcr_bullish_above"], votes["pcr_bearish_below"]) == (band["bullish_above"], band["bearish_below"])
    assert (sg.DEFAULTS["votes"]["pcr_bullish_above"], sg.DEFAULTS["votes"]["pcr_bearish_below"]) == (1.2, 0.8)
    js = CLIENT_LABELS.read_text(encoding="utf-8")
    m = re.search(r"export const PCR_BAND = \{\s*bullishAbove: ([\d.]+), bearishBelow: ([\d.]+), status: 'UNCALIBRATED'", js)
    assert m and (float(m.group(1)), float(m.group(2))) == (band["bullish_above"], band["bearish_below"])


def test_t898_pcr_component_says_its_cut_offs_are_uncalibrated(tmp_path):
    m = model(build_store(tmp_path, 150))
    pcr = next(c for c in m["components"] if c["id"] == "pcr_oi")
    assert "UNCALIBRATED" in pcr["detail"]


# ── M25b: no advice verbs, no strategy suggestion ────────────────────────────────────────────────────────────
def test_t898_atm_signals_carry_patterns_not_buy_sell(tmp_path):
    m = model(build_store(tmp_path, 150))
    entry = atm_api.symbol_entry(m, CFG)
    assert entry["cutoffs"] == {"rule_score_min": 65, "short_buildup_score_min": 55, "band_high_at_least": 85,
                                "band_medium_at_least": 70, "status": "UNCALIBRATED"}
    assert not ADVICE.search(_text(entry))
    matched = [r["signal"] for r in entry["strikes_matrix"] if r["signal"]["action"] != "NEUTRAL"]
    for sig in matched:
        assert sig["action_label"].startswith("pattern: ") and "(UNCALIBRATED)" in sig["action_label"]
        assert not {"target_price", "stop_loss_price", "net_credit"} & set(sig)
    for key in ("best_buyer_trade", "best_seller_trade"):
        if entry[key]:
            assert not {"target1_price", "stop_loss_price", "net_credit_inr", "daily_theta_inr"} & set(entry[key])
    label = atm_api.pattern_label("SELL_PE", 24900.0, 68)
    assert label == "pattern: put-side confluence 68 (UNCALIBRATED) · 24900 PE short build-up" and not ADVICE.search(label)


def test_t898_decision_has_no_iron_condor_target_stop_or_pop(tmp_path):
    m = model(build_store(tmp_path, 150))
    d = api.decision_payload(m, CFG)
    assert d["seller_strategy"] == {} and d["buyer_strategy"] == {}
    assert d["seller_strategy_status"].startswith("REMOVED (T-898)") and d["buyer_strategy_status"].startswith("REMOVED (T-898)")
    text = _text(d)
    for banned in ("Iron condor", "iron condor", "probability_of_profit", "target_rule", "stop_loss", "buyer-side", "seller-side"):
        assert banned not in text, banned
    assert not ADVICE.search(text)
    assert d["cutoffs"]["status"] == "UNCALIBRATED" and d["cutoffs"]["direction_bullish_at_least"] == 60
    assert d["top_recommendation"]["name"] is None and "UNCALIBRATED" in d["regime_title"]
    assert not hasattr(api, "seller_strategy") and not hasattr(api, "buyer_strategy")
