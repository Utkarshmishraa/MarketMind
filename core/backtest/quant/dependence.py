"""Dependence and risk-budget maths folded from the v2 overnight quant study (T-4116, 20 Nov 2026). SIMULATED / research
output only: nothing here approves, rejects or sizes a live alert, and nothing is a gate (D-006: personal limits are
advisory). Pure NumPy, no data root, no clock.

* ``variance_ratio``       Lo-MacKinlay VR(q) with the heteroskedasticity-robust z*: a daily series that behaves like a
                           martingale has VR near 1 (VR > 1 trends, VR < 1 mean-reverts). Lo and MacKinlay, "Stock market
                           prices do not follow random walks", Review of Financial Studies 1(1), 1988, 41-66,
                           https://doi.org/10.1093/rfs/1.1.41 (retrieved 2026-11-21).
* ``market_model``         y on one factor: alpha, beta and R-squared (the share of the variance the factor explains).
* ``correlation_structure`` average pairwise correlation and the first principal component's share of the variance.
* ``stress_risk``          the correlation-aware risk budget of open positions: each position's risk in rupees (stop
                           distance x quantity), a side (+1 long / -1 short) and ONE stress correlation between any two
                           positions (single-factor equicorrelation). It returns the stressed total next to the plain
                           sum, so three "different" same-side positions read as the one market bet they are.

The stress correlation is an INPUT with no default: the v2 study measured 0.26 on average and 0.4-0.75 in stress on one
year of NIFTY 50 closes and ten years of five stock futures (an own measurement, not a primary-source market rule), so
any value passed here is UNCALIBRATED until the backtest measures it on its own universe.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

LABEL = "SIMULATED"


def variance_ratio(r: Sequence[float], q: int) -> dict:
    """VR(q) of a return series with overlapping q-sums and the robust z* (Lo-MacKinlay 1988, eq. 2.9 / 2.10).

    Returns ``{"vr", "z", "n", "q"}``; ``vr`` and ``z`` are None when the series is too short (n <= q + 1), has no
    variance, or the robust variance is zero."""
    x = np.asarray(r, dtype=float)
    x = x[np.isfinite(x)]
    n = int(x.size)
    base = {"n": n, "q": int(q), "vr": None, "z": None, "label": LABEL}
    if q < 2 or n <= q + 1:
        return base
    mu = float(x.mean())
    d = x - mu
    s1 = float((d ** 2).sum()) / (n - 1)
    if s1 <= 0:
        return base
    sums = np.convolve(x, np.ones(q), "valid")
    m = q * (n - q + 1) * (1 - q / n)
    sq = float(((sums - q * mu) ** 2).sum()) / m
    vr = sq / s1
    d2 = d ** 2
    total = float(d2.sum())
    theta = 0.0
    for j in range(1, q):
        # delta_j without the factor n: sqrt(n) (VR - 1) / sqrt(n * theta) = (VR - 1) / sqrt(theta)
        theta += (2 * (q - j) / q) ** 2 * float((d2[j:] * d2[:-j]).sum()) / (total ** 2)
    z = (vr - 1) / math.sqrt(theta) if theta > 0 else None
    return {**base, "vr": vr, "z": z}


def market_model(y: Sequence[float], factor: Sequence[float]) -> dict:
    """OLS of ``y`` on ``factor`` over the days both are finite: alpha, beta, R-squared and the day count."""
    a, f = np.asarray(y, dtype=float), np.asarray(factor, dtype=float)
    if a.shape != f.shape:
        raise ValueError("y and factor must have the same length")
    ok = np.isfinite(a) & np.isfinite(f)
    a, f = a[ok], f[ok]
    n = int(a.size)
    out = {"n": n, "alpha": None, "beta": None, "r2": None, "label": LABEL}
    if n < 3:
        return out
    fc, ac = f - f.mean(), a - a.mean()
    var_f = float((fc ** 2).sum())
    if var_f <= 0:
        return out
    beta = float((fc * ac).sum()) / var_f
    resid = ac - beta * fc
    ss_tot = float((ac ** 2).sum())
    r2 = 1.0 - float((resid ** 2).sum()) / ss_tot if ss_tot > 0 else 0.0
    return {**out, "alpha": float(a.mean() - beta * f.mean()), "beta": beta, "r2": r2}


def correlation_structure(returns: np.ndarray) -> dict:
    """``returns`` is days x names. The average pairwise correlation and the first principal component's share of the
    variance (of the correlation matrix). Needs at least two names and three days."""
    x = np.asarray(returns, dtype=float)
    if x.ndim != 2 or x.shape[1] < 2 or x.shape[0] < 3:
        raise ValueError("returns must be days x names with at least 2 names and 3 days")
    c = np.corrcoef(x.T)
    n = c.shape[0]
    avg = float((c.sum() - n) / (n * (n - 1)))
    ev = np.linalg.eigvalsh(c)
    return {"names": n, "days": int(x.shape[0]), "average_correlation": avg,
            "first_component_share": float(ev[-1] / ev.sum()), "label": LABEL}


def stress_risk(risks: Sequence[float], sides: Sequence[int], stress_correlation: float,
                budget: float | None = None) -> dict:
    """The stressed total risk of open positions under one equicorrelation.

    ``risks`` are the rupees each position loses at its stop (stop distance x quantity, positive), ``sides`` +1 long /
    -1 short, ``stress_correlation`` in [0, 1] (UNCALIBRATED input, see the module note). With rho the correlation
    between any two positions' losses before the sign, the stressed total is
    sqrt(sum r_i^2 + rho * sum_{i != j} s_i s_j r_i r_j): same-side positions add up toward the plain sum as rho -> 1,
    opposite sides offset. ``budget`` (rupees) is the owner's own figure, advisory: the verdict only says whether the
    stressed total is within it."""
    r = np.asarray(risks, dtype=float)
    s = np.asarray(sides, dtype=float)
    if r.shape != s.shape or r.ndim != 1:
        raise ValueError("risks and sides must be one-dimensional and of equal length")
    if not np.all(r >= 0) or not np.all(np.abs(s) == 1):
        raise ValueError("risks must be >= 0 and sides +1 or -1")
    if not 0.0 <= stress_correlation <= 1.0:
        raise ValueError("stress_correlation must be between 0 and 1")
    signed = r * s
    cross = float(signed.sum() ** 2 - (signed ** 2).sum())
    stressed = math.sqrt(max(float((r ** 2).sum()) + stress_correlation * cross, 0.0))
    plain = float(r.sum())
    out = {"positions": int(r.size), "plain_sum": plain, "stressed_total": stressed,
           "stress_correlation": float(stress_correlation), "stress_correlation_status": "UNCALIBRATED",
           "diversification_credit": plain - stressed, "label": LABEL, "advisory": True}
    if budget is not None:
        out["budget"] = float(budget)
        out["within_budget"] = stressed <= budget
    return out


def beta_weighted_exposure(notionals: Sequence[float], sides: Sequence[int], betas: Sequence[float]) -> float:
    """Net market exposure in rupees: sum of side x notional x beta (the beta from ``market_model``, refit often: the
    study found a typical stock's beta moves by about 1.1 over a year of 60-day windows)."""
    n, s, b = (np.asarray(v, dtype=float) for v in (notionals, sides, betas))
    if not (n.shape == s.shape == b.shape):
        raise ValueError("notionals, sides and betas must have the same length")
    return float((n * s * b).sum())
