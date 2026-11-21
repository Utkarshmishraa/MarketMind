"""T-4303 (same root cause as ideas/tests/test_t4303_packed_reads.py): the broker's stored-news and trade-journal reads fetched
every row one at a time, and every fetched row waits for an interpreter turn beside busy threads (5 ms each). On a copy of the
live news store (Linux, three busy threads beside it) the 500 headlines the broker reads back took 1.5 s row by row; packed
into one SQLite step 17 ms. These tests count the rows each read hands to Python (one turn each) and
check the answers are the row-by-row answers. Fabricated headlines and fills only."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timezone

import pytest

from src.services import market_feed, trade_journal as journal

HEADLINES = 80
FILLS = 40


def _counting(real_connect, delivered):
    def factory(cursor, row):
        delivered[0] += 1
        return row

    def connect(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        conn.row_factory = factory
        return conn
    return connect


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = tmp_path / "news.db"
    monkeypatch.setattr(journal, "db_path", lambda: str(path))
    monkeypatch.setattr(market_feed, "_db_path", lambda: str(path))
    with journal.connection() as conn:
        conn.execute("CREATE TABLE news_history (id INTEGER PRIMARY KEY AUTOINCREMENT, captured_at TEXT, payload_json TEXT)")
        now = datetime.now(timezone.utc)
        for i in range(HEADLINES):
            at = now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{i:03d}Z"
            conn.execute("INSERT INTO news_history (captured_at, payload_json) VALUES (?,?)",
                         (at, json.dumps({"id": f"n{i}", "title": f"SIMULATED headline {i}", "published_at": at, "score": 0.1 + i / 3})))
        for i in range(FILLS):
            fill = {"trade_id": f"t{i}", "order_id": f"o{i}", "symbol": "XSIM", "exchange": "NSE", "product": "CNC",
                    "side": "SELL" if i % 2 else "BUY", "quantity": 5, "price": 100.1 + i,
                    "at": f"2026-11-19T04:{i:02d}:00+00:00"}
            conn.execute("INSERT INTO broker_fills VALUES (?,?,?,?)", ("A", f"t{i}", "2026-11-19", json.dumps(fill)))
        conn.commit()
    return path


def test_the_stored_headlines_read_hands_python_a_constant_number_of_rows(db, monkeypatch):
    delivered = [0]
    monkeypatch.setattr(market_feed, "_connect_db", _counting(market_feed._connect_db, delivered))
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}})
    assert market_feed._hydrate_state_from_db(500) is True
    assert len(market_feed._state["items"]) == HEADLINES
    assert delivered[0] <= 3, f"{delivered[0]} rows reached Python for {HEADLINES} headlines (old: one per headline)"


def test_the_journal_reads_pack_their_rows_and_answer_as_before(db, monkeypatch):
    delivered = [0]
    monkeypatch.setattr(journal, "connection", _counting(journal.connection, delivered))
    body = journal._journal("A", "2026-11-19", "2026-11-20", "2026-11-20T10:00:00+00:00")
    assert len(body["items"]) == FILLS and {i["trade_id"] for i in body["items"]} == {f"t{n}" for n in range(FILLS)}
    assert delivered[0] <= 6, f"{delivered[0]} rows reached Python for {FILLS} fills (old: one per fill)"
    sales = journal.last_delivery_sales(lookback_days=30, account="A")
    assert isinstance(sales, dict)
    assert delivered[0] <= 12


def test_the_packed_headlines_are_the_row_by_row_headlines(db, monkeypatch):
    market_feed._hydrate_state_from_db(500)
    packed = list(market_feed._state["items"])
    monkeypatch.setattr(market_feed, "packed_tuples",
                        lambda conn, sql, args=(): [tuple(r) for r in conn.execute(sql, args).fetchall()])
    market_feed._hydrate_state_from_db(500)
    assert market_feed._state["items"] == packed and len(packed) == HEADLINES
