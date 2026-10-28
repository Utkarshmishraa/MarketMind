"""T-2125 index audit, engine_signals (decisions database, schema owned by signal_router._SCHEMA). The observed-signals
reads (orchestrator/observed_signals.py) filter on status='observed' across every session. Measured on a 200,000-signal
test copy (400 observed; best of 7, /dev/shm):

  observed families (all sessions)       8.57 ms SCAN engine_signals -> SEARCH engine_signals_status
  sessions still to settle              11.11 ms SCAN engine_signals -> SEARCH engine_signals_status
"""
from __future__ import annotations

import sqlite3

from orchestrator import observed_signals, signal_router


def _plan(conn: sqlite3.Connection, sql: str, args=()) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_observed_signal_reads_find_the_observed_rows_through_an_index(tmp_path):
    conn = sqlite3.connect(tmp_path / "decisions.sqlite3")
    conn.executescript(signal_router._SCHEMA)
    conn.executescript(observed_signals._OUTCOME_SCHEMA)
    families = _plan(conn, "SELECT signal_id, payload_json FROM engine_signals WHERE status='observed'")
    unsettled = _plan(conn, "SELECT DISTINCT session FROM engine_signals WHERE status='observed' AND signal_id NOT IN "
                            "(SELECT signal_id FROM observed_signal_outcomes WHERE status IN ('COMPLETE','INVALID_RISK')) "
                            "ORDER BY session")
    conn.close()
    for plan in (families, unsettled):
        assert "engine_signals_status" in plan and "SCAN engine_signals" not in plan, plan
