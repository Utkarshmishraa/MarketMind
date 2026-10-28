"""T-2125 index audit, Tracker database. TradeRepository.initialize() (numbered migrations, then the legacy tables)
builds the schema. Measured on a 3,000-setup / 24,000-event / 45,000-personal-event test copy (best of 7, /dev/shm):

  lifecycle events of one setup          0.45 ms SCAN lifecycle_events (per setup, per pass) -> SEARCH idx_lifecycle_trade
  pending outbox rows (nothing pending)  0.33 ms SCAN notification_outbox -> SEARCH idx_outbox_pending
  undelivered personal events            0.99 ms SCAN + TEMP B-TREE -> SCAN of the partial idx_personal_events_undelivered
"""
from __future__ import annotations

import sqlite3

from trade_tracker.storage import TradeRepository


def _plan(conn: sqlite3.Connection, sql: str, args=()) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_tracker_hot_reads_use_an_index(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    seen: list[str] = []
    with repo.connect() as conn:   # the pool keeps one connection per database per thread (T-565)
        conn.set_trace_callback(seen.append)
    repo.pending_notifications()
    with repo.connect() as conn:
        conn.set_trace_callback(None)
    outbox = next(s for s in seen if s.startswith("SELECT payload FROM notification_outbox"))
    conn = sqlite3.connect(repo.database_path)
    plans = {
        "lifecycle": _plan(conn, "SELECT payload FROM lifecycle_events WHERE trade_id=?", ("t1",)),   # storage.py
        "outbox": _plan(conn, outbox),
        "undelivered": _plan(conn, "SELECT event_id, payload FROM personal_events WHERE delivered=0 ORDER BY at, rowid"),
    }   # the last one is personal_trades.deliver_pending
    conn.close()
    assert "idx_lifecycle_trade" in plans["lifecycle"], plans
    assert "idx_outbox_pending" in plans["outbox"], plans
    assert "idx_personal_events_undelivered" in plans["undelivered"], plans
    assert "TEMP B-TREE FOR ORDER BY" not in plans["undelivered"] and "TEMP B-TREE" not in plans["outbox"], plans
    for name in ("lifecycle", "outbox"):
        assert "SCAN" not in plans[name], plans
