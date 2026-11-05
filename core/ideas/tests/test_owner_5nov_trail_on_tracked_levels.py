"""Owner 5 Nov 2026 (NIFTY NOV 23450 CE, BUY 65 at 519.60): the table's stop at entry was 436.10 but each trail call
recomputed the levels and measured the trail from a stop of 437.35 (R 82.25 instead of 83.50), so the last trail read
594.30 where the rule (ideas.yaml exits.trailing: step_r 0.5, lock_r 0.75, tick 0.05; lifecycle.manage_exits) on the
tracked levels gives 593.35. Fails on the old code: trailing_step ignored the tracked initial stop and targets."""
from __future__ import annotations

from datetime import datetime

from ideas.ideas.levels import trailing_step
from ideas.ideas.series import IST

AT = datetime(2026, 11, 4, 9, 27, tzinfo=IST)
PARAMS = {"exits": {"trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "max_notices": 3, "tick": 0.05}}}
TRACKED = {"initial_stop": 436.1, "targets": [576.65, 627.9, 681.15]}


def test_the_trail_is_measured_on_the_levels_the_trade_is_tracked_on():
    state = {"peak": 656.0, "stop": 547.35, "trail_level": 610.0, "notices": 2, "targets_hit": 2, **TRACKED}
    # the recomputed levels of the moment (437.35 / other targets) are what the service would pass in
    out = trailing_step(519.6, 437.35, [580.0, 630.0, 690.0], PARAMS, state, AT)
    assert out["moved"] is True
    assert out["initial_stop"] == 436.1
    assert out["trailing_stop"] == 593.35          # floor((656 - 0.75 x 83.50) / 0.05) x 0.05; old: 594.30 (R 82.25)


def test_the_three_moves_of_the_live_trade_on_one_r():
    stop, state = 436.1, {"notices": 0, "targets_hit": 0, **TRACKED}
    moves = []
    for peak, hit in ((562.45, 0), (610.0, 1), (656.0, 2)):
        out = trailing_step(519.6, 437.35, [580.0, 630.0, 690.0], PARAMS,
                            {**state, "peak": peak, "stop": stop, "targets_hit": hit}, AT)
        assert out["moved"]
        stop, state = out["trailing_stop"], {**out["state"], **TRACKED}
        moves.append(stop)
    assert moves == [499.8, 547.35, 593.35]       # old: 500.75, 548.30, 594.30


def test_without_tracked_levels_the_given_levels_are_used_as_before():
    out = trailing_step(519.6, 436.1, [576.65, 627.9, 681.15], PARAMS,
                        {"peak": 562.45, "stop": 436.1, "notices": 0, "targets_hit": 0}, AT)
    assert out["initial_stop"] == 436.1 and out["trailing_stop"] == 499.8
