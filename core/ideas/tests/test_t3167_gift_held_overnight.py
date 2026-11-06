"""T-3167 (owner 7 Nov 2026: keep GIFT NIFTY in check for predictions): an idea held to the next open is stated with market-data's
one implied-gap estimate for that open, with or against its side. Never a gate. Synthetic rows, no Kite, no order."""
from __future__ import annotations

from ideas import premarket_plan as pp
from ideas.ideas.lifecycle import HOLD_TO_NEXT_OPEN


def row(option="CE", held=True, session="2026-11-09") -> dict:
    return {"idea_id": "i1", "symbol": "NIFTY", "opened_session": session, "exit_state": {HOLD_TO_NEXT_OPEN: True} if held else {},
            "contract": {"label": "NIFTY 24500 CE", "option_type": option}}


def gift(gap=0.6, target="2026-11-10", status="OK") -> dict:
    return {"status": status, "implied_gap_pct": gap, "target_session": target, "label": "RESEARCH"}


def test_a_gap_up_is_with_a_call_and_against_a_put():
    call = pp.held_overnight_block([row("CE")], gift())["rows"][0]
    put = pp.held_overnight_block([row("PE")], gift())["rows"][0]
    assert call["gap_side"] == "with" and "+0.6%" in call["line"] and "RESEARCH" in call["line"] and "NIFTY 24500 CE" in call["line"]
    assert put["gap_side"] == "against"


def test_a_gap_down_is_against_a_call_and_no_gap_is_said_as_such():
    assert pp.held_overnight_block([row("CE")], gift(-0.4))["rows"][0]["gap_side"] == "against"
    assert pp.held_overnight_block([row("PE")], gift(-0.4))["rows"][0]["gap_side"] == "with"
    assert pp.held_overnight_block([row("CE")], gift(0.0))["rows"][0]["gap_side"] == "flat"


def test_only_ideas_held_to_the_next_open_are_listed():
    assert pp.held_overnight_block([row(held=False)], gift()) == {"count": 0, "rows": []}
    assert pp.held_overnight_block(None, gift()) == {"count": 0, "rows": []}


def test_no_read_or_a_read_for_an_earlier_open_is_never_shown_as_a_prediction():
    for estimate in (None, gift(status="NO_BASIS"), gift(target="2026-11-09"), gift(gap=None)):
        out = pp.held_overnight_block([row()], estimate)["rows"][0]
        assert out["gap_side"] is None and "no GIFT NIFTY read" in out["line"]
