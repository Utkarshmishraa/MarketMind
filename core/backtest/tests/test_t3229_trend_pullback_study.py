"""T-3229: the trend pullback study's pure parts on small synthetic series with hand-computed answers. SIMULATED bars only.
Old code: no such study, so every test fails on it. What matters: monthly pivots are read only once confirmed by closed months, the weekly RSI only from closed
weeks, the base needs no new low before the break, stops fill at the open on a gap, the Chandelier only ratchets up, delivery costs come off."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from backtest.tools import trend_pullback_study as tp


def test_monthly_pivot_is_known_only_after_its_confirming_months_close():
    days = [date(2020, m, 15) for m in range(1, 8)]          # one session per month: each day closes its month once the next one exists
    highs = np.array([1, 2, 5, 3, 2, 4, 1], dtype=float)
    pivot, months = tp.monthly_pivot_high(days, highs, 2)
    # month 2 (high 5) beats 2 months each side; confirmed when month 4 has closed, i.e. at day 4's close (day 5 is in a later month)
    assert np.isnan(pivot[:4]).all()
    assert list(pivot[4:]) == [5, 5, 5]
    assert list(months) == [1, 2, 3, 4, 5, 6, 6]              # the last day has no next session: its month is still forming
    one, _ = tp.monthly_pivot_high(days, highs, 1)
    # strength 1: month 2 confirmed at day 3; month 5 (4 > 2 and > 1) would need month 6 closed, which never happens
    assert np.isnan(one[2]) and one[3] == 5 and one[6] == 5


def test_trend_filter_needs_the_pivot_to_be_the_life_high_and_the_close_near_it():
    closes = np.array([4.0, 4.3, 4.2, 6.0])
    highs = np.array([5.0, 5.0, 5.0, 6.1])
    pivot = np.array([5.0, 5.0, 5.0, 5.0])
    months = np.array([30, 30, 30, 30])
    got = tp.trend_filter(closes, highs, pivot, months, 0.15)
    # 0.85 x 5 = 4.25: 4.0 fails, 4.3 passes, 4.2 fails; day 3 made a new high (6.1) above the pivot: no longer the "last pivot is the life high"
    assert list(got) == [False, True, False, False]
    assert not tp.trend_filter(closes, highs, pivot, np.array([23] * 4), 0.15).any()    # under 24 closed months: never


def test_weekly_rsi_reads_closed_weeks_only():
    start = date(2024, 1, 1)                                   # a Monday
    days = [start + timedelta(days=7 * w + d) for w in range(4) for d in range(5)] + [start + timedelta(days=28)]
    closes = np.array([v for v in (10, 12, 11, 13) for _ in range(5)] + [13], dtype=float)
    got3 = tp.weekly_rsi_min(days, closes, 3, period=2)
    got1 = tp.weekly_rsi_min(days, closes, 1, period=2)
    # weekly closes 10, 12, 11, 13; RSI(2): seed at week 2 gain (2+0)/2 = 1, loss (0+1)/2 = 0.5 -> 66.67; week 3 gain 1.5, loss 0.25 -> 85.71
    assert np.isnan(got1[13])                                  # week 2 closes on day 14
    assert got1[14] == pytest.approx(200 / 3)
    assert got1[19] == pytest.approx(600 / 7)                  # week 3 closes on day 19: day 20 is in a later week
    assert got3[19] == pytest.approx(200 / 3)                  # the lowest of the last 3 closed weeks
    assert got1[20] == pytest.approx(600 / 7)                  # the forming week does not count


def test_base_candle_shapes_and_their_lows():
    #            hammer       red    engulf     red    harami    plain
    o = np.array([10.0,       10.0,  9.4,       10.0,  9.2,      9.0])
    c = np.array([10.2,       9.5,   10.2,      9.0,   9.6,      9.1])
    h = np.array([10.3,       10.1,  10.3,      10.1,  9.7,      9.5])
    l = np.array([9.0,        9.4,   9.3,       8.9,   9.1,      8.0])
    code, low = tp.patterns(o, h, l, c)
    assert tp.PATTERNS[code[0]] == "hammer / pin bar" and low[0] == 9.0
    assert tp.PATTERNS[code[2]] == "bullish engulfing" and low[2] == 9.3     # min of its two candles' lows (9.4, 9.3)
    assert tp.PATTERNS[code[4]] == "bullish harami" and low[4] == 8.9        # the red mother candle's low
    assert code[1] == -1 and code[3] == -1
    assert code[5] == -1                                       # long lower tail (1.0 of a 1.5 range) but the upper tail 0.4 is over a quarter (0.375)


def _base_series():
    # day 0 the pattern (low 9), days 1-5 stay above 9 with highs at most 10.5, day 6 closes 10.4 (not above), day 7 closes 10.8 (> 10.6: the break)
    h = np.array([10.0, 10.2, 10.5, 10.3, 10.1, 10.2, 10.6, 11.0, 11.0])
    l = np.array([9.0, 9.5, 9.6, 9.4, 9.2, 9.3, 9.8, 10.2, 10.5])
    c = np.array([9.8, 10.0, 10.2, 9.9, 9.7, 10.0, 10.4, 10.8, 10.9])
    code = np.array([0, -1, -1, -1, -1, -1, -1, -1, -1], dtype=np.int8)
    low = np.array([9.0] + [np.nan] * 8)
    return h, l, c, code, low


def test_signal_waits_for_the_base_then_the_first_close_above_its_high():
    h, l, c, code, low = _base_series()
    setup = np.ones(len(c), dtype=bool)
    assert tp.find_signals(h, l, c, setup, code, low, 5, "close") == [(0, 7, 9.0, 10.6)]
    # read on the high: day 6's high 10.6 is above the base high 10.5
    assert tp.find_signals(h, l, c, setup, code, low, 5, "high") == [(0, 6, 9.0, 10.5)]
    # 6 sessions of no new low: day 6 is part of the base, the break is still day 7 (10.8 > 10.6)
    assert tp.find_signals(h, l, c, setup, code, low, 6, "close") == [(0, 7, 9.0, 10.6)]
    l2 = l.copy()
    l2[3] = 8.9                                                # a new low inside the base: void
    assert tp.find_signals(h, l2, c, setup, code, low, 5, "close") == []
    assert tp.find_signals(h, l, c, np.zeros(len(c), dtype=bool), code, low, 5, "close") == []


def test_stop_fills_at_the_open_on_a_gap_and_holds_end_on_their_close():
    o = np.array([10.0, 10.0, 10.2, 9.0, 9.5])
    h = np.array([10.5, 10.4, 10.6, 9.2, 9.8])
    l = np.array([9.8, 9.9, 10.0, 8.8, 9.4])
    c = np.array([10.2, 10.3, 10.4, 9.1, 9.6])
    atr = np.full(5, 0.5)
    # bought at day 1's open, stop 9.5: day 3 opens 9.0, under the stop -> filled at 9.0
    assert tp.simulate(o, h, l, c, atr, 1, 9.5, "hold 3", 0, 3.0) == (3, 9.0, "stop")
    # stop 8.0 never hit: hold 2 = the close of session 0 + 2
    assert tp.simulate(o, h, l, c, atr, 1, 8.0, "hold 2", 0, 3.0) == (2, 10.4, "time")
    assert tp.simulate(o, h, l, c, atr, 1, 8.0, "hold 9", 0, 3.0) is None


def test_chandelier_ratchets_up_and_never_down():
    o = np.array([100, 100, 104, 110, 108, 103], dtype=float)
    h = np.array([101, 103, 108, 112, 109, 104], dtype=float)
    l = np.array([99, 99, 103, 108, 104, 100], dtype=float)
    c = np.array([100, 102, 107, 111, 105, 101], dtype=float)
    atr = np.full(6, 2.0)
    # bought day 1; levels after each close: d1 max(95, 103-6=97)=97, d2 102, d3 106 (112-6), d4 stays 106 (109 < 112) -> day 4's low 104 hits 106: filled at min(open 108, 106) = 106
    assert tp.simulate(o, h, l, c, atr, 1, 95.0, "chandelier", 0, 3.0) == (4, 106.0, "stop")
    # never hit: closes at the last close, "end"
    assert tp.simulate(o, h, l, c, atr, 1, 50.0, "chandelier", 0, 30.0) == (5, 101.0, "end")


def test_delivery_costs_come_off_in_rupees_percent_and_r():
    # T-3385: a complete block (every rate the one formula needs; a missing rate is unknown, never 0), only STT non-zero
    block = {"brokerage": {"pct_per_order": 0.0, "cap_rupees_per_order": 0}, "stt_buy_pct": 0.1, "stt_sell_pct": 0.1,
             "nse_txn_pct": 0.0, "sebi_rupees_per_crore": 0, "stamp_buy_pct": 0.0, "dp_rupees_per_sell": 0, "gst_pct": 18,
             "slippage_pct_per_side": 0.0}
    got = tp.net_of(100.0, 110.0, 95.0, block)
    # 1,000 shares; costs (1,00,000 + 1,10,000) x 0.1 % = 210; net 10,000 - 210 = 9,790
    assert got["cost_rs"] == pytest.approx(210)
    assert got["net_rs"] == pytest.approx(9790)
    assert got["net_pct"] == pytest.approx(9.79)
    assert got["net_r"] == pytest.approx((10 - 0.21) / 5)
    assert got["gross_r"] == pytest.approx(2.0)


def test_top_ten_percent_share():
    got = tp.top_share([50, 5, 5, 5, 5, -10, -5, 0, 0, 0])
    # top 1 of 10 = 50; net total 55 -> 90.9 %; winners 70 -> 71.4 %
    assert got == {"n_top": 1, "of_net": 90.9, "of_wins": 71.4}
    assert tp.top_share([-1, -2])["of_net"] is None
    assert tp.top_share(list(range(11)))["n_top"] == 2         # 10 % of 11 trades rounds up to 2: 10 + 9 = 19 of 55 -> 34.5 %
    assert tp.top_share(list(range(11)))["of_net"] == 34.5


def test_every_neighbour_changes_one_value_of_the_primary():
    for name, cfg in tp.READINGS.items():
        changed = [k for k in tp.PRIMARY if cfg[k] != tp.PRIMARY[k]]
        assert len(changed) == (0 if name == "primary" else 1), name
    assert tp.tries() == len(tp.READINGS) * len(tp.PLANS) + 2 + 3
