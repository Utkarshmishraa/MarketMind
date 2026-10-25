"""T-1346 phase 2: the owner's decisions on alert candidates, append-only (never a rule change, never an order).

A decision records what the owner chose for one OPEN candidate evaluation of the nightly search
(orchestrator/alert_candidates.py): APPROVE or REJECT, with a reason. APPROVE changes nothing live: it becomes a normal
ticket + gate + deploy (owner 22 Oct 2026 ~18:55: "proven winners come to me for one-click approval").

APPROVE is refused (fails closed) below the evidence bar: the candidate's holdout must hold at least
``validation.yaml minimum_sample.holdout_trades`` trades AND its forward PAPER track on live sessions at least
``minimum_sample.sessions`` sessions and ``minimum_sample.holdout_trades`` trades. The forward track is phase 3; until
it exists every APPROVE is refused with FORWARD_TRACK_MISSING (REJECT is always allowed).

Storage: ``tuning_decisions`` in its own side file next to the trading database (``<db stem>-tuning-decisions.sqlite3``,
orchestrator.side_stores), written by the decisions service's POST (behind the service token, T-1190); UPDATE and
DELETE are refused by triggers. GETs never create or write anything.
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from market_observability.sqlite_pool import pooled_connection
from orchestrator import clock as clk
from orchestrator.side_stores import SideStore, side_path

KIND = "tuning-decisions"
APPROVE, REJECT = "APPROVE", "REJECT"
SCHEMA = """
CREATE TABLE IF NOT EXISTS tuning_decisions (
  decision_id TEXT PRIMARY KEY, evaluation_id TEXT NOT NULL UNIQUE, candidate_id TEXT NOT NULL,
  decision TEXT NOT NULL CHECK (decision IN ('APPROVE','REJECT')), reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
  decided_at TEXT NOT NULL, evidence_json TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS tuning_decisions_no_update BEFORE UPDATE ON tuning_decisions
  BEGIN SELECT RAISE(ABORT, 'owner tuning decisions are append-only (T-1346)'); END;
CREATE TRIGGER IF NOT EXISTS tuning_decisions_no_delete BEFORE DELETE ON tuning_decisions
  BEGIN SELECT RAISE(ABORT, 'owner tuning decisions are append-only (T-1346)'); END;
"""


class DecisionError(Exception):
    def __init__(self, status: int, problem: str) -> None:
        super().__init__(problem)
        self.status, self.problem = status, problem


def path_of(trading_db: "str | Path") -> Path:
    return side_path(trading_db, KIND)


def decisions(trading_db: "str | Path") -> list[dict]:
    """Every recorded decision, read only (no file or table: none yet)."""
    path = path_of(trading_db)
    if not path.is_file():
        return []
    with pooled_connection(path, busy_ms=500, foreign_keys=False) as conn:
        conn.execute("PRAGMA query_only = ON")
        try:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tuning_decisions'").fetchone() \
                    is None:
                return []
            cur = conn.execute("SELECT * FROM tuning_decisions ORDER BY decided_at")
            names = [d[0] for d in cur.description]
            return [dict(zip(names, row)) for row in cur.fetchall()]
        finally:
            conn.execute("PRAGMA query_only = OFF")


def decided_ids(trading_db: "str | Path") -> set[str]:
    return {d["evaluation_id"] for d in decisions(trading_db)}


def approve_block(row: dict, validation: dict) -> str | None:
    """Why APPROVE is refused for this candidate evaluation (None = allowed)."""
    minimum = validation.get("minimum_sample") or {}
    trades, sessions = int(minimum["holdout_trades"]), int(minimum["sessions"])
    if int(row.get("holdout_trades") or 0) < trades:
        return f"BELOW_MINIMUM_SAMPLE: {row.get('holdout_trades')} holdout trades < {trades}"
    forward = (json.loads(row.get("result_json") or "{}") or {}).get("forward")
    if not forward:
        return "FORWARD_TRACK_MISSING: no forward paper track on live sessions yet (phase 3)"
    if int(forward.get("sessions") or 0) < sessions or int(forward.get("trades") or 0) < trades:
        return (f"BELOW_MINIMUM_SAMPLE: forward {forward.get('sessions')} sessions / {forward.get('trades')} trades "
                f"< {sessions} / {trades}")
    return None


def candidates_view(trading_db: "str | Path", ledger, validation: dict | None = None) -> dict:
    """GET body: the OPEN candidates (with whether APPROVE is allowed and why not) and every decision."""
    from orchestrator.alert_candidates import LABEL, CandidateStore, validation_rules
    validation = validation or validation_rules()
    done = decisions(trading_db)
    rows = []
    for row in CandidateStore(ledger).open_rows({d["evaluation_id"] for d in done}):
        block = approve_block(row, validation)
        rows.append({"evaluation_id": row["evaluation_id"], "candidate_id": row["candidate_id"], "tag": row["tag"],
                     "param": row["param"], "value": json.loads(row["value_json"]), "evaluated_at": row["evaluated_at"],
                     "holdout_trades": row["holdout_trades"], "result": json.loads(row["result_json"]),
                     "approve_allowed": block is None, "approve_blocked_reason": block})
    return {"label": LABEL, "candidates": rows, "decisions": done,
            "note": "Approve records your decision only; the change then goes through a ticket, the gate and a deploy."}


def decide(trading_db: "str | Path", ledger, body: dict, validation: dict | None = None,
           now: datetime | None = None) -> dict:
    """POST: record one owner decision (append-only). Refuses unknown / already decided / not open candidates, an
    empty reason, and an APPROVE below the evidence bar."""
    from orchestrator.alert_candidates import CandidateStore, validation_rules
    validation = validation or validation_rules()
    evaluation_id = str((body or {}).get("evaluation_id") or "").strip()
    decision = str((body or {}).get("decision") or "").strip().upper()
    reason = str((body or {}).get("reason") or "").strip()
    if not evaluation_id or decision not in (APPROVE, REJECT) or not reason:
        raise DecisionError(422, "evaluation_id, decision (APPROVE or REJECT) and a reason are required")
    done = decided_ids(trading_db)
    if evaluation_id in done:
        raise DecisionError(409, "this candidate already has a decision; decisions are never changed")
    row = next((r for r in CandidateStore(ledger).open_rows(done) if r["evaluation_id"] == evaluation_id), None)
    if row is None:
        raise DecisionError(404, "no open candidate with this evaluation_id")
    if decision == APPROVE and (block := approve_block(row, validation)):
        raise DecisionError(409, block)
    record = {"decision_id": uuid.uuid4().hex, "evaluation_id": evaluation_id, "candidate_id": row["candidate_id"],
              "decision": decision, "reason": reason, "decided_at": (now or clk.now()).isoformat(),
              "evidence_json": json.dumps({"holdout_trades": row["holdout_trades"], "verdict": row["verdict"]},
                                          sort_keys=True)}
    with SideStore(path_of(trading_db), SCHEMA).connect() as conn:
        conn.execute("INSERT INTO tuning_decisions (decision_id, evaluation_id, candidate_id, decision, reason, "
                     "decided_at, evidence_json) VALUES (:decision_id, :evaluation_id, :candidate_id, :decision, "
                     ":reason, :decided_at, :evidence_json)", record)
    return record
