"""T-4231: the stop's words are ONE phrase for the Ideas card and the Trades side (shared.contracts.stop_words), so a stop alert
on your trade says "trailed up from 42.00 at 10:05" like the card says "trailed up from 1,167.30 at 10:17" (the Trades side
used to say "trailed from 42, last moved at 10:05 IST"). Fixed times, no clock."""
from __future__ import annotations

import json
import sqlite3

from ideas.ideas import level_check
from trades.personal_levels import LevelsMixin
from shared.contracts.stop_words import stop_note, stop_words

MOVED = "2026-11-19T04:47:00+00:00"   # 10:17 IST


def test_one_phrase_for_a_trailed_stop_up_or_down_and_an_ended_idea():
    up = {"stop_now": 1359.3, "stop_initial": 1167.3, "stop_trailed": True, "stop_moved_at": MOVED, "ended_at": None}
    assert stop_note(up) == "trailed up from 1,167.30 at 10:17"
    assert stop_words(up) == "1,359.30 (trailed up from 1,167.30 at 10:17)"
    down = {**up, "stop_now": 40.0, "stop_initial": 54.25}
    assert stop_note(down) == "trailed down from 54.25 at 10:17"
    ended = {**up, "ended_at": "2026-11-19T10:10:00Z"}
    assert stop_words(ended) == "final stop 1,359.30 (trailed up from 1,167.30 at 10:17 · ended at 15:40)"


def test_a_stop_that_never_trailed_and_an_unreadable_time_say_less_never_wrong_things():
    plain = {"stop_now": 1167.3, "stop_initial": 1167.3, "stop_trailed": False, "stop_moved_at": None, "ended_at": None}
    assert stop_words(plain) == "1,167.30" and stop_note(plain) == ""
    no_time = {**plain, "stop_now": 1359.3, "stop_trailed": True, "stop_moved_at": "not a time"}
    assert stop_note(no_time) == "trailed up from 1,167.30"
    assert stop_words({"stop_now": None}) == "" and stop_words({"stop_now": 0}) == ""


def test_the_trades_side_trail_text_equals_the_ideas_words_for_the_same_stop():
    pair = level_check.stop_pair({"stop": 54.25, "exit_state": {"initial_stop": 42.0}, "status": "ACTIVE",
                                  "events": [{"type": "STOP_TRAILED", "at": MOVED, "detail": {"previous_stop": 42.0}}]})
    assert stop_note(pair) == "trailed up from 42.00 at 10:17"
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE personal_events (position_id TEXT, at TEXT, type TEXT, payload TEXT)")
    conn.execute("INSERT INTO personal_events VALUES ('p1', ?, 'TRAIL_MOVED', ?)", (MOVED, json.dumps({"previous_stop": 42.0, "new_stop": 54.25})))
    trail = LevelsMixin._trail_detail(conn, {"id": "p1"}, 42.0, 54.25)
    assert trail["text"] == stop_note(pair)          # old: "trailed from 42, last moved at 10:17 IST"
