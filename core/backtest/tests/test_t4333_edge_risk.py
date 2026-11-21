"""T-4333: the risk figures of one strategy's trade record (backtest.research.edge_risk): R, R-squared, Kelly, Monte Carlo, doubling.
Every figure is checked against a hand-computable record; all draws are seeded, so a rerun gives the same numbers."""
from __future__ import annotations

import numpy as np
import pytest

from backtest.research import edge_risk as er


def _record(p_win: float, win: float, loss: float, n: int, seed: int = 1) -> list[float]:
    """A record of n trades with exactly round(n * p_win) wins, shuffled by a seeded generator."""
    wins = int(round(n * p_win))
    x = np.array([win] * wins + [-loss] * (n - wins), dtype=float)
    np.random.default_rng(seed).shuffle(x)
    return list(x)


def test_r_record_figures_by_hand() -> None:
    rec = er.r_record([1.0, -1.0, 2.0, -1.0, -1.0, 1.0])
    assert rec["n"] == 6 and rec["mean_r"] == pytest.approx(1 / 6)
    assert rec["win_rate"] == pytest.approx(0.5)
    assert rec["avg_win_r"] == pytest.approx(4 / 3) and rec["avg_loss_r"] == pytest.approx(-1.0)
    assert rec["gain_loss_ratio"] == pytest.approx(4 / 3)          # gains 4, losses 3
    assert rec["longest_losing_run"] == 2
    assert rec["max_drawdown_r"] == pytest.approx(2.0)             # cumulative 1, 0, 2, 1, 0, 1: the fall from 2 to 0
    assert rec["total_r"] == pytest.approx(1.0)


def test_r_record_empty_and_no_loss() -> None:
    assert er.r_record([])["n"] == 0 and er.r_record([])["mean_r"] is None
    rec = er.r_record([1.0, 2.0, 0.5])
    assert rec["gain_loss_ratio"] is None and rec["max_drawdown_r"] == 0.0 and rec["longest_losing_run"] == 0


def test_line_fit_straight_curve_noise_and_short() -> None:
    assert er.line_fit(list(range(10))) == pytest.approx(1.0)
    assert er.line_fit([5.0] * 10) is None
    assert er.line_fit([1.0, 2.0]) is None
    noise = list(np.random.default_rng(3).normal(size=400))
    assert er.line_fit(noise) < 0.2                                 # a random level does not look like a trend
    assert er.line_fit(list(range(10, 0, -1))) == pytest.approx(1.0)  # a straight fall is also 1.0: it is not a measure of profit


def test_curve_fits_name_both_figures() -> None:
    r = _record(0.6, 1.0, 1.0, 100)
    both = er.curve_fits(r, [v * 100 for v in r])
    assert both["r2_cumulative_r"] is not None and both["r2_equity"] is not None
    assert "cumulative R" in both["r2_words"] and "equity" in both["r2_words"]
    assert er.curve_fits(r)["r2_equity"] is None


def test_kelly_fractions_by_hand_and_half_quarter() -> None:
    r = _record(0.6, 1.0, 1.0, 200)                                 # p = 0.6, b = 1: f* = 0.6 - 0.4 / 1 = 0.2
    k = er.win_payoff_fractions(r)
    assert k["full"] == pytest.approx(0.2) and k["half"] == pytest.approx(0.1) and k["quarter"] == pytest.approx(0.05)
    assert k["win_rate"] == pytest.approx(0.6) and k["payoff"] == pytest.approx(1.0)


def test_kelly_is_zero_without_an_edge_and_flags_the_estimation_error() -> None:
    losing = _record(0.4, 1.0, 1.0, 200)
    k = er.win_payoff_fractions(losing)
    assert k["full"] == 0.0 and k["half"] == 0.0 and k["raw_full"] < 0
    thin = er.win_payoff_fractions(_record(0.52, 1.0, 1.0, 100))   # a thin edge on 100 trades: the spread reaches zero or below
    assert thin["p05"] < thin["full"] < thin["p95"]
    assert thin["overbet_risk"] is True and thin["share_no_bet"] > 0.05
    strong = er.win_payoff_fractions(_record(0.7, 1.0, 1.0, 400))
    assert strong["overbet_risk"] is False


def test_kelly_needs_enough_trades_and_is_seeded() -> None:
    assert er.win_payoff_fractions([1.0, -1.0, 1.0])["full"] is None
    r = list(np.random.default_rng(2).normal(0.2, 1.0, 120))
    assert er.win_payoff_fractions(r, seed=5) == er.win_payoff_fractions(r, seed=5)
    assert er.win_payoff_fractions(r, seed=5)["p05"] != er.win_payoff_fractions(r, seed=6)["p05"]


def test_kelly_resamples_whole_sessions_when_given() -> None:
    r = _record(0.6, 1.0, 1.0, 120)
    sessions = [f"d{i // 4}" for i in range(120)]
    assert er.win_payoff_fractions(r, sessions)["resample_unit"] == "session"
    assert er.win_payoff_fractions(r)["resample_unit"] == "trade"


def test_monte_carlo_is_deterministic_and_at_least_5000_paths() -> None:
    r = _record(0.55, 1.0, 1.0, 200)
    a = er.monte_carlo(r, risk_fraction=0.01, seed=7, scheme="stationary")
    b = er.monte_carlo(r, risk_fraction=0.01, seed=7, scheme="stationary")
    assert a == b and a["paths"] >= 5000 and a["state"] == "OK" and a["block"] >= 1
    assert er.monte_carlo(r, risk_fraction=0.01, seed=8, scheme="stationary") != a


def test_monte_carlo_all_winning_record_never_loses_and_edgeless_record_does() -> None:
    sure = er.monte_carlo([0.5] * 40, risk_fraction=0.02, seed=1)
    assert sure["p_loss"] == 0.0 and sure["p_ruin"] == 0.0 and sure["max_drawdown"]["p95"] == 0.0
    flat = _record(0.5, 1.0, 1.0, 200)                              # no edge, sized at 10 % per R: ruin is common
    mc = er.monte_carlo(flat, risk_fraction=0.10, seed=1, scheme="iid")
    assert mc["p_ruin"] > 0.2 and mc["p_loss"] > 0.4
    assert mc["max_drawdown"]["p99"] >= mc["max_drawdown"]["p95"] >= mc["max_drawdown"]["p50"]


def test_monte_carlo_refuses_a_record_that_is_too_short() -> None:
    assert er.monte_carlo([1.0, -1.0], risk_fraction=0.01, seed=1)["state"] == "TOO_FEW_TRADES"


def test_drawdown_grows_with_the_kelly_fraction_and_no_bet_is_said() -> None:
    r = _record(0.6, 1.0, 1.0, 200)
    k = er.win_payoff_fractions(r)
    rows = er.sizing_table(r, {"full Kelly": k["full"], "half Kelly": k["half"], "quarter Kelly": k["quarter"], "no edge": 0.0}, seed=3)
    by = {x["name"]: x for x in rows}
    assert by["no edge"]["state"] == "NO_BET"
    assert (by["full Kelly"]["max_drawdown"]["p95"] > by["half Kelly"]["max_drawdown"]["p95"]
            > by["quarter Kelly"]["max_drawdown"]["p95"])


def test_doubling_after_a_loss_is_no_edge_and_ruins_more_often_than_fixed_risk() -> None:
    flat = _record(0.5, 1.0, 1.0, 200)
    d = er.doubling_compare(flat, base_fraction=0.02, seed=11)
    assert d["state"] == "OK"
    assert d["doubling_after_loss"]["p_drawdown_over_half"] > d["fixed"]["p_drawdown_over_half"]
    assert d["doubling_after_loss"]["p_below_ruin_level"] > d["fixed"]["p_below_ruin_level"]
    assert "cannot make an edge" in d["words"] and "Never a recommendation" in d["words"]
    sure = er.doubling_compare([0.5] * 40, base_fraction=0.02, seed=11)   # even a sure win is not helped: nothing to double
    assert sure["fixed"]["p_end_below_start"] == 0.0


def test_loss_units_scale_by_the_average_loss_and_say_when_there_is_none() -> None:
    x, unit = er.to_loss_units([2.0, -1.0, -3.0, 4.0])
    assert unit == er.UNIT_LOSS and list(x) == pytest.approx([1.0, -0.5, -1.5, 2.0])
    y, unit2 = er.to_loss_units([1.0, 2.0])
    assert unit2 == "percent" and list(y) == [1.0, 2.0]


def test_risk_block_has_every_figure_the_owner_asked_for() -> None:
    r = _record(0.58, 1.2, 1.0, 150)
    block = er.risk_block(r, unit=er.UNIT_R, net_rupees=[v * 500 for v in r], groups=[f"s{i // 3}" for i in range(150)], risk_fraction=0.005, n_paths=5000)
    assert block["state"] == "OK" and block["unit"] == "R"
    for key in ("mean_r", "win_rate", "gain_loss_ratio", "max_drawdown_r", "r2_cumulative_r", "r2_equity", "kelly", "monte_carlo", "by_fraction", "doubling"):
        assert key in block
    assert set(block["monte_carlo"]) == {"iid", "block"}
    assert [x["name"] for x in block["by_fraction"]] == ["full Kelly", "half Kelly", "quarter Kelly", "fixed risk"]
    assert block["monte_carlo"]["block"]["paths"] >= 5000
    assert er.risk_block([1.0, -1.0], unit="R", risk_fraction=0.005)["state"] == "TOO_FEW_TRADES"
