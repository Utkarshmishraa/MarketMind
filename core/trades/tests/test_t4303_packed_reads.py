"""T-4303 (same root cause as ideas/tests/test_t4303_packed_reads.py): the tracker store's reads fetched every row one at a
time, and every fetched row waits for an interpreter turn beside busy threads (5 ms each). Measured on a copy of the live
tracker store (Linux, three busy threads beside it): the 364 stored legs 3.6 s, a day's 1,263 events 10.7 s, the recorded
orders of 20 contracts 3.5 s and their 1,629 events 21.9 s; one packed SQLite step each 10-26 ms. These tests count the rows each read hands to Python (one turn each:
the old reads handed over one per stored leg / event, the fixed ones a constant) and check the answers are the row-by-row
answers."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager

import pytest

from trades import day_score, idea_match, order_history, personal_closed, personal_legs, personal_sync, personal_trades
from trades import booked_days, personal_views, pullback_read, trade_advice
from trades.tests.test_t2683_closed_read_bounded import LEGS, _legs
from trades.tests.test_t977_order_history import DAY, world  # noqa: F401 (fixture)


def _counting(repo):
    """Every row any read through ``repo.connect`` fetches is counted: one count = one turn of the interpreter."""
    delivered = [0]
    real = repo.connect

    def factory(cursor, row):
        delivered[0] += 1
        return sqlite3.Row(cursor, row)

    @contextmanager
    def connect():
        with real() as conn:
            conn.row_factory = factory
            try:
                yield conn
            finally:
                conn.row_factory = sqlite3.Row
    repo.connect = connect
    return delivered


def _row_by_row(monkeypatch):
    """The old reads: every row fetched one at a time (what these modules' reads did before)."""
    def dicts(conn, sql, args=()):
        return [dict(r) for r in conn.execute(sql, args).fetchall()]

    def tuples(conn, sql, args=()):
        return [tuple(r) for r in conn.execute(sql, args).fetchall()]
    for module in (personal_trades, personal_views, personal_closed, personal_legs, personal_sync, pullback_read,
                   order_history, idea_match, booked_days):
        monkeypatch.setattr(module, "packed_dicts", dicts)
    for module in (day_score, trade_advice):
        monkeypatch.setattr(module, "packed_tuples", tuples)


def test_the_closed_rebuild_hands_python_a_constant_number_of_rows_not_one_per_leg(world):  # noqa: F811
    repo, tracker = _legs(world)
    delivered = _counting(repo)
    body = tracker.closed_trades(DAY, DAY)
    assert len(body["items"]) == LEGS
    # the closed legs, their events, idea links and matches, the advice: each ONE row (the old reads: a row per leg and event)
    assert delivered[0] <= 20, f"{delivered[0]} rows reached Python for {LEGS} legs"


def test_the_row_by_row_reads_hand_python_a_row_per_leg_and_event(world, monkeypatch):  # noqa: F811
    """The control: the old way of reading (what the test above fails on) hands over every row."""
    repo, tracker = _legs(world)
    _row_by_row(monkeypatch)
    delivered = _counting(repo)
    assert len(tracker.closed_trades(DAY, DAY)["items"]) == LEGS
    assert delivered[0] > 2 * LEGS


def test_the_packed_closed_read_answers_what_the_row_by_row_read_answers(world, monkeypatch):  # noqa: F811
    repo, tracker = _legs(world)
    packed = tracker.closed_trades(DAY, DAY)
    packed_events = {i["id"]: tracker.events_for(i["id"]) for i in packed["items"]}
    _row_by_row(monkeypatch)
    plain = tracker.closed_trades(DAY, DAY)
    assert packed == plain
    assert {i["id"]: tracker.events_for(i["id"]) for i in plain["items"]} == packed_events


def test_the_event_and_order_lookups_pack_their_rows(world):  # noqa: F811
    repo, tracker = _legs(world)
    ids = [f"iex-{n}" for n in range(1, LEGS)] + ["iex"]
    delivered = _counting(repo)
    with repo.connect() as conn:
        by_id = personal_trades.PersonalTracker._events_by_id(conn, ids)
        links = personal_trades.PersonalTracker._idea_links_by_id(conn, ids)
        symbols = {r[0] for r in conn.execute("SELECT DISTINCT tradingsymbol FROM broker_orders")}
        orders = order_history.load_orders(conn, symbols)
    assert by_id and isinstance(links, dict) and orders
    assert delivered[0] <= 10, f"{delivered[0]} rows (old: one per event, link, order and order event)"
