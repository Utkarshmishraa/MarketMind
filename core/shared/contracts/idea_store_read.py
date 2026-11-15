"""T-3022: the stored idea rows the after-close research jobs read from the ideas store, SELECT only.

The ideas service owns the store and its schema (ideas.ideas.store.IdeaStore writes it, migrates it and serves its full
read model). The backtest jobs that only need an idea's stored payload and when its last event happened read those
facts here instead of running the service's store in their own process: the same rows IdeaStore.ideas returns (the
stored payload, quarantined REPLAYED_INTO_LIVE ideas left out, voided events skipped, newest entry first), on this
thread's pooled connection (WAL + busy_timeout), never a write. A table the database never got reads as nothing stored.
The caller names the database (the ideas owner's path); this module never chooses one."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

# one idea = one lifecycle (ADR-10 / FT-08): an idea in one of these statuses is frozen. T-361 (H-002 / H-004): a
# pending idea cancelled before entry and an idea withdrawn because later passes no longer derive its trigger are
# terminal too. The ideas store reads this set (one home).
IDEA_TERMINAL_STATUS = frozenset({"CLOSED", "EXPIRED", "CANCELLED", "WITHDRAWN"})
_CHUNK = 500


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def session_ideas(database: Path, session: str) -> list[dict]:
    """The stored payload of every idea opened in ``session`` (IST trading date, YYYY-MM-DD), newest entry first, as
    IdeaStore.ideas(session=..., events="none") stores it; quarantined ideas left out. [] when nothing is stored."""
    from shared.observability.sqlite_pool import pooled_connection
    with pooled_connection(Path(database)) as conn:
        tables = _tables(conn)
        if "ideas" not in tables:
            return []
        where = "opened_session=?"
        if "idea_quarantine" in tables:
            where += " AND idea_id NOT IN (SELECT idea_id FROM idea_quarantine)"
        rows = conn.execute(f"SELECT payload_json FROM ideas WHERE {where} ORDER BY entry_at DESC, idea_id",
                            (session,)).fetchall()
    return [json.loads(r[0]) for r in rows]


def last_event_at(database: Path, idea_ids: list[str]) -> dict[str, str]:
    """{idea_id: ``at`` of its last stored event} (events in stored order: at, rowid; voided events skipped, as the
    ideas read model skips them). An idea with no event is absent."""
    from shared.observability.sqlite_pool import pooled_connection
    ids = sorted(set(idea_ids))
    out: dict[str, str] = {}
    if not ids:
        return out
    with pooled_connection(Path(database)) as conn:
        if "idea_events" not in _tables(conn):
            return out
        live = " AND void_reason IS NULL" if "void_reason" in _columns(conn, "idea_events") else ""
        for start in range(0, len(ids), _CHUNK):
            chunk = ids[start:start + _CHUNK]
            for idea_id, at in conn.execute(f"SELECT idea_id, at FROM idea_events WHERE idea_id IN"
                                            f" ({','.join('?' * len(chunk))}){live} ORDER BY idea_id, at, rowid",
                                            chunk):
                out[idea_id] = at
    return out
