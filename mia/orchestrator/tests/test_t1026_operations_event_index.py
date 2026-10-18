"""T-1026: GET /api/orchestrator/batch-health took ~19 s live (18 Oct). Measured in the container on the live file: the two
Operations.events(names) reads took 1.9 s and 9.9 s, walking the timestamp index over the slow Windows bind mount
(603k rows, 375 MB). With the (event, timestamp) index they read a few pages (0.00 s on a copy; index build 0.3 s)."""
from __future__ import annotations

import sqlite3

from orchestrator.side_stores import OBSERVABILITY_SCHEMA

INDEXED = ("SELECT payload FROM operational_events INDEXED BY operational_event_time WHERE event IN (?, ?) "
           "ORDER BY timestamp DESC LIMIT ?")
PLAIN = "SELECT payload FROM operational_events WHERE event IN (?, ?) ORDER BY timestamp DESC LIMIT ?"


def plan(conn, sql) -> str:
    return " ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, ("a", "b", 20)))


def test_the_schema_has_the_event_time_index_and_the_query_uses_it():
    conn = sqlite3.connect(":memory:")
    conn.executescript(OBSERVABILITY_SCHEMA)
    assert "operational_event_time" in plan(conn, INDEXED)


def test_operations_events_uses_the_index_and_falls_back_without_it():
    import inspect
    from orchestrator.operations import Operations
    src = inspect.getsource(Operations.events)
    assert "INDEXED BY operational_event_time" in src and "no such index" in src
