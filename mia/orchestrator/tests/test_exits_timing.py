"""Exit management, ambiguous bars and entry-timing variants (T-053, T-185, T-186; user point 2, 5 Oct 2026)."""
import copy
from dataclasses import replace
from datetime import date

import pytest

from orchestrator.ideas.lifecycle import step_equity, step_option
from orchestrator.ideas.messages import render
from orchestrator.ideas.params import load_params
from orchestrator.ideas.policy import apply_staged_budget
from orchestrator.ideas.staged import find_approaching, simulate_staged, staged_defaults
from orchestrator.tests.test_ideas_engine import PARAMS, bar, ctx, equity_idea, option_idea
from orchestrator.tests.test_staged_alerts import CONTRACTS, PREV, minute_bars


def params_with(**exits) -> dict:
    params = copy.deepcopy(PARAMS)
    for name, value in exits.items():
        params["exits"][name].update(value)
    return params


TRAIL = {"mode": "apply", "step_r": 0.5, "lock_r": 1.0, "max_notices": 2, "tick": 0.05}


def test_config_defaults_and_staged_section_share_exit_rules():
    params = load_params()
    assert params["ambiguous_bar_rule"] == "stop_first"
    assert params["exits"]["trailing"]["mode"] in {"off", "apply"}
    for key in ("ambiguous_bar_rule", "exits", "entry_timing"):
        assert params["staged"][key] == params[key]
    assert not params["exits"]["time_stop"]["enabled"] and not params["entry_timing"]["retest"]["enabled"]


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


def staged_params(**timing) -> dict:
    params = {**staged_defaults(), "loss_filters": {"mode": "off"}}   # entry timing alone (T-1006 filters: own test)
    params["entry_timing"] = copy.deepcopy(params["entry_timing"])
    for name, value in timing.items():
        params["entry_timing"][name].update(value)
    return params


def test_retest_entry_waits_for_the_broken_level_to_hold():
    # level 100 (previous-day high), ATR 4: band 0.6. Break 09:41, extend to 101.5, retest 100.3 at 10:30, hold.
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6, "10:00": 101.5, "10:30": 100.3, "10:31": 100.7})
    premium = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:00": 6.0, "10:30": 4.9, "10:31": 5.2, "11:30": 9.0})
    params = staged_params(retest={"enabled": True, "within_atr": 0.15, "hold_minutes": 3})
    ideas = simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], params)
    idea = ideas[0]
    kinds = {e.type: e for e in idea.events}
    assert kinds["IDEA"].detail["condition"] == "at" and kinds["IDEA"].at.strftime("%H:%M") == "10:34"
    assert kinds["ACTIVATED"].price == 5.2 and "retest of the broken level" in " ".join(idea.reasons)


def test_approaching_notice_precedes_the_watchlist_without_lookahead():
    # 09:35-09:39: spot 99.8 (0.05 ATR short of 100) on 5x volume; break at 09:41
    spot = [replace(b, volume=5000) if "09:35" <= b.ts.strftime("%H:%M") < "09:40" else b
            for b in minute_bars({"09:15": 98.0, "09:35": 99.8, "09:41": 100.6})]
    premium = minute_bars({"09:15": 4.0, "09:50": 5.0})
    params = staged_params(approaching={"enabled": True})
    ideas = simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], params)
    types = [e.type for e in ideas[0].events]
    assert types[:2] == ["APPROACHING", "WATCHLIST"]
    approach = ideas[0].events[0]
    assert approach.at.strftime("%H:%M") == "09:40" and approach.detail["distance_atr"] <= 0.25
    assert "approaching its previous-day high" in render(ideas[0], approach)
    # the same session cut before the break: the notice exists on its own (no future data needed)
    early = [b for b in spot if b.ts.strftime("%H:%M") < "09:41"]
    alone = simulate_staged("X", PREV, early, CONTRACTS, lambda c: premium if c.strike == 105 else [], params)
    assert [e.type for e in alone[0].events] == ["APPROACHING"] and alone[0].status == "APPROACHING"
    assert alone[0].idea_id == ideas[0].idea_id and alone[0].events[0].event_id == approach.event_id
    budget = copy.deepcopy(PARAMS)
    budget["notifications"]["staged_approaching_per_session"] = 0
    budget["notifications"]["fno_count_limits"] = True   # the old count limits (user 8 Oct: off in config)
    apply_staged_budget(alone, budget, {})
    assert alone[0].events[0].event_id in alone[0].silent_events


def test_approaching_index_skips_volume_but_stock_keeps_volume_filter():
    zero_volume_index = [replace(b, volume=0) for b in minute_bars({"09:15": 99.8}, end="09:29")]
    low_volume_stock = [replace(b, volume=1) for b in minute_bars({"09:15": 99.8}, end="09:29")]
    rule = {"volume_window_minutes": 5, "within_atr": 0.25, "volume_ratio": 2.0}
    params = {"latest_watch": "15:00"}

    index_notice = find_approaching(PREV, zero_volume_index, "CE", rule, params, "NIFTY 50")
    stock_notice = find_approaching(PREV, low_volume_stock, "CE", rule, params, "MAZDOCK")

    assert index_notice is not None and index_notice[2] <= 0.25 and index_notice[3] is None
    assert stock_notice is None


def test_trailing_notices_follow_the_idea_budget():
    params = {**staged_defaults(), "loss_filters": {"mode": "off"}}   # trailing alone (T-1006 filters: own test)
    params["exits"] = copy.deepcopy(params["exits"])
    params["exits"]["trailing"].update(TRAIL)
    spot = minute_bars({"09:15": 99.0, "09:41": 100.6})
    # entry 5.10 (activated 10:21), initial stop 4.35, T1 5.60: the 10:40 high 5.52 is +0.56 R, short of T1
    premium = minute_bars({"09:15": 4.0, "09:50": 5.0, "10:05": 4.6, "10:10": 4.62, "10:20": 5.2, "10:40": 5.5})
    ideas = []
    for symbol in ("A", "B"):
        for idea in simulate_staged("X", PREV, spot, CONTRACTS, lambda c: premium if c.strike == 105 else [], params):
            idea.symbol = symbol
            ideas.append(idea)
    trailed = [i for i in ideas if any(e.type == "STOP_TRAILED" for e in i.events)]
    assert len(trailed) == 2
    limited = {**PARAMS, "notifications": {**PARAMS["notifications"], "fno_count_limits": True}}   # the old limits
    apply_staged_budget(ideas, limited, {"A": "Auto", "B": "Banks"})
    a, b = trailed
    a_trail = next(e for e in a.events if e.type == "STOP_TRAILED")
    b_trail = next(e for e in b.events if e.type == "STOP_TRAILED")
    assert a_trail.event_id not in a.silent_events      # notified idea: stop move reaches the inbox
    assert b_trail.event_id in b.silent_events          # same 15-minute window: idea silenced, so is its trail
