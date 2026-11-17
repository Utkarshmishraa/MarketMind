"""T-3976 (follow-up of T-3845, 17 Nov 2026: the main Account B had no recorded orders, so no execution facts or lessons):
the Trades order recorder reads every Kite account's order book on its own, stores each order with its ``account_id``
(Tracker migration 17, additive) and a leg's execution facts use its own account's orders only.

Fails on the old code: the recorder read ``/kite/orders`` once with no account (Account A's book only), broker_orders had
no account column, and a leg's cancelled attempts were matched by contract and side across every stored order. The
server and the ideas service are an httpx MockTransport answering per account (SIMULATED orders); no Kite, no orders
placed, modified or cancelled."""
from __future__ import annotations

import asyncio
import sqlite3
from datetime import date, datetime
from urllib.parse import parse_qs

import httpx
import pytest

from shared.contracts import kite_session
from shared.observability.sqlite_pool import close_thread
from trades import order_history as oh
from trades.migrations import MIGRATIONS
from trades.personal_trades import IST, PersonalConfig
from trades.storage import TradeRepository

DAY = date(2026, 11, 17)
SYM = "NIFTY26NOV24000CE"


def at(hms: str) -> str:
    return datetime.combine(DAY, datetime.strptime(hms, "%H:%M:%S").time(), IST).isoformat()


def order(oid, status, hms, side="SELL", price=100.0):
    return {"order_id": oid, "tradingsymbol": SYM, "exchange": "NFO", "transaction_type": side, "order_type": "LIMIT",
            "product": "NRML", "variety": "regular", "validity": "DAY", "quantity": 75, "price": price,
            "filled_quantity": 75 if status == "COMPLETE" else 0, "average_price": price if status == "COMPLETE" else 0,
            "status": status, "order_timestamp": at(hms), "exchange_update_timestamp": at(hms)}


# SIMULATED books: A (primary) one filled sell; B (second, the main book) a cancelled attempt then a filled sell
BOOKS = {"primary": [order("2001", "COMPLETE", "10:00:00")],
         "second": [order("3001", "CANCELLED", "11:00:00", price=101.0), order("3002", "COMPLETE", "11:02:00")]}


class Server:
    def __init__(self, failing: set[str] = frozenset()):
        self.failing, self.asked = set(failing), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        query = parse_qs(request.url.query.decode())
        account = query.get("account", ["primary"])[0]
        if request.url.path == "/kite/orders":
            self.asked.append(("orders", account))
            if account in self.failing:
                return httpx.Response(503, json={"detail": "not logged in"})
            return httpx.Response(200, json={"status": "AVAILABLE", "items": BOOKS[account]})
        if request.url.path == "/kite/orders/history":
            oid = query["order_id"][0]
            self.asked.append(("history", account))
            mine = next(o for o in BOOKS[account] if o["order_id"] == oid)   # only that account's key knows it
            return httpx.Response(200, json={"status": "AVAILABLE", "items": [mine]})
        if request.url.path == "/api/ideas/quote-tape/book":
            return httpx.Response(200, json={"status": "UNAVAILABLE", "reason": "no tape"})
        return httpx.Response(404)


@pytest.fixture(autouse=True)
def _two_accounts_and_pool(monkeypatch):   # the owner's registry: A tracked, B the main book
    monkeypatch.setattr(kite_session, "ACCOUNTS", (kite_session.KiteAccount("primary", "Account A", "tracked"),
                                                   kite_session.KiteAccount("second", "Account B (main)", "book")))
    yield
    close_thread()


def _recorder(tmp_path, server):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return repo, oh.OrderRecorder(repo, PersonalConfig(), transport=httpx.MockTransport(server.handler))


def test_order_history_account_each_book_is_read_on_its_own_and_rows_keep_their_account(tmp_path):
    server = Server()
    repo, recorder = _recorder(tmp_path, server)
    out = asyncio.run(recorder.poll_once(datetime.fromisoformat(at("11:10:00"))))
    assert out["status"] == "OK" and out["accounts"] == {"read": ["second", "primary"], "failed": {}}
    assert ("orders", "second") in server.asked and ("history", "second") in server.asked   # old code: A only
    with repo.connect() as conn:
        rows = {r["order_id"]: r["account_id"] for r in conn.execute("SELECT order_id, account_id FROM broker_orders")}
    assert rows == {"2001": "primary", "3001": "second", "3002": "second"}


def test_order_history_account_one_failed_book_leaves_only_that_account_out_and_says_which(tmp_path):
    repo, recorder = _recorder(tmp_path, Server(failing={"primary"}))
    out = asyncio.run(recorder.poll_once(datetime.fromisoformat(at("11:10:00"))))
    assert out["status"] == "PARTIAL" and out["accounts"]["read"] == ["second"]
    assert out["reason"] == "Account A: orders HTTP 503" == recorder.state["last_error"]
    with repo.connect() as conn:
        assert {r[0] for r in conn.execute("SELECT account_id FROM broker_orders")} == {"second"}


def _leg(position_key, oid):
    return {"tradingsymbol": SYM, "position_key": position_key, "lot_size": 75,
            "fills": [{"order_id": oid, "time": at("11:02:30"), "effect": "CLOSE"}]}


def test_order_history_account_execution_facts_use_the_legs_own_account_only():
    orders = {"3001": {**order("3001", "CANCELLED", "11:00:00", price=101.0), "account_id": "second",
                       "placed_at": at("11:00:00"), "events": []},
              "3002": {**order("3002", "COMPLETE", "11:02:00"), "account_id": "second", "placed_at": at("11:02:00"),
                       "events": []},
              # an A order of the same contract and side, cancelled just before B's fill: never B's attempt
              "2009": {**order("2009", "CANCELLED", "11:01:00", price=99.0), "account_id": "primary",
                       "placed_at": at("11:01:00"), "events": []}}
    b = oh.execution(_leg("second|NFO|NIFTY26NOV24000CE|NRML", "3002"), orders, None)
    assert b["status"] == "AVAILABLE"
    assert [a["price"] for a in b["exits"][0]["cancelled_attempts"]] == [101.0]   # old code: [101.0, 99.0]
    a = oh.execution(_leg("NFO|NIFTY26NOV24000CE|NRML", "3002"), orders, None)  # A's leg never sees B's order
    assert a["status"] == "UNAVAILABLE"


def test_order_history_account_migration_on_an_old_shaped_database_keeps_rows_as_primary(tmp_path):
    path = tmp_path / "tracker.sqlite3"
    with sqlite3.connect(path) as conn:   # a Tracker file at migration 16: broker_orders without account_id, one row
        conn.execute(MIGRATIONS[0].sql[0])
        conn.execute("INSERT INTO broker_orders (order_id, session, tradingsymbol, status, signature, first_seen, "
                     "updated_at) VALUES ('1001', '2026-11-16', 'X', 'COMPLETE', 's', 'f', 'u')")
        conn.execute("PRAGMA user_version = 16")
    TradeRepository(path).initialize()
    with sqlite3.connect(path) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == MIGRATIONS[-1].version >= 17   # T-3772: + 18
        assert conn.execute("SELECT order_id, account_id FROM broker_orders").fetchall() == [("1001", "primary")]
        indexes = {r[1] for r in conn.execute("PRAGMA index_list(broker_orders)")}
    assert "idx_broker_orders_account" in indexes
    assert list((tmp_path / "backups").iterdir())                         # backed up before the migration
