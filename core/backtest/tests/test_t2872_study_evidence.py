"""T-2872: the Backtest page's read (GET /api/ideas/backtest/families) carries one attempted-trial count across every
study and certification attempt, the yearly trial budget and the holdouts already read. Before, the count and the
budget existed only in the trial ledger's CLI (``python -m backtest.trial_ledger budget``) and no page read had them.
Fixture ledgers in a temporary folder (the committed holdout ledger is a per-test copy, conftest); no clock, no network."""
from __future__ import annotations

import json

from backtest import trial_ledger as tl
from backtest.core import holdout_once


def _rows(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_one_count_and_the_yearly_budget_across_studies():
    trials = ([{"family": "STAGED", "evaluated_at": "2026-10-25", "source": "STUDY"}] * 16
              + [{"family": "INTRADAY", "evaluated_at": "2026-11-01", "source": "CERTIFY"}] * 3
              + [{"family": "STAGED", "evaluated_at": "2025-06-01", "source": "STUDY"}])
    spent = [{"spent_at": "2026-11-05", "prereg_file": "a.json", "digest": "d1", "detail": {"ticket": "T-2736"}}]
    got = tl.study_evidence(trials, spent, 15)
    assert got["attempted_trials"] == 20 and got["by_source"] == {"CERTIFY": 3, "STUDY": 17}
    assert got["years"] == [
        {"year": "2025", "trials": 1, "families": 1, "budget": 15, "over_budget_families": 0},
        {"year": "2026", "trials": 19, "families": 2, "budget": 30, "over_budget_families": 1}]
    assert [c["family"] for c in got["budget"]["over_budget"]] == ["STAGED"]
    assert got["holdouts_spent"] == 1 and got["holdouts"][0]["ticket"] == "T-2736"
    assert got["note"] == "warning only: never a gate"


def test_no_budget_set_is_stated():
    got = tl.study_evidence([{"family": "X", "evaluated_at": "2026-01-01"}], [], None)
    assert got["attempted_trials"] == 1 and got["budget"]["state"] == "UNAVAILABLE" and got["years"] == []


def test_the_files_on_disk_are_read_and_a_new_row_is_counted(tmp_path, monkeypatch):
    runtime = tmp_path / "backtest" / "trials.jsonl"
    register = tmp_path / "research_trials.jsonl"
    _rows(runtime, [{"family": "STAGED", "evaluated_at": "2026-11-01", "source": "CERTIFY"}])
    _rows(register, [{"family": "STAGED", "evaluated_at": "2026-10-25", "source": "STUDY"}] * 2)
    _rows(holdout_once.LEDGER, [{"spent_at": "2026-11-05", "prereg_file": "p.json", "digest": "d", "detail": {}}])
    monkeypatch.setattr(tl, "STUDY_REGISTER", register)
    monkeypatch.setattr(tl, "SEARCHES", tmp_path / "no_searches.jsonl")   # T-3363: the shown count is the one count (searches too)
    got = tl.study_evidence_now(tmp_path)
    assert got["state"] == "OK" and got["attempted_trials"] == 3 and got["holdouts_spent"] == 1
    tl.append_jsonl(runtime, [{"family": "STAGED", "evaluated_at": "2026-11-02", "source": "CERTIFY"}])
    assert tl.study_evidence_now(tmp_path)["attempted_trials"] == 4


def test_an_unreadable_ledger_is_stated(tmp_path, monkeypatch):
    def broken(root=None):
        raise OSError("no disk")
    monkeypatch.setattr(tl, "ledger_path", broken)
    got = tl.study_evidence_now(tmp_path)
    assert got == {"state": "UNAVAILABLE", "reason": "trial ledger unreadable (OSError)"}


def test_the_backtest_page_read_carries_the_study_evidence(monkeypatch):
    from ideas import backtest_freshness, backtest_summary as bs
    monkeypatch.setattr(backtest_freshness, "current_cached", lambda: {"state": "OK"})
    monkeypatch.setattr(tl, "study_evidence_now", lambda root=None: {"state": "OK", "attempted_trials": 7})
    got = bs._with_freshness({"state": "OK", "families": []})
    assert got["study_evidence"] == {"state": "OK", "attempted_trials": 7}
