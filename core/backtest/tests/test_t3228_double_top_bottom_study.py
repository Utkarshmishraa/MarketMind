"""T-3228: the W / M detector, the walk, the forward read and the bar, on a small synthetic series whose answers are worked out by hand."""
from __future__ import annotations

from dataclasses import replace
from datetime import date

import numpy as np
import pytest

from backtest.tools import double_top_bottom_study as dt

# index: open, high, low, close. Swing lows (k = 1): bar 2 (7.0) and bar 6 (7.2); the peak between them is bar 4 (10.2).
BARS = [
    (10.0, 10.5, 9.5, 10.0),
    (10.0, 10.0, 8.0, 8.5),
    (8.5, 9.0, 7.0, 7.5),      # first low L1 = 7.0
    (7.5, 9.0, 7.5, 8.8),
    (8.8, 10.2, 8.5, 10.0),    # neckline P = 10.2
    (10.0, 10.0, 8.6, 8.8),
    (8.8, 9.0, 7.2, 7.6),      # second low L2 = 7.2 (0.2 from L1, under 1 ATR)
    (7.6, 9.5, 7.4, 9.4),      # L2 known at this close (k = 1); no close above P yet: the second-test signal
    (9.4, 10.6, 9.3, 10.5),    # first close above 10.2: confirmed
    (10.6, 11.0, 10.4, 10.9),  # confirmed entry at this open, 10.6
    (10.9, 13.5, 10.8, 13.3),  # target 10.2 + 3.2 = 13.4 reached
    (13.0, 13.2, 12.5, 12.8),
]
READ = replace(dt.PRIMARY, k=1, gap=(2, 10), tol_atr=1.0, depth_atr=2.0, hold=3)


def series(bars=BARS, intraday=False, entry_ok=None, month=1) -> dt.Series:
    o, h, l, c = (np.array(col, dtype=float) for col in zip(*bars))
    n = len(bars)
    return dt.Series(o, h, l, c, np.ones(n), np.arange(n, dtype=np.int64) if not intraday else np.zeros(n, dtype=np.int64), np.zeros(n, dtype=np.int64),
                     np.ones(n, dtype=bool) if entry_ok is None else entry_ok, np.full(n, n - 1 if intraday else -1, dtype=np.int64), np.ones(n),
                     np.full(n, month, dtype=np.int8), intraday)


def test_swing_lows_known_k_bars_later():
    assert dt.swing_lows(series().l, 1).tolist() == [2, 6]


def test_w_found_with_hand_computed_levels():
    (p,) = dt.patterns(series(), READ)
    assert (p["i1"], p["i2"], p["peak"], p["known"]) == (2, 6, 4, 7)
    assert p["neck"] == 10.2 and p["bottom"] == 7.0
    assert p["height"] == pytest.approx(3.2) and p["stop"] == pytest.approx(6.75)
    assert p["second_test"] == 7 and p["confirmed"] == 8


def test_confirmed_trade_hits_the_measured_move():
    rows, _ = dt.trades(series(), READ, "confirmed", 1)
    (r,) = rows
    assert (r["entry_i"], r["exit_i"], r["outcome"]) == (9, 10, "TARGET")
    assert r["entry"] == 10.6 and r["target"] == pytest.approx(13.4)
    assert r["points"] == pytest.approx(2.8) and r["risk"] == pytest.approx(3.85)
    assert r["fwd"][0] == pytest.approx(0.3)          # close of the entry bar 10.9 less the entry 10.6


def test_second_test_targets_the_neckline():
    (r,), _ = dt.trades(series(), READ, "second test", 1)
    assert (r["entry_i"], r["entry"], r["exit_i"], r["exit"], r["outcome"]) == (8, 9.4, 8, 10.2, "TARGET")


def test_bulkowski_target_is_the_cited_fraction():
    (r,), _ = dt.trades(series(), replace(READ, target="bulkowski"), "confirmed", 1)
    assert r["target"] == pytest.approx(10.2 + 0.65 * 3.2)


def test_m_is_the_w_on_the_mirrored_series():
    top = [(20 - o, 20 - l, 20 - h, 20 - c) for o, h, l, c in BARS]       # the same shape upside down: an M with neckline 9.8
    s = series(top).mirror()
    (p,) = dt.patterns(s, READ)
    assert (p["i1"], p["i2"], p["confirmed"]) == (2, 6, 8) and -p["neck"] == pytest.approx(9.8)
    (r,), _ = dt.trades(s, READ, "confirmed", -1)
    assert r["outcome"] == "TARGET" and r["points"] == pytest.approx(2.8)   # short from 9.4 to 6.6: 2.8 points on the side


def test_a_stop_touch_wins_over_the_target_in_one_bar():
    bars = BARS[:10] + [(10.9, 13.5, 6.0, 7.0), BARS[11]]
    (r,), _ = dt.trades(series(bars), READ, "confirmed", 1)
    assert (r["outcome"], r["exit"]) == ("STOP", 6.75)


def test_tolerance_gap_and_depth_reject():
    assert dt.patterns(series(), replace(READ, tol_atr=0.1)) == []          # 0.2 apart
    assert dt.patterns(series(), replace(READ, gap=(5, 10))) == []          # 4 bars apart
    assert dt.patterns(series(), replace(READ, depth_atr=3.5)) == []        # height 3.2
    assert dt.patterns(series(), replace(READ, tol_atr=9, tol_pct=2.0)) == []   # 0.2 is 2.9 % of 7.0
    assert len(dt.patterns(series(), replace(READ, tol_atr=9, tol_pct=3.0))) == 1


def test_monthly_filter_and_daily_atr_stop():
    assert dt.patterns(series(month=-1), replace(READ, monthly=True)) == []
    assert len(dt.patterns(series(month=1), replace(READ, monthly=True))) == 1
    (p,) = dt.patterns(series(), replace(READ, stop="daily_atr"))
    assert p["stop"] == pytest.approx(6.0)


def test_intraday_late_signal_is_not_entered():
    ok = np.ones(len(BARS), dtype=bool)
    ok[8] = False
    rows, skipped = dt.trades(series(intraday=True, entry_ok=ok), READ, "confirmed", 1)
    assert rows == [] and skipped["late or next session"] == 1


def test_time_exit_at_the_hold():
    (r,), _ = dt.trades(series(), replace(READ, hold=1), "confirmed", 1)
    assert (r["outcome"], r["exit_i"], r["exit"]) == ("TIME", 9, 10.9)


def test_cluster_t_by_hand():
    mean, t = dt.cluster_t(np.array([1, 1, 2, 2, 3, 3.0]), np.array([0, 0, 1, 1, 2, 2]))
    assert mean == 2.0 and t == pytest.approx(2 / (1 / 3) ** 0.5)


def test_month_trend_reads_closed_months_only():
    days = [date(2020, 1, 31), date(2020, 2, 1), date(2020, 2, 28), date(2020, 3, 2), date(2020, 3, 31), date(2020, 4, 1)]
    closes = [10, 11, 12, 13, 11, 14]
    assert dt.month_trend(days, closes, months=2) == [0, 0, 0, 1, 1, -1]


def test_control_is_the_same_slot_mean():
    s = series()
    ctrl = dt.control(s, (1,))
    expect = np.mean([s.c[t + 1] - s.o[t + 1] for t in range(len(BARS) - 1)])
    assert ctrl[0][0] == pytest.approx(expect)


def test_verdict_needs_every_part():
    good = {"net_r": 0.3, "t": 3.2, "half1_r": 0.2, "half2_r": 0.4, "stress_r": 0.25}
    assert dt.verdict(good, {"a": {"net_r": 0.1}})["holds"] is True
    assert dt.verdict({**good, "t": 2.9}, {"a": {"net_r": 0.1}})["holds"] is False
    assert dt.verdict({**good, "half1_r": -0.1}, {"a": {"net_r": 0.1}})["holds"] is False
    assert dt.verdict(good, {"a": {"net_r": 0.1}, "b": {"net_r": -0.01}})["holds"] is False


def test_trial_names_count_daily_only_readings_once():
    names = dt.trial_names()
    per_side = len(dt.READINGS) + 2 * (len(dt.READINGS) - len(dt.DAILY_ONLY))
    assert len(names) == len(set(names)) == 2 * 2 * 2 * per_side
