"""Quant engine: Merton jump-diffusion (exact simulation, P / Q apart, estimation with intervals, GBM comparison).
Fixed seeds, synthetic data."""
from __future__ import annotations

import math

import numpy as np
import pytest

from backtest.quant import jump

DT = 1.0 / 252


def _p(lam=25.0):
    return jump.MertonParams.physical(mu=0.10, sigma=0.15, lam=lam, m=-0.02, s=0.03)


def test_measures_are_never_mixed():
    with pytest.raises(ValueError):
        jump.MertonParams("P", 0.2, 1, 0, 0.1, r=0.05)
    with pytest.raises(ValueError):
        jump.MertonParams("Q", 0.2, 1, 0, 0.1, mu=0.1)
    with pytest.raises(ValueError):
        jump.simulate(_p(), measure="Q", s0=100, dt=DT, steps=5, n_paths=10, seed=1)
    with pytest.raises(ValueError):
        jump.martingale_check(_p(), s0=100, dt=DT, steps=5, n_paths=10, seed=1)


def test_lambda_zero_equals_gbm_moments():
    p = jump.MertonParams.physical(mu=0.12, sigma=0.2, lam=0.0, m=-0.05, s=0.1)
    sim = jump.simulate(p, measure="P", s0=100, dt=DT, steps=50, n_paths=20000, seed=2)
    x = np.diff(np.log(sim["prices"]), axis=1).ravel()
    assert sim["jumps"].sum() == 0
    assert abs(x.mean() - (0.12 - 0.02) * DT) < 4 * 0.2 * math.sqrt(DT) / math.sqrt(x.size)
    assert abs(x.var() / (0.04 * DT) - 1) < 0.01
    m = jump.moments(p, DT)
    assert m["c3"] == 0 and m["c4"] == 0


def test_jump_count_and_analytic_moments_are_matched():
    p = _p()
    sim = jump.simulate(p, measure="P", s0=100, dt=DT, steps=252, n_paths=4000, seed=3)
    lam_hat = sim["jumps"].mean() / DT
    assert abs(lam_hat - 25.0) < 4 * math.sqrt(25.0 * DT / sim["jumps"].size) / DT
    x = np.diff(np.log(sim["prices"]), axis=1).ravel()
    m = jump.moments(p, DT)
    assert abs(x.mean() - m["mean"]) < 4 * math.sqrt(m["var"] / x.size)
    assert abs(x.var() / m["var"] - 1) < 0.02
    c = x - x.mean()
    k3 = float((c ** 3).mean())
    k4 = float((c ** 4).mean()) - 3 * float((c ** 2).mean()) ** 2
    assert abs(k3 / m["c3"] - 1) < 0.15 and abs(k4 / m["c4"] - 1) < 0.2
    terminal = sim["prices"][:, -1] / 100
    assert abs(terminal.mean() / math.exp(0.10) - 1) < 4 * terminal.std() / math.sqrt(len(terminal))


def test_q_measure_discounted_price_is_a_martingale():
    q = jump.MertonParams.risk_neutral(r=0.065, q=0.01, sigma=0.15, lam=8.0, m=-0.05, s=0.06)
    chk = jump.martingale_check(q, s0=24000, dt=DT, steps=60, n_paths=40000, seed=4)
    assert chk["passes"], chk
    assert q.drift == pytest.approx(0.055)


def test_estimation_recovers_known_parameters_within_its_interval():
    p = _p(lam=20.0)
    x = jump.simulate_returns(p, DT, 2500, seed=5)
    fit = jump.fit_mle(x, DT, bootstrap=16, seed=6)
    assert fit["state"] == "OK" and fit["label"] == "MODEL" and fit["validation"] == "UNCALIBRATED"
    iv = fit["intervals"]
    for k, true in (("sigma", 0.15), ("lam", 20.0), ("m", -0.02), ("s", 0.03)):
        lo, hi = iv[k]
        assert lo <= true <= hi, (k, lo, hi, fit["params"][k])
    th = jump.fit_threshold(x, DT)
    assert th["state"] == "OK" and abs(th["params"]["sigma"] - 0.15) < 0.04 and th["jumps_found"] > 5
    cmp = jump.compare_with_gbm(x, fit, DT)
    assert cmp["verdict"] == "jumps fit the tail better"
    assert cmp["tail_table"][0]["observed"] > cmp["tail_table"][0]["expected_gbm"]


def test_jump_free_data_says_jumps_add_nothing_and_small_samples_are_downgraded():
    g = jump.MertonParams.physical(mu=0.1, sigma=0.2, lam=0.0, m=0.0, s=0.01)
    x = jump.simulate_returns(g, DT, 1500, seed=7)
    fit = jump.fit_mle(x, DT)
    assert jump.compare_with_gbm(x, fit, DT)["verdict"] == "jumps add nothing here"
    assert jump.fit_mle(x[:40], DT)["state"] == "NOT ENOUGH DATA"
    assert jump.confidence(300, 50) == "LOW" and jump.confidence(3000, 5) == "LOW" and jump.confidence(3000, 60) == "HIGH"
    assert jump.fit_mle(list(x[:200]) + [float("nan"), None], DT)["n"] == 200


def test_overnight_and_intraday_split_from_day_bars():
    g = np.random.default_rng(8)
    bars, c = [], 100.0
    for _ in range(300):
        o = c * math.exp(g.normal(0, 0.004))
        c = o * math.exp(g.normal(0, 0.009))
        bars.append({"open": o, "close": c})
    parts = jump.split_returns(bars)
    assert len(parts["overnight"]) == len(parts["intraday"]) == len(parts["close_to_close"]) == 299
    assert np.allclose(np.add(parts["overnight"], parts["intraday"]), parts["close_to_close"])
    res = jump.calibrate(bars[:120])
    assert res["measure"] == "P" and set(res["parts"]) == {"close_to_close", "overnight", "intraday"}
