"""Request log: every service-client request with the evidence it sent, the provider/model that answered,
timing and the answer, so a person can see exactly what the AI was given and what it said (board T-134).

Kinds logged (T-117): intelligence capabilities (market/*), text generation (text/generate), knowledge
calls from host applications (knowledge/publish, knowledge/search, knowledge/purge), and analyses started
from AIAD's own UI (client "aiad-ui").

Retention (user decision 4 Oct, R-070): full detail (evidence sent and answer) for the request detail window,
then a row is compacted, not deleted: the evidence and answer text are dropped and a small summary (time,
client, capability, model, timing, status, attempt path) is kept so long-term accuracy can still be studied.
The window is AIAD_REQUEST_DETAIL_DAYS (installer: 7 on the RTX 2060 machine, 30 on the RTX 5070 Ti) unless
the user changed it from the Overview tab (T-159, stored in the database; see storage/runtime_settings.py).
Contexts were already checked for credentials before any model call.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from aiad.storage import runtime_settings

MAX_CONTEXT_CHARS = 60_000
KEEP_DAYS = runtime_settings.REQUEST_DETAIL_FALLBACK
COMPACTED = '{"compacted": true}'
KINDS = {"intelligence": ("market/",), "text": ("text/",), "knowledge": ("knowledge/",)}


def detail_days(conn: sqlite3.Connection | None = None) -> int:
    """The effective detail window: the UI value if one was set, else the environment, else 30."""
    return int(runtime_settings.request_detail_days(conn)["value"])


def _cutoff(days: int, now: datetime | None) -> str:
    return ((now or datetime.now(UTC)) - timedelta(days=days)).isoformat()


def compaction_preview(conn: sqlite3.Connection, days: int, now: datetime | None = None) -> dict[str, Any]:
    """What compacting with a `days` window would remove, without changing anything."""
    cutoff = _cutoff(days, now)
    count, chars, oldest, newest = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(LENGTH(context_json) + LENGTH(COALESCE(result_json, ''))), 0), "
        "MIN(created_at), MAX(created_at) FROM intelligence_requests WHERE created_at < ? AND context_json != ?",
        (cutoff, COMPACTED)).fetchone()
    by_capability = {cap: n for cap, n in conn.execute(
        "SELECT capability, COUNT(*) FROM intelligence_requests WHERE created_at < ? AND context_json != ? "
        "GROUP BY capability ORDER BY 2 DESC", (cutoff, COMPACTED))}
    return {"days": days, "cutoff": cutoff, "rows": int(count), "detail_bytes": int(chars),
            "oldest": oldest, "newest": newest, "by_capability": by_capability,
            "kept": "time, client, capability, status, model, seconds and the attempt path stay; "
                    "the evidence sent and the answer text are removed"}


def compact_old(conn: sqlite3.Connection, now: datetime | None = None, days: int | None = None) -> int:
    """Drop evidence/answer text of rows older than the detail window; keep the summary columns."""
    cutoff = _cutoff(days if days is not None else detail_days(conn), now)
    rows = conn.execute("SELECT id, result_json FROM intelligence_requests WHERE created_at < ? AND context_json != ?",
                        (cutoff, COMPACTED)).fetchall()
    for row_id, result_json in rows:
        try:
            result = json.loads(result_json or "null") or {}
        except ValueError:
            result = {}
        if not isinstance(result, dict):
            result = {}
        summary = {"compacted": True, "status": result.get("status"), "model_path": result.get("model_path"),
                   "usage": result.get("usage"), "warnings": (result.get("warnings") or [])[:3]}
        runtime = (result.get("data_quality") or {}).get("runtime")
        if runtime:   # T-3040: "the AI was off" stays readable on a compacted row
            summary["data_quality"] = {"runtime": runtime}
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


def record(conn: sqlite3.Connection, client: str, capability: str, context: dict[str, Any],
           result: dict[str, Any], *, status: str = "ok", seconds: float | None = None,
           request_id: str = "-") -> int:
    """One finished call that involves no model (knowledge publish/search/purge): logged in one step."""
    now = _now()
    cur = conn.execute(
        "INSERT INTO intelligence_requests (created_at, finished_at, client, request_id, capability, priority, status, "
        "model, location, seconds, context_json, result_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (now, now, client, request_id[:80], capability, "normal", status, None, "local",
         round(seconds, 3) if seconds is not None else None,
         json.dumps(context, default=str)[:MAX_CONTEXT_CHARS], json.dumps(result, default=str)[:MAX_CONTEXT_CHARS]))
    compact_old(conn)
    conn.commit()
    return int(cur.lastrowid)


def recent(conn: sqlite3.Connection, limit: int = 50, request_id: int | None = None, *, kind: str | None = None,
           status: str | None = None, client: str | None = None) -> list[dict[str, Any]]:
    cols = ("id", "created_at", "finished_at", "client", "request_id", "capability", "priority", "status", "model",
            "location", "seconds", "context_json", "result_json")
    query = f"SELECT {', '.join(cols)} FROM intelligence_requests"
    if request_id is not None:
        rows = conn.execute(query + " WHERE id=?", (request_id,)).fetchall()
    else:
        where, params = [], []
        if kind in KINDS:
            where.append("(" + " OR ".join("capability LIKE ?" for _ in KINDS[kind]) + ")")
            params += [p + "%" for p in KINDS[kind]]
        if status:
            where.append("status = ?")
            params.append(status)
        if client:
            where.append("client = ?")
            params.append(client)
        sql = query + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
        rows = conn.execute(sql, (*params, max(1, min(limit, 200)))).fetchall()
    out = []
    for row in rows:
        item = dict(zip(cols, row))
        compacted = item["context_json"] == COMPACTED
        item["context"] = json.loads(item.pop("context_json") or "{}") if request_id is not None else None
        result = json.loads(item.pop("result_json") or "null")
        item["compacted"] = compacted
        item["result"] = result if request_id is not None else None
        item["model_path"] = (result or {}).get("model_path") if isinstance(result, dict) else None
        item["warnings"] = ((result or {}).get("warnings") or [])[:3] if isinstance(result, dict) else []
        out.append(item)
    return out


def facets(conn: sqlite3.Connection) -> dict[str, Any]:
    """Counts for the Requests tab filters (all rows, including compacted ones)."""
    clients = {c: n for c, n in conn.execute("SELECT client, COUNT(*) FROM intelligence_requests GROUP BY client")}
    statuses = {s: n for s, n in conn.execute("SELECT status, COUNT(*) FROM intelligence_requests GROUP BY status")}
    kinds = {}
    for kind, prefixes in KINDS.items():
        kinds[kind] = conn.execute(
            "SELECT COUNT(*) FROM intelligence_requests WHERE " + " OR ".join("capability LIKE ?" for _ in prefixes),
            [p + "%" for p in prefixes]).fetchone()[0]
    return {"clients": clients, "statuses": statuses, "kinds": kinds}
