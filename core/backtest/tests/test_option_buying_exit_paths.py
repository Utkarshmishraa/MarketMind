"""Option buying study, exit paths (owner 19 Nov 2026): the pre-registered exit grid on premium paths, train then holdout. Made-up paths, no clock."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import numpy as np
import pytest

from backtest.research import exit_paths as ep

IST = timezone(timedelta(hours=5, minutes=30))


def _sessions(n):
    out, d = [], date(2024, 1, 1)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _path(ohlc, entry=100.0, stop=90.0, t1=110.0, side="CE", under=None, invalid=None, session="2025-03-04"):
    ts = [datetime(2025, 3, 4, 10, 0, tzinfo=IST) + timedelta(minutes=5 * i) for i in range(len(ohlc))]
    a = np.array(ohlc, dtype=float)
    return ep.Path(ts, a[:, 0], a[:, 1], a[:, 2], a[:, 3], entry, stop, t1, ts[0], side, session, 100,
                   None if under is None else np.array(under, dtype=float), invalid)


def _free(p, price, j, why):
    return 0.0


def test_stop_target_and_the_stop_first_rule_inside_a_bar():
    both = _path([(100, 112, 89, 100)])   # touches the stop (90) and T1 (110) in one bar: the stop is taken
    assert ep.net_r(both, ep.BASELINE, _free) == pytest.approx(-1.0)
    up = _path([(100, 104, 99, 103), (103, 111, 102, 108)])
    assert ep.net_r(up, ep.BASELINE, _free) == pytest.approx(1.0)
    gap = _path([(100, 101, 99, 100), (85, 86, 80, 84)])   # opens through the stop: fills at the open, worse than -1 R
    assert ep.net_r(gap, ep.BASELINE, _free) == pytest.approx(-1.5)


def test_costs_are_taken_off_in_r_of_the_initial_risk():
    p = _path([(100, 112, 99, 111)])
    assert ep.net_r(p, ep.BASELINE, lambda *a: 100.0) == pytest.approx(1.0 - 100.0 / (10 * 100))


def test_trailing_ladder_breakeven_and_time_exits():
    run = _path([(100, 112, 99, 111), (111, 125, 110, 124), (124, 126, 115, 116)])
    trail = {"kind": "trail", "stop_r": 1.0, "activate_r": 0.5, "trail_r": 1.0, "max_bars": None}
    assert ep.net_r(run, trail, _free) == pytest.approx(1.5)   # the stop sees the PRIOR highs only: 125 less 1 R = 115 stops it: +1.5 R
    ladder = {"kind": "ladder", "stop_r": 1.0, "t1_r": 1.0, "t2_r": 2.0}
    assert ep.net_r(run, ladder, _free) == pytest.approx(0.5 * 1.0 + 0.5 * 2.0)
    fail = _path([(100, 112, 99, 111), (111, 112, 99, 100), (100, 101, 80, 85)])   # T1 first, then back to the entry: the rest leaves at breakeven
    assert ep.net_r(fail, ladder, _free) == pytest.approx(0.5 * 1.0 + 0.5 * 0.0)
    be = {"kind": "breakeven", "stop_r": 1.0, "trigger_r": 0.5, "target_r": None}
    retrace = _path([(100, 106, 99, 105), (105, 106, 95, 96)])
    assert ep.net_r(retrace, be, _free) == pytest.approx(0.0)
    timed = {"kind": "fixed", "stop_r": 1.0, "target_r": None, "max_bars": 2}
    assert ep.net_r(_path([(100, 104, 99, 102), (102, 106, 101, 105), (105, 130, 104, 129)]), timed, _free) == pytest.approx(0.5)


def test_signal_reversal_exit_needs_the_underlying_and_uses_the_bar_close():
    p = _path([(100, 103, 98, 102), (102, 103, 96, 97), (97, 98, 95, 96)], under=[50, 48, 47], invalid=49.0)
    rule = {"kind": "reversal", "stop_r": 1.0, "target_r": None}
    assert ep.net_r(p, rule, _free) == pytest.approx(-0.3)   # exits at the close of the second bar, 97
    assert ep.net_r(_path([(100, 103, 98, 102)]), rule, _free) is None


def test_grid_study_reads_the_train_best_rule_once_on_the_holdout():
    rng = np.random.default_rng(3)
    sessions = _sessions(500)
    paths = []
    for s in sessions:
        for _ in range(3):
            c = 100 + np.cumsum(rng.normal(0, 4, size=12))
            paths.append(_path([(c[k - 1] if k else 100.0, c[k] + 3, c[k] - 3, c[k]) for k in range(12)], session=s))
    res = ep.grid_study(paths, _free, rules=ep.GRID[:30], holdout_from=sessions[300], reps=50)
    plan = ep.rule_name(ep.BASELINE)
    best = max((r for r in res["rows"] if r["name"] != plan and r["n_train"] >= 300), key=lambda r: r["train_mean_r"])
    assert res["train_best"]["name"] == best["name"]
    assert res["train_best"]["n"] > 100 and res["baseline"]["n"] > 100
    # random walks: no rule has an edge, so the rule picked on the train data does worse on the holdout than it did on the train data
    assert res["train_best"]["train_mean_r"] > res["train_best"]["holdout_mean_r"]
    assert res["holdout_mean_r_over_rules"]["of"] == 30
    # PBO of a grid of rules with no edge: the best in half the months is about as likely to be below the median as above it in the other half
    assert res["pbo"]["state"] == "OK" and 0.2 <= res["pbo"]["pbo"] <= 0.8


def test_excursions_count_the_share_that_reach_a_gain_before_the_stop():
    ups = _path([(100, 130, 99, 125)])
    down = _path([(100, 101, 80, 85), (85, 140, 84, 130)])   # the stop comes first
    ex = ep.excursions([ups, down])
    assert ex["levels"]["+25%"] == {"any_time": 1.0, "before_plan_stop": 0.5}
    assert len(ep.GRID) == 113


def test_theta_drag_is_negative_and_larger_closer_to_expiry():
    def with_contract(expiry):
        p = _path([(100, 101, 99, 100)] * 40, under=[1000.0] * 40)
        p.meta = {"iv": 0.3, "contract": {"strike": 1000.0, "expiry": expiry, "type": "CE"}}
        return p
    far = ep.theta_drag_r(with_contract("2025-03-27"), 39, 0.065)
    near = ep.theta_drag_r(with_contract("2025-03-05"), 39, 0.065)
    assert far < 0 and near < far   # the same 200 minutes cost more R one day before expiry than three weeks before
    no_under = _path([(100, 101, 99, 100)])
    assert ep.theta_drag_r(no_under, 0, 0.065) is None


def test_baseline_check_compares_the_walker_with_the_stored_label():
    a = _path([(100, 112, 99, 111)])
    a.meta = {"stored_net_r": 1.0}
    b = _path([(100, 101, 80, 85)])
    b.meta = {"stored_net_r": -1.0}
    c = _path([(100, 104, 99, 103), (103, 111, 102, 108)])
    c.meta = {"stored_net_r": 0.5}   # the walker says +1.0: a mismatch the check must show
    got = ep.baseline_check([a, b, c], _free)
    assert got["n"] == 3 and got["share_within_tolerance"] == pytest.approx(2 / 3) and got["mean_abs_difference_r"] == pytest.approx(0.5 / 3)


def test_from_capture_starts_at_the_fill_bar_and_keeps_the_stored_result():
    rec = {"row": {"entry_at": "2025-03-04T10:05:00+05:30", "entry": 100.0, "stop": 90.0, "t1": 110.0, "side": "CE", "session": "2025-03-04", "lot_size": 100,
                   "net_rupees": 500.0, "risk_rupees": 1000.0, "symbol": "X", "iv": 0.3},
           "bars": [["2025-03-04T10:00:00+05:30", 99, 101, 98, 100], ["2025-03-04T10:05:00+05:30", 100, 104, 99, 103], ["2025-03-04T10:10:00+05:30", 103, 111, 102, 108]],
           "under": [None, [10, 11, 9, 10, 1], [10, 12, 9, 11, 1]], "contract": {"lot": 100}}
    p = ep.from_capture(rec)
    assert len(p.c) == 2 and p.o[0] == 100 and p.meta["stored_net_r"] == 0.5 and p.under_close.tolist() == [10.0, 11.0]
    assert ep.from_capture({**rec, "row": {**rec["row"], "entry_at": "2025-03-04T11:00:00+05:30"}}) is None   # no bar at or after the entry instant
