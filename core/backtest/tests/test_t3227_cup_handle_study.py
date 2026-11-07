"""T-3227 cup with handle study: detection on a hand-built series with hand-computed answers, the V it must refuse, the inverse on the reciprocal series,
the monthly structure, market types and the stop / target plan. Synthetic bars, fixed dates, never an order."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from backtest.tools import cup_handle_study as ch

A, R, T = 140, 240, 250        # left lip, right lip, breakout day


def cup_series(v_shape: bool = False):
    """0..140 a rise 60 -> 100; 140..240 a half-sine cup to 80 (or a straight V); 241..249 a handle drifting 99.5 -> 97.5; 250 closes 101; then up."""
    c = list(np.linspace(60, 100, A + 1))
    for k in range(A + 1, R + 1):
        x = (k - A) / (R - A)
        c.append(100 - 20 * (1 - abs(2 * x - 1)) if v_shape else 100 - 20 * np.sin(np.pi * x))
    c += list(np.linspace(99.5, 97.5, T - R - 1)) + [101.0] + list(np.linspace(101.5, 120, 45))
    c = np.array(c)
    vol = np.full(len(c), 1000.0)
    vol[R + 1:T] = 500.0
    vol[T] = 2000.0
    return c, c + 0.5, c - 0.5, c, vol      # open, high, low, close, volume


def test_cup_found_with_hand_computed_geometry():
    o, h, lo, c, v = cup_series()
    found = [b for b in ch.breakouts(h, lo, c, v, True) if b.t == T]
    assert len(found) == 1
    bo = found[0]
    assert bo.r == R and bo.pivot == pytest.approx(100.5)
    assert bo.handle_low == pytest.approx(97.0)                 # 97.5 - 0.5
    assert bo.handle_depth == pytest.approx(3.5 / 100.5)
    assert bo.drift_down and bo.dry_up and bo.loud
    assert [cup.a for cup in bo.cups] == [A]
    cup = bo.cups[0]
    assert cup.b == 190
    assert cup.depth == pytest.approx(21.0 / 100.5)             # (100.5 - 79.5) / 100.5
    assert cup.place == pytest.approx(0.5)
    assert cup.prior == pytest.approx(100.5 / (60 + 40 * 10 / 140 - 0.5) - 1)   # lowest low of the 130 sessions before the lip is bar 10
    # bottom third: closes <= 86.5, i.e. sin(pi x) >= 0.675 on the 101 cup closes
    x = (np.arange(A, R + 1) - A) / (R - A)
    assert cup.share == pytest.approx(float(((100 - 20 * np.sin(np.pi * x)) <= 86.5).mean()))
    assert 0.5 < cup.share < 0.55
    assert cup.upper_half                                         # 97 >= 79.5 + 0.5 x 21
    assert ch.reading_cup(bo, ch.READINGS["R0 O'Neil"][1], True, False) is cup
    assert ch.reading_cup(bo, ch.READINGS["N6 handle 8"][1], True, False) is cup
    assert ch.reading_cup(bo, ch.READINGS["G 50 candles"][1], True, False) is None     # the whole pattern is 110 sessions
    assert ch.reading_cup(bo, ch.READINGS["R0 + monthly"][1], True, False) is None


def test_a_straight_v_is_not_a_cup():
    o, h, lo, c, v = cup_series(v_shape=True)
    bo = next(b for b in ch.breakouts(h, lo, c, v, True) if b.t == T)
    cup = bo.cups[0]
    assert cup.share == pytest.approx(1 / 3, abs=0.02)
    assert ch.reading_cup(bo, ch.READINGS["R0 O'Neil"][1], True, False) is None
    assert ch.reading_cup(bo, ch.READINGS["N7 round 30"][1], True, False) is not None


def test_volume_rules_and_indexes_without_volume():
    o, h, lo, c, v = cup_series()
    v[R + 1:T] = 1500.0                                           # no dry-up in the handle
    bo = next(b for b in ch.breakouts(h, lo, c, v, True) if b.t == T)
    assert bo.dry_up is False
    assert ch.reading_cup(bo, ch.READINGS["R0 O'Neil"][1], True, False) is None
    assert ch.reading_cup(bo, ch.READINGS["N5 no volume"][1], True, False) is not None
    assert ch.reading_cup(bo, ch.READINGS["R0 O'Neil"][1], False, False) is not None   # an index: the volume rules are skipped


def test_inverted_cup_is_found_on_the_reciprocal_series():
    o, h, lo, c, v = cup_series()
    # the same picture upside down: prices 10000 / x, so a high becomes a low
    ro, rh, rl, rc = 10000 / o, 10000 / lo, 10000 / h, 10000 / c
    mo, mh, ml, mc = ch.mirror(ro, rh, rl, rc)
    bo = next(b for b in ch.breakouts(mh, ml, mc, v, True) if b.t == T)
    assert bo.r == R and bo.cups[0].a == A
    assert bo.cups[0].depth == pytest.approx(21.0 / 100.5)


def test_plan_exit_stop_target_and_time():
    o = np.array([100, 100, 99, 98, 120.0])
    h = np.array([101, 101, 100, 99, 121.0])
    lo = np.array([99, 99, 94, 97, 119.0])
    c = np.array([100, 100, 98, 98, 120.0])
    assert ch.plan_exit(1, o, h, lo, c, 1, 100.0, 95.0, 120.0, 4) == (2, 95.0)          # the low reaches the stop
    assert ch.plan_exit(1, o, h, lo, c, 1, 100.0, 90.0, 120.0, 4) == (4, 120.0)         # opens at the target
    assert ch.plan_exit(1, o, h, lo, c, 1, 100.0, 90.0, 130.0, 3) == (3, 98.0)          # out at the close of the cap
    assert ch.plan_exit(-1, o, h, lo, c, 1, 100.0, 105.0, 94.5, 4) == (2, 94.5)         # a put: the low reaches the target
    assert ch.side_move(-1, 100.0, 94.5) == pytest.approx(5.5)


def test_monthly_structure_life_high_pivot():
    days, d = [], date(2020, 1, 1)
    while len(days) < 200:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    months = sorted({(x.year, x.month) for x in days})
    peak = {m: 100.0 for m in months}
    peak[months[3]] = 150.0                                       # the pivot month (April), highest of all
    highs = np.array([peak[(x.year, x.month)] for x in days])
    closes = highs - 5
    closes[[k for k, x in enumerate(days) if (x.year, x.month) == months[6]][0]] = 140.0   # within 10 % of 150 in July
    got = ch.monthly_structure(days, highs, closes)
    july = [k for k, x in enumerate(days) if (x.year, x.month) == months[6]]
    june = [k for k, x in enumerate(days) if (x.year, x.month) == months[5]]
    assert got[july[0]] and not got[july[1]]                      # 140 >= 135; 95 is not
    assert not got[june].any()                                    # in June the pivot's second month after it (June) has not closed


def test_market_types():
    up = np.linspace(100, 200, 100)
    assert ch.market_types(up)[-1] == 1
    assert ch.market_types(up[::-1])[-1] == -1
    assert ch.market_types(np.full(100, 100.0))[-1] == 0
    assert ch.market_types(up)[:69].tolist() == [0] * 69          # no 50-session average 20 sessions back yet


def test_near_extreme_and_one_at_a_time():
    c = np.r_[np.linspace(100, 200, 260), [195.0, 185.0]]
    near, new = ch.near_extreme(c + 1, c - 1, c, 1)
    assert near[259] and new[259] and near[260] and not new[260] and not near[261]     # 185 < 0.95 x 201
    assert ch.one_at_a_time([10, 15, 31, 40, 52]) == 3           # 10 holds to 30, 31 to 51, then 52
