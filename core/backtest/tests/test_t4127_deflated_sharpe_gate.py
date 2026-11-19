"""T-4127 (backtest quant study 19 Nov 2026: 702k cells tried, nothing certified, and the gate could not say why with a
number): the research gate stores, for every trial and cell it evaluates, the Sharpe ratio of its session-level P&L,
the sessions, skew and kurtosis and the trials of its family, and grades every candidate family with the Deflated
Sharpe Ratio (Bailey and Lopez de Prado 2014) against validation.yaml backtest_gate.dsr_min. A reported grade only:
the certification verdict is unchanged (D-013). Fails on the old code: no session_pnl_moments, no sr_* / family_trials
columns, no dsr_block / dsr_families / dsr_threshold, no dsr_min. SIMULATED trades; nothing reaches Kite."""
from __future__ import annotations

import math
from statistics import variance

import pytest

from backtest.core import gate_store, stats
from backtest.core.certify import (DSR_NO_EDGE, DSR_PASS, certify, dsr_block, dsr_families, dsr_threshold,
                                   family_trial_stats, format_report)
from backtest.splits import load_validation
from ideas.tests.test_backtest_gate import BT, GATE, LIBRARY, trades

# The paper's worked example (Bailey and Lopez de Prado 2014, section "A numerical example"): annual SR 2.5 over
# five years of daily returns, skew -3, kurtosis 10, N = 100 trials whose annualised Sharpe ratios have variance 0.5.
PAPER = {"sr_session": 2.5 / math.sqrt(250), "sr_n": 1250, "sr_skew": -3.0, "sr_kurtosis": 10.0}
PAPER_V = 0.5 / 250


def test_the_dsr_formula_gives_the_paper_worked_example():
    got = dsr_block(PAPER, 100, PAPER_V, 0.95)
    assert got["state"] == "OK"
    assert got["dsr"] == pytest.approx(0.9004, abs=1e-4)
    assert got["trials"] == 100 and got["observations"] == 1250
    assert "Bailey and Lopez de Prado 2014" in got["label"] and got["note"] == "report only: never a gate"


@pytest.mark.parametrize("trials, variance, expected", [
    (100, PAPER_V, 0.1132),     # the paper: E[max SR] of 100 trials = 0.1132 per day
    (10, 1.0, 1.5746),          # sqrt(1) x ((1 - g) x Z^-1(0.9) + g x Z^-1(1 - 1/(10 e)))
    (1, 1.0, 0.0),              # one trial selects nothing
])
def test_the_expected_maximum_of_n_sharpes(trials, variance, expected):
    assert dsr_block(PAPER, trials, variance, 0.95)["sr0"] == pytest.approx(expected, abs=1e-4)


def test_the_grade_uses_the_threshold_and_never_fails_open():
    assert dsr_block(PAPER, 100, PAPER_V, 0.95)["grade"] == DSR_NO_EDGE      # 0.9004 < 0.95
    assert dsr_block(PAPER, 100, PAPER_V, 0.90)["grade"] == DSR_PASS         # 0.9004 >= 0.90
    missing = dsr_block({"sr_session": None, "sr_n": 2}, 100, PAPER_V, 0.95)
    assert missing["state"] == "UNAVAILABLE" and missing["grade"] == DSR_NO_EDGE
    # without a measured variance of the trial Sharpes the null variance 1/T is used, and said
    null = dsr_block(PAPER, 100, None, 0.95)
    assert null["sharpe_variance"] == pytest.approx(1 / 1250, abs=1e-6) and "1/T" in null["variance_basis"]


def test_the_threshold_is_the_one_value_in_validation_yaml():
    assert load_validation()["backtest_gate"]["dsr_min"] == 0.95
    assert dsr_threshold({"backtest_gate": {"fdr_q": 0.1}}) == 0.95       # a test's own block reads the file
    assert dsr_threshold({"backtest_gate": {"dsr_min": 0.8}}) == 0.8
    from backtest.research import grading
    assert grading.DSR_MIN == 0.95


def _row(session: str, minute: int, r: float) -> dict:
    return {"session": session, "entry_at": f"{session}T10:{minute:02d}:00+05:30", "symbol": "X",
            "outcome": "T1_BEFORE_STOP" if r > 0 else "STOP_FIRST", "net_rupees": 1000.0 * r, "risk_rupees": 1000.0}


def test_each_cell_stores_the_sharpe_of_its_session_level_pnl():
    # session P&L in R: 1.0 + 0.5 = 1.5, -0.5, 2.0 (a session counts once, its trades summed, not averaged)
    rows = [_row("2026-01-05", 10, 1.0), _row("2026-01-05", 20, 0.5), _row("2026-01-06", 10, -0.5),
            _row("2026-01-07", 10, 2.0)]
    m = stats.cell_metrics(rows, {}, "k", [])
    assert m["sr_n"] == 3
    assert m["sr_session"] == pytest.approx(0.755929, abs=1e-6)
    assert m["sr_skew"] == pytest.approx(-0.595170, abs=1e-6)
    assert m["sr_kurtosis"] == pytest.approx(1.5, abs=1e-6)
    # a trade without its risk: no figure (sessions counted 0), the same rule as the t statistic
    bad = stats.cell_metrics(rows[:-1] + [{**rows[-1], "risk_rupees": None}], {}, "k", [])
    assert bad["sr_session"] is None and bad["sr_n"] == 0


def test_the_gate_cache_stores_the_moments_and_the_family_trials(tmp_path):
    cells = [{"scope": scope, "symbol": symbol, "family": family, "side": "PE", "regime_key": "R", "layer": "L",
              "n": 5, "sr_session": 0.25, "sr_n": 30, "sr_skew": -0.4, "sr_kurtosis": 4.5}
             for scope, symbol, family in (("SYMBOL", "A", "F1"), ("SYMBOL", "B", "F1"), ("SYMBOL", "A", "F2"),
                                           ("UNIVERSE", "*", "F1"))]
    per_family = {"F1": 2, "F2": 1}           # what gate_cells sets: SYMBOL cells (the run's trials unit) per family
    for c in cells:
        c["family_trials"] = per_family[c["family"]]
    store = gate_store.GateStore(tmp_path / "gate.sqlite3")
    store.initialize()
    run_id = store.begin_run("v1", inputs={})
    store.finish_run(run_id, "v1", cells, [], trials=3)
    got = store.cell("*", "F1", "PE", "R", "L", "v1")
    assert (got["sr_session"], got["sr_n"], got["sr_skew"], got["sr_kurtosis"], got["family_trials"]) == \
        (0.25, 30, -0.4, 4.5, 2)
    assert store.family_trials("v1") == {"F1": 2, "F2": 1}


def test_gate_cells_count_the_trials_of_each_family():
    result = stats.gate_cells(trades(), BT)
    symbol_cells = [c for c in result["cells"] if c["scope"] == "SYMBOL"]
    assert symbol_cells and all(c["family_trials"] == len(symbol_cells) for c in result["cells"])
    assert all(c.get("sr_n") for c in symbol_cells)


def test_family_trial_stats_counts_old_rows_without_a_sharpe():
    rows = [{"family": "F", "development": {"sr_session": 0.1}}, {"family": "F", "development": {"t_stat": 2.0}},
            {"family": "F", "development": "2024-01-01..2024-06-30"}, {"family": "G", "development": {"sr_session": 0.3}}]
    assert family_trial_stats(rows) == {"F": {"trials": 3, "sharpes": [0.1]}, "G": {"trials": 1, "sharpes": [0.3]}}


def test_certification_stores_and_grades_every_development_cell_without_changing_the_verdict():
    rows = trades()
    plain = certify(rows, GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1", lambda k: None)
    prior = {"INTRADAY_BREAKDOWN": {"trials": 41, "sharpes": [0.05, -0.02, 0.11]}}
    graded = certify(rows, GATE, BT["gate_cache"], load_validation(), LIBRARY, "v1", lambda k: None,
                     prior_family=prior, family_cells={"INTRADAY_BREAKDOWN": 500})
    assert [c["status"] for c in graded["cells"]] == [c["status"] for c in plain["cells"]]   # verdicts unchanged
    cell = [c for c in graded["cells"] if c.get("development")][0]
    dev = cell["development"]
    assert dev["sr_n"] >= 3 and dev["sr_session"] is not None and dev["sr_kurtosis"] is not None
    block = dev["dsr_family"]
    assert block["trials"] == 500 and "gate cache cells" in block["trials_basis"]   # the larger count is used
    # V[SR] over the family's 3 prior trial Sharpes and this run's one
    assert block["sharpe_variance"] == pytest.approx(variance([0.05, -0.02, 0.11, dev["sr_session"]]), abs=1e-6)
    assert dev["dsr_grade"] == block["grade"] and block["threshold"] == 0.95
    # the trial ledger row keeps the moments and the family count; the certification record keeps the grade
    ledger = [r for r in graded["trial_ledger"] if r["family"] == "INTRADAY_BREAKDOWN"][0]
    assert ledger["family_trials"] == 500 and ledger["development"]["sr_session"] == dev["sr_session"]
    assert graded["records"][0]["verdict"] == plain["records"][0]["verdict"]
    assert graded["records"][0]["dev"]["dsr_grade"] == block["grade"]
    families = graded["dsr_families"]
    assert [f["family"] for f in families] == ["INTRADAY_BREAKDOWN"] and families[0]["grade"] == block["grade"]
    text = format_report({"config_version": "v1", "certification": {**graded, "recorded": 1}, "cells": [],
                          "track_record": {}})
    assert "deflated Sharpe by family (report only, never a gate; below 0.95 = no proven edge" in text
    assert f"DSR {block['dsr']}" in text and f"N 500) -> {block['grade']}" in text


def test_the_family_row_is_its_best_cell_and_an_unmeasured_family_has_no_proven_edge():
    def entry(family, side, dsr_value):
        block = ({"state": "OK", "dsr": dsr_value, "grade": DSR_PASS if dsr_value >= 0.95 else DSR_NO_EDGE}
                 if dsr_value is not None else {"state": "UNAVAILABLE", "grade": DSR_NO_EDGE, "reason": "few sessions"})
        return {"family": family, "side": side, "market_regime": "ALL", "layer": "L", "status": "DEVELOPMENT_FAIL",
                "development": {"dsr_family": block}}
    rows = dsr_families([entry("A", "CE", 0.59), entry("A", "PE", 0.97), entry("B", "CE", None),
                         {"family": "C", "side": "CE", "market_regime": "ALL", "layer": "L", "status": "UNPROVEN_FAMILY"}])
    assert [(r["family"], r["side"], r["grade"]) for r in rows] == [("A", "PE", DSR_PASS), ("B", "CE", DSR_NO_EDGE)]
