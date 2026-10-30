"""T-545 (user 9 Oct 2026): 'Underlying chart UNAVAILABLE: Service returned HTTP 500' from the desk card modal.

idea_chart built price levels with idea["targets"][0] (IndexError for an idea without targets) and drew an OPTION
idea's PREMIUM entry/stop on the underlying's price axis."""
from orchestrator.ideas.router.idea_review import chart_levels

OPTION = {"kind": "OPTION", "entry": 104.0, "stop": 83.0, "targets": [119.0, 134.0, 149.0],
          "underlying_invalidation": 3298.5, "events": [{"detail": {"stop": 83.0, "targets": [119.0, 134.0, 149.0]}}]}


def test_underlying_chart_of_an_option_idea_draws_only_underlying_levels():
    levels = chart_levels(OPTION, use_contract=False)
    assert levels == {"underlying_invalidation": 3298.5}
    assert not {"entry", "stop", "target"} & set(levels)          # premium levels never on the price axis


def test_option_idea_without_targets_or_invalidation_does_not_raise():
    idea = {**OPTION, "targets": [], "underlying_invalidation": None, "events": []}
    assert chart_levels(idea, use_contract=False) == {}
    assert chart_levels(idea, use_contract=True) == {"entry": 104.0, "stop": 83.0}


def test_contract_chart_keeps_premium_levels_and_trailing_stop():
    idea = {**OPTION, "stop": 95.0}
    assert chart_levels(idea, use_contract=True) == {"entry": 104.0, "stop": 83.0, "trailing_stop": 95.0,
                                                     "target_1": 119.0, "target_2": 134.0, "target_3": 149.0}


def test_equity_idea_without_targets_does_not_raise_and_keeps_entry_stop():
    idea = {"kind": "EQUITY", "entry": 500.0, "stop": 490.0, "targets": [], "events": []}
    assert chart_levels(idea, use_contract=False) == {"entry": 500.0, "stop": 490.0}
    moved = {"kind": "EQUITY", "entry": 500.0, "stop": 495.0, "targets": [520.0],
             "events": [{"detail": {"stop": 490.0, "targets": [515.0]}}]}
    assert chart_levels(moved, use_contract=False) == {"entry": 500.0, "stop": 490.0, "current_stop": 495.0,
                                                       "target": 520.0, "initial_target": 515.0}
