"""T-4081 part 2 (18 Nov 2026): the order recorder's PARTIAL state (one account's order book not read) showed nowhere, so the
owner could not tell that Account A's fills and charges were being recorded without its orders. The Trades sync line now
names the account in plain words. Fixed clock, the T-3976 SIMULATED books over an httpx MockTransport; no Kite, no orders
placed. Fails on the old code: no ``books_not_read``, ``sync_line`` took no order state, the view never rebuilt on it."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

from trades import view_parts
from trades.tests.test_t3976_order_recorder_per_account import (Server, _recorder, _two_accounts_and_pool, at)  # noqa: F401

OK_POSITIONS = {"sync": {"last_ok_sync_at": "2026-11-17T05:40:00+00:00", "last_sync_status": "OK", "market": "OPEN"}}


def _poll(recorder):
    now = datetime.fromisoformat(at("11:10:00"))
    asyncio.run(recorder.poll_once(now))
    return now


def test_an_unread_order_book_is_named_on_the_sync_line_in_plain_words(tmp_path):
    _repo, recorder = _recorder(tmp_path, Server(failing={"primary"}))
    now = _poll(recorder)
    unread = recorder.books_not_read(now + timedelta(seconds=30))
    assert list(unread) == ["primary"]
    line = view_parts.sync_line(OK_POSITIONS, orders_not_read=unread)
    assert line["word"] == "partly read" and line["orders_not_read"] == ["primary"]
    assert line["help"] == "Account A's orders were not read in the last pass, so its fills and charges may be late."
    assert "HTTP" not in line["help"] and "503" not in line["help"]


def test_every_book_read_leaves_the_sync_line_as_it_was(tmp_path):
    _repo, recorder = _recorder(tmp_path, Server())
    now = _poll(recorder)
    assert recorder.books_not_read(now) == {}
    assert view_parts.sync_line(OK_POSITIONS, orders_not_read=recorder.books_not_read(now))["word"] == "ok"


def test_an_old_failure_is_not_shown_as_current_and_a_failed_positions_read_keeps_its_own_words(tmp_path):
    _repo, recorder = _recorder(tmp_path, Server(failing={"second"}))
    now = _poll(recorder)
    assert recorder.books_not_read(now + timedelta(seconds=3 * recorder.poll_seconds + 1)) == {}
    failing = {"sync": {"last_ok_sync_at": "2026-11-17T05:40:00+00:00", "last_sync_status": "ERROR", "last_error": "Kite down"}}
    line = view_parts.sync_line(failing, orders_not_read=recorder.books_not_read(now))
    assert line["word"] == "failing" and line["help"] == "Kite down"


def test_a_positions_read_that_was_partly_read_says_both(tmp_path):
    _repo, recorder = _recorder(tmp_path, Server(failing={"primary"}))
    now = _poll(recorder)
    partly = {"sync": {**OK_POSITIONS["sync"], "kite_accounts": {"failed": {"second": "not logged in to Kite"}}}}
    line = view_parts.sync_line(partly, orders_not_read=recorder.books_not_read(now))
    assert line["help"] == ("Account B (main) not read: not logged in to Kite. Account A's orders were not read in the last "
                            "pass, so its fills and charges may be late.")


def test_the_view_is_told_when_the_set_of_unread_books_changes(tmp_path):
    server = Server(failing={"primary"})
    _repo, recorder = _recorder(tmp_path, server)
    told = []
    recorder.on_books_changed = lambda: told.append(1)
    _poll(recorder)
    _poll(recorder)                       # the same unread set again: nothing new to show
    server.failing = set()
    _poll(recorder)                       # read again: the line must lose its note
    assert len(told) == 2
