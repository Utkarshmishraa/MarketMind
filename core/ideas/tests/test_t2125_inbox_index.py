"""T-2125 index audit, approval inbox (decisions database). Reads captured from the real Inbox methods (sqlite3 trace,
parameters expanded) on the schema Inbox.initialize() builds. Measured on a 10,000-row test copy (best of 7, /dev/shm):

  items() newest 50, no filter           3.98 ms SCAN + TEMP B-TREE -> walk of inbox_time under LIMIT, no sort
  items(status=PENDING_APPROVAL)         1.56 ms SEARCH inbox_status + TEMP B-TREE -> SEARCH inbox_status_time, no sort
  select() approval queue (one status)   1.01 ms SEARCH inbox_status + TEMP B-TREE -> SEARCH inbox_status_time, no sort
"""
from __future__ import annotations

import sqlite3

from ideas.inbox import Inbox
from shared.observability import sqlite_pool


def _plan(conn: sqlite3.Connection, sql: str) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql))


def _captured(monkeypatch, call) -> str:
    seen: list[str] = []
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(seen.append)
        return conn

    sqlite_pool.close_all()   # T-2930: the inbox reads on the thread's pooled connection; reopen it traced
    monkeypatch.setattr(sqlite3, "connect", connect)
    call()
    monkeypatch.setattr(sqlite3, "connect", real)
    sqlite_pool.close_all()
    # T-2195: the rows come as one JSON row (ideas.sqlite_rows.rows_at_once); its inner read is planned with it
    found = [s for s in seen if s.startswith("SELECT json_group_array(json_array(_n,") and " FROM notification_inbox" in s]
    assert len(found) == 1, seen
    return found[0]


def test_inbox_reads_in_event_time_order_without_a_sort(tmp_path, monkeypatch):
    inbox = Inbox(tmp_path / "inbox.sqlite3")
    inbox.initialize()
    newest = _captured(monkeypatch, lambda: inbox.items(limit=50))
    pending = _captured(monkeypatch, lambda: inbox.items(status="PENDING_APPROVAL", limit=50))
    queue = _captured(monkeypatch, lambda: inbox.select(statuses=["PENDING_APPROVAL"], categories=["OPTION_IDEA"]))
    conn = sqlite3.connect(inbox.database_path)
    plans = {"newest": _plan(conn, newest), "pending": _plan(conn, pending), "queue": _plan(conn, queue)}
    conn.close()
    assert "inbox_time" in plans["newest"], plans
    assert "inbox_status_time" in plans["pending"] and "inbox_status_time" in plans["queue"], plans
    for plan in plans.values():
        # an ordered walk of an index under LIMIT reads "SCAN ... USING INDEX"; a full table scan has no index
        assert "notification_inbox" not in [step.strip().removeprefix("SCAN ") for step in plan.split("|")], plans
        assert "TEMP B-TREE" not in plan, plans
