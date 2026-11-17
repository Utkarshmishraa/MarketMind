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
