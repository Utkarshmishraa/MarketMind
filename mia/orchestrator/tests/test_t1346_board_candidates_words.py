"""T-1346 (live 29 Oct): the alert-review board said tuning candidates were 'NOT_BUILT, phase 2: not built yet' although
the nightly search runs. The board now reports what the search stored, in plain words."""
from __future__ import annotations

import json

from orchestrator import alert_review as ar
from orchestrator.alert_candidates import CandidateStore
from orchestrator.paper_ledger import PaperLedger


def _row(n: int, is_open: int) -> dict:
    return {"evaluation_id": f"e{n}", "candidate_id": f"c{n}", "tag": "WICK_ENTRY", "param": "p", "value_json": "1",
            "evaluated_at": f"2026-10-2{n}T02:05:00+05:30", "params_version": "v", "verdict": "PASS" if is_open else "FAIL",
            "open": is_open, "holdout_sessions": json.dumps([]), "holdout_trades": 0, "result_json": "{}"}


def test_no_ledger_and_nothing_open_say_nothing_to_decide(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.sqlite")
    summary = ar.candidates_summary(ledger)
    assert summary["status"] == "NONE_OPEN" and summary["open"] == 0
    assert "nothing to decide" in summary["note"] and "not built" not in summary["note"].lower()
    CandidateStore(ledger).append([_row(7, 0)])
    summary = ar.candidates_summary(ledger)
    assert summary["status"] == "NONE_OPEN" and summary["last_scored"] == "2026-10-27"
    assert "Last scored 2026-10-27." in summary["note"]


def test_an_open_candidate_is_counted_for_the_owner(tmp_path):
    ledger = PaperLedger(tmp_path / "paper.sqlite")
    CandidateStore(ledger).append([_row(7, 0), _row(8, 1)])
    summary = ar.candidates_summary(ledger)
    assert summary["status"] == "OPEN" and summary["open"] == 1
    assert summary["note"].startswith("1 candidate beat the current rules on held-back days")
    view = ar.board_view(ledger, 1)
    assert view["candidates"]["status"] == "OPEN"
