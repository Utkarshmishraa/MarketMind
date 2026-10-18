"""Index audit (owner, 18 Oct 2026: "we must index our database so fast retrieval is possible").

Measured on a read-only copy of the live news.db (sqlite3 immutable=1 + .backup into RAM, 18 Oct; best of 7, copy in
/dev/shm so the real mount is slower still). Each test builds the schema with the service's own bootstrap and asserts
EXPLAIN QUERY PLAN uses the new index.

  news_history (88,439 rows)  ORDER BY captured_at DESC, id DESC LIMIT 500 after a 72 h cut-off
                              263 ms (SCAN + TEMP B-TREE) -> 0.17 ms (SEARCH idx_news_history_captured)
  news_history                newest 100, no cut-off      181 ms -> 0.03 ms
  news_history                retention DELETE WHERE captured_at < ?   18 ms full scan -> 0.00 ms
  market_events (11,495)      newest 500 for the RAG feed  17 ms -> 0.5 ms
  market_events               sentiment WHERE captured_at >= ? 1.7 ms -> 0.03 ms
  market_events               per-symbol evidence WHERE UPPER(symbol)=? AND capture_date >= ...  2.9 ms -> 0.23 ms
  market_events               latest event per symbol (MAX(captured_at) GROUP BY symbol)  10.7 ms -> 1.7 ms
"""
from __future__ import annotations

import sqlite3

from src.services import knowledge_repository, market_feed


def _plan(conn: sqlite3.Connection, sql: str, args=()) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql, args))


def test_news_history_reads_and_retention_use_the_captured_at_index(monkeypatch, tmp_path):
    path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(path))
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)
    market_feed._ensure_db()
    conn = sqlite3.connect(path)
    recent = _plan(conn, "SELECT payload_json FROM news_history WHERE captured_at >= ? "
                         "ORDER BY captured_at DESC, id DESC LIMIT ?", ("2026-10-15", 500))
    latest = _plan(conn, "SELECT payload_json FROM news_history ORDER BY captured_at DESC, id DESC LIMIT ?", (100,))
    purge = _plan(conn, "DELETE FROM news_history WHERE captured_at < ?", ("2026-09-01",))
    conn.close()
    for plan in (recent, latest, purge):
        assert "idx_news_history_captured" in plan, plan
    assert "TEMP B-TREE" not in recent and "TEMP B-TREE" not in latest


def test_market_events_reads_use_their_indexes(monkeypatch, tmp_path):
    path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(path))
    knowledge_repository._ensure_db()
    conn = sqlite3.connect(path)
    newest = _plan(conn, "SELECT event_key FROM market_events ORDER BY captured_at DESC LIMIT ?", (500,))
    since = _plan(conn, "SELECT headline FROM market_events WHERE captured_at >= ? ORDER BY captured_at DESC LIMIT 200",
                  ("2026-10-18",))
    evidence = _plan(conn, "SELECT headline FROM market_events WHERE UPPER(symbol) = ? "
                           "AND capture_date >= date('now', '-30 days') ORDER BY captured_at DESC LIMIT 20", ("TCS",))
    latest = _plan(conn, "SELECT symbol, MAX(captured_at) FROM market_events GROUP BY symbol")
    conn.close()
    assert "idx_market_events_captured" in newest and "TEMP B-TREE" not in newest
    assert "idx_market_events_captured" in since
    assert "idx_market_events_upper_symbol_date" in evidence
    assert "idx_market_events_symbol_captured" in latest
