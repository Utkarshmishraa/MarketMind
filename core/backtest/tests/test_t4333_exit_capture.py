"""T-4333 exit study: the frozen entries of a live My strategy row become Trades on the underlying. Pins: the entry is the signal's own entry and
stop (mirrored for a short, so the walker is written once for the long side); the path ends at the plan's own exit; the plan exit walked on the
rebuilt path reproduces the stored label's net R (a rebuild that does not match its own source is not evidence); the cost is one futures round trip
in price points; a plan that holds overnight is refused (the study covers same-day plans); a signal with no finished plan is left out."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from backtest.research import exit_capture as xc, exit_rules as xr
from backtest.tests.test_t3244_my_strategy_rules import DOWN, UP, _with
from backtest.tools import my_strategy_rules as msr

COST_PCT = 0.02


def _trades(key: str, inp):
    settings, strategy = msr.strategy_of(key)
    return xc.futures_trades(inp, settings, strategy, COST_PCT, "NIFTY 50", "MY_TEST")


def test_a_short_signal_is_mirrored_so_one_walker_serves_both_sides():
    inp = _with(DOWN, "dema-10-20-15-breakdown")
    trades = _trades("dema-10-20-15-breakdown", inp)
    assert trades, "a falling market gives breakdown signals"
    for t in trades:
        assert t.side == "SHORT" and t.entry > t.stop and t.r0 > 0           # mirrored: the stop is below the entry in the walker's space
        assert t.xc[t.i0] == pytest.approx(-inp.intraday[__import__("datetime").date.fromisoformat(t.session)][t.i0 - t.s0].close)
        assert t.i0 > t.s0 - 1 and t.i0 < t.n - 1 and t.lot == 1


def test_the_plan_exit_on_the_rebuilt_path_reproduces_the_stored_label():
    inp = _with(DOWN, "dema-10-20-15-breakdown")
    trades = _trades("dema-10-20-15-breakdown", inp)
    diffs = [xr.net_r(t, xr.BASE, xc.futures_cost) - t.stored_net_r for t in trades]
    assert diffs and max(abs(d) for d in diffs) < 0.05, "the walker's plan exit is the label's: same stop, same exit time, same cost"
    base = xc.baseline_check(trades, xc.futures_cost)
    assert base["n"] == len(trades) and base["share_within_tolerance"] == 1.0


def test_the_cost_is_one_futures_round_trip_in_price_points_and_the_path_ends_at_the_plans_exit():
    inp = _with(DOWN, "dema-10-20-15-breakdown")
    t = _trades("dema-10-20-15-breakdown", inp)[0]
    assert t.meta["cost_points"] == pytest.approx(COST_PCT / 100.0 * abs(t.entry))
    assert xc.futures_cost(t, 0.0, 0, "STOP") == t.meta["cost_points"]
    last = t.ts[-1]
    assert last is not None and (last + timedelta(minutes=5)).time() <= xr.datetime(2000, 1, 1, 15, 30).time()


def test_an_overnight_plan_is_refused_and_a_breakdown_row_only_ever_gives_short_trades():
    with pytest.raises(ValueError, match="same-day"):
        _trades("late-day-index-calls", _with(UP, "late-day-index-calls"))
    assert {t.side for t in _trades("dema-10-20-15-breakdown", _with(UP, "dema-10-20-15-breakdown"))} <= {"SHORT"}


def test_the_grid_runs_on_these_trades_without_a_missing_figure():
    trades = _trades("dema-10-20-15-breakdown", _with(DOWN, "dema-10-20-15-breakdown"))
    for rule in xr.GRID:
        vals = [xr.net_r(t, rule, xc.futures_cost) for t in trades]
        assert all(v is not None and np.isfinite(v) for v in vals), xr.rule_name(rule)
