"""T-1585: one trial ledger across certification, user strategies and replay studies, and the yearly trial budget
(warning only). SIMULATED rows; nothing here reads live data."""
from __future__ import annotations

import json

from replay_lab import trial_ledger as tl
from replay_lab.backtest import certify


def test_study_rows_count_every_non_baseline_variant_per_layer():
    rows = tl.study_rows("T-1590", "replay_lab.tools.payoff_shape_study", ["REAL_OPTION", "MODELLED"], "2026-10-25",
                         "abc123def456", "STAGED")
    from replay_lab.tools.payoff_shape_study import VARIANTS
    assert len(rows) == 2 * (len(VARIANTS) - 1)
    assert "B0 live rules" not in {r["variant"] for r in rows}            # the baseline is the live rule, not a trial
    assert {r["source"] for r in rows} == {"STUDY"} and {r["family"] for r in rows} == {"STAGED"}


def test_register_is_append_only_and_skips_rows_already_registered(tmp_path):
    path = tmp_path / "research_trials.jsonl"
    rows = tl.study_rows("T-1224", "replay_lab.tools.partial_booking_study", ["REAL_OPTION"], "2026-10-25", "v1", "STAGED")
    assert tl.register(rows, path) == len(rows)
    assert tl.register(rows, path) == 0                                    # same study, same config: not a new trial
    again = [{**r, "config_version": "v2"} for r in rows]
    assert tl.register(again, path) == len(rows)                           # a new config version is a new attempt
    assert len(tl.read_rows(path)) == 2 * len(rows)


def test_all_trials_is_runtime_ledger_plus_study_register_and_unreadable_lines_still_count(tmp_path):
    ledger, register = tmp_path / "backtest" / "trials.jsonl", tmp_path / "research_trials.jsonl"
    tl.append_numbered(ledger, {"family": "STAGED_BREAKOUT", "evaluated_at": "2026-10-01"})
    tl.append_numbered(ledger, {"family": "USER:x", "evaluated_at": "2026-10-02"})
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write("not json\n")
    tl.append_jsonl(register, [{"family": "STAGED", "evaluated_at": "2026-10-25"}])
    rows = tl.all_trials(ledger, register)
    assert len(rows) == 4 and [r.get("trial_number") for r in tl.read_rows(ledger)][:2] == [1, 2]


def test_budget_warns_per_family_and_year_and_is_never_a_gate():
    rows = [{"family": "STAGED", "evaluated_at": "2026-10-25"}] * 16 + [{"family": "STAGED", "evaluated_at": "2025-03-01"}]
    out = tl.budget(rows, 15)
    assert out["over_budget"] == [{"family": "STAGED", "year": "2026", "trials": 16, "budget": 15, "over": True}]
    assert out["note"] == "warning only: never a gate" and out["total"] == 17
    assert tl.budget(rows, None)["state"] == "UNAVAILABLE"


def test_committed_register_holds_this_queues_studies_and_certify_has_no_second_ledger_reader():
    rows = tl.read_rows(tl.STUDY_REGISTER)
    assert {"T-1224", "T-1228", "T-1590"} <= {r["ticket"] for r in rows}
    assert len({tuple(r.get(k) for k in tl.STUDY_KEY) for r in rows}) == len(rows)     # no duplicate trial
    assert all(json.dumps(r) and r["source"] == "STUDY" for r in rows)
    assert not hasattr(certify, "_ledger_rows") and not hasattr(certify, "_ledger_append")   # retired copies
