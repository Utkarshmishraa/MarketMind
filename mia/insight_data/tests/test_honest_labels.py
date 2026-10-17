"""T-372 (6 Oct 2026): Insight responses use honest labels. SIMULATED fixtures only; expected values are written by hand."""
import json

import pytest

from insight_data import atm_api, options
from insight_data import signals as sg
from insight_data import signals_api as api
from insight_data.tests.test_signals import CFG, build_store, model

BANNED = ("certainty %", "institutional conviction", "option buy confirmed", "high-probability", "statistical edge",
          "no clear edge", "(buyer regime)", "(seller regime)", "low-certainty")


def _payload_text(obj) -> str:
    return json.dumps(obj, default=str).lower()


def test_buildup_is_the_standard_quadrant_by_hand():
    # price up & OI up / price down & OI up / price down & OI down / price up & OI down
    assert options.buildup(1.0, 10) == "LONG_BUILDUP"
    assert options.buildup(-1.0, 10) == "SHORT_BUILDUP"
    assert options.buildup(-1.0, -10) == "LONG_UNWINDING"
    assert options.buildup(1.0, -10) == "SHORT_COVERING"
    assert options.buildup(0, 10) is None and options.buildup(1.0, 0) is None and options.buildup(None, 5) is None


def test_materiality_threshold_suppresses_small_changes_and_defaults_to_sign_only():
    # default: sign only, a 0.01 percent move still classifies
    assert options.buildup(0.01, 1, price_pct=0.01, oi_pct=0.01) == "LONG_BUILDUP"
    # a 0.1 percent price floor drops the 0.05 percent move but keeps the 0.5 percent move
    assert options.buildup(0.05, 100, price_pct=0.05, oi_pct=5.0, min_price_pct=0.1) is None
    assert options.buildup(0.5, 100, price_pct=0.5, oi_pct=5.0, min_price_pct=0.1) == "LONG_BUILDUP"
    # an OI floor of 1 percent
    assert options.buildup(2.0, 5, price_pct=2.0, oi_pct=0.4, min_oi_pct=1.0) is None
    # a threshold with a missing percentage never classifies (fail closed)
    assert options.buildup(2.0, 5, price_pct=None, oi_pct=3.0, min_price_pct=0.1) is None


def test_side_change_honours_the_configured_materiality():
    first, last = {"ltp": 100.0, "oi": 1000}, {"ltp": 100.05, "oi": 1100}
    assert sg.side_change(first, last)["buildup"] == "LONG_BUILDUP"
    assert sg.side_change(first, last, {"min_price_change_pct": 0.1})["buildup"] is None
    assert (CFG["buildup_materiality"]["min_price_change_pct"], CFG["buildup_materiality"]["min_oi_change_pct"]) == (0.0, 0.0)


def test_readings_say_consistent_with_never_observed_facts():
    for text in [r[1] for r in sg.READING.values()] + list(api.POSITION.values()):
        assert text.startswith("Consistent with")
    low = " ".join(r[1] for r in sg.READING.values()).lower()
    assert "resistance building" not in low and "support building" not in low


def test_model_has_agreement_index_and_no_certainty(tmp_path):
    m = model(build_store(tmp_path, 150))
    assert "certainty_pct" not in m
    assert m["agreement_index"] == round(abs(m["score"] - 50) * 2, 1)


def test_decision_payload_labels(tmp_path):
    m = model(build_store(tmp_path, 150))
    d = api.decision_payload(m, CFG)
    text = _payload_text(d)
    for banned in BANNED:
        assert banned not in text, banned
    assert d["agreement_index"] == m["agreement_index"]
    assert "not a probability" in d["agreement_note"].lower()
    # T-898 (audit M25b): was "Rule match (unvalidated): ... buyer-side / seller-side rule" (a role, i.e. who should trade)
    assert d["regime_title"].startswith("Rule readings (UNCALIBRATED)") and "side rule" not in d["regime_title"]
    assert "Score (UNCALIBRATED)" in d["regime_description"]
    # the compatibility alias exists only for the unmodified frontend and is declared as an alias
    assert d["market_certainty_pct"] == d["agreement_index"] and "alias" in d["market_certainty_pct_is"]


def test_smart_money_payload_is_not_conviction(tmp_path):
    m = model(build_store(tmp_path, 150))
    sm = api.smart_money_payload(m, CFG)
    assert sm["agreement_index"] == sm["conviction_score"] and "alias" in sm["conviction_score_is"]
    assert "institution" not in _payload_text({k: v for k, v in sm.items() if k != "walls"}).replace(
        "not conviction and not a statement about institutions", "").replace("or institutional activity", "")
    assert "consistent with" in sm["label"].lower()


def test_confluence_signal_text_has_no_edge_wording(tmp_path):
    m = model(build_store(tmp_path, 150))
    out = api.confluence_payload(m, CFG, 2)
    text = _payload_text(out)
    for banned in BANNED:
        assert banned not in text, banned
    for s in out["strikes"]:
        assert s["confluence"]["signal"].startswith(("Score (uncalibrated)", "Mixed readings"))


def test_atm_signal_entry_labels(tmp_path):
    m = model(build_store(tmp_path, 150))
    entry = atm_api.symbol_entry(m, CFG)
    text = _payload_text(entry)
    for banned in BANNED + ("put writers dominant", "call writers dominant"):
        assert banned not in text, banned
    for row in entry["strikes_matrix"]:
        assert row["signal"]["label"] in ("Rule match (unvalidated)", "No rule match")
        assert "uncalibrated" in row["signal"]["score_note"]
        assert row["dominant_writer"] in ("PUT OI SHARE HIGHER", "CALL OI SHARE HIGHER", "BALANCED OI")
    for key in ("best_buyer_trade", "best_seller_trade"):
        trade = entry[key]
        if trade:
            assert "unvalidated" in trade["rule_match"]


def test_every_payload_states_the_oi_unit(tmp_path):
    m = model(build_store(tmp_path, 150))
    for payload in (api.confluence_payload(m, CFG, 2), api.decision_payload(m, CFG), api.smart_money_payload(m, CFG)):
        assert payload["oi_unit"].startswith("units")
