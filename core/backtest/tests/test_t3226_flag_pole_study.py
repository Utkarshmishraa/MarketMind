"""T-3226: the flag and pole study's pattern and trade rule on a hand-built 20-bar series (answers worked out by hand in the comments)."""
from __future__ import annotations

import hashlib
from datetime import date

import numpy as np

from backtest import ema_cross_cuts as ec
from backtest.tools import flag_pole_study as fp

# bars 0-5 flat at 100; pole 6-10 (100 -> 106); flag 11-13 drifting down (highs 105.5..104.5, lows 104..103); breakout 14 closes 106.2 > 105.5;
# then 15 runs on and 16 reaches 112; 17-19 drift inside the new range.
O = [100] * 6 + [100.2, 101, 102, 103, 104] + [105.5, 104.5, 104] + [104] + [106.5, 107.5, 111, 110.5, 110]
H = [100.5] * 6 + [101, 102, 103, 104, 106] + [105.5, 105, 104.5] + [107] + [108, 112, 111.5, 111, 110.8]
L = [99.5] * 6 + [100, 101, 102, 103, 104] + [104, 103.5, 103] + [103.8] + [106, 107, 110, 109.5, 109]
C = [100] * 6 + [100.8, 101.8, 102.8, 103.8, 105.5] + [104.5, 104, 103.5] + [106.2] + [107.5, 111, 110.5, 110, 109.5]
ATR = [1.0] * 20


def flags(highs=H, lows=L, closes=C, k=3.5, r=0.5):
    return fp.find_flags(highs, lows, closes, ATR, 5, 2, 10, k, r)


def test_one_bull_flag_found_by_hand():
    # pole top bar 10 (high 106, the highest of bars 6-10), pole low 100 at bar 6: H = 6 >= 3.5 x ATR 1; flag 11-13 (3 bars) stays above 106 - 0.5 x 6 = 103
    # and slopes down; bar 14 is the first close (106.2) over the flag high 105.5. Poles at 8 and 9 end on the next bar's higher high; later poles find no
    # breakout before the series ends.
    assert flags() == [{"k": 14, "p": 10, "j": 6, "H": 6.0, "flag_high": 105.5, "flag_low": 103.0, "length": 3}]


def test_flag_sloping_with_the_pole_is_not_a_flag():
    closes = list(C)
    closes[11:14] = [103.5, 104.0, 104.5]
    assert flags(closes=closes) == []


def test_deeper_pullback_than_the_reading_allows_ends_the_pole():
    # R 0.382: floor 106 - 2.292 = 103.708; bar 13's low 103 is under it before any breakout
    assert flags(r=0.382) == []


def test_pole_too_small_for_the_atr_reading():
    # K 4.5 needs H >= 4.5: bar 10's pole is 6 (passes), but at K 6.5 nothing is tall enough
    assert flags(k=4.5)[0]["k"] == 14
    assert flags(k=6.5) == []


def test_bear_flag_is_the_mirror():
    bear_o, bear_h, bear_l, bear_c = (200 - np.array(x, float) for x in (O, L, H, C))     # a falling copy: highs come from the lows
    mo, mh, ml, mc = fp.mirrored(bear_o, bear_h, bear_l, bear_c)
    got = fp.find_flags(mh, ml, mc, ATR, 5, 2, 10, 3.5, 0.5)
    assert [(g["k"], g["p"], g["H"], g["length"]) for g in got] == [(14, 10, 6.0, 3)]
    # real levels: stop = the flag's highest high 200 - 103 = 97; target = flag low (200 - 105.5) - 6 = 88.5
    assert -got[0]["flag_low"] == 97.0 and -(got[0]["flag_high"] + got[0]["H"]) == 88.5


def test_trade_rule_target_by_hand():
    # entry 106.5 at bar 15; stop 103 (flag low), target 105.5 + 6 = 111.5; bar 16's high 112 reaches it
    assert fp.walk_trade(O, H, L, C, 15, 17, 103.0, 111.5) == (111.5, 16, "TARGET")


def test_trade_rule_time_stop_gap_and_no_trade():
    o, h, l, c = [10, 10.5, 9.0], [10.4, 10.8, 9.2], [9.8, 10.1, 8.5], [10.2, 10.6, 8.8]
    assert fp.walk_trade(o, h, l, c, 0, 1, 9.5, 12.0) == (10.6, 1, "TIME")
    assert fp.walk_trade(o, h, l, c, 0, 2, 9.5, 12.0) == (9.0, 2, "STOP")            # bar 2 opens under the stop: out at its open
    assert fp.walk_trade([10], [12.5], [9.0], [11], 0, 0, 9.5, 12.0) == (9.5, 0, "STOP")  # both levels in one bar: stop first
    assert fp.walk_trade([9.4], [10], [9], [9.8], 0, 0, 9.5, 12.0) is None             # entry already through the stop


def test_small_pure_pieces():
    assert fp.slope([3, 2, 1]) == -1.0
    assert fp.market_word(1, 1) == "up" and fp.market_word(-1, -1) == "down" and fp.market_word(1, -1) == "mixed"
    cal = {ec.to_day(date(2024, 1, d)): i for i, d in enumerate((1, 2, 3, 5))}
    days = [ec.to_day(date(2024, 1, d)) for d in (1, 2, 5)]
    assert fp.consecutive(cal, days, 0, 1) and not fp.consecutive(cal, days, 1, 1)
    assert fp.neighbours((3.5, 0.5)) == [(2.5, 0.5), (4.5, 0.5), (3.5, 0.382)]


def test_monthly_trend_filter_by_hand():
    # one session a month; month highs 8, 9, 20, 12, 11, 15, 13, 12, 10. Pivot highs (2 months each side): month 2 (20) and month 5 (15).
    # Month 2 is confirmed from month 5 on, month 5 from month 8 on.
    days = [date(2020, m, 3) for m in range(1, 10)]
    highs = [8, 9, 20, 12, 11, 15, 13, 12, 10]
    closes = [8, 9, 19, 12, 11, 19, 13, 12, 10]
    got = fp.monthly_trend_up(days, highs, closes)
    # months 0-4: no confirmed pivot; month 5: last pivot 20 is the high so far and the close 19 >= 0.9 x 20; months 6-7: closes 13, 12 are far under 20;
    # month 8: the last confirmed pivot is 15, under the earlier 20, so not structurally up
    assert got.tolist() == [False] * 5 + [True, False, False, False]


def test_persistence_split_by_an_earlier_win():
    rows = [{"sym": "A", "day": 1, "trade": 1.0, "exit_day": 2}, {"sym": "A", "day": 5, "trade": 2.0, "exit_day": 6},
            {"sym": "B", "day": 5, "trade": -1.0, "exit_day": 6}, {"sym": "B", "day": 7, "trade": -3.0, "exit_day": 8}]
    p = fp.persistence(rows, ["A", "B", "C"], halves_at=4, second_sessions=50)
    # A's day-5 trade follows its day-1 win (exit day 2 < 5); B never won: after a win 2.0, the others 1.0, -1.0, -3.0 -> mean -1.0
    assert p["a_after_an_earlier_win"]["mean_a"] == 2.0 and p["a_after_an_earlier_win"]["mean_b"] == -1.0
    # second half (day >= 4): A (won in the first half) has 1 breakout in 50 sessions = 2 per 100; B 2 (4 per 100) and C 0 -> 2 per 100
    assert p["b_second_half"]["rate_per_100_sessions"] == [2.0, 2.0]
    assert p["b_second_half"]["trade"]["mean_a"] == 2.0 and p["b_second_half"]["trade"]["mean_b"] == -2.0


def test_verdict_needs_every_check():
    good = {"n": 100, "mean": 0.5, "t": 3.2}
    cell = {"trade_net": good, "trade_excess": {"n": 100, "mean": 0.3, "t": 2.1},
            "halves": {h: {"net": {"n": 50, "mean": 0.4}, "excess": {"n": 50, "mean": 0.2}} for h in ("first", "second")}}
    assert fp.verdict(cell, {(2.5, 0.5): {"trade_net": good}})["passes"]
    cell["trade_net"] = {"n": 100, "mean": 0.5, "t": 2.9}
    assert not fp.verdict(cell, {})["passes"]


def test_readings_come_from_the_committed_preregistration():
    body = fp.PREREG_PATH.read_bytes().replace(b"\r\n", b"\n")
    assert fp.config_version() == hashlib.sha256(body).hexdigest()[:12]
    assert len(fp.READINGS) == 6 and fp.CENTRAL in fp.READINGS
    assert fp.TRADE_HOLD == {"day": 3, "15minute": 1, "video": 4, "video_trend": 4}
