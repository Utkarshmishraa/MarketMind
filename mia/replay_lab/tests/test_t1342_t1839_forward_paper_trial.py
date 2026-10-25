"""T-1342 / T-1839 forward paper trials: forward sessions only, recorded once, labelled PAPER TRIAL, variants exactly the
pre-registered ones. Old behaviour: no forward record existed, so the T-1590 / T-1342 replay results could never be
checked on new sessions. SIMULATED rows only; nothing reaches Kite or a live rule."""
import json
from datetime import date
from types import SimpleNamespace

import pytest

from replay_lab.tools import forward_paper_trial as fpt
from replay_lab.tools import payoff_shape_study, staged_activation_study


def test_trial_variants_are_the_pre_registered_ones():
    assert set(fpt.TRIALS["T-1839"]["variants"]) <= set(payoff_shape_study.VARIANTS)
    assert set(fpt.TRIALS["T-1342"]["variants"]) <= set(staged_activation_study.VARIANTS)
    assert all(t["start"] == "2026-10-26" for t in fpt.TRIALS.values())


def test_sessions_before_the_start_are_refused(tmp_path):
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-1839", "2026-10-23", "REAL_OPTION", {"B0 live rules": [10.0]})
    with pytest.raises(ValueError):
        fpt.record(tmp_path / "l.jsonl", "T-9999", "2026-10-26", "REAL_OPTION", {})
    assert not (tmp_path / "l.jsonl").exists()


def test_candidates_of_the_session_only_and_a_skip_is_no_trade():
    cands = [SimpleNamespace(session=date(2026, 10, 26), net=50.0), SimpleNamespace(session=date(2026, 10, 27), net=9.0)]
    fns = {"B0 live rules": lambda c: {"net": c.net}, "R1 T1 raised to 1.0R": lambda c: "no valid ladder"}
    assert fpt.from_candidates(cands, "2026-10-26", fns) == {"B0 live rules": [50.0], "R1 T1 raised to 1.0R": []}


def test_recorded_once_labelled_and_reported_against_the_baseline(tmp_path):
    ledger = tmp_path / "l.jsonl"
    day1 = {"B0 live rules": [100.0, -50.0], "R1 T1 raised to 1.0R": [120.0], "H2 static stop or 15:15 exit": [-40.0]}
    day2 = {"B0 live rules": [10.0], "R1 T1 raised to 1.0R": [30.0], "H2 static stop or 15:15 exit": [10.0]}
    assert fpt.record(ledger, "T-1839", "2026-10-26", "REAL_OPTION", day1) == 3
    assert fpt.record(ledger, "T-1839", "2026-10-26", "REAL_OPTION", day1) == 0          # idempotent
    fpt.record(ledger, "T-1839", "2026-10-27", "REAL_OPTION", day2)
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert all(r["label"] == fpt.LABEL and "PAPER TRIAL" in r["label"] for r in rows)
    rep = fpt.report(ledger)["trials"]["T-1839"]["layers"]["REAL_OPTION"]
    assert rep["B0 live rules"] == {"sessions": 2, "trades": 3, "net_per_trade": 20.0}
    assert rep["R1 T1 raised to 1.0R"]["session_diff_vs_baseline"] == 45.0              # (+70 + 20) / 2 sessions
