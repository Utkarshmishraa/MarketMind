"""T-497: MODELLED evidence may only HOLD (review 05 section 10 recommendation 6a), the decay monitor (recommendation 7)
and modelled-vs-real error (section 14 item 18).

Synthetic cells and trades only (SIMULATED test data). Nothing reaches Kite or any network, nothing places orders.
"""
from backtest.core import live_verdict
import copy

import pytest

from ideas.ideas import backtest_gate
from backtest.core import gate_rules
from ideas.tests.test_backtest_gate import (BT, CONFIG, EVENT, KEY, LIBRARY, RISK, bundle, codes,  # noqa: F401
                                                   good_cell, regime, subject, trades)
from backtest.core.certify import certify
from backtest.core.model_health import (ACTIVE, INSUFFICIENT, REVIEW_05_TRAILING_TRADES, SUSPENDED,
                                              UNAVAILABLE, decay_status, model_error)
from backtest.splits import load_validation

COMMITTED_LAYER = RISK["backtest_gate"]["layers"]["OPTION"]
COMMITTED = {**CONFIG, "gate": {**CONFIG["gate"], "layers": dict(RISK["backtest_gate"]["layers"])}}


def modelled_bundle():
    cell = good_cell(layer=COMMITTED_LAYER)
    return bundle(own=cell, certification={"verdict": "CERTIFIED", "layer": COMMITTED_LAYER,
                                                  "approval_ref": "SIMULATED-OWNER-OK"})


# ── MODELLED may only hold ──────────────────────────────────────────────────────────────────────────────────

def test_committed_option_layer_is_modelled():
    assert gate_rules.layer_type(COMMITTED_LAYER) == "MODELLED" and gate_rules.screen_only(COMMITTED_LAYER)
    assert not gate_rules.screen_only(RISK["backtest_gate"]["real_option_layer"])
    assert not gate_rules.screen_only(RISK["backtest_gate"]["layers"]["EQUITY"])
    assert not gate_rules.screen_only(None)


def test_a_perfect_modelled_cell_still_holds_and_is_labelled():
    """Every other check passes (certified, fresh, all minimums met): the MODELLED layer alone holds the idea."""
    result = live_verdict.evaluate(subject(), EVENT, regime(), modelled_bundle(), COMMITTED)
    assert result["verdict"] == "HOLD", result["reasons"]
    assert codes(result) == {"MODELLED_SCREEN_ONLY"} and result["code"] == "MODELLED_SCREEN_ONLY"
    assert result["evidence"] == "MODELLED" and result["layer"] == COMMITTED_LAYER
    assert result["n"] == 220                                   # the fixture's final n value is 220


def test_modelled_reason_comes_after_the_specific_reasons():
    bad = good_cell(layer=COMMITTED_LAYER, expectancy=-10.0)
    result = live_verdict.evaluate(subject(), EVENT, regime(), bundle(own=bad), COMMITTED)
    assert result["verdict"] == "HOLD" and result["code"] == "NEGATIVE_EXPECTANCY"
    assert result["reasons"][-1]["code"] == "MODELLED_SCREEN_ONLY"


def test_real_evidence_can_promote():
    real = RISK["backtest_gate"]["real_option_layer"]
    config = copy.deepcopy(COMMITTED)
    config["gate"]["layers"]["OPTION"] = real
    result = live_verdict.evaluate(subject(), EVENT, regime(), bundle(own=good_cell(layer=real)), config)
    assert result["verdict"] == "ELIGIBLE" and result["evidence"] == "REAL_OPTION"


def test_modelled_cells_are_never_certified_and_the_holdout_is_not_spent():
    rows = [dict(t, layer="MODELLED", interval=COMMITTED_LAYER.split("|")[1]) for t in trades()]
    looked = []

    def recorded(key):
        looked.append(key)
        return None
    result = certify(rows, COMMITTED["gate"], BT["gate_cache"], load_validation(), LIBRARY, "v1", recorded)
    cell = [c for c in result["cells"] if c["family"] == "INTRADAY_BREAKDOWN"][0]
    assert result["records"] == [] and cell["status"] == "MODELLED_SCREEN_ONLY"
    assert "holdout" not in cell and "development" not in cell and looked == [] and result["trials"] == 0
    assert result["trial_ledger"] == []                         # display-only screens consume no trial budget


# ── decay monitor ───────────────────────────────────────────────────────────────────────────────────────────

def real_trades(nets, layer="REAL_OPTION", interval="minute"):
    return [{"layer": layer, "interval": interval, "net_rupees": net, "session": f"2026-09-{1 + n // 4:02d}",
             "entry_at": f"10:{n % 60:02d}"} for n, net in enumerate(nets)]


def test_decay_suspends_below_the_backtest_ci_low():
    window = REVIEW_05_TRAILING_TRADES
    early_good = real_trades([500.0] * 30 + [-100.0] * window)      # the last 50 are the losing ones
    result = decay_status(50.0, early_good, window)
    assert result["status"] == SUSPENDED and result["trailing_n"] == window
    assert result["trailing_expectancy"] == -100.0 and result["real_trades"] == 80
    assert decay_status(50.0, real_trades([100.0] * window), window)["status"] == ACTIVE
    assert decay_status(50.0, real_trades([50.0] * window), window)["status"] == ACTIVE   # equal to CI low: not below


def test_decay_ignores_modelled_rows_and_needs_a_full_window():
    window = 5
    rows = real_trades([100.0] * 4) + real_trades([-900.0] * 10, layer="MODELLED", interval="5minute")
    result = decay_status(50.0, rows, window)
    assert result["status"] == INSUFFICIENT and result["excluded_modelled"] == 10 and result["trailing_n"] == 4
    assert decay_status(None, real_trades([100.0] * window), window)["status"] == UNAVAILABLE
    with pytest.raises(ValueError):
        decay_status(50.0, [], 0)


# ── modelled vs real error ──────────────────────────────────────────────────────────────────────────────────

def leg(layer, net, outcome, entry_at="2026-09-01T10:10:00+05:30", strike=2140):
    return {"layer": layer, "interval": "minute", "symbol": "X", "family": "INTRADAY_BREAKDOWN", "side": "PE",
            "session": "2026-09-01", "entry_at": entry_at, "net_rupees": net, "outcome": outcome, "strike": strike}


def test_model_error_pairs_the_same_entries_only():
    rows = [leg("MODELLED", 900.0, "T1_BEFORE_STOP"), leg("REAL_OPTION", 300.0, "T1_BEFORE_STOP"),
            leg("MODELLED", 500.0, "T1_BEFORE_STOP", entry_at="2026-09-01T11:00:00+05:30"),
            leg("REAL_OPTION", -600.0, "STOP_FIRST", entry_at="2026-09-01T11:00:00+05:30", strike=2160),
            leg("MODELLED", 100.0, "T1_BEFORE_STOP", entry_at="2026-09-01T12:00:00+05:30")]
    result = model_error(rows)
    assert result["pairs"] == 2 and result["modelled_only"] == 1 and result["real_only"] == 0
    assert result["mean_error"] == round((600.0 + 1100.0) / 2, 2) and result["mean_abs_error"] == 850.0
    assert result["outcome_agreement"] == 0.5
    assert [p["same_strike"] for p in result["detail"]] == [True, False]
    assert "MODELLED vs REAL_OPTION" in result["label"]
    empty = model_error([leg("MODELLED", 1.0, "T1_BEFORE_STOP")])
    assert empty["pairs"] == 0 and empty["mean_error"] is None and empty["outcome_agreement"] is None
