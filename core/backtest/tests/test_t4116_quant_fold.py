"""T-4116: the v2 overnight quant study's maths folded into backtest.quant (dependence, portfolio, growth).
Fixed seeds, synthetic data, no clock, no data root. Each test fails on a tree without the module."""
from __future__ import annotations

import math

import numpy as np
import pytest

from backtest.core import sizing
from backtest.quant import dependence, growth, jump, portfolio, stop_stress


# ---- dependence ----------------------------------------------------------------------------------------------------

def test_variance_ratio_matches_a_hand_computed_value():
    r = [0.01, 0.02, -0.01, 0.0, 0.03]
    got = dependence.variance_ratio(r, 2)
    mu = 0.01
    s1 = sum((x - mu) ** 2 for x in r) / 4
    sums = [r[i] + r[i + 1] for i in range(4)]
    m = 2 * (5 - 2 + 1) * (1 - 2 / 5)
    assert got["vr"] == pytest.approx(sum((s - 2 * mu) ** 2 for s in sums) / m / s1)
    d2 = [(x - mu) ** 2 for x in r]
    theta = (2 * 1 / 2) ** 2 * sum(a * b for a, b in zip(d2[1:], d2[:-1])) / sum(d2) ** 2
    assert got["z"] == pytest.approx((got["vr"] - 1) / math.sqrt(theta))


def test_variance_ratio_separates_trending_noise_and_mean_reverting_series():
    g = np.random.default_rng(5)
    noise = g.normal(0, 1, 4000)
    trend, revert = np.zeros(4000), np.zeros(4000)
    for t in range(1, 4000):
        trend[t] = 0.4 * trend[t - 1] + noise[t]
        revert[t] = -0.4 * revert[t - 1] + noise[t]
    assert abs(dependence.variance_ratio(noise, 5)["z"]) < 3
    assert dependence.variance_ratio(trend, 5)["vr"] > 1.3 and dependence.variance_ratio(trend, 5)["z"] > 5
    assert dependence.variance_ratio(revert, 5)["vr"] < 0.8 and dependence.variance_ratio(revert, 5)["z"] < -5


def test_variance_ratio_short_or_flat_series_gives_none_not_a_number():
    assert dependence.variance_ratio([0.1, 0.2], 5)["vr"] is None
    assert dependence.variance_ratio([0.0] * 20, 2)["vr"] is None
    assert dependence.variance_ratio([0.1, float("nan"), 0.3, 0.2, 0.1, 0.4], 2)["n"] == 5


def test_market_model_recovers_beta_and_r_squared():
    g = np.random.default_rng(1)
    f = g.normal(0, 0.01, 2000)
    y = 0.0002 + 1.5 * f + g.normal(0, 0.01, 2000)
    m = dependence.market_model(y, f)
    assert m["beta"] == pytest.approx(1.5, abs=0.1) and m["alpha"] == pytest.approx(0.0002, abs=0.0006)
    assert m["r2"] == pytest.approx(2.25 * 1e-4 / (2.25 * 1e-4 + 1e-4), abs=0.04)
    assert dependence.market_model([1, 2, 3], [5, 5, 5])["beta"] is None
    with pytest.raises(ValueError):
        dependence.market_model([1, 2, 3], [1, 2])


def test_correlation_structure_one_common_factor_vs_independent_names():
    g = np.random.default_rng(2)
    common = g.normal(0, 1, (3000, 1))
    linked = common + 0.5 * g.normal(0, 1, (3000, 6))
    alone = g.normal(0, 1, (3000, 6))
    a, b = dependence.correlation_structure(linked), dependence.correlation_structure(alone)
    assert a["average_correlation"] == pytest.approx(0.8, abs=0.03) and a["first_component_share"] > 0.8
    assert abs(b["average_correlation"]) < 0.03 and b["first_component_share"] < 0.25
    with pytest.raises(ValueError):
        dependence.correlation_structure(np.ones((10, 1)))


def test_stress_risk_same_side_positions_add_up_and_opposite_sides_offset():
    same = dependence.stress_risk([1000, 1000], [1, 1], 0.7)
    assert same["stressed_total"] == pytest.approx(math.sqrt(2 + 2 * 0.7) * 1000)
    assert same["plain_sum"] == 2000 and same["stress_correlation_status"] == "UNCALIBRATED"
    hedged = dependence.stress_risk([1000, 1000], [1, -1], 0.7)
    assert hedged["stressed_total"] == pytest.approx(math.sqrt(2 - 2 * 0.7) * 1000)
    assert dependence.stress_risk([1000, 1000], [1, 1], 1.0)["stressed_total"] == pytest.approx(2000)
    assert dependence.stress_risk([1000, 1000], [1, 1], 0.0)["stressed_total"] == pytest.approx(math.sqrt(2) * 1000)


def test_stress_risk_budget_verdict_is_advisory_and_inputs_are_checked():
    over = dependence.stress_risk([1000, 1000, 1000], [1, 1, 1], 0.7, budget=2000)
    assert over["within_budget"] is False and over["advisory"] is True
    assert dependence.stress_risk([1000], [1], 0.7, budget=1000)["within_budget"] is True
    for bad in (([-1], [1], 0.5), ([1], [2], 0.5), ([1], [1], 1.5), ([1, 2], [1], 0.5)):
        with pytest.raises(ValueError):
            dependence.stress_risk(*bad)
    assert dependence.beta_weighted_exposure([100, 200], [1, -1], [1.0, 0.5]) == pytest.approx(0.0)


# ---- portfolio -----------------------------------------------------------------------------------------------------

def test_ledoit_wolf_is_well_conditioned_where_the_sample_covariance_is_singular():
    g = np.random.default_rng(3)
    x = g.normal(0, 1, (20, 40))   # fewer days than names
    cov, delta = portfolio.ledoit_wolf(x)
    assert 0 < delta <= 1 and np.linalg.eigvalsh(cov).min() > 0
    assert np.trace(cov) == pytest.approx(np.trace(np.cov(x.T, bias=True)), rel=1e-9)
    scales = np.array([1.0, 3.0, 0.3])   # a true covariance that is NOT the identity: the target is wrong, so little shrinkage
    long_sample = g.normal(0, 1, (5000, 3)) * scales
    assert portfolio.ledoit_wolf(long_sample)[1] < 0.1 < delta


def test_long_only_minimum_variance_of_independent_assets_is_inverse_variance():
    w = portfolio.long_only(np.diag([1.0, 4.0]))
    assert w == pytest.approx([0.8, 0.2], abs=1e-3)
    assert w.sum() == pytest.approx(1.0) and (w >= 0).all()


def test_a_near_riskless_asset_gets_the_weight_and_mean_variance_needs_risk_aversion():
    w = portfolio.long_only(np.diag([1e-6, 1.0, 1.0]))
    assert w[0] > 0.99
    with pytest.raises(ValueError, match="risk_aversion"):
        portfolio.weights(np.random.default_rng(1).normal(0, 1, (50, 3)), "mean_variance")
    with pytest.raises(ValueError, match="unknown method"):
        portfolio.weights(np.zeros((5, 2)), "best")


def test_inverse_volatility_and_effective_n():
    g = np.random.default_rng(4)
    x = np.column_stack([g.normal(0, 1, 5000), g.normal(0, 2, 5000)])
    assert portfolio.weights(x, "inverse_vol") == pytest.approx([2 / 3, 1 / 3], abs=0.02)   # 1 / volatility
    assert portfolio.weights(x, "equal").tolist() == [0.5, 0.5]
    assert portfolio.effective_n([1, 1, 1, 1]) == pytest.approx(4.0)
    assert portfolio.effective_n([1.0, 0.0]) == pytest.approx(1.0)


def test_walk_forward_weights_use_only_rows_before_the_rows_they_trade():
    g = np.random.default_rng(6)
    panel = g.normal(0, 0.01, (300, 3)) * np.array([1.0, 2.0, 3.0])
    a = portfolio.walk_forward(panel, 100, 50, methods=("equal", "inverse_vol", "min_variance"))
    poisoned = panel.copy()
    poisoned[200:] = g.normal(0, 5.0, (100, 3))     # the future changes
    b = portfolio.walk_forward(poisoned, 100, 50, methods=("equal", "inverse_vol", "min_variance"))
    for m in ("inverse_vol", "min_variance"):
        assert a["methods"][m]["refits"] == 4
        assert np.allclose(a["methods"][m]["weights"][:2], b["methods"][m]["weights"][:2])   # refits at 100 and 150
        assert not np.allclose(a["methods"][m]["weights"][3], b["methods"][m]["weights"][3])
    assert len(a["methods"]["equal"]["oos"]) == 200 and a["methods"]["equal"]["turnover"] == pytest.approx(0.0)
    assert a["label"] == "SIMULATED"
    with pytest.raises(ValueError):
        portfolio.walk_forward(panel, 400, 50)


def test_minimum_variance_lowers_out_of_sample_volatility_against_equal_weight():
    g = np.random.default_rng(8)
    scale = np.array([0.5, 1.0, 1.0, 2.0, 4.0])
    panel = g.normal(0, 0.01, (800, 5)) * scale
    wf = portfolio.walk_forward(panel, 200, 100, methods=("equal", "min_variance"))
    assert wf["methods"]["min_variance"]["oos"].std() < 0.6 * wf["methods"]["equal"]["oos"].std()


# ---- growth --------------------------------------------------------------------------------------------------------

def test_optimal_fraction_of_a_symmetric_bet_is_two_p_minus_one():
    r = np.array([1.0] * 60 + [-1.0] * 40)
    assert growth.optimal_fraction(r) == pytest.approx(0.2, abs=1e-3)        # 2p - 1
    assert growth.log_growth(r, 0.2) > growth.log_growth(r, 0.1)
    assert growth.log_growth(r, 0.2) > growth.log_growth(r, 0.4)


def test_optimal_fraction_is_zero_without_an_edge_a_loss_or_enough_trades():
    assert growth.optimal_fraction([1.0] * 50 + [-1.0] * 50) == 0.0
    assert growth.optimal_fraction([-0.5, -0.2, 0.1, -0.3, 0.1, 0.1]) == 0.0
    assert growth.optimal_fraction([1.0, 1.0, 1.0, 1.0, 1.0, 1.0]) == 0.0      # no loss: no finite optimum
    assert growth.optimal_fraction([1.0, -1.0, 1.0]) == 0.0


def test_a_short_zero_edge_record_gives_a_spread_down_to_zero_and_a_zero_ceiling():
    g = np.random.default_rng(9)
    r = g.normal(0.0, 1.0, 120)
    sessions = [f"2026-11-{1 + i // 6:02d}" for i in range(120)]            # 20 sessions of 6 trades
    spread = growth.fraction_spread(r, sessions, reps=300, seed=11)
    assert spread["sessions"] == 20 and spread["p05"] == 0.0 and spread["p95"] > 0.0
    assert 0.2 < spread["share_zero"] < 0.8
    assert spread == growth.fraction_spread(r, sessions, reps=300, seed=11)  # reproducible
    ceiling = growth.fraction_ceiling(r - 0.5, sessions, reps=200, seed=11)
    assert ceiling["fraction"] == 0.0 and ceiling["status"] == "UNCALIBRATED" and ceiling["information_only"]


def test_ceiling_is_a_quarter_of_the_low_percentile_and_never_above_the_point_value_for_a_real_edge():
    r = np.array(([1.0] * 60 + [-1.0] * 40) * 5)
    sessions = [f"d{i // 4:03d}" for i in range(len(r))]
    c = growth.fraction_ceiling(r, sessions, reps=300, seed=3)
    assert 0 < c["fraction"] <= 0.25 * growth.fraction_spread(r, sessions, reps=300, seed=3)["p50"] + 1e-9
    assert c["fraction"] <= 0.25 * growth.optimal_fraction(r) + 0.02
    other = growth.fraction_ceiling(r, sessions, reps=300, seed=3, quantile=0.5)
    assert other["fraction"] >= c["fraction"]
    with pytest.raises(ValueError, match="at most a quarter"):
        growth.fraction_ceiling(r, sessions, reps=10, seed=1, share=0.5)


def test_doubling_after_a_loss_is_ruinous_on_a_zero_edge_record_and_fixed_sizing_is_not():
    g = np.random.default_rng(12)
    record = np.where(g.random(300) < 0.5, 1.0, -1.0)                      # a fair coin in R
    fixed = growth.simulate_sizing(record, "fixed", base_fraction=0.005, n_trades=500, n_paths=2000, seed=7)
    dbl = growth.simulate_sizing(record, "doubling_after_loss", base_fraction=0.005, n_trades=500, n_paths=2000, seed=7)
    assert fixed["p_drawdown_over_half"] < 0.01 and fixed["p_below_ruin_level"] == 0.0
    assert dbl["p_drawdown_over_half"] > 0.5 and dbl["p_below_ruin_level"] > 0.3
    assert dbl["refused_policy"] is True and fixed["refused_policy"] is False
    assert dbl["max_drawdown_p95"] > fixed["max_drawdown_p95"]
    assert fixed == growth.simulate_sizing(record, "fixed", base_fraction=0.005, n_trades=500, n_paths=2000, seed=7)


def test_a_drawdown_halt_sits_out_trades_and_reports_the_drawdown_against_the_true_peak():
    got = growth.simulate_drawdown_halt([-1.0], base_fraction=0.1, halt_drawdown=0.15, pause_trades=2, n_trades=6,
                                        n_paths=3, seed=1)
    assert got["median_end_equity"] == pytest.approx(0.9 ** 4)     # 4 of the 6 trades taken
    assert got["halts_per_path"] == 2 and got["share_of_trades_skipped"] == pytest.approx(2 / 6)
    assert got["max_drawdown_p50"] == pytest.approx(1 - 0.6561)    # the reset baseline hides nothing
    assert got["halt_status"] == "UNCALIBRATED" and got["refused_policy"] is False
    plain = growth.simulate_sizing([-1.0], "fixed", base_fraction=0.1, n_trades=6, n_paths=3, seed=1)
    assert plain["median_end_equity"] == pytest.approx(0.9 ** 6)
    assert plain["median_end_equity"] < got["median_end_equity"]


def test_a_drawdown_halt_protects_a_losing_record_and_costs_growth_on_a_winning_one():
    g = np.random.default_rng(14)
    losing = np.where(g.random(300) < 0.4, 1.0, -1.0)           # -0.2 R a trade
    winning = np.where(g.random(300) < 0.6, 1.0, -1.0)          # +0.2 R a trade
    args = dict(base_fraction=0.02, n_trades=400, n_paths=2000, seed=5)
    halt = dict(halt_drawdown=0.1, pause_trades=20)
    lose_fixed, lose_halt = growth.simulate_sizing(losing, "fixed", **args), growth.simulate_drawdown_halt(losing, **args, **halt)
    win_fixed, win_halt = growth.simulate_sizing(winning, "fixed", **args), growth.simulate_drawdown_halt(winning, **args, **halt)
    assert lose_halt["median_end_equity"] > lose_fixed["median_end_equity"]
    assert lose_halt["max_drawdown_p95"] < lose_fixed["max_drawdown_p95"]
    assert win_halt["median_end_equity"] < win_fixed["median_end_equity"] and win_halt["share_of_trades_skipped"] > 0


def test_simulate_sizing_checks_its_inputs_and_the_config_refusal_still_stands():
    with pytest.raises(ValueError, match="halt_drawdown"):
        growth.simulate_drawdown_halt([1.0, -1.0], base_fraction=0.1, halt_drawdown=1.5, pause_trades=2, n_trades=5,
                                      n_paths=5, seed=1)
    with pytest.raises(ValueError, match="unknown policy"):
        growth.simulate_sizing([1.0, -1.0], "all_in", base_fraction=0.1, n_trades=5, n_paths=5, seed=1)
    with pytest.raises(ValueError):
        growth.simulate_sizing([], "fixed", base_fraction=0.1, n_trades=5, n_paths=5, seed=1)
    with pytest.raises(sizing.SizingRefused):
        sizing.refuse_martingale({"sizing": {"method": growth.POLICIES[1]}})


def test_the_quant_entry_point_prints_the_sizing_read_in_plain_words(tmp_path, capsys):
    import json
    from backtest.quant import entry
    g = np.random.default_rng(13)
    f = tmp_path / "outcomes.jsonl"
    f.write_text("\n".join(json.dumps({"r": float(v), "session": f"2026-10-{1 + i // 5:02d}"})
                           for i, v in enumerate(np.where(g.random(100) < 0.5, 1.0, -1.0))), encoding="utf-8")
    assert entry.main(["sizing", "--file", str(f), "--seed", "7", "--base-fraction", "0.005", "--reps", "100",
                       "--trades", "200", "--paths", "500", "--halt-drawdown", "0.1", "--pause-trades", "10"]) == 0
    out = capsys.readouterr().out
    assert "with a drawdown stop (UNCALIBRATED: sit out 10 trades after a 10.0% fall)" in out
    assert "SIMULATED" in out and "Never a gate or an order size" in out and "(refused policy)" in out
    assert "doubling after loss from 0.5%" in out and "fixed from 0.5%" in out
    f.write_text(json.dumps({"r": 1.0}), encoding="utf-8")
    entry.main(["sizing", "--file", str(f), "--seed", "7", "--base-fraction", "0.005"])
    assert "not enough data" in capsys.readouterr().out


# ---- stop stress ---------------------------------------------------------------------------------------------------

def _law(lam, sigma, m=-0.01, s=0.04):
    return jump.MertonParams.physical(mu=0.0, sigma=sigma, lam=lam, m=m, s=s)


def _total_matched_gbm(p):
    return jump.MertonParams.physical(mu=0.0, sigma=stop_stress.total_sigma(p), lam=0.0, m=0.0, s=0.0)


STOP = dict(stop_sigmas=1.5, max_sessions=5, overnight_share=0.4, steps=25, n_trades=20000, seed=21)


def test_gbm_without_an_overnight_share_never_loses_more_than_its_stop():
    r = stop_stress.stopped_trades(_total_matched_gbm(_law(8.0, 0.14)), **{**STOP, "overnight_share": 0.0})
    assert r.min() >= -1.0 - 1e-9 and 0.1 < stop_stress.summary(r)["share_stopped"] < 0.9


def test_jumps_and_a_results_gap_fatten_the_loss_tail_beyond_gbm_at_the_same_total_volatility():
    p = _law(8.0, 0.14)
    gbm_s = stop_stress.summary(stop_stress.stopped_trades(_total_matched_gbm(p), **STOP))
    mer_s = stop_stress.summary(stop_stress.stopped_trades(p, **STOP))
    res_s = stop_stress.summary(stop_stress.stopped_trades(p, **STOP, results_session=2, results_sd=0.019))
    assert gbm_s["p_loss_over_2r"] < mer_s["p_loss_over_2r"] < res_s["p_loss_over_2r"]
    assert gbm_s["worst_1pct_r"] > mer_s["worst_1pct_r"] > res_s["worst_1pct_r"]
    assert res_s["p_loss_over_1_25r"] > gbm_s["p_loss_over_1_25r"] and res_s["label"] == "SIMULATED"


def test_a_stop_stress_is_reproducible_and_checks_its_inputs():
    p = _law(8.0, 0.14)
    a = stop_stress.stopped_trades(p, **{**STOP, "n_trades": 500})
    assert np.array_equal(a, stop_stress.stopped_trades(p, **{**STOP, "n_trades": 500}))
    assert not np.array_equal(a, stop_stress.stopped_trades(p, **{**STOP, "n_trades": 500, "seed": 22}))
    with pytest.raises(ValueError, match="physical"):
        stop_stress.stopped_trades(jump.MertonParams.risk_neutral(r=0.06, sigma=0.14, lam=1, m=0, s=0.1), **STOP)
    with pytest.raises(ValueError, match="overnight_share"):
        stop_stress.stopped_trades(p, **{**STOP, "overnight_share": 1.0})
    with pytest.raises(ValueError, match="results_session"):
        stop_stress.stopped_trades(p, **STOP, results_session=0, results_sd=0.02)


def test_drawdown_paths_compound_at_the_risk_fraction():
    losing = stop_stress.drawdown_paths(np.array([-1.0]), risk_fraction=0.1, n_trades=3, n_paths=4, seed=1)
    assert losing == pytest.approx([1 - 0.9 ** 3] * 4)
    assert stop_stress.drawdown_paths(np.array([1.0]), risk_fraction=0.1, n_trades=3, n_paths=2, seed=1).tolist() == [0.0, 0.0]
    with pytest.raises(ValueError):
        stop_stress.drawdown_paths(np.array([1.0]), risk_fraction=1.5, n_trades=3, n_paths=2, seed=1)
