"""T-3972 slice: an alert on your own trade leads with its next action in a few plain words, read from the plan the row's verdict
already holds (no new rule, no new level). Fixed SIMULATED verdicts; no clock, no network. Fails on the old code: the Trades alert
line carried only the event's name and its long message, no action."""
from __future__ import annotations

from trades import view_lines
from trades.alert_actions import action_line
from trades.personal_rules import _verdict

MAX_WORDS = 12
BOOK = {"action": "BOOK", "reason": "TARGET_REACHED", "stop": 90.0, "advised_stop": 101.0}
SINGLE = {"action": "HOLD", "reason": "TARGET_REACHED_SINGLE_LOT", "stop": 90.0, "advised_stop": 101.0}


def test_target_reached_says_book_part_and_where_the_stop_goes():
    assert action_line("TARGET_1_HIT", BOOK) == "Book part. Move the stop to 101.00."
    assert action_line("TARGET_2_HIT", SINGLE) == "Move the stop to 101.00."                    # one lot cannot part-book
    assert action_line("TARGET_1_HIT", {**BOOK, "advised_stop": None}) == "Book part. Keep the stop where it is."
    assert action_line("TARGET_4_HIT", {"action": "EXIT", "reason": "ALL_TARGETS"}) == "Every target is reached: exit the rest."


def test_stop_hit_says_exit_and_a_touched_stop_with_the_price_back_says_your_call():
    assert action_line("STOP_HIT", {"action": "EXIT", "reason": "STOP", "stop": 90.0}) == "Exit: the stop 90.00 is hit."
    assert action_line("TRAILING_STOP_HIT", {"action": "EXIT", "reason": "STOP", "stop": 125.25}) == "Exit: the stop 125.25 is hit."
    assert action_line("TRAILING_STOP_HIT", {"action": "EXIT", "reason": "STOP_HIT_RECORDED", "stop": 125.25, "back": True}) == \
        "Stop 125.25 was touched; the price is back. Your call."
    assert action_line("STOP_HIT", {"action": "HOLD", "reason": "STOP_DOUBT"}) == "The price through the stop is not believed yet: read again."


def test_nothing_to_say_gives_none_and_every_line_is_a_dozen_words_or_fewer():
    assert action_line("STOP_NEAR", BOOK) is None and action_line("PULLBACK_READ", BOOK) is None
    assert action_line("TARGET_1_HIT", None) is None and action_line("STOP_HIT", {"action": "HOLD", "reason": "WITHIN_RULES"}) is None
    lines = [action_line(k, v) for k in ("TARGET_1_HIT", "STOP_HIT", "TRAILING_STOP_HIT", "PLAN_EXIT_REACHED")
             for v in (BOOK, SINGLE, {"action": "EXIT", "reason": "STOP", "stop": 1234.5}, {"action": "EXIT", "reason": "ALL_TARGETS"},
                       {"action": "EXIT", "reason": "STOP_HIT_RECORDED", "stop": 1234.5}, {"action": "HOLD", "reason": "STOP_DOUBT"})]
    lines = [x for x in lines if x]
    assert lines and all(len(x.split()) <= MAX_WORDS for x in lines), [x for x in lines if len(x.split()) > MAX_WORDS]
    assert not [x for x in lines if any(ch.isdigit() for ch in x.split()[0])]               # the action leads, not a figure


def test_a_short_position_and_the_real_verdict_give_the_same_words():
    base = {"ltp": 70.0, "anchor_entry": 100.0, "avg_price": 100.0, "quantity": -150, "lots": 2,
            "levels": {"stop": 120.0, "targets": [80.0, 60.0, 40.0]}, "events": []}
    verdict = _verdict(base)
    assert verdict["reason"] == "TARGET_REACHED" and verdict["action"] == "BOOK"
    assert action_line("TARGET_1_HIT", verdict) == "Book part. Move the stop to 100.00."       # cost, side-signed: the short's stop comes down


def test_the_latest_alert_of_a_row_carries_the_action():
    item = {"verdict": BOOK, "events": [{"type": "TARGET_1_HIT", "at": "2026-11-23T10:42:00+05:30", "message": "NIFTY traded 112 - rule target 1 reached."}]}
    assert view_lines.latest_alert(item)["action"] == "Book part. Move the stop to 101.00."
    assert view_lines.latest_alert({**item, "verdict": None})["action"] is None
