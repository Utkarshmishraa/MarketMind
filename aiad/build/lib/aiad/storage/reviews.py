"""Reviewer decisions and supervisor sign-offs. Trust is never inferred from silence:
a sign-off exists only if a named person/agent recorded it, and it can be revoked."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

REVIEWERS_NOT_ALLOWED_TO_SELF_SIGN = frozenset({"qwen", "local", "model"})


def _now() -> str:
    return datetime.now(UTC).isoformat()


def add_review(
    conn: sqlite3.Connection, observation_id: int, reviewer: str, decision: str, note: str = ""
) -> int:
    if decision not in {"pass", "fail"}:
        raise ValueError("decision must be 'pass' or 'fail'")
    if reviewer.strip().lower() in REVIEWERS_NOT_ALLOWED_TO_SELF_SIGN:
        raise ValueError("a local model cannot review its own work")
    if conn.execute(
        "SELECT 1 FROM capability_observations WHERE id = ?", (observation_id,)
    ).fetchone() is None:
        raise ValueError(f"no observation #{observation_id}")
    with conn:
        # One current verdict per reviewer per run: a repeat review replaces, it does not stack.
        existing = conn.execute(
            "SELECT id FROM observation_reviews WHERE observation_id = ? AND reviewer = ? COLLATE NOCASE",
            (observation_id, reviewer.strip()),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE observation_reviews SET reviewed_at = ?, decision = ?, note = ? WHERE id = ?",
                (_now(), decision, note, existing[0]),
            )
            return int(existing[0])
        cur = conn.execute(
            "INSERT INTO observation_reviews (observation_id, reviewed_at, reviewer, decision, note)"
            " VALUES (?, ?, ?, ?, ?)",
            (observation_id, _now(), reviewer.strip(), decision, note),
        )
    return int(cur.lastrowid or 0)


def add_signoff(
    conn: sqlite3.Connection, model_key: str, category: str, signed_by: str, note: str = ""
) -> int:
    if signed_by.strip().lower() in REVIEWERS_NOT_ALLOWED_TO_SELF_SIGN:
        raise ValueError("a local model cannot sign off its own category")
    with conn:
        cur = conn.execute(
            "INSERT INTO category_signoffs (signed_at, model_key, task_category, signed_by, note)"
            " VALUES (?, ?, ?, ?, ?)",
            (_now(), model_key, category, signed_by, note),
        )
    return int(cur.lastrowid or 0)


def revoke_signoff(conn: sqlite3.Connection, model_key: str, category: str) -> int:
    with conn:
        cur = conn.execute(
            "UPDATE category_signoffs SET revoked_at = ? "
            "WHERE model_key = ? AND task_category = ? AND revoked_at IS NULL",
            (_now(), model_key, category),
        )
    return cur.rowcount
