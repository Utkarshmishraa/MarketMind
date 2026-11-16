"""Quant engine: the one RNG rule and the one bootstrap (audit 16 Nov 2026, F4). Fixed seeds, synthetic data.
Fails on the old code: there was no backtest.quant; five bootstraps with two random-number families lived apart."""
from __future__ import annotations

import math
from types import SimpleNamespace

import numpy as np
import pytest

from backtest.quant import resample as rs
from backtest.quant import rng


def _old_stationary_index_matrix(n, reps, mean_block, seed):
    """The research library's former inference.stationary_index_matrix, verbatim (parity reference)."""
    r = np.random.default_rng(seed)
    p = 1.0 / max(float(mean_block), 1.0)
    start = r.integers(0, n, size=(reps, n))
    new = r.random((reps, n)) < p
    new[:, 0] = True
    idx = np.empty((reps, n), dtype=np.int64)
    cur = start[:, 0].copy()
    idx[:, 0] = cur
    for i in range(1, n):
        cur = np.where(new[:, i], start[:, i], (cur + 1) % n)
        idx[:, i] = cur
    return idx


def test_stationary_indices_keep_the_old_draws_at_the_same_seed():
    assert np.array_equal(rs.stationary_indices(37, 50, 4.0, 20261113), _old_stationary_index_matrix(37, 50, 4.0, 20261113))


def test_same_seed_same_result_and_a_different_seed_a_valid_different_one():
    x = list(np.random.default_rng(1).normal(size=80))
    a, _ = rs.cluster_means(x, reps=500, seed=5, scheme="stationary")
    b, _ = rs.cluster_means(x, reps=500, seed=5, scheme="stationary")
    c, _ = rs.cluster_means(x, reps=500, seed=6, scheme="stationary")
    assert np.array_equal(a, b) and not np.array_equal(a, c)
    assert abs(a.mean() - c.mean()) < 0.05 and np.all(np.isfinite(c))


def test_seed_is_required_and_streams_are_independent():
    with pytest.raises(ValueError):
        rng.generator(None)
    s = rng.streams(3, 2)
    x, y = s[0].standard_normal(20000), s[1].standard_normal(20000)
    assert abs(np.corrcoef(x, y)[0, 1]) < 0.03
    blocks = [k for _, k in rng.path_blocks(1, 10000, block=4096)]
    assert blocks == [4096, 4096, 1808]


def test_percentile_interval_covers_a_known_mean_near_nominal():
    g = np.random.default_rng(11)
    hits = 0
    trials = 200
    for i in range(trials):
        x = g.normal(1.0, 1.0, size=60)
        m, _ = rs.cluster_means(list(x), reps=400, seed=i)
        lo, hi = np.quantile(m, [0.05, 0.95])
        hits += lo <= 1.0 <= hi
    assert 0.83 <= hits / trials <= 0.96


def _lag1(x):
    x = x - x.mean(axis=-1, keepdims=True)
    return (x[..., 1:] * x[..., :-1]).sum(axis=-1) / (x * x).sum(axis=-1)


def test_block_bootstrap_keeps_ar1_autocorrelation_and_iid_destroys_it():
    g = np.random.default_rng(2)
    x = np.zeros(800)
    for t in range(1, 800):
        x[t] = 0.7 * x[t - 1] + g.standard_normal()
    assert _lag1(x) > 0.6
    blk = rs.stationary_indices(800, 200, 25.0, 3)
    circ = rs.circular_indices(800, 200, 25.0, 3)
    iid = rs.iid_indices(800, 200, 3)
    assert _lag1(x[blk]).mean() > 0.5
    assert _lag1(x[circ]).mean() > 0.5
    assert abs(_lag1(x[iid]).mean()) < 0.05


def test_auto_block_is_longer_for_a_dependent_series():
    g = np.random.default_rng(4)
    noise = g.standard_normal(1000)
    ar = np.zeros(1000)
    for t in range(1, 1000):
        ar[t] = 0.8 * ar[t - 1] + noise[t]
    a, b = rs.auto_block(noise), rs.auto_block(ar)
    assert b["stationary"] > 3 * a["stationary"] and b["circular"] > 0
    assert rs.auto_block([1.0, 2.0])["stationary"] is None


def test_sessions_move_whole_and_nan_or_empty_inputs_are_handled():
    vals = [1.0, 1.0, float("nan"), -2.0, None, 3.0]
    sess = ["d1", "d1", "d1", "d2", "d2", "d3"]
    sums, counts, keys = rs.clusters_of(vals, sess)
    assert keys == ["d1", "d2", "d3"] and list(sums) == [2.0, -2.0, 3.0] and list(counts) == [2, 1, 1]
    m, unit = rs.cluster_means(vals, sess, reps=100, seed=1)
    assert unit == "session" and np.all(np.isfinite(m))
    empty, _ = rs.cluster_means([], reps=10, seed=1)
    assert empty.size == 0
    assert rs.mean_interval([1.0, 2.0], reps=10, seed=1)["lo"] is None
    with pytest.raises(ValueError):
        rs.indices(0, 5, 1)


def test_the_five_former_copies_now_call_the_one_bootstrap():
    from backtest import baseline
    from backtest.core import stats
    from backtest.research import metrics
    from strategy_lab.stats import bootstrap_ci
    vals = [0.5, -0.2, 1.1, 0.3, -0.7, 0.9, 0.4, -0.1]
    sess = ["a", "a", "b", "c", "c", "d", "e", "e"]
    one = baseline.expectancy_interval(vals, sess, samples=300, seed=9)
    assert one == baseline.expectancy_interval(vals, sess, samples=300, seed=9) and one["resampled"] == "session"
    rows = [{"session": s, "net_rupees": v * 100} for s, v in zip(sess, vals)]
    assert stats.bootstrap(rows, 300, 0.9, 1, "K") == stats.bootstrap(list(reversed(rows)), 300, 0.9, 1, "K")
    trades = [{"session": s, "net": v} for s, v in zip(sess, vals)]
    b = metrics.bootstrap(trades, sorted(set(sess)), n=300)
    assert b["total_lo"] <= b["total"] <= b["total_hi"]
    lo, hi = bootstrap_ci([SimpleNamespace(session=s, r=v) for s, v in zip(sess, vals)], samples=300)
    assert lo <= sum(vals) / len(vals) <= hi
    import backtest.research.inference as inf
    assert not hasattr(inf, "stationary_index_matrix") and not hasattr(baseline, "_resampled_means")
    assert math.isfinite(rs.default_block(100))
