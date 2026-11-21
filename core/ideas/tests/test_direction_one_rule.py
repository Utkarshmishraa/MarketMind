"""One rule for "which way does this leg lean" (T-4120 refactor slice): a bought call, a sold put, a long future or share lean up
(+1); a bought put, a sold call, a short future lean down (-1); an unknown side, or an option without CE / PE, cannot be told
(None). It lives in ``shared.contracts.same_bet.direction``; every reader below answers from it. Characterisation: each
reader gives the same answer the grid below gives (the grid was recorded from the readers before the copies were deleted)."""
from __future__ import annotations

import pytest

from ideas import paper_replay
from ideas.ideas import direction_arbiter, trade_attribution
from ideas import market_context, personal_day_review
from shared.contracts import same_bet
from trades import at_line

# (kind, option_type, side) -> direction
GRID = [
    ("OPTION", "CE", "BUY", 1), ("OPTION", "PE", "SELL", 1), ("OPTION", "PE", "BUY", -1), ("OPTION", "CE", "SELL", -1),
    ("EQUITY", None, "BUY", 1), ("EQUITY", None, "SELL", -1), ("FUTURE", None, "BUY", 1), ("FUTURE", None, "SELL", -1),
    ("OPTION", None, "BUY", None), ("OPTION", "XX", "SELL", None),
    ("EQUITY", None, None, None), ("OPTION", "CE", None, None), ("FUTURE", None, "HOLD", None),
]
WORD = {1: "BULLISH", -1: "BEARISH", None: None}
LONG = {1: "LONG", -1: "SHORT", None: "UNKNOWN"}


@pytest.mark.parametrize("kind,option_type,side,want", GRID)
def test_the_one_rule(kind, option_type, side, want):
    assert same_bet.direction(kind, option_type, side) == want


@pytest.mark.parametrize("kind,option_type,side,want", GRID)
def test_every_reader_gives_the_one_answer(kind, option_type, side, want):
    assert direction_arbiter.direction(kind, side, {"option_type": option_type}) == want
    assert trade_attribution.direction(kind, side, option_type) == LONG[want]
    assert personal_day_review.direction(kind, side, option_type) == WORD[want]
    row = {"kind": kind, "side": side, "tradingsymbol": f"X26OCT100{option_type}" if option_type in ("CE", "PE") else "X"}
    if side in ("BUY", "SELL"):   # the paper replay reads a missing side as a buy (an idea always has one)
        assert paper_replay.direction(row) == WORD[want]


@pytest.mark.parametrize("kind,option_type,side,want", [g for g in GRID if g[0] != "OPTION" or g[1] in ("CE", "PE")])
def test_the_trades_at_the_line_reader_gives_the_one_answer(kind, option_type, side, want):
    """A position whose side cannot be told has no direction, so no at-the-line fact (it read as 'falling' before)."""
    assert at_line.direction_of({"side": side, "option_type": option_type}) == want


def test_a_stock_idea_with_a_symbol_ending_in_ce_is_not_an_option():
    """paper_replay read the option type from the symbol only for an OPTION row (a share named ...CE stays a share)."""
    assert paper_replay.direction({"kind": "EQUITY", "side": "BUY", "tradingsymbol": "RELIANCE-CE"}) == "BULLISH"


def test_position_hint_direction_by_option_type_and_action():
    assert market_context.position_direction("CE", "BUY") == "BULLISH" and market_context.position_direction("PE", "SELL") == "BULLISH"
    assert market_context.position_direction("PE", "BUY") == "BEARISH" and market_context.position_direction("CE", "SELL") == "BEARISH"
