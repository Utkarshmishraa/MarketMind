"""T-3716 (workstream C, smallest slice): every AI read leaves one row, and what happened next is recorded on it for scoring.

Table ``ai_reads`` (aiad.sqlite3). A row is written for every Ask turn (``ask.remember``): which feature, which provider
and model, whether the AI or MarketMind's own code wrote what was shown (``shown_by``), and how it ended: ``answered``
(every sentence shown passed its checks), ``withheld`` (a sentence failed the figure or words check and was not shown) or
``failed`` (no answer, or one cut off). Unlike ``ask_messages`` (a conversation, deleted after its retention window) this is
the RECORD: it holds no question or answer text, only the facts needed to score the AI, and no retention job deletes it.

``set_outcome`` records what happened next on a read that makes a claim that can come true or not (a pullback read, a
second opinion); it is written once, never changed, and a read with no outcome is counted apart as not scored yet. Nothing
here scores an explanation as right or wrong: an Ask answer has no outcome, its measure is the figure check
("answers checked exact x of n": the AI's own answers whose every sentence passed, of all the AI's answers).

``summary`` is the honest record per feature and provider: a bad record shows exactly as a good one, an empty one says so.
Reading and counting only; nothing here approves a trade, places an order or changes a gate."""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from typing import Any

ANSWERED, WITHHELD, FAILED = "answered", "withheld", "failed"
AI, CODE = "ai", "code"
WITHHELD_PREFIX = "The rest of the answer was withheld"   # ask.WITHHELD_*: a sentence failed its check
NO_RECORD = "AI reads: no record yet"
LABEL = "AI reads, counted read by read (an explanation has no outcome; it is measured by its figure check)"


def _iso(at: datetime | None) -> str:
    return (at or datetime.now(UTC)).astimezone(UTC).isoformat()


def status_of(sentences: int, reason: str | None) -> str:
    """How a read ended: withheld by a check, failed (nothing shown or cut off), else answered."""
    if reason and reason.startswith(WITHHELD_PREFIX):
        return WITHHELD
    return FAILED if reason or sentences == 0 else ANSWERED


def record(conn: sqlite3.Connection, feature: str, *, provider: str | None, model: str | None, subject: str | None,
           sentences: int, reason: str | None, shown_by_code: bool = False, now: datetime | None = None,
           read_id: str | None = None,
           claim: dict[str, Any] | None = None) -> str:
    """Write one read and return its id. ``reason``: why something was not shown (a failed check, a failed or cut run).
    ``claim``: what the read says will happen, when it can be scored later. The caller commits."""
    rid = read_id or uuid.uuid4().hex
    conn.execute(
        "INSERT OR IGNORE INTO ai_reads (read_id, feature, subject, provider, model, shown_by, issued_at, status, reason,"
        " sentences, claim_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (rid, feature, subject, provider, model, CODE if shown_by_code else AI, _iso(now),
         status_of(sentences, reason), reason, sentences, json.dumps(claim, default=str) if claim else None))
    return rid


def set_outcome(conn: sqlite3.Connection, read_id: str, outcome: dict[str, Any], now: datetime | None = None) -> bool:
    """What happened next, written once: False when the read does not exist or already has an outcome."""
    with conn:
        cursor = conn.execute("UPDATE ai_reads SET outcome_json=?, scored_at=? WHERE read_id=? AND outcome_json IS NULL",
                              (json.dumps(outcome, default=str), _iso(now), read_id))
    return cursor.rowcount == 1


def due(conn: sqlite3.Connection, feature: str, limit: int = 500) -> list[dict[str, Any]]:
    """Reads of a feature that make a claim and have no outcome yet: what the scoring job fills in."""
    rows = conn.execute("SELECT read_id, subject, provider, model, issued_at, claim_json FROM ai_reads "
                        "WHERE feature=? AND claim_json IS NOT NULL AND outcome_json IS NULL ORDER BY issued_at LIMIT ?",
                        (feature, limit)).fetchall()
    return [{"read_id": r[0], "subject": r[1], "provider": r[2], "model": r[3], "issued_at": r[4],
             "claim": json.loads(r[5])} for r in rows]


def checked_line(exact: int, total: int) -> str:
    """'answers checked exact 41 of 44' (the AI's own answers whose every sentence passed the figure and words checks, of
    every read it was asked), or the plain 'no AI answers yet'."""
    return f"answers checked exact {exact} of {total}" if total else "no AI answers yet"


def summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """Per feature, provider and model asked: reads, how the AI's own answer ended (answered / withheld by a check / failed),
    how many were shown as MarketMind's own sentences instead (``shown_by_code``), how many carry a claim and an outcome, and
    the figure check line. Every read counts; none is filtered, and a withheld answer shown by code is still withheld."""
    rows = conn.execute(
        "SELECT feature, COALESCE(provider, 'unknown'), COALESCE(model, ''), shown_by, status, COUNT(*), "
        "SUM(claim_json IS NOT NULL), SUM(outcome_json IS NOT NULL) FROM ai_reads "
        "GROUP BY feature, COALESCE(provider, 'unknown'), COALESCE(model, ''), shown_by, status").fetchall()
    groups: dict[tuple, dict[str, Any]] = {}
    for feature, provider, model, who, status, n, claims, scored in rows:
        g = groups.setdefault((feature, provider, model), {
            "feature": feature, "provider": provider, "model": model or None, "reads": 0, "shown_by_code": 0,
            "answered": 0, "withheld": 0, "failed": 0, "claims": 0, "scored": 0})
        g["reads"] += n
        g[status] += n
        g["claims"] += claims or 0
        g["scored"] += scored or 0
        g["shown_by_code"] += n if who == CODE else 0
    out = sorted(groups.values(), key=lambda g: (g["feature"], g["provider"], g["model"] or ""))
    for g in out:
        g["not_scored_yet"] = g["claims"] - g["scored"]
        g["checked_line"] = checked_line(g["answered"], g["reads"])
    return {"label": LABEL, "rows": out, "line": None if out else NO_RECORD}
