"""T-2844 (live 5 Nov 2026 09:15): legs carried from 4 Nov gapped through T1-T3 at the open and kept their old stop.

M&M NOV 3000 CE (stop 43.45, LTP 114.6) and NIFTY NOV 24500 CE (stop 73.4) were never trailed: ``manage_exits``
returned nothing once every target was reached; NIFTY NOV 23450 CE stayed at 594.30 because its three trailing notices
(ideas.yaml exits.trailing.max_notices 3) were spent on 4 Nov and the target ladder of ``lifecycle.step`` (after T1 the
stop goes to the entry, after Tn to T(n-1)) was never applied to a tracked leg. Rule now (config/ideas.yaml
exits.trailing step_r 0.5, lock_r 0.75, tick 0.05, max_notices 3 per idea, which a new session does not reset;
lifecycle.step's ladder): a gap through several rungs moves the stop to the highest one reached in ONE move, the trail
and the ladder both candidates; ladder moves are not notices; a stop is never loosened. Fails on the old code."""
from __future__ import annotations

from datetime import datetime

from ideas.ideas.levels import trailing_step
from ideas.ideas.series import IST

AT = datetime(2026, 11, 5, 9, 15, tzinfo=IST)
PARAMS = {"exits": {"trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "max_notices": 3, "tick": 0.05}}}
NIFTY_23450 = {"initial_stop": 436.1, "targets": [576.65, 627.9, 681.15]}


def test_a_gap_through_all_targets_trails_in_one_move_to_the_highest_rung():
    # entry 50, stop 43.45 (R 6.55), targets 59.8 / 63.1 / 66.4; the carried leg opens at 114.6 through all three
    tracked = {"initial_stop": 43.45, "targets": [59.8, 63.1, 66.4]}
    out = trailing_step(50.0, 43.45, [], PARAMS, {"peak": 114.6, "stop": 43.45, "notices": 0, "targets_hit": 3,
                                                  **tracked}, AT)
    assert out["moved"] is True                                   # old: no move (all targets reached)
    assert out["trailing_stop"] == 109.65                         # floor((114.6 - 0.75 x 6.55) / 0.05) x 0.05
    assert out["state"]["notices"] == 1 and out["state"]["targets_hit"] == 3


def test_spent_notices_from_an_earlier_session_still_take_the_reached_target_rung():
    state = {"peak": 1014.9, "stop": 594.3, "trail_level": 656.0, "notices": 3, "targets_hit": 3, **NIFTY_23450}
    out = trailing_step(519.6, 436.1, [], PARAMS, state, AT)
    assert out["moved"] is True and out["trailing_stop"] == 627.9   # T2 after T3; old: 594.30 kept
    assert out["state"]["notices"] == 3                              # the ladder is no trailing notice


def test_a_gap_through_two_targets_takes_the_higher_of_the_trail_and_the_ladder():
    state = {"peak": 660.0, "stop": 436.1, "notices": 0, "targets_hit": 2, **NIFTY_23450}
    out = trailing_step(519.6, 436.1, [], PARAMS, state, AT)
    assert out["moved"] is True and out["trailing_stop"] == 597.35   # trail 660 - 0.75 x 83.5 beats the ladder 576.65
    spent = trailing_step(519.6, 436.1, [], PARAMS, {**state, "notices": 3}, AT)
    assert spent["trailing_stop"] == 576.65                          # notices spent: the ladder rung T1


def test_a_stop_is_never_loosened_by_the_ladder():
    state = {"peak": 640.0, "stop": 600.0, "trail_level": 640.0, "notices": 3, "targets_hit": 2, **NIFTY_23450}
    out = trailing_step(519.6, 436.1, [], PARAMS, state, AT)
    assert out["moved"] is False and out["trailing_stop"] == 600.0
