"""T-3929 (17 Nov 2026, Holdings and the Ideas Info band: "TMPV · Exit below stop · Stop 252.40 (3.8% below the price)"
read as "exit now"). Root cause: ideas/holding_review.py ACTION_WORDS[EXIT] was one fixed phrase whatever the price beside
it. Now the exit case's words match the facts: a condition while the price is on the safe side of the stop, the exit
word only when a believable price is at or past it, side-signed for a short. When a review is made and what it decides
are unchanged. Fixed rows, no clock, no Kite."""
from __future__ import annotations

from ideas import holding_review as hr


def test_a_long_above_its_stop_gets_the_condition_not_the_exit_word():
    words = hr.exit_words(252.40, 262.0)   # 3.8% above the stop
    assert words == "Stop 252.40: exit if it trades below"
    assert words != "Exit below stop" and not words.startswith("Exit")


def test_the_exit_word_only_once_a_believable_price_is_through_the_stop():
    assert hr.exit_words(24810.0, 24800.0) == "Through the stop 24,810.00: exit"
    assert hr.exit_words(24810.0, 24810.0) == "Through the stop 24,810.00: exit"     # at the stop counts
    for bad in (None, 0, -5.0, float("nan"), "n/a"):                                # not a believable price
        assert hr.exit_words(24810.0, bad) == "Stop 24,810.00: exit if it trades below"
    assert hr.exit_words(None, 100.0) == "Exit case: no stop known"


def test_a_short_is_side_signed():
    assert hr.exit_words(110.0, 100.0, short=True) == "Stop 110.00: exit if it trades above"
    assert hr.exit_words(110.0, 111.0, short=True) == "Through the stop 110.00: exit"
    assert hr.action_text(hr.EXIT, 110.0, 100.0, quantity=-50) == "Stop 110.00: exit if it trades above"


def test_hold_and_reduce_keep_their_words():
    assert hr.action_text(hr.HOLD, 90.0, 100.0) == "Hold to target"
    assert hr.action_text(hr.REDUCE, 90.0, 100.0) == "Reduce on strength"


def test_a_review_stored_before_the_fix_reads_with_the_new_words():
    body = {"session": "2026-11-16", "accounts": [{"account": "b", "holdings": [
        {"symbol": "TMPV", "state": "OK", "action": "EXIT", "action_text": "Exit below stop", "price": 262.0,
         "quantity": 10, "stop": {"price": 252.40}},
        {"symbol": "ABC", "state": "OK", "action": "HOLD", "action_text": "Hold to target", "price": 50.0,
         "stop": {"price": 40.0}},
        {"symbol": "NEW", "state": "NO_HISTORY", "action": None}]}, {"account": "c", "state": "NOT_READ", "holdings": []}]}
    out = hr.reword(body)
    rows = out["accounts"][0]["holdings"]
    assert rows[0]["action_text"] == "Stop 252.40: exit if it trades below" and rows[0]["action"] == "EXIT"
    assert rows[1]["action_text"] == "Hold to target" and "action_text" not in rows[2]
