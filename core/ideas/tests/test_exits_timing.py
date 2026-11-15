"""Exit management and ambiguous bars (T-053, T-186; user point 2, 5 Oct 2026)."""
import copy
from datetime import date

import pytest

from ideas.ideas.lifecycle import step_equity, step_option
from ideas.ideas.messages import render
from shared.contracts.ideas_params import load_params
from ideas.tests.test_ideas_engine import PARAMS, bar, ctx, equity_idea, option_idea


def params_with(**exits) -> dict:
    params = copy.deepcopy(PARAMS)
    for name, value in exits.items():
        params["exits"][name].update(value)
    return params


TRAIL = {"mode": "apply", "step_r": 0.5, "lock_r": 1.0, "max_notices": 2, "tick": 0.05}


def test_config_defaults_of_the_exit_rules():
    params = load_params()
    assert params["ambiguous_bar_rule"] == "stop_first"
    assert params["exits"]["trailing"]["mode"] in {"off", "apply"}
    assert not params["exits"]["time_stop"]["enabled"]


def test_ambiguous_option_bar_counts_as_stop_even_when_it_opened_beyond_the_target():
    # User decision T-053 (5 Oct 2026): a bar touching both stop and target is a stop, whatever its open.
    idea = option_idea()
    assert step_option(idea, bar(20, 61, 62, 41, 55, 1), 5, PARAMS)[0].type == "STOP_HIT"
    assert idea.ambiguous_bars == 1
    legacy = option_idea()
    events = step_option(legacy, bar(20, 61, 62, 41, 55, 1), 5, dict(PARAMS, ambiguous_bar_rule="open_heuristic"))
    assert events[0].type == "TARGET_1_HIT" and legacy.ambiguous_bars == 1


def test_ambiguous_equity_bar_counts_as_stop():
    idea = equity_idea()
    target, stop = idea.targets[0], idea.stop
    prev = ctx(ll20=1, hh20=10_000)
    step_equity(idea, bar(5, target + 1, target + 2, stop - 1, target, 1, day=date(2026, 9, 30), span=15), 15, prev,
                dict(PARAMS, equity=dict(PARAMS["equity"], convert_on_flash_stop=False)))
    assert idea.events[-1].type == "STOP_HIT" and idea.ambiguous_bars == 1


def test_unknown_rules_are_rejected():
    with pytest.raises(ValueError):
        step_option(option_idea(), bar(20, 52, 61, 41, 55, 1), 5, dict(PARAMS, ambiguous_bar_rule="target_first"))
    notify = params_with(trailing=dict(TRAIL, mode="notify"))
    with pytest.raises(ValueError):
        step_option(option_idea(), bar(20, 52, 57, 50, 56, 1), 5, notify)


def test_trailing_off_moves_nothing():
    idea = option_idea()
    assert step_option(idea, bar(20, 52, 58, 50, 57, 1), 5, params_with(trailing={"mode": "off"})) == []
    assert idea.stop == 42.0


def test_trailing_apply_notifies_moves_and_caps():
    params = params_with(trailing=dict(TRAIL, step_r=0.25))
    idea = option_idea()                                  # entry 51, stop 42 (R 9), targets 60 / 65 / 72
    assert step_option(idea, bar(20, 52, 53, 50, 52.5, 1), 5, params) == []        # +0.22 R: below step
    [event] = step_option(idea, bar(21, 54, 56, 53, 55.5, 1), 5, params)        # +0.56 R
    assert event.type == "STOP_TRAILED" and idea.stop == 47.0 == event.detail["new_stop"]   # 56 − 9
    assert event.detail["next_target"] == 60.0 and event.detail["final_target"] == 72.0
    text = render(idea, event, test=True)
    assert "The engine's stop is now ₹47" in text and "Target 1 ₹60" in text and "final target ₹72" in text
    assert step_option(idea, bar(22, 55, 58, 54, 57, 1), 5, params) == []          # < 0.25 R beyond 56
    [second] = step_option(idea, bar(23, 57, 59.5, 56, 59, 1), 5, params)
    assert idea.stop == 50.5 and second.detail["previous_stop"] == 47.0
    assert step_option(idea, bar(24, 59, 59.9, 58, 59, 1), 5, params) == []        # cap of 2 notices reached
    # T1 resets the reference level, but the cap still holds; the trailed stop then exits as a trailing stop
    assert [e.type for e in step_option(idea, bar(25, 59, 61, 58, 60.5, 1), 5, params)] == ["TARGET_1_HIT"]
    assert idea.stop == 51.0
    assert step_option(idea, bar(26, 60, 60, 50, 50, 1), 5, params)[0].type == "TRAILING_STOP_HIT"


def test_trailed_stop_applies_from_the_next_bar_and_is_never_above_the_high():
    params = params_with(trailing=dict(TRAIL, lock_r=0.0))
    idea = option_idea()
    [event] = step_option(idea, bar(20, 52, 56, 47, 55, 1), 5, params)           # low 47 is before the new stop
    assert idea.status == "ACTIVE" and event.detail["new_stop"] == 56.0 and idea.stop <= 56
    assert step_option(idea, bar(21, 55, 55, 54, 54, 1), 5, params)[0].type == "TRAILING_STOP_HIT"


def test_stop_to_cost_variant():
    params = params_with(stop_to_cost={"enabled": True, "after_r": 0.5})
    idea = option_idea()
    [event] = step_option(idea, bar(20, 52, 56, 50, 55, 1), 5, params)
    assert event.type == "STOP_TRAILED" and event.detail["reason"] == "STOP_TO_COST" and idea.stop == 51.0
    assert step_option(idea, bar(21, 55, 57, 54, 56, 1), 5, params) == []          # one-time move


def test_time_stop_variant():
    params = params_with(time_stop={"enabled": True, "minutes": 10})
    idea = option_idea()                                   # entry_at 10:50
    assert step_option(idea, bar(19, 51, 52, 50, 51, 1), 5, params) == []          # bar ends 10:55
    [event] = step_option(idea, bar(20, 51, 53, 50, 52, 1), 5, params)           # ends 11:00
    assert event.type == "TIME_EXIT" and event.price == 52 and idea.status == "CLOSED"
    assert "Time stop" in render(idea, event)


def test_underlying_invalidation_variant():
    params = params_with(underlying_invalidation={"enabled": True})
    idea = option_idea()                                   # PE, invalidation 2181.6
    assert step_option(idea, bar(20, 51, 52, 49, 50, 1), 5, params, bar(20, 2170, 2180, 2165, 2175, 1)) == []
    assert step_option(idea, bar(21, 50, 50, 47, 48, 1), 5, params) == []         # no underlying bar: skipped
    [event] = step_option(idea, bar(22, 48, 49, 46, 47, 1), 5, params, bar(22, 2175, 2190, 2174, 2185, 1))
    assert event.type == "STOP_HIT" and event.detail["reason"] == "UNDERLYING_INVALIDATION" and event.price == 47
    assert "Setup invalidated" in render(idea, event)
