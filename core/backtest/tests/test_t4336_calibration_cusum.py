"""T-4336 c2: the family ladder's CUSUM calibration study. SIMULATED residuals with a fixed seed; the CUSUM is the shared function
the ladder itself runs (tests/test_t1589_family_ladder.py pins its behaviour). Fails on the old code (no such tool, no shared CUSUM)."""
from __future__ import annotations

import numpy as np
import pytest

from backtest.tools import calibration_cusum as cc
from ideas import family_ladder
from shared.contracts import cusum


def residuals(sd=0.3, n=500, seed=1):
    x = np.random.default_rng(seed).normal(0.0, sd, n)
    return x - x.mean()


def test_the_ladder_and_the_study_run_the_same_cusum_function():
    assert family_ladder.cusum_breach is cusum.cusum_breach and cc.cusum_breach is cusum.cusum_breach


def test_block_bootstrap_keeps_runs_and_the_length_and_is_seeded():
    res = np.arange(100, dtype=float)
    a = cc.block_bootstrap(res, 60, np.random.default_rng(3))
    b = cc.block_bootstrap(res, 60, np.random.default_rng(3))
    assert len(a) == 60 and (a == b).all()
    steps = np.diff(a)
    assert (steps == 1).sum() >= 60 * 4 // 5 - 12          # most neighbours are consecutive residuals: the blocks are kept (wraps and block joins differ)


def test_quiet_noise_is_caught_slowly_if_at_all_and_a_real_decay_is_caught():
    quiet = cc.cell(residuals(sd=0.3), 7.0, 0.2, runs=300)
    assert quiet["false_demotion_60"] <= 0.10 and quiet["detection_30"] > 0.5 and quiet["median_delay"] <= 30
    noisy = cc.cell(residuals(sd=1.5), 7.0, 0.2, runs=300)
    assert noisy["detection_30"] < quiet["detection_30"]               # a -0.2 R shift hides in wide session noise, the ladder is then slower
    sensitive = cc.cell(residuals(sd=0.3), 3.0, 0.1, runs=300)
    assert sensitive["false_demotion_60"] >= quiet["false_demotion_60"]  # a lower bar can only demote more


def test_the_pre_registered_decision_rule():
    ok = {"cusum_h": 7.0, "drift_r": 0.2, "false_demotion_60": 0.05, "detection_30": 0.85}
    bad_false = {**ok, "false_demotion_60": 0.30}
    other = {"cusum_h": 9.0, "drift_r": 0.2, "false_demotion_60": 0.02, "detection_30": 0.75}
    other_bad = {**other, "detection_30": 0.3}
    assert cc.decide([ok, other], [ok, other])["verdict"] == "KEPT"
    proposal = cc.decide([bad_false, other], [bad_false, other])
    assert proposal["verdict"] == "CHANGE_PROPOSED" and proposal["candidate"] == {"cusum_h": 9.0, "drift_r": 0.2}
    assert cc.decide([bad_false, other], [ok, other_bad])["verdict"] == "INSUFFICIENT"     # no cell meets both on both spans
    assert cc.decide([ok, other], [bad_false, other])["verdict"] == "CHANGE_PROPOSED"      # the current cell fails the later span


def test_the_session_series_has_its_own_mean_removed_and_one_try_per_cell():
    trades = [{"session": f"2020-01-{d:02d}", "r": r} for d, r in ((1, 0.2), (1, 0.4), (2, -0.5), (3, 0.1))]
    x = cc.session_series(trades, ["2020-01-01", "2020-01-02", "2020-01-03", "2020-01-04"])
    assert len(x) == 3 and abs(x.mean()) < 1e-12 and x[0] == pytest.approx(0.3 - (0.3 - 0.5 + 0.1) / 3)
    rows = cc.ledger_rows({"prereg_sha256": "ab" * 32, "selection": {"grid": [{"cusum_h": 7.0, "drift_r": 0.2}]}}, "2026-11-22")
    assert rows[0]["variant"] == "family_ladder cusum_h=7.0 drift_r=0.2" and rows[0]["ticket"] == "T-4336"
