"""Quant engine: Monte Carlo paths, strategy-risk figures, the permutation test, the run record and the entry point.
Fixed seeds, synthetic data, no clock, no data root."""
from __future__ import annotations

import math

import numpy as np
import pytest
from scipy.stats import norm

from backtest.quant import entry, montecarlo as mc, permutation, risk, runs


def _outcomes(n_sessions=120, seed=1, edge=50.0):
    g = np.random.default_rng(seed)
    out = []
    for d in range(n_sessions):
        for _ in range(int(g.integers(1, 4))):
            out.append({"session": f"2025-{1 + d // 28:02d}-{1 + d % 28:02d}", "net": float(g.normal(edge, 400))})
    return out


def test_same_seed_same_paths_different_seed_valid_different():
    o = _outcomes()
    v, s = [r["net"] for r in o], [r["session"] for r in o]
    a = mc.empirical(v, s, n_paths=2000, seed=3)
    b = mc.empirical(v, s, n_paths=2000, seed=3)
    c = mc.empirical(v, s, n_paths=2000, seed=4)
    assert np.array_equal(a.steps, b.steps) and not np.array_equal(a.steps, c.steps)
    assert a.label == "SIMULATED" and a.unit == "session" and a.horizon == 120
    for kind in (mc.normal(0, 1, n_paths=10, horizon=5, seed=1), mc.student_t(0, 1, 4, n_paths=10, horizon=5, seed=1),
                 mc.lognormal(0, 0.1, n_paths=10, horizon=5, seed=1), mc.poisson(2, n_paths=10, horizon=5, seed=1),
                 mc.compound_poisson(2, -0.01, 0.02, n_paths=10, horizon=5, seed=1)):
        assert kind.steps.shape == (10, 5) and np.all(np.isfinite(kind.steps))


def test_parametric_moments_and_correlation():
    p = mc.compound_poisson(3.0, 0.5, 1.0, n_paths=40000, horizon=1, seed=2).steps.ravel()
    assert abs(p.mean() - 1.5) < 0.04 and abs(p.var() - 3.0 * (0.25 + 1.0)) < 0.1
    t = mc.student_t(0, 1, 5, n_paths=40000, horizon=1, seed=3).steps.ravel()
    assert abs(t.var() - 5 / 3) < 0.15
    x = mc.multivariate_normal([0, 0], [[1, 0.6], [0.6, 1]], n_paths=20000, horizon=2, seed=4)
    assert x.shape == (20000, 2, 2) and abs(np.corrcoef(x[:, 0, 0], x[:, 0, 1])[0, 1] - 0.6) < 0.03
    with pytest.raises(ValueError):
        mc.multivariate_normal([0, 0], [[1, 2], [2, 1]], n_paths=5, horizon=1, seed=1)


def test_var_and_es_match_the_normal_closed_form():
    mu, sd = 10.0, 100.0
    paths = mc.normal(mu, sd, n_paths=200000, horizon=1, seed=5)
    r = risk.strategy_risk(paths, capital=1e6)
    for a in (0.95, 0.99):
        z = norm.ppf(1 - a)
        var_true = -(mu + sd * z)
        es_true = -mu + sd * norm.pdf(z) / (1 - a)
        got = r["var_es"][str(int(a * 100))]
        assert abs(got["horizon_var"] - var_true) < 4 * max(got["horizon_var_se"], 0.5)
        assert abs(got["horizon_es"] - es_true) < 4 * max(got["horizon_es_se"], 0.5)


def test_risk_of_ruin_matches_the_unit_bet_formula():
    g = np.random.default_rng(6)
    steps = np.where(g.random((20000, 600)) < 0.55, 1.0, -1.0)
    r = risk.strategy_risk(mc.from_array(steps), capital=10.0, ruin_threshold=1.0)
    want = risk.ruin_probability_unit_bets(0.55, 10)
    assert abs(r["risk_of_ruin"]["p"] - want) < 4 * r["risk_of_ruin"]["se"] + 0.005


def test_drawdown_streak_and_recovery_of_a_hand_made_path():
    steps = np.array([[10.0, -5.0, -7.0, 3.0, 20.0, -1.0]])
    r = risk.strategy_risk(mc.from_array(steps), capital=100.0, daily_loss_limit=6, capital_limit=3, ruin_threshold=0.5)
    assert r["max_drawdown"]["mean"] == 12.0
    assert r["losing_streak"]["mean"] == 2.0
    assert r["p_daily_loss_limit_breach"]["p"] == 1.0 and r["p_capital_limit_breach"]["p"] == 0.0
    assert r["risk_of_ruin"]["p"] == 0.0
    assert risk.strategy_risk(mc.from_array(steps), capital=100.0, capital_limit=2)["p_capital_limit_breach"]["p"] == 1.0
    assert risk.recovery_steps(np.array([[100.0, 110.0, 105.0, 98.0, 101.0, 121.0, 120.0]]))[0] == 2


def test_costs_are_counted_exactly_once():
    o = _outcomes()
    v, s = [r["net"] for r in o], [r["session"] for r in o]
    base = mc.empirical(v, s, n_paths=500, seed=7)
    dear = mc.empirical(v, s, n_paths=500, seed=7, extra_cost_per_trade=25.0)
    assert np.allclose(base.steps - dear.steps, 25.0 * base.trades)
    assert np.allclose(dear.steps.sum(), base.steps.sum() - 25.0 * base.trades.sum())
    r = risk.strategy_risk(base, capital=1e5, extra_costs=[25.0])
    assert math.isclose(r["cost_sensitivity"][0]["mean"], round(float(dear.steps.sum(axis=1).mean()), 2), abs_tol=0.01)
    with pytest.raises(ValueError):
        mc.empirical(v, s, n_paths=10, seed=1, values_are="gross")
    with pytest.raises(ValueError):
        mc.normal(0, 1, n_paths=10, horizon=2, seed=1).with_extra_cost(5)


def test_convergence_error_shrinks_with_paths():
    o = _outcomes()
    paths = mc.empirical([r["net"] for r in o], [r["session"] for r in o], n_paths=16000, horizon=60, seed=8)
    conv = runs.convergence(paths)
    assert [c["paths"] for c in conv] == [1000, 2000, 4000, 8000, 16000]
    assert conv[-1]["p_profit_se"] < 0.6 * conv[0]["p_profit_se"]
    assert conv[-1]["mean_se"] < 0.3 * conv[0]["mean_se"]
    assert runs.validation_status(conv, 120) == runs.CONVERGED
    assert runs.validation_status(conv, 5) == runs.NOT_ENOUGH


def test_nan_and_empty_inputs():
    with pytest.raises(ValueError):
        mc.empirical([], n_paths=10, seed=1)
    with pytest.raises(ValueError):
        mc.empirical([float("nan"), None], n_paths=10, seed=1)
    p = mc.empirical([1.0, float("nan"), -2.0, 3.0], n_paths=50, seed=1, scheme="iid")
    assert np.all(np.isfinite(p.steps)) and p.meta["recorded_units"] == 3
    assert permutation.sign_flip_test([], seed=1)["state"] == "NOT ENOUGH DATA"
    res = entry.analyse_outcomes([{"session": "d", "net": 1.0}], capital=1e5, seed=1)
    assert res["state"] == "NOT ENOUGH DATA" and res["lines"][0].startswith("SIMULATED")
    with pytest.raises(ValueError):
        risk.strategy_risk(mc.normal(0, 1, n_paths=5, horizon=2, seed=1), capital=0)


def test_permutation_p_is_uniform_under_the_null_and_small_with_an_edge():
    ps = []
    for i in range(150):
        x = np.random.default_rng(100 + i).normal(0, 1, 40)
        ps.append(permutation.sign_flip_test(list(x), benchmark=0.0, reps=300, seed=i, block=1)["p"])
    ps = np.asarray(ps)
    assert ps.min() > 0 and 0.03 <= (ps <= 0.1).mean() <= 0.2 and 0.4 <= np.median(ps) <= 0.62
    o = _outcomes(edge=150.0)
    t = permutation.sign_flip_test([r["net"] for r in o], [r["session"] for r in o], benchmark=0.0, seed=1)
    assert t["p"] < 0.01 and t["label"] == "SIMULATED"
    sig = [float(v) for v in np.random.default_rng(1).normal(1.0, 1, 60)]
    ctl = [float(v) for v in np.random.default_rng(2).normal(0.0, 1, 60)]
    days_s = [f"2025-01-{1 + i % 28:02d}a{i}" for i in range(60)]
    days_c = [f"2025-01-{1 + i % 28:02d}b{i}" for i in range(60)]
    lt = permutation.label_test(sig, days_s, ctl, days_c, reps=400, seed=3)
    assert lt["p"] < 0.01


def test_entry_point_prints_plain_simulated_lines_and_a_full_record(tmp_path, capsys):
    o = _outcomes()
    res = entry.analyse_outcomes(o, capital=200000, seed=7, n_paths=4000, daily_loss_limit=800, capital_limit=20000,
                                 ruin_threshold=0.2, extra_costs=[20], tries_counted=12, save_to=tmp_path)
    rec = res["record"]
    for k in ("seed", "n_paths", "spec_hash", "dataset_version", "code_version", "duration_s", "convergence",
              "validation_status", "numpy_version", "label"):
        assert k in rec
    assert rec["label"] == "SIMULATED" and res["lines"][0].startswith("SIMULATED")
    assert any("Tries counted" in line for line in res["lines"])
    assert (tmp_path / rec["run_id"] / "manifest.json").exists()
    again = entry.analyse_outcomes(o, capital=200000, seed=7, n_paths=4000, daily_loss_limit=800)
    assert again["record"]["dataset_version"] == rec["dataset_version"]
    assert again["risk"]["p_profit"] == res["risk"]["p_profit"]
    f = tmp_path / "o.jsonl"
    f.write_text("\n".join(__import__("json").dumps(r) for r in o), encoding="utf-8")
    assert entry.main(["risk", "--file", str(f), "--capital", "200000", "--seed", "7", "--paths", "2000"]) == 0
    assert capsys.readouterr().out.startswith("SIMULATED")
