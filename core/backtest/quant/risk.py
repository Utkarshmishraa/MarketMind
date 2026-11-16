"""Strategy-risk figures over simulated paths (audit 16 Nov 2026, section 4.4). SIMULATED, information only.

Loss is stated as a positive number; every figure carries its horizon, confidence and Monte Carlo error. Every limit
is an INPUT (capital, daily loss limit, capital limit, ruin threshold): nothing here holds a user value, and nothing
here is a gate (D-006: personal limits are advisory).

* drawdown   DD_t = max_{s<=t} E_s - E_t with E_0 = capital; MDD = max_t DD_t per path; quantiles over paths.
* VaR / ES   VaR_a = -q_(1-a)(X), ES_a = -E[X | X <= q_(1-a)(X)], X the horizon P&L (and the one-step P&L).
* streak     the longest run of losing steps (step < 0) per path.
* ruin       P(min_t E_t <= (1 - theta) capital) for the stated ``ruin_threshold`` theta over the horizon.
* recovery   steps from a path's deepest trough back to its earlier peak (paths that never recover are counted apart).
* Monte Carlo error: a probability's binomial SE sqrt(p(1-p)/N); any other figure's SE by batch means (20 batches).
"""
from __future__ import annotations

import math
from typing import Callable, Sequence

import numpy as np

from backtest.quant import LABEL
from backtest.quant.montecarlo import Paths

QUANTILES = (0.01, 0.05, 0.25, 0.5, 0.75, 0.95, 0.99)
DD_QUANTILES = (0.5, 0.9, 0.95, 0.99)
BATCHES = 20


def _r(v, nd: int = 4):
    return None if v is None or not math.isfinite(float(v)) else round(float(v), nd)


def prob(flags: np.ndarray) -> dict:
    n = int(flags.size)
    p = float(flags.mean()) if n else float("nan")
    return {"p": _r(p), "se": _r(math.sqrt(p * (1 - p) / n)) if n else None, "paths": n}


def batch_se(values: np.ndarray, stat: Callable[[np.ndarray], float], batches: int = BATCHES) -> float | None:
    """The Monte Carlo standard error of ``stat`` by batch means over ``batches`` equal batches of paths."""
    v = np.asarray(values)
    if len(v) < 2 * batches:
        return None
    parts = np.array_split(v, batches)
    est = np.array([stat(p) for p in parts], dtype=float)
    return float(est.std(ddof=1) / math.sqrt(batches))


def var_es(x: np.ndarray, level: float) -> tuple[float, float]:
    q = float(np.quantile(x, 1.0 - level))
    tail = x[x <= q]
    return -q, -float(tail.mean()) if tail.size else -q


def max_drawdowns(equity: np.ndarray) -> np.ndarray:
    peak = np.maximum.accumulate(equity, axis=1)
    return (peak - equity).max(axis=1)


def longest_losing_run(steps: np.ndarray) -> np.ndarray:
    """Per path, the longest run of consecutive steps below 0."""
    losing = steps < 0
    run = np.zeros(steps.shape[0], dtype=np.int64)
    best = np.zeros(steps.shape[0], dtype=np.int64)
    for j in range(steps.shape[1]):
        run = np.where(losing[:, j], run + 1, 0)
        best = np.maximum(best, run)
    return best


def recovery_steps(equity: np.ndarray) -> np.ndarray:
    """Per path, steps from the deepest trough back to the peak before it; -1 = not recovered in the horizon; 0 = no
    drawdown."""
    out = np.full(equity.shape[0], -1, dtype=np.int64)
    peak = np.maximum.accumulate(equity, axis=1)
    dd = peak - equity
    trough = dd.argmax(axis=1)
    for i in range(equity.shape[0]):
        t = int(trough[i])
        if dd[i, t] <= 0:
            out[i] = 0
            continue
        after = np.nonzero(equity[i, t:] >= peak[i, t])[0]
        if after.size:
            out[i] = int(after[0])
    return out


def _dist(x: np.ndarray, qs: Sequence[float] = QUANTILES, nd: int = 2) -> dict:
    return {"mean": _r(x.mean(), nd), "quantiles": {f"q{int(q * 100):02d}": _r(np.quantile(x, q), nd) for q in qs}}


def strategy_risk(paths: Paths, *, capital: float, daily_loss_limit: float | None = None,
                  capital_limit: float | None = None, ruin_threshold: float | None = None,
                  levels: Sequence[float] = (0.95, 0.99), extra_costs: Sequence[float] = ()) -> dict:
    """Every figure of the brief on one path set. ``capital`` (rupees, > 0) is the starting equity. ``daily_loss_limit``
    (rupees): P(any single step loses at least this much), meaningful when a step is a session. ``capital_limit``
    (rupees): P(the running loss from the start reaches it). ``ruin_threshold`` theta in (0, 1]: P(equity falls to
    (1 - theta) capital). ``extra_costs``: per-trade cost increments for the cost-sensitivity table (empirical paths)."""
    if not capital or capital <= 0:
        raise ValueError("capital must be a positive amount")
    s = paths.steps
    if s.size == 0:
        raise ValueError("no paths")
    s = np.nan_to_num(s, nan=0.0)
    total = s.sum(axis=1)
    equity = capital + np.concatenate([np.zeros((s.shape[0], 1)), np.cumsum(s, axis=1)], axis=1)
    mdd = max_drawdowns(equity)
    streak = longest_losing_run(s)
    rec = recovery_steps(equity)
    out: dict = {"label": LABEL, "paths": paths.n_paths, "horizon_steps": paths.horizon, "unit": paths.unit,
                 "capital": capital, "kind": paths.kind}
    out["p_profit"] = prob(total > 0)
    out["return"] = {"mean": _r(total.mean(), 2), "mean_se": _r(batch_se(total, np.mean), 2),
                     "median": _r(np.median(total), 2), "median_se": _r(batch_se(total, np.median), 2),
                     "mean_pct": _r(100 * total.mean() / capital, 3), "distribution": _dist(total)["quantiles"]}
    out["max_drawdown"] = {**_dist(mdd, DD_QUANTILES), "q95_se": _r(batch_se(mdd, lambda x: np.quantile(x, 0.95)), 2),
                           "q95_pct_of_capital": _r(100 * np.quantile(mdd, 0.95) / capital, 3)}
    out["losing_streak"] = {**_dist(streak.astype(float), DD_QUANTILES, 1), "counts": "steps in a row below 0"}
    recovered = rec[rec > 0]
    out["recovery"] = {"no_drawdown": prob(rec == 0)["p"], "never_recovered": prob(rec < 0),
                       "median_steps_when_recovered": _r(np.median(recovered), 1) if recovered.size else None}
    var = {}
    for a in levels:
        v, e = var_es(total, a)
        v1, e1 = var_es(s.ravel(), a)
        var[f"{int(round(a * 100))}"] = {
            "horizon_var": _r(v, 2), "horizon_es": _r(e, 2),
            "horizon_var_se": _r(batch_se(total, lambda x, a=a: var_es(x, a)[0]), 2),
            "horizon_es_se": _r(batch_se(total, lambda x, a=a: var_es(x, a)[1]), 2),
            "step_var": _r(v1, 2), "step_es": _r(e1, 2)}
    out["var_es"] = var
    lowest = equity.min(axis=1)
    if daily_loss_limit is not None:
        out["p_daily_loss_limit_breach"] = {**prob((s <= -abs(float(daily_loss_limit))).any(axis=1)),
                                            "limit": float(daily_loss_limit)}
    if capital_limit is not None:
        out["p_capital_limit_breach"] = {**prob(lowest <= capital - abs(float(capital_limit))),
                                         "limit": float(capital_limit)}
    if ruin_threshold is not None:
        th = float(ruin_threshold)
        if not 0 < th <= 1:
            raise ValueError("ruin_threshold must be in (0, 1]")
        out["risk_of_ruin"] = {**prob(lowest <= (1.0 - th) * capital), "threshold": th,
                               "ruin_level": round((1.0 - th) * capital, 2)}
    if extra_costs:
        rows = []
        for c in extra_costs:
            p2 = paths.with_extra_cost(c)
            t2 = p2.steps.sum(axis=1)
            rows.append({"extra_cost_per_trade": float(c), "mean": _r(t2.mean(), 2), "p_profit": prob(t2 > 0)["p"]})
        out["cost_sensitivity"] = rows
    return out


def ruin_probability_unit_bets(p_win: float, capital_units: int) -> float:
    """Closed form check value: unit bets, win probability p > 1/2, infinite horizon: ((1 - p) / p) ^ C."""
    return ((1.0 - p_win) / p_win) ** capital_units
