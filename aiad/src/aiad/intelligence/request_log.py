"""Request log: every service-client request with the evidence it sent, the provider/model that answered,
timing and the answer, so a person can see exactly what the AI was given and what it said (board T-134).

Retention (user decision 4 Oct, R-070): full detail (evidence sent and answer) for AIAD_REQUEST_DETAIL_DAYS
(default 30; 90 on the RTX 2060 machine, 30 on the RTX 5070 Ti). After that a row is compacted, not deleted:
the evidence and answer text are dropped and a small summary (time, client, capability, model, timing, status,
attempt path) is kept so long-term accuracy can still be studied. Contexts were already checked for credentials
before any model call.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

MAX_CONTEXT_CHARS = 60_000
KEEP_DAYS = 30
COMPACTED = '{"compacted": true}'


def detail_days() -> int:
    try:
        return max(1, int(os.environ.get("AIAD_REQUEST_DETAIL_DAYS", KEEP_DAYS)))
    except ValueError:
        return KEEP_DAYS


def compact_old(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Drop evidence/answer text of rows older than the detail window; keep the summary columns."""
    cutoff = ((now or datetime.now(UTC)) - timedelta(days=detail_days())).isoformat()
    rows = conn.execute("SELECT id, result_json FROM intelligence_requests WHERE created_at < ? AND context_json != ?",
                        (cutoff, COMPACTED)).fetchall()
    for row_id, result_json in rows:
        try:
            result = json.loads(result_json or "null") or {}
        except ValueError:
            result = {}
        summary = {"compacted": True, "status": result.get("status"), "model_path": result.get("model_path"),
                   "usage": result.get("usage"), "warnings": (result.get("warnings") or [])[:3]}
        conn.execute("UPDATE intelligence_requests SET context_json=?, result_json=? WHERE id=?",
                     (COMPACTED, json.dumps(summary, default=str), row_id))
    return len(rows)


def _now() -> str:
    return datetime.now(UTC).isoformat()


def start(conn: sqlite3.Connection, client: str, req: Any, priority: str) -> int:
    context = json.dumps(req.context, default=str)[:MAX_CONTEXT_CHARS]
    cur = conn.execute(
        "INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status, context_json) "
        "VALUES (?,?,?,?,?,?,?)", (_now(), client, req.request_id, f"{req.domain}/{req.task}", priority, "running", context))
    conn.commit()
    return int(cur.lastrowid)


def finish(conn: sqlite3.Connection, row_id: int, result: dict[str, Any] | None, error: str | None = None) -> None:
    path = (result or {}).get("model_path") or []
    winner = next((p for p in reversed(path) if p.get("outcome") == "pass"), path[-1] if path else {})
    conn.execute(
        "UPDATE intelligence_requests SET finished_at=?, status=?, model=?, location=?, seconds=?, result_json=? WHERE id=?",
        (_now(), (result or {}).get("status") or ("error" if error else "unknown"), winner.get("model_id"),
         winner.get("location", "local"), ((result or {}).get("usage") or {}).get("seconds"),
         json.dumps(result if result is not None else {"error": error}, default=str), row_id))
    compact_old(conn)
    conn.commit()


def recent(conn: sqlite3.Connection, limit: int = 50, request_id: int | None = None) -> list[dict[str, Any]]:
    cols = ("id", "created_at", "finished_at", "client", "request_id", "capability", "priority", "status", "model",
            "location", "seconds", "context_json", "result_json")
    query = f"SELECT {', '.join(cols)} FROM intelligence_requests"
    rows = (conn.execute(query + " WHERE id=?", (request_id,)) if request_id is not None
            else conn.execute(query + " ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),))).fetchall()
    out = []
    for row in rows:
        item = dict(zip(cols, row))
        item["context"] = json.loads(item.pop("context_json") or "{}") if request_id is not None else None
        result = json.loads(item.pop("result_json") or "null")
        item["result"] = result if request_id is not None else None
        item["model_path"] = (result or {}).get("model_path") if isinstance(result, dict) else None
        item["warnings"] = ((result or {}).get("warnings") or [])[:3] if isinstance(result, dict) else []
        out.append(item)
    return out
