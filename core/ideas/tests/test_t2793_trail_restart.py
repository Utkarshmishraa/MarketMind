"""T-2793 (5 Nov, NIFTY NOV 23450 CE: the Tracker trailed to an exit at 10:17 the idea engine would not have taken): the
idea engine (lifecycle.step_option, the rule the backtests measure) on a target hit moves the stop to the ladder rung
(T1 -> entry, T2 -> T1) AND restarts the trail from that target (``trail_level`` = the target, no trail in the bar that
hit it). The Tracker's ``levels.trailing_step`` took the ladder (T-2844) but trailed on from the old trail level in the
same answer, so its stop sat tighter than the engine's. The caller now says which targets it had answered
(``targets_answered``); a target reached since restarts the trail as the engine does. Fixed clock, pure functions."""
from __future__ import annotations

from datetime import datetime, timedelta

from ideas.ideas.levels import trailing_step
from ideas.ideas.lifecycle import Idea, step_option
from shared.session import IST
from shared.contracts.bar import Bar

AT = datetime(2026, 11, 5, 9, 20, tzinfo=IST)
RULES = {"trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "max_notices": 3, "tick": 0.05}}
PARAMS = {"exits": RULES}
TRACKED = {"initial_stop": 80.0, "targets": [120.0, 140.0, 160.0]}   # entry 100, R 20


def engine_stops(highs: list[float]) -> list[float]:
    """The idea engine's stop after each 1-minute bar (low one point under the high: never at the stop)."""
    idea = Idea(idea_id="t", kind="OPTION", symbol="", side="BUY", family="T", horizon="OPTION", entry=100.0,
                entry_at=AT, stop=80.0, targets=[120.0, 140.0, 160.0], reasons=[], opened_session=AT.date())
    out = []
    for n, high in enumerate(highs):
        step_option(idea, Bar(AT + timedelta(minutes=n), high - 1, high, high - 1, high, 0.0), 1, {"exits": RULES})
        out.append(idea.stop)
    return out


def tracker_stops(highs: list[float], answered: bool = True) -> list[float]:
    """The Tracker's stop after each peak, asking trailing_step as personal_trades does."""
    state, out = {"stop": 80.0, "notices": 0, "targets_hit": 0}, []
    for high in highs:
        hit = sum(1 for t in TRACKED["targets"] if high >= t)
        hit = max(hit, state["targets_hit"])
        ask = {**state, "peak": max(high, state.get("peak") or 0.0), "targets_hit": hit, **TRACKED}
        if answered:
            ask["targets_answered"] = state["targets_hit"]
        answer = trailing_step(100.0, 80.0, [], PARAMS, ask, AT)
        state = {**answer["state"], "targets_hit": hit}
        out.append(answer["trailing_stop"])
    return out


def test_a_target_hit_restarts_the_trail_from_the_target_as_the_engine_does():
    highs = [110.0, 121.0, 129.0, 131.0, 141.0, 151.0]
    assert engine_stops(highs) == [95.0, 100.0, 100.0, 116.0, 120.0, 136.0]
    assert tracker_stops(highs) == engine_stops(highs)
    # old: the answer that took T1 trailed on from the last trail level 110 (121 - 0.75 x 20 = 106)
    assert tracker_stops(highs, answered=False)[:2] == [95.0, 106.0]


def test_the_restart_keeps_the_target_as_the_next_trail_base_and_counts_no_notice():
    out = trailing_step(100.0, 80.0, [], PARAMS, {"peak": 121.0, "stop": 80.0, "notices": 0, "targets_hit": 1,
                                                   "targets_answered": 0, **TRACKED}, AT)
    assert out["trailing_stop"] == 100.0 and out["state"]["trail_level"] == 120.0
    assert out["state"]["notices"] == 0 and out["trail_restarted_at_target"] == 1


def test_a_gap_through_two_targets_takes_the_higher_rung_and_trails_from_the_second():
    out = trailing_step(100.0, 80.0, [], PARAMS, {"peak": 146.0, "stop": 80.0, "notices": 0, "targets_hit": 2,
                                                   "targets_answered": 0, **TRACKED}, AT)
    assert engine_stops([146.0]) == [120.0]
    assert out["trailing_stop"] == 120.0 and out["state"]["trail_level"] == 140.0
