"""Backtest method audit 13 Nov 2026 (local-data/reviews/2026-11-13-backtest-method-audit.md), two defects of the research grader:

1. Holm over every counted try built one dict entry per unscored try (11.9 M at p = 1: 4.3 GB and about 70 s each night, and in the
   T-3363 unit test). ``baseline.holm(m=...)`` gives the same adjusted p without them.
2. The edge over a no-signal control divided a per-TRADE mean difference by the standard error of per-DAY means. On a universe
   that fires many trades on one day (F&O stocks) the numerator and the error belong to different estimators, so one busy day could
   make a large edge t that the day-clustered mean does not have. The edge now uses the mean of per-day means (``day_mean``).
"""
from __future__ import annotations

import random

import pytest

from backtest import baseline
from backtest import research_rules as rr


def test_holm_with_family_size_equals_the_materialised_family():
    rng = random.Random(7)
    real = {("R", f"l{i}"): rng.random() ** 4 for i in range(40)}
    m = 5_000
    full = {**{("try", i): 1.0 for i in range(m - len(real))}, **real}
    want = baseline.holm(full, 0.05)
    got = baseline.holm(real, 0.05, m=m)
    for key in real:
        assert got[key] == want[key]


def test_holm_family_size_never_shrinks_below_the_scored_count():
    p = {"a": 0.01, "b": 0.02}
    assert baseline.holm(p, 0.05, m=1) == baseline.holm(p, 0.05)


def _line(mean: float, t: float, se: float) -> dict:
    return {"primary": {"all": {"n": 400, "days": 400, "mean": mean, "t": t, "se": se},
                        "halves": {"first": {"n": 200, "mean": mean}, "second": {"n": 200, "mean": mean}}},
            "n1": {"all": {"n": 400, "mean": mean}}, "n2": {"all": {"n": 400, "mean": mean}}}


def test_tiers_never_materialises_the_unscored_tries(monkeypatch):
    seen = []
    real_holm = baseline.holm

    def spy(pvals, alpha=0.05, m=None):
        seen.append(len(pvals))
        return real_holm(pvals, alpha, m=m)

    monkeypatch.setattr(baseline, "holm", spy)
    result = {"name": "R", "development": {"lines": {"up": _line(0.2, 6.5, 0.03)}}}
    rr.tiers([result], 11_900_000, registered=[("R", "up")])
    assert seen and max(seen) <= 1
    # t 6.5 one-sided p ~ 4.0e-11, times 11.9 M tries ~ 4.8e-4: the Holm label is the same p as before (T-3433: a label, PROVEN also
    # needs an out-of-sample confirmation this fixture has not got)
    assert result["tiers"]["up"]["holm_p"] == pytest.approx(rr.one_sided_p(6.5) * 11_900_000, rel=1e-3)
    assert result["tiers"]["up"]["tier"] == rr.SMALL_EDGE


def _events(per_day: dict[str, list[float]]) -> tuple[list[float], list[str]]:
    values, days = [], []
    for d, vs in per_day.items():
        values += vs
        days += [d] * len(vs)
    return values, days


def test_edge_over_control_uses_the_day_clustered_mean_not_the_trade_mean():
    rng = random.Random(3)
    day_list = [f"2020-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(80)]
    # the rule: one busy day with 100 winners, every other day one small loser -> trade mean > 0, mean of day means ~ 0
    rule = {d: [round(-0.02 + rng.gauss(0, 0.1), 4)] for d in day_list[1:]}
    rule[day_list[0]] = [1.0] * 100
    control = {d: [round(rng.gauss(0, 0.1), 4)] for d in day_list}
    rv, rd = _events(rule)
    cv, cd = _events(control)
    r_all, c_all = rr._line(rv, rd), rr._line(cv, cd)
    assert r_all["mean"] > 0.5                  # the per-trade mean is driven by the one busy day
    assert abs(r_all["day_mean"]) < 0.05        # the per-day mean is not
    half = {"first": r_all, "second": r_all}
    edge = rr.edge_over_control({"all": r_all, "halves": half}, {"all": c_all, "halves": {"first": c_all, "second": c_all}})
    assert edge["all"]["mean"] == pytest.approx(r_all["day_mean"] - c_all["day_mean"], abs=1e-3)
    assert edge["all"]["t"] < 2.0               # the old per-trade numerator gave t ~ 30 here


def test_aggregate_path_keeps_the_same_day_mean():
    values, days = _events({"2020-01-01": [0.5, 0.5, 0.5], "2020-01-02": [-0.1], "2020-01-03": [0.2]})
    trades = [{"line": "x", "reading": rr.PRIMARY, "signal_day": d, "net_pct": v, "outcome": "TIME"} for v, d in zip(values, days)]
    fold = rr.fold_trades(trades, None, {})
    agg = rr.score_fold(fold[rr._key("x", rr.PRIMARY)], None, {})["all"]
    ev = rr._line(values, days)
    assert agg["day_mean"] == pytest.approx(ev["day_mean"]) == pytest.approx((0.5 - 0.1 + 0.2) / 3)


def test_index_lines_one_trade_a_day_are_unchanged():
    values = [0.1, -0.05, 0.2, 0.0, 0.15]
    days = [f"2020-01-0{i + 1}" for i in range(5)]
    block = rr._line(values, days)
    assert block["day_mean"] == pytest.approx(block["mean"], abs=1e-3)
