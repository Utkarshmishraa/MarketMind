"""T-2130 (index audit 29 Oct): journal.load without event ids (an idea's process-notes click, the card-verdict and
trade-link reads) found the idea's inbox rows through ``json_extract(payload_json,'$.idea_id') IN (...)``: a scan of the
whole inbox decoding every payload. The inbox now indexes that expression (inbox_idea, Inbox.initialize) and the
readers use the one shared text (inbox.IDEA_ID_EXPR), so the read is an index search returning the same rows: the
idea's own cards and any other row naming the idea (an early-exit warning has its own event id). Built with
IdeaStore.initialize() and fake rows; the real statement is captured (sqlite3 trace). Old code: SCAN notification_inbox."""
from __future__ import annotations

import json
import sqlite3

from ideas import held_track
from ideas.ideas import journal
from ideas.ideas.store import IdeaStore
from shared.observability import sqlite_pool


def _row(conn, n: int, idea_id: str | None, event_id: str | None = None, category: str = "OPTION_IDEA") -> None:
    payload = {"event_type": "ENTRY_READY", "price": 1.0} | ({"idea_id": idea_id} if idea_id else {})
    conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol, test, title,"
                 " message, payload_json, status) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (event_id or f"ev-{n}", f"2026-10-29T09:{n % 60:02d}:00+05:30", None, "IDEAS", category, "NIFTY", 0,
                  "t", "m", json.dumps(payload), "PENDING_APPROVAL"))


def test_journal_finds_an_ideas_inbox_rows_by_index_with_the_same_rows(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        for n in range(400):
            _row(conn, n, f"idea-{n % 40}" if n % 5 else None)
        _row(conn, 900, "idea-7", event_id="early-exit:idea-7:w1", category="PERSONAL_TRADE")
    wanted = ["idea-7", "idea-8", "no-such-idea"]
    with store.connect() as conn:
        old = {i: [r["event_id"] for r in conn.execute(   # the old statement, per idea, in rowid order
            "SELECT event_id FROM notification_inbox WHERE json_extract(payload_json,'$.idea_id') IN (?) ORDER BY rowid",
            (i,))] for i in wanted}
    assert "early-exit:idea-7:w1" in old["idea-7"] and len(old["idea-7"]) == 11 and old["no-such-idea"] == []

    seen: list[str] = []
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(seen.append)
        return conn

    sqlite_pool.close_all()   # T-2930: the store reads on the thread's pooled connection; reopen it traced
    monkeypatch.setattr(sqlite3, "connect", connect)
    try:
        loaded = journal.load(store, wanted)
        held_track.held_ideas(store, wanted)   # the other reader of an idea's inbox rows (same expression)
    finally:
        monkeypatch.setattr(sqlite3, "connect", real)
        sqlite_pool.close_all()
    assert {i: [c["event_id"] for c in loaded[i]["cards"]] for i in wanted} == old
    journal_sql = [s for s in seen if s.startswith("SELECT rowid AS rid, * FROM notification_inbox WHERE")]
    held_sql = [s for s in seen if s.startswith("SELECT rowid, event_id, status, payload_json FROM notification_inbox")]
    assert len(journal_sql) == 1 and len(held_sql) == 1, seen
    with real(store.database_path) as conn:
        for statement in journal_sql + held_sql:
            plan = " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + statement))
            assert "inbox_idea" in plan and "SCAN notification_inbox" not in plan, plan
