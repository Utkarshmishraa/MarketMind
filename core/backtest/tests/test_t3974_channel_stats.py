"""T-3974 research: the statistics and tables of the channel study (backtest.research.channel_stats, channel_report).
Synthetic arrays, fixed seeds, no store. The old code had none of these modules, so every test fails on it."""
from __future__ import annotations

from types import SimpleNamespace

import numpy as np
import pytest

from backtest.research import channel_report as rep
from backtest.research import channel_stats as cs


def sessions_of(n_sessions: int, per: int) -> np.ndarray:
    return np.repeat(np.arange(n_sessions), per)


def test_max_drawdown_is_the_largest_fall_of_the_cumulative_net_in_entry_order_not_array_order():
    net = np.array([5.0, -10.0, 3.0, -4.0, 20.0])
    order = np.array([0, 1, 2, 3, 4])
    assert cs.max_drawdown(net, order) == 11.0           # peak 5, then 5 - 10 + 3 - 4 = -6: a fall of 11
    shuffled = np.array([4, 0, 3, 1, 2])
    assert cs.max_drawdown(net[shuffled], order[shuffled]) == 11.0     # the same trades, given in another order


def test_the_clustered_bootstrap_excludes_zero_for_a_real_edge_and_includes_it_for_noise():
    rng = np.random.default_rng(1)
    s = sessions_of(200, 3)
    edge = rng.normal(0.3, 1.0, len(s))
    noise = rng.normal(0.0, 1.0, len(s))
    assert cs.bootstrap_mean(edge, s)["lo"] > 0
    b = cs.bootstrap_mean(noise, s)
    assert b["lo"] < 0 < b["hi"]
    assert cs.bootstrap_mean(edge, s) == cs.bootstrap_mean(edge, s)    # seeded: the same answer twice


def test_a_cell_below_the_minimum_has_no_verdict_whatever_its_mean():
    r = np.full(40, 2.0)
    s = sessions_of(20, 2)
    c = cs.cell(r, r * 100, r * 10, s, np.arange(40))
    assert c["trades"] == 40 and c["sufficient"] is False and c["mean_r"] == 2.0
    big = cs.cell(np.full(400, 0.1), np.full(400, 10.0), np.full(400, 1.0), sessions_of(100, 4), np.arange(400))
    assert big["sufficient"] is True
    assert cs.grade(c, big, {"grade": "passes the deflated Sharpe test"}) == cs.INSUFFICIENT
    assert cs.grade(big, c, {"grade": "passes the deflated Sharpe test"}) == cs.INSUFFICIENT


def test_small_edge_needs_both_windows_positive_the_interval_above_zero_and_the_deflated_sharpe():
    dev = {"sufficient": True, "mean_r": 0.1, "boot_r": {"lo": 0.02}}
    oos = {"sufficient": True, "mean_r": 0.05}
    passed, failed = {"grade": "passes the deflated Sharpe test"}, {"grade": "no proven edge"}
    assert cs.grade(dev, oos, passed) == cs.SMALL_EDGE
    assert cs.grade(dev, oos, failed) == cs.NO_EDGE
    assert cs.grade(dev, {**oos, "mean_r": -0.01}, passed) == cs.NO_EDGE
    assert cs.grade({**dev, "boot_r": {"lo": -0.01}}, oos, passed) == cs.NO_EDGE
    assert "PROVEN" not in cs.SMALL_EDGE


def test_more_trials_lower_the_deflated_sharpe_of_the_same_cell():
    rng = np.random.default_rng(3)
    s = sessions_of(300, 2)
    r = rng.normal(0.08, 1.0, len(s))
    c = cs.cell(r, r * 50, r * 5, s, np.arange(len(s)))
    few = cs.dsr(c, 5, 0.0004)
    many = cs.dsr(c, 343, 0.0004)
    assert few["dsr"] > many["dsr"]
    assert many["trials"] == 343


def make_run(plans, R, sessions):
    return SimpleNamespace(plans=plans, R=np.array(R, dtype=float), index_of={p: i for i, p in enumerate(plans)},
                           col={"session": np.array(sessions)}, insample=np.ones(len(sessions), dtype=bool))


def test_plan_names_parse_into_their_features_and_unknown_names_do_not():
    assert rep.parse_plan("S25_CHAN_BOOK50_EOD") == {"stop": 25, "ladder": "CHAN", "part": "BOOK50", "exit": "EOD"}
    assert rep.parse_plan("S15_NOTARGET_H45") == {"stop": 15, "ladder": "NONE", "part": "NONE", "exit": "H45"}
    assert rep.parse_plan("LADDER_NIFTY_RUNNER") is None


def test_a_plan_feature_effect_is_the_paired_difference_on_the_same_signals():
    plans = ["S25_CHAN_BOOK50_EOD", "S25_CHAN_NOBOOK_EOD", "S35_CHAN_BOOK50_EOD", "S35_CHAN_NOBOOK_EOD", "LADDER_NIFTY_RUNNER"]
    n = 60
    base = np.linspace(-1, 1, n)
    R = np.stack([base + 0.2, base, base + 0.4, base + 0.2, base * 0], axis=1)    # booking adds 0.2 on every signal
    run = make_run(plans, R, np.repeat(np.arange(30), 2))
    got = rep.feature_delta(run, np.ones(n, dtype=bool), "part", "BOOK50", "NOBOOK")
    assert got["pairs"] == 2 and got["mean_delta_r"] == pytest.approx(0.2, abs=1e-6)
    assert got["boot"]["lo"] == pytest.approx(0.2, abs=1e-6) == got["boot"]["hi"]      # no spread: the interval is the value
    assert rep.feature_delta(run, np.ones(n, dtype=bool), "exit", "H45", "EOD")["pairs"] == 0


def test_a_clustered_difference_of_means_covers_the_true_gap():
    rng = np.random.default_rng(5)
    sa, sb = sessions_of(150, 2), sessions_of(150, 2)
    a, b = rng.normal(0.5, 1, len(sa)), rng.normal(0.0, 1, len(sb))
    d = rep._cluster_diff(a, sa, b, sb)
    assert d["lo"] < 0.5 < d["hi"] and d["lo"] > 0


def test_out_of_sample_r_squared_is_near_zero_for_noise_and_high_for_a_real_feature_and_never_peeks_at_the_test_year():
    rng = np.random.default_rng(11)
    years = np.repeat(np.arange(2018, 2026), 1500)
    cat = rng.integers(0, 3, len(years)).astype(object)
    noise = rng.normal(0, 1, len(years))
    signal = (cat.astype(int) == 1) * 1.5 + rng.normal(0, 1, len(years))
    assert rep.r2_oos(noise, [cat], years)["r2_oos"] < 0.002
    got = rep.r2_oos(signal, [cat], years)
    assert got["r2_oos"] > 0.2 and set(got["by_test_year"]) == {2022, 2023, 2024, 2025}
    shifted = signal.copy()
    shifted[years == 2025] = rng.normal(0, 1, (years == 2025).sum())      # the test year changes: only its own score may move
    again = rep.r2_oos(shifted, [cat], years)
    assert again["by_test_year"][2023] == got["by_test_year"][2023] and again["by_test_year"][2025] < got["by_test_year"][2025]
