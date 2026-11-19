"""Option buying study: the paper ledger, research-library and forward-trial readers (owner 19 Nov 2026). Made-up rows in a temp database."""
from __future__ import annotations

import json
import sqlite3

import pytest

from backtest.research import buyer_sources as src


def test_paper_rows_keep_only_closed_option_buys_with_a_net_r(tmp_path):
    path = tmp_path / "ledger.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE paper_ledger (idea_id TEXT, session TEXT, family TEXT, kind TEXT, side TEXT, symbol TEXT, tradingsymbol TEXT, "
               "regime_label TEXT, entry_at TEXT, card_entry TEXT, entry_fill TEXT, entry_fill_basis TEXT, exit_fill_basis TEXT, outcome TEXT, "
               "status TEXT, exit_type TEXT, gross_r REAL, net_r REAL, gate_verdict TEXT, risk_points TEXT)")
    rows = [("a", "2026-11-02", "F", "OPTION", "BUY", "X", "X26NOVCE", "RANGE", "2026-11-02T10:00:00+05:30", "2.0", "2.1", "TAPE", "TAPE",
             "STOP_FIRST", "CLOSED", "STOP_HIT", -0.9, -1.0, "HOLD", "0.5"),
            ("b", "2026-11-02", "F", "OPTION", "BUY", "X", "X26NOVCE", "RANGE", "2026-11-02T10:00:00+05:30", "2.0", None, "TAPE", None,
             "OPEN", "OPEN", None, None, None, "HOLD", None),
            ("c", "2026-11-02", "F", "EQUITY", "BUY", "Y", "Y", "RANGE", "2026-11-02T10:00:00+05:30", "20", "20", "TAPE", "TAPE",
             "T1_BEFORE_STOP", "CLOSED", "TARGET_HIT", 1.0, 0.9, "HOLD", "2")]
    db.executemany("INSERT INTO paper_ledger VALUES (" + ",".join("?" * 20) + ")", rows)
    db.commit()
    db.close()
    got = src.paper_rows(path)
    assert len(got) == 1
    assert got[0]["layer"] == "PAPER_LIVE" and got[0]["net_r"] == -1.0 and got[0]["gross_r"] == -0.9
    assert got[0]["cost_r"] == pytest.approx(0.1) and got[0]["entry"] == 2.1
    assert got[0]["risk_frac"] == pytest.approx(0.5 / 2.1)   # the stop sits 24 % of the premium below the entry


def test_library_rows_carry_the_search_correction_and_both_halves():
    payload = {"development": {"lines": {"gap|liq": {"primary": {"all": {"n": 500, "days": 200, "mean": 0.12, "win_pct": 41.0, "t_trade": 2.1,
                                                                      "t_cluster": 1.9, "sr": 0.1},
                                                      "halves": {"first": {"mean": 0.2}, "second": {"mean": -0.01}}},
                                         "empty": {"all": {}}}}}}
    per_try = {"R1\tgap|liq\tprimary": {"t": 1.2, "beats_search": False}}
    rows = src.library_rows({"R1": payload}, per_try)
    assert len(rows) == 1
    row = rows[0]
    assert row["n"] == 500 and row["both_halves_positive"] is False and row["search_t"] == 1.2 and row["beats_search"] is False
    assert "not R" in row["unit"]


def test_forward_trials_sum_sessions_per_variant():
    lines = [json.dumps({"trial": "T", "variant": "B0", "layer": "REAL_OPTION", "n": 2, "net_total": 100.0, "nets": [150.0, -50.0]}),
             json.dumps({"trial": "T", "variant": "B0", "layer": "REAL_OPTION", "n": 1, "net_total": -20.0, "nets": [-20.0]})]
    got = src.forward_trials(lines)
    assert len(got) == 1 and got[0]["sessions"] == 2 and got[0]["n"] == 3 and got[0]["net_total"] == 80.0
    assert got[0]["win_pct"] == pytest.approx(33.33, abs=0.01) and "SIMULATED" in got[0]["label"]


def test_idea_outcomes_count_the_ideas_that_never_entered_and_why(tmp_path):
    path = tmp_path / "ideas.sqlite3"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE idea_outcome_records (kind TEXT, outcome TEXT, state TEXT)")
    db.executemany("INSERT INTO idea_outcome_records VALUES (?,?,?)",
                   [("OPTION", "NOT_ENTERED", "FILTERED_OUT"), ("OPTION", "NOT_ENTERED", "FILTERED_OUT"), ("OPTION", "NOT_ENTERED", "NEVER_TRIGGERED"),
                    ("OPTION", "STOP_FIRST", "STOP_HIT"), ("EQUITY", "NOT_ENTERED", "FILTERED_OUT")])
    db.commit()
    db.close()
    got = src.idea_outcomes(path)
    assert got["ideas"] == 4 and got["never_entered"] == 3 and got["never_entered_share"] == 0.75
    assert got["never_entered_by_state"] == {"FILTERED_OUT": 2, "NEVER_TRIGGERED": 1}


def test_library_summary_sets_the_t_counts_against_what_noise_gives():
    rows = [{"rule": "R", "line": "l", "reading": str(i), "t_cluster": t, "mean_net_pct": 0.1 if t > 0 else -0.1, "beats_search": t > 5}
            for i, t in enumerate([0.1, -0.3, 2.5, 3.2, 6.0, -2.2] + [0.5] * 994)]
    got = src.library_summary(rows)
    assert got["lines"] == 1000 and got["abs_t_ge_2"] == 4 and got["abs_t_ge_3"] == 2 and got["positive_t_ge_3"] == 2
    assert got["abs_t_ge_2_expected_if_noise"] == pytest.approx(45.5, abs=0.2) and got["abs_t_ge_3_expected_if_noise"] == pytest.approx(2.7, abs=0.1)
    assert got["beats_whole_search"] == ["R | l | 4"]
