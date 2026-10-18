"""Index audit (owner, 18 Oct 2026: "we must index our database so fast retrieval is possible").

Measured on a read-only copy of the live orchestrator.sqlite3 (immutable=1, .backup into RAM; best of 7, so the real
Windows bind mount is slower still). Tables are still small, so the gain is mostly "no longer a full scan of an
append-only log"; the plans are what the tests pin.

  idea_events (742 rows)       WHERE idea_id=? / IN (...)  was SCAN idea_events (0.03-0.10 ms) -> SEARCH idea_events_idea
                               (0.00-0.06 ms); the `ORDER BY at, rowid` form walked the whole `at` index before.
  notification_inbox (782)     alert-service backfill WHERE received_at >= ? ORDER BY received_at, rowid
                               1.07 ms (SCAN + TEMP B-TREE) -> 0.74 ms (SEARCH inbox_received, no sort)
"""
from __future__ import annotations

import sqlite3

from orchestrator.ideas.store import IdeaStore
from orchestrator.inbox import Inbox


def _plan(conn: sqlite3.Connection, sql: str, args=()) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_idea_events_are_found_by_idea_id_through_an_index(tmp_path):
    path = tmp_path / "ideas.sqlite3"
    IdeaStore(path, "REPLAY").initialize()
    conn = sqlite3.connect(path)
    by_idea = _plan(conn, "SELECT event_id FROM idea_events WHERE idea_id=? ORDER BY rowid", ("i1",))
    timeline = _plan(conn, "SELECT type, at, price FROM idea_events WHERE idea_id=? ORDER BY at, rowid", ("i1",))
    many = _plan(conn, "SELECT * FROM idea_events WHERE idea_id IN (?, ?)", ("i1", "i2"))
    conn.close()
    for plan in (by_idea, timeline, many):
        assert "idea_events_idea" in plan, plan
    assert "SCAN idea_events" not in by_idea + many


def test_inbox_backfill_reads_by_received_at_without_a_sort(tmp_path):
    path = tmp_path / "inbox.sqlite3"
    Inbox(path).initialize()
    conn = sqlite3.connect(path)
    plan = _plan(conn, "SELECT * FROM notification_inbox WHERE received_at >= ? ORDER BY received_at, rowid",
                 ("2026-10-18",))
    conn.close()
    assert "inbox_received" in plan and "TEMP B-TREE" not in plan, plan
