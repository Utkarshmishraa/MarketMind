"""T-3913 (17 Nov 2026, Trades > History, Account B): "Gave back by session" showed 13 Nov close -1,80,584 while that
day's closed trades netted about +4,779. The close is the kept day net (DAY_NET_V2): the legs closed that day after
their charges PLUS the legs still open, from their own entry. The record now serves both parts beside the close, from
the kept figure itself, so the row matches the trade list or says what else it adds; a kept figure without the parts
(a tracked account's row) gives none, never a guess.

Fixed SIMULATED payloads, a temporary store, no clock. Old code: no closed_net / open_from_entry on a row."""
from __future__ import annotations

import json
import sqlite3

from trades import keep_gains
from trades.personal_migrations import ensure_personal_schema
from trades.tests.test_t3313_kite_accounts import at, poll, row, tracker, two  # noqa: F401 - fixtures


def store(tmp_path, rows):
    path = tmp_path / "tracker.sqlite3"
    ensure_personal_schema(path)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executemany("INSERT INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?)",
                     [(a, s, json.dumps(p), "k") for a, s, p in rows])
    return conn


def test_the_close_says_its_closed_trades_and_its_open_positions(tmp_path):
    book = {"value": -180584.0, "closed_gross": 5700.0, "charges_closed": 921.0, "open_gross": -184900.0,
            "charges_open": 463.0}
    conn = store(tmp_path, [("second", "2026-11-13", book), ("primary", "2026-11-13", {"value": 30000.0})])
    with conn:
        b = keep_gains.gave_back_sessions(conn, None, "second")["rows"][0]
        a = keep_gains.gave_back_sessions(conn, None, "primary")["rows"][0]
    assert b["close"] == -180584.0
    assert b["closed_net"] == 4779.0                                        # the day's closed trades, after charges
    assert b["open_from_entry"] == -185363.0                                # what else the close adds
    assert round(b["closed_net"] + b["open_from_entry"], 2) == b["close"]
    assert a["close"] == 30000.0 and a["closed_net"] is None and a["open_from_entry"] is None   # not kept: not guessed


def test_close_parts_needs_its_own_figures():
    assert keep_gains.close_parts({"value": 100.0}) == {}
    assert keep_gains.close_parts({"value": 100.0, "closed_gross": 150.0, "charges_closed": 10.0}) == {
        "closed_net": 140.0, "open_from_entry": -40.0}


# ── T-3913 reopened (live 19 Nov 08:28, Account A rows of 18, 17, 16, 13 and 12 Nov: the close only, no split) ──
# Root cause: a tracked account's day-net row carried only its value, so its kept close had nothing to split, and the
# days already kept could never get one. Now the row carries its own closed_gross / charges_closed, and a kept close
# without them takes the net of that account's trades closed that session from its stored legs.
def test_a_tracked_accounts_kept_row_carries_its_own_split():
    row = {"account": "primary", "value": 70315.0, "state": "MARKET_CLOSED", "closed_gross": 1200.0, "charges_closed": 85.0}
    kept = keep_gains.account_payload({"version": "DAY_NET_V2", "as_of": "t"}, row, "2026-11-20")
    assert keep_gains.close_parts(kept) == {"closed_net": 1115.0, "open_from_entry": 69200.0}   # old: {} (not kept)
    bare = keep_gains.account_payload({}, {"account": "primary", "value": 5.0}, "2026-11-20")
    assert "closed_gross" not in bare and keep_gains.close_parts(bare) == {}                    # none served: none kept


def test_a_close_kept_without_its_split_takes_it_from_that_days_closed_trades(tmp_path):
    conn = store(tmp_path, [("primary", "2026-11-18", {"value": 70315.0}), ("primary", "2026-11-17", {"value": 61719.0})])
    asked = []
    closed = {"2026-11-18": 0.0, "2026-11-17": None}                        # 17 Nov: a closed leg's figure is unknown
    with conn:
        rows = keep_gains.gave_back_sessions(conn, None, "primary",
                                             closed_net_of=lambda s: asked.append(s) or closed[s])["rows"]
    assert asked == ["2026-11-18", "2026-11-17"]
    assert (rows[0]["closed_net"], rows[0]["open_from_entry"]) == (0.0, 70315.0)   # old: None, None
    assert rows[1]["closed_net"] is None and rows[1]["open_from_entry"] is None    # unknown stays unknown


def test_the_tracker_serves_account_as_rows_with_the_split(tracker, two):  # noqa: F811
    """End to end on the mocked server: the tracked account's day-net row names its closed part, and its Gave back row
    of a kept day with no trade closed reads "closed 0 · open from entry <the close>"."""
    tracker, upstream = tracker
    upstream.books = {"primary": [row()], "second": [row(qty=1500, avg=790.0, ltp=810.0)]}
    poll(tracker, upstream, at(10, 0))
    tracked = tracker.positions(at(10, 0, 5), "open")["day"]["day_net"]["tracked"][0]
    assert tracked["account"] == "second" and {"closed_gross", "charges_closed"} <= set(tracked)   # old: neither key
    with tracker.repo.connect() as conn:
        conn.execute("INSERT INTO personal_day_net(account, session, payload, kept_at) VALUES (?,?,?,?)",
                     ("second", "2026-11-11", json.dumps({"value": 30000.0}), "k"))
    record = tracker.gave_back_record("second", at(10, 0, 10))
    day = next(r for r in record["rows"] if r["session"] == "2026-11-11")
    assert (day["close"], day["closed_net"], day["open_from_entry"]) == (30000.0, 0.0, 30000.0)   # old: no split
