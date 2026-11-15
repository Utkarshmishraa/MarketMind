"""T-2998 follow-up: the premium PATH candidates of backtest.tools.iv_benchmark (--study-set path) on fixed data, fixed
clock.

Before this change the study could only test static IV terms (skew, days to expiry): no sticky-strike vs
sticky-moneyness IV, no fitted spot beta, no intraday IV drift priced at each bar's own minute and no level from the
previous session's recorded ATM IV. Each test fails on that tool.
"""
import math
from datetime import date, datetime, time, timedelta

import pytest

from backtest.core import engine
from backtest.tools import iv_benchmark as ib
from shared.session import IST
from shared.contracts.bar import Bar

from backtest.tests.test_t2998_premium_model_study import CALLS, DAY, NEXT, RATE, SIGMA, SPOT, _ctx, _row

OPEN = datetime.combine(DAY, time(9, 15), IST)


def test_the_spot_beta_is_fitted_from_consecutive_near_the_money_points_of_one_contract():
    pts, beta = [], -1.8
    for i in range(40):
        key, s1, s2 = f"C{i}", 1000.0, 1000.0 * (1 + (i - 20) / 1000)
        o1 = 0.2
        o2 = o1 * math.exp(0.01 + beta * math.log(s2 / s1))
        pts += [("STOCK", key, DAY, OPEN, s1, o1, 0.0), ("STOCK", key, DAY, OPEN + timedelta(hours=1), s2, o2, 0.0)]
    # a far-from-the-money first point never makes a pair (its IV moves along the skew, not by leverage)
    pts += [("STOCK", "FAR", DAY, OPEN, 1000.0, 0.2, 0.2), ("STOCK", "FAR", DAY, OPEN + timedelta(hours=1), 1100.0,
                                                           2.0, 0.1)]
    got = ib.fit_spot_beta(pts)["STOCK"]
    assert got["n"] == 40 and got["beta"] == pytest.approx(beta, abs=1e-3) and got["alpha"] == pytest.approx(0.01,
                                                                                                         abs=1e-4)
    assert ib.fit_spot_beta(pts[:20])["STOCK"]["beta"] is None          # fewer than MIN_FIT_POINTS pairs: no beta


def test_the_intraday_drift_is_the_observed_change_from_the_first_minute_net_of_the_base_path():
    first = min(ib.SAMPLE_MINUTES)
    pts = []
    for i in range(30):
        key = f"C{i}"
        pts.append(("INDEX", key, DAY, first, 0.20, 0.18, 0.0))
        # observed IV falls 10 % by 135 minutes; the base path itself fell 5 %: the residual drift is ln(0.9/0.95)
        pts.append(("INDEX", key, DAY, 135, 0.18, 0.18 * 0.95, 0.0))
        pts.append(("INDEX", key, DAY, 255, 0.18, 0.18, 0.2))           # later minutes count when the FIRST is near
    pts += [("INDEX", "FAR", DAY, first, 0.3, 0.2, 0.2), ("INDEX", "FAR", DAY, 135, 0.6, 0.2, 0.0)]
    got = ib.fit_intraday_drift(pts)["INDEX"]
    assert got["h"][first] == 0.0
    assert got["h"][135] == pytest.approx(math.log(0.9 / 0.95), abs=1e-4)
    assert got["h"][255] == pytest.approx(math.log(0.9), abs=1e-4) and got["n"][135] == 30


def test_a_timed_iv_interpolates_by_minute_after_the_open_and_is_priced_bar_by_bar():
    vol = ib.TimedVol(0.2, {15: 0.0, 75: -0.1}, DAY)
    assert vol.drift(OPEN) == 0.0 and vol.drift(OPEN + timedelta(minutes=45)) == pytest.approx(-0.05)
    assert vol.drift(OPEN + timedelta(minutes=300)) == pytest.approx(-0.1)    # flat after the last knot
    assert vol.at(OPEN + timedelta(minutes=75))(1000.0) == pytest.approx(0.2 * math.exp(-0.1))
    bars = [b for b in SPOT if b.session == DAY][:90]
    timed = ib._price(bars, CALLS[2], vol, RATE)
    flat = engine.premium_bars(bars, CALLS[2], 0.2, RATE, 1)
    assert timed[10].close == flat[10].close and timed[80].close < flat[80].close
    assert ib._sigma(vol, bars[80]) == pytest.approx(0.2 * math.exp(-0.1))


def test_the_previous_session_atm_iv_is_point_in_time():
    pts = [("XYZ", DAY, 0.30, 0.0), ("XYZ", DAY, 0.34, 0.01), ("XYZ", DAY, 0.9, 0.2),   # far OTM: not ATM
           ("XYZ", NEXT, 0.50, 0.0)]
    atm = ib.session_atm_iv(pts)
    assert atm == {"XYZ": [(DAY.isoformat(), 0.32), (NEXT.isoformat(), 0.5)]}
    assert ib.previous_atm(atm, "XYZ", NEXT) == 0.32            # never the session's own IV
    assert ib.previous_atm(atm, "XYZ", DAY) is None
    assert ib.previous_atm(atm, "XYZ", NEXT + timedelta(days=3)) == 0.5
    assert ib.previous_atm(atm, "XYZ", NEXT + timedelta(days=ib.PREV_ATM_MAX_DAYS + 1)) is None


def test_sticky_strike_holds_the_contracts_iv_while_sticky_moneyness_moves_it_with_the_spot():
    base = engine.IvPath(0.25, 1000.0, 2.47, 0.1, 1.2)
    cell = {"a": 0.0, "b": -0.5, "c": 3.0, "d": {}}
    params = {"STICKY_STRIKE": {"STOCK": cell}, "STICKY_MONEYNESS": {"STOCK": cell},
              "SPOT_BETA": {"STOCK": {"beta": -1.0}}, "INTRADAY_DRIFT": {}, "PREV_ATM_LEVEL": {"XYZ": [
                  (DAY.isoformat(), 0.4)]}}
    c = CALLS[-1]   # strike 1040
    strike = ib.candidate_vol("STICKY_STRIKE", params, base, c, NEXT, "STOCK", "XYZ")
    x0 = math.log(1040 / 1000)
    assert strike == pytest.approx(0.25 * math.exp(-0.5 * x0 + 3 * x0 * x0))          # a constant over the session
    money = ib.candidate_vol("STICKY_MONEYNESS", params, base, c, NEXT, "STOCK", "XYZ")
    x1 = math.log(1040 / 1040)
    assert money(1000.0) == pytest.approx(strike) and money(1040.0) == pytest.approx(0.25 * math.exp(x1))
    beta = ib.candidate_vol("SPOT_BETA", params, base, c, NEXT, "STOCK", "XYZ")
    assert beta.elasticity == 1.0 and beta.sigma0 == 0.25
    prev = ib.candidate_vol("PREV_ATM_LEVEL", params, base, c, NEXT, "STOCK", "XYZ")
    assert prev.sigma0 == 0.4 and prev.elasticity == 2.47 and prev.ref == 1000.0
    assert ib.candidate_vol("PREV_ATM_LEVEL", params, base, c, DAY, "STOCK", "XYZ") is base   # no earlier session
    assert ib.candidate_vol("INTRADAY_DRIFT", params, base, c, NEXT, "STOCK", "XYZ") is base  # nothing fitted


def _drifting(contract, rate=-0.0008):
    """Recorded bars whose IV falls through the session: SIGMA x exp(rate x minutes after the open)."""
    out = []
    for b in SPOT:
        open_at = datetime.combine(b.session, time(9, 15), IST)
        iv = SIGMA * math.exp(rate * (b.ts - open_at).total_seconds() / 60)
        out.append(engine.premium_bars([b], contract, iv, RATE, 1)[0])
    return out


def test_an_intraday_drift_fitted_on_the_early_part_closes_the_held_out_return_error(monkeypatch):
    monkeypatch.setattr(ib, "MIN_FIT_POINTS", 3)       # five contracts on one fit session
    options = {c: _drifting(c) for c in CALLS}
    ctx = _ctx(options)
    snap = ib.study_snapshot(ctx, DAY, study_set="path")
    h = snap["surfaces"]["INTRADAY_DRIFT"]["STOCK"]["h"]
    assert h[135] == pytest.approx(-0.0008 * 120, abs=0.01)
    assert [d for d, _ in snap["surfaces"]["PREV_ATM_LEVEL"]["XYZ"]] == [DAY.isoformat(), NEXT.isoformat()]
    rows = [_row(ctx, options[CALLS[2]], DAY, CALLS[2]), _row(ctx, options[CALLS[2]], NEXT, CALLS[2])]
    trades = ib.study_trades(rows, ctx, snap["surfaces"], DAY, "path")
    cell = trades["groups"]["SCORE|STOCK"]
    assert trades["groups"]["SCORE|CE"]["n"] == trades["groups"]["SCORE|STOCK|CE"]["n"] == 1
    base_ret = cell["MODEL"]["return_error_pct_points"]["median"]
    drift_ret = cell["INTRADAY_DRIFT"]["return_error_pct_points"]["median"]
    assert base_ret > 1.0 and abs(drift_ret) < 0.3 * base_ret       # the constant IV is too kind over the holding
    verdict = ib.study_verdict(snap, trades, ib.PATH_CANDIDATES)
    assert set(verdict) == set(ib.PATH_CANDIDATES)
    text = ib.study_text({"fit_end": DAY.isoformat(), "candidates": list(ib.PATH_CANDIDATES), "verdict": verdict,
                          "snapshot": snap, "trades": trades})
    assert "INTRADAY_DRIFT   STOCK h(min after open)" in text and "PREV_ATM_LEVEL   point in time" in text


def test_a_combination_applies_the_outer_candidate_on_the_inner_candidates_iv():
    base = engine.IvPath(0.25, 1000.0, 2.47, 0.1, 1.2)
    params = {"INTRADAY_DRIFT": {"STOCK": {"h": {15: 0.0, 75: -0.1}}},
              "PREV_ATM_LEVEL": {"XYZ": [(DAY.isoformat(), 0.4)]}}
    combo = ib.candidate_vol("INTRADAY_DRIFT+PREV_ATM_LEVEL", params, base, CALLS[2], NEXT, "STOCK", "XYZ")
    late = datetime.combine(NEXT, time(10, 30), IST)
    assert combo.base.sigma0 == 0.4 and combo.at(late)(1000.0) == pytest.approx(0.4 * math.exp(-0.1))
    assert "INTRADAY_DRIFT+PREV_ATM_LEVEL" in ib.STUDY_SETS["path_post_hoc"]
