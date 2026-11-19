"""Option buying study: conditional buckets and pre-registered filters (owner 19 Nov 2026). Made-up trades with a planted filter effect."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from backtest.research import buyer_filters as bf


def _sessions(n):
    out, d = [], date(2023, 1, 2)
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def _rows(n_sessions=500, per=4, seed=2, planted=0.0, holdout_effect=None):
    rng = np.random.default_rng(seed)
    sessions = _sessions(n_sessions)
    hold = sessions[int(n_sessions * 0.7)]
    rows = []
    for s in sessions:
        for _ in range(per):
            early = rng.random() < 0.5
            effect = planted if (holdout_effect is None or s < hold) else holdout_effect
            net = -0.15 + (effect if early else 0.0) + rng.normal(0, 1.0)
            rows.append({"session": s, "net_r": net, "gross_r": net + 0.15, "cost_r": 0.15, "tod_min": 30.0 if early else 200.0,
                         "premium": 8.0, "dte_days": 5.0, "market_trend": "RANGE", "dist_ema44": rng.normal(), "vix_pct": rng.random(),
                         "premium_spread_pct": rng.random() * 4, "entry_at": s + "T10:00:00+05:30", "symbol": "X"})
    return rows, hold


def test_bucket_edges_come_from_the_development_sessions_only():
    rows, hold = _rows()
    for r in rows:
        if r["session"] >= hold:
            r["dist_ema44"] += 100.0   # the holdout drifts far away: the edges must not move with it
    out = bf.conditional(rows, ["dist_ema44"], [], holdout_from=hold)
    edges = out["dist_ema44"]["edges_from_development"]
    assert len(edges) == 2 and max(edges) < 3
    last = [k for k in out["dist_ema44"]["buckets"] if k.endswith("+inf]")]
    assert last and out["dist_ema44"]["buckets"][last[0]]["n"] > len(rows) // 3   # the shifted holdout all lands in the top bucket


def test_a_planted_filter_improves_both_periods_with_an_interval_above_zero():
    rows, hold = _rows(planted=0.6)
    res = bf.evaluate(rows, holdout_from=hold, reps=200)
    f = res["filters"]["first_90_minutes"]
    assert f["development"]["improvement"]["difference"] > 0.2 and f["development"]["improvement"]["ci_low"] > 0
    assert f["holdout"]["improvement"]["ci_low"] > 0
    assert f["improves_both_periods"] is True
    assert f["development"]["mean_net_r_kept"] > f["development"]["mean_net_r_all"]


def test_a_filter_that_stops_working_on_the_holdout_is_not_reported_as_improving_both_periods():
    rows, hold = _rows(planted=0.6, holdout_effect=0.0)
    res = bf.evaluate(rows, holdout_from=hold, reps=200)
    f = res["filters"]["first_90_minutes"]
    assert f["development"]["improves_after_fdr"] is True
    assert f["holdout"]["improves_after_fdr"] is False and f["improves_both_periods"] is False


def test_an_empty_filter_is_named_empty_and_a_small_one_has_no_verdict():
    rows, hold = _rows(n_sessions=120, per=2)
    res = bf.evaluate(rows, holdout_from=hold, reps=50)
    assert res["filters"]["trend_day"]["development"]["state"] == "EMPTY"   # every trade is a RANGE day
    assert res["filters"]["first_90_minutes"]["development"]["state"] == "INSUFFICIENT_SAMPLE"


def test_combo_keeps_only_trades_passing_every_part():
    rows, hold = _rows()
    res = bf.evaluate(rows, holdout_from=hold, reps=50)
    solo = res["filters"]["first_90_minutes"]["development"]["n_kept"]
    combo_a = res["filters"].get("combo_A", {}).get("development", {})
    assert combo_a.get("n_kept", 0) == 0 and solo > 0   # trend_day never holds in this data, so the combo keeps nothing
    assert "combo_B" in res["filters"] and "descriptions" in res


def test_paired_difference_is_zero_for_a_filter_that_keeps_everything():
    rows, _ = _rows(n_sessions=100)
    got = bf.paired_difference(rows, [True] * len(rows), reps=100)
    assert got["difference"] == pytest.approx(0.0, abs=1e-9) and got["ci_low"] == pytest.approx(0.0, abs=1e-9)
