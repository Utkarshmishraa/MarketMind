"""T-2130 (index audit 29 Oct): Inbox.counts() groups by status with the T-365 provenance filter
(REPLAYED_INTO_LIVE rows hidden). Before, the filter made SQLite read every inbox row (payload and history JSON
included) to look at provenance. With inbox_status_provenance (status, provenance) the count is answered from the index
alone. The real statement is captured from counts() (sqlite3 trace) on the schema Inbox.initialize() builds; the
counts equal a plain Python count of the same rows. Old code: no such index, the plan reads the table."""
from __future__ import annotations

import sqlite3
from collections import Counter

from ideas.inbox import Inbox
from shared.observability import sqlite_pool

STATUSES = ("PENDING_APPROVAL", "ALERT_ONLY", "APPROVED", "LAPSED", "INFO_ONLY")


def _fill(inbox: Inbox) -> list[tuple[str, str | None]]:
    rows = []
    with sqlite3.connect(inbox.database_path) as conn:
        for n in range(300):
            status = STATUSES[n % len(STATUSES)]
            provenance = "REPLAYED_INTO_LIVE" if n % 7 == 0 else ("LIVE" if n % 3 == 0 else None)
            if status == "INFO_ONLY":
                provenance = "REPLAYED_INTO_LIVE"   # a status with ONLY hidden rows: absent from the default counts
            conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol, test,"
                         " title, message, payload_json, status, provenance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (f"e{n}", f"2026-10-29T09:{n % 60:02d}:00+05:30", None, "IDEAS", "OPTION_IDEA", "NIFTY", 0,
                          "t", "m", '{"idea_id": "x"}', status, provenance))
            rows.append((status, provenance))
    return rows


def _captured(monkeypatch, call):
    seen: list[str] = []
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.set_trace_callback(seen.append)
        return conn

    sqlite_pool.close_all()   # T-2930: the inbox reads on the thread's pooled connection; reopen it traced
    monkeypatch.setattr(sqlite3, "connect", connect)
    try:
        out = call()
    finally:
        monkeypatch.setattr(sqlite3, "connect", real)
        sqlite_pool.close_all()
    # T-2195: the grouped read is wrapped in one json_group_object row (ideas.sqlite_rows); the plan is the same query's
    found = [s for s in seen if "SELECT status, COUNT(*)" in s]
    assert len(found) == 1, seen
    return out, found[0]


def test_counts_read_only_the_index_and_match_the_rows(tmp_path, monkeypatch):
    inbox = Inbox(tmp_path / "inbox.sqlite3")
    inbox.initialize()
    rows = _fill(inbox)
    visible, sql = _captured(monkeypatch, inbox.counts)
    every, sql_all = _captured(monkeypatch, lambda: inbox.counts(include_quarantined=True))
    assert visible == dict(Counter(s for s, p in rows if p != "REPLAYED_INTO_LIVE"))
    assert every == dict(Counter(s for s, _ in rows))
    assert "INFO_ONLY" not in visible and every["INFO_ONLY"] == 60
    with sqlite3.connect(inbox.database_path) as conn:
        plans = [" | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + s)) for s in (sql, sql_all)]
    assert "USING COVERING INDEX inbox_status_provenance" in plans[0], plans
    assert "USING COVERING INDEX" in plans[1], plans   # without the filter any status-first index answers it
