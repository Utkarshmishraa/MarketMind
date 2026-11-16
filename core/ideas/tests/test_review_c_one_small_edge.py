"""Review C F-7 (17 Nov 2026): SMALL EDGE has one meaning, the research library's (n, t, halves, neighbours, false
discovery: backtest.research_rules.tier_of). An idea card's backtest cell, where none of those checks ran, never says it.

Old behaviour this fails on: desk_action.backtest_grade called any cell with expectancy above zero SMALL EDGE, so a
cell of 10 trades averaging +Rs 5 read like a line that passed significance tests.
"""
from __future__ import annotations

from backtest import research_rules as rr
from ideas.ideas import desk_action


def test_a_small_positive_cell_is_positive_so_far_never_small_edge():
    item = {"backtest_gate": {"verdict": "HOLD", "expectancy": 5.0, "n": 10}}
    grade = desk_action.backtest_grade(item["backtest_gate"], 5.0)
    assert grade == rr.POSITIVE_SO_FAR != rr.SMALL_EDGE


def test_the_card_and_the_library_share_one_vocabulary():
    assert (desk_action.PROVEN, desk_action.NO_EDGE, desk_action.NOT_TESTED) == (rr.PROVEN, rr.NO_EDGE, rr.NOT_TESTED)
    assert not hasattr(desk_action, "SMALL_EDGE")          # no second definition of the word on the card side
    assert {rr.card_grade(c, e) for c in (True, False) for e in (-1.0, 0.0, 5.0, None)} == \
        {rr.PROVEN, rr.POSITIVE_SO_FAR, rr.NO_EDGE, rr.NOT_TESTED}
    weak = {"all": {"n": 10, "mean": 0.5, "t": 1.0}, "halves": {"first": {"n": 5, "mean": 0.4}, "second": {"n": 5, "mean": 0.6}}}
    assert rr.tier_of(weak, [], None, None, None)["tier"] == rr.NO_EDGE   # the library's own bar for the same cell
