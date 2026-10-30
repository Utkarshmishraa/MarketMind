"""T-2377 (T-2133): the held-backtest lookup uses the inbox's indexed idea-id expression (no raw json_extract scan), and
the session-options fetch reads one day of chain snapshots through the indexed half-open captured_at range."""
from __future__ import annotations

import json
import sqlite3

from orchestrator.alerts import service
from orchestrator.inbox import IDEA_ID_EXPR


def _plan(conn: sqlite3.Connection, sql: str, params) -> str:
    return " ".join(str(r[-1]) for r in conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall())


def test_held_backtest_lookup_uses_the_idea_index():
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE notification_inbox (payload_json TEXT, status TEXT, received_at TEXT)")
    conn.execute(f"CREATE INDEX inbox_idea ON notification_inbox({IDEA_ID_EXPR})")
    conn.execute("INSERT INTO notification_inbox VALUES (?, 'HELD_BACKTEST', '2026-10-30T10:00:00+05:30')",
                 (json.dumps({"idea_id": "I-1", "backtest_hold": {"code": "UNPROVEN"}}),))
    seen: list[str] = []
    conn.set_trace_callback(seen.append)
    service._held_hold(conn, "I-1")
    conn.set_trace_callback(None)
    sql = next(s for s in seen if "notification_inbox" in s)
    assert IDEA_ID_EXPR in sql
    assert "inbox_idea" in _plan(conn, sql.replace("'I-1'", "?"), ("I-1",))


def test_session_options_day_range_uses_the_captured_index():
    from insight_data.snapshots import CAPTURED_INDEX
    from market_contracts.session_date import day_range
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE chain_snapshots (symbol TEXT, expiry TEXT, atm REAL, captured_at TEXT)")
    conn.execute(CAPTURED_INDEX)
    sql = ("SELECT symbol, expiry, atm, captured_at FROM chain_snapshots WHERE captured_at >= ? AND captured_at < ? "
           "ORDER BY captured_at")
    assert "chain_snapshots_captured" in _plan(conn, sql, day_range("2026-10-30"))
    import inspect
    from replay_lab.tools import fetch_session_options
    src = inspect.getsource(fetch_session_options)
    assert "captured_at LIKE" not in src and "day_range(" in src
