"""T-2300 / T-2195 / T-2274 / T-2623: the ideas list's ``rows`` step (store.ideas, 470-980 ms in session on 3-4 Nov)
and the inbox reads (inbox.items / counts / statuses, up to 480 ms for a few rows) waited on the GIL once per row.

CPython's sqlite3 releases the GIL around every sqlite3_step (one per row fetched) and must take it back before the
next row; while another thread runs Python code each take-back waits up to the 5 ms switch interval. On the 4 Nov
after-close copy, with one CPU-bound thread beside the read, the list read went from 35 ms alone to 2.7-3.9 s; the
same read in one step took 0.2-0.3 s with identical output. So these reads now fetch ONE row per query (a JSON array
of the rows, ideas.sqlite_rows) and take table / column facts from a schema cache.

Counted here (no timing): how many rows the reads pull from SQLite, through a counting connection factory."""
from __future__ import annotations

import json
import sqlite3

import pytest

from ideas.ideas.store import IdeaStore
from ideas.sqlite_rows import SchemaCache, rows_at_once

IDEAS, EVENTS_EACH, INBOX_ROWS = 40, 5, 60


class _CountingCursor:
    def __init__(self, cursor: sqlite3.Cursor, tally: list[int]) -> None:
        self._cursor, self._tally = cursor, tally

    def fetchone(self):
        row = self._cursor.fetchone()
        self._tally[0] += row is not None
        return row

    def fetchall(self):
        rows = self._cursor.fetchall()
        self._tally[0] += len(rows)
        return rows

    def __iter__(self):
        for row in self._cursor:
            self._tally[0] += 1
            yield row

    def __getattr__(self, name):
        return getattr(self._cursor, name)


@pytest.fixture
def counted(monkeypatch):
    tally = [0]

    class Counting(sqlite3.Connection):
        def execute(self, *args, **kwargs):
            return _CountingCursor(super().execute(*args, **kwargs), tally)

    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda *a, **k: real(*a, **{"factory": Counting, **k}))
    return tally


def _store(tmp_path) -> IdeaStore:
    store = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    store.initialize()
    conn = sqlite3.connect(store.database_path)
    for n in range(IDEAS):
        idea_id = f"idea-{n:03d}"
        entry = f"2026-11-04T{9 + n // 10:02d}:{n % 60:02d}:00+05:30"
        payload = {"idea_id": idea_id, "symbol": "RELIANCE", "status": "OPEN", "opened_session": "2026-11-04",
                   "entry_at": entry, "family": "F"}
        conn.execute("INSERT INTO ideas (idea_id, mode, symbol, status, opened_session, entry_at, updated_at,"
                     " payload_json) VALUES (?,?,?,?,?,?,?,?)",
                     (idea_id, "LIVE", "RELIANCE", "OPEN", "2026-11-04", entry, entry, json.dumps(payload)))
        for k in range(EVENTS_EACH):
            conn.execute("INSERT INTO idea_events (event_id, idea_id, mode, type, at, price, detail_json, message)"
                         " VALUES (?,?,?,?,?,?,?,?)",
                         (f"{idea_id}:{k}", idea_id, "LIVE", "IDEA" if k == 0 else "UPDATE", entry,
                          (0.1 + 0.2) * (k + 1), json.dumps({"k": k, "backtest_gate": {"n": k}}), f"m{k}"))
    for n in range(INBOX_ROWS):
        at = f"2026-11-04T04:{n % 60:02d}:00+00:00"
        conn.execute("INSERT INTO notification_inbox (event_id, received_at, event_at, source, category, symbol, test,"
                     " title, message, payload_json, status, segment) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (f"e{n:03d}", at, at if n % 3 else None, "ORCHESTRATOR", "IDEA", "RELIANCE", 0, "t", "m",
                      json.dumps({"idea_id": f"idea-{n % IDEAS:03d}"}),
                      "PENDING_APPROVAL" if n % 4 else "LAPSED", "FNO" if n % 2 else "STOCK"))
    conn.commit()
    conn.close()
    return store


def test_the_ideas_list_read_pulls_a_few_rows_not_one_per_idea_and_event(tmp_path, counted):
    store = _store(tmp_path)
    counted[0] = 0
    ideas = store.ideas(session="2026-11-04", events="compact", limit=500)
    assert len(ideas) == IDEAS and all(len(i["events"]) == EVENTS_EACH for i in ideas)
    # old: 40 idea rows + 200 event rows + table_info / sqlite_master scans (~280 rows); now one row per query
    assert counted[0] <= 16, counted[0]
    assert [i["idea_id"] for i in ideas] == [f"idea-{n:03d}" for n in reversed(range(IDEAS))]   # entry_at DESC
    assert [e["event_id"] for e in ideas[0]["events"]] == [f"idea-039:{k}" for k in range(EVENTS_EACH)]
    assert ideas[0]["events"][2]["price"] == (0.1 + 0.2) * 3   # a REAL comes back bit-identical
    assert "backtest_gate" in ideas[0]["events"][0]["detail"] and "backtest_gate" not in ideas[0]["events"][1]["detail"]


def test_the_inbox_reads_pull_one_row_per_query(tmp_path, counted):
    store = _store(tmp_path)
    counted[0] = 0
    items = store.inbox.items(None, None, 50)
    assert len(items) == 50 and counted[0] <= 6, counted[0]   # old: 50 rows + a 19-row table_info scan
    counted[0] = 0
    counts, pending = store.inbox.counts(), store.inbox.pending_by_segment()
    assert counts == {"PENDING_APPROVAL": 45, "LAPSED": 15} and pending == {"STOCK": 15, "FNO": 30}
    assert counted[0] <= 10, counted[0]
    counted[0] = 0
    statuses = store.inbox.statuses([i["event_id"] for i in items])
    assert len(statuses) == 50 and counted[0] <= 6, counted[0]
    queue = store.inbox.select(statuses=["PENDING_APPROVAL"], limit=500)
    keys = [(i["event_at"] or i["received_at"]) for i in queue]
    assert len(queue) == 45 and keys == sorted(keys)   # oldest first, as before


def test_rows_at_once_keeps_order_limit_types_and_exact_floats():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE t (k TEXT, a, b REAL, c INTEGER)")
    values = [("x", 0.1 + 0.2, 1234.5678901234567, 2 ** 53 + 1), ("y", None, 100, -7), ("x", "text [1]", 1e-300, 0)]
    conn.executemany("INSERT INTO t VALUES (?,?,?,?)", values * 3)
    rows = rows_at_once(conn, "t", ["k", "a", "b", "c"], where="k = ?", params=("x",), order="k, rowid DESC",
                        tail="LIMIT ? OFFSET ?", tail_params=(3, 1))
    plain = conn.execute("SELECT k, a, b, c FROM t WHERE k = ? ORDER BY k, rowid DESC LIMIT 3 OFFSET 1",
                         ("x",)).fetchall()
    assert [tuple(r.values()) for r in rows] == plain
    assert rows_at_once(conn, "t", ["k"], where="k = 'none'", order="rowid") == []
    cache = SchemaCache()
    assert cache.names(conn, "t") == ["k", "a", "b", "c"] and "t" in cache.tables(conn)
    conn.execute("ALTER TABLE t ADD COLUMN d TEXT")   # the schema version moves: the cache reads it again
    assert cache.names(conn, "t") == ["k", "a", "b", "c", "d"]
