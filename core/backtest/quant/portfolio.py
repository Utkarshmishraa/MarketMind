"""Portfolio weights across strategy families or names, folded from the v2 quant study (T-4116, 20 Nov 2026).
SIMULATED research output only: nothing here sizes, approves or gates a live alert (D-006), and the weights are a
risk-budgeting read, not a stock-picking signal (the study: weak as an alpha tool, useful as a correlation-aware cap).

* ``ledoit_wolf``      covariance shrunk toward a scaled identity. Ledoit and Wolf, "A well-conditioned estimator for
                       large-dimensional covariance matrices", Journal of Multivariate Analysis 88(2), 2004, 365-411,
                       https://doi.org/10.1016/S0047-259X(03)00096-4 (retrieved 2026-11-21).
* ``long_only``        minimum-variance (or mean-variance) weights on the simplex by projected gradient (weights >= 0,
                       sum 1); the simplex projection is Duchi et al., ICML 2008, "Efficient projections onto the
                       l1-ball for learning in high dimensions", https://doi.org/10.1145/1390156.1390191.
* ``weights``          equal, inverse volatility, minimum variance or mean variance from a training window.
* ``walk_forward``     expanding-window refits with out-of-sample returns, weights and turnover per method: the weights
                       of a refit use only rows BEFORE the rows they are applied to.

The study's finding on its own backtest rows (an own measurement, 20 Nov 2026): out of sample, mean-variance did not beat
equal weight and turned over about 5 times more, inverse volatility matched the Sharpe with a smaller drawdown. Mean
variance needs a risk-aversion figure, which is an UNCALIBRATED input with no default.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np

LABEL = "SIMULATED"
METHODS = ("equal", "inverse_vol", "min_variance", "mean_variance")


def ledoit_wolf(returns: np.ndarray) -> tuple[np.ndarray, float]:
    """(shrunk covariance, shrinkage intensity delta in [0, 1]) of a days x names matrix (columns demeaned inside)."""
    x = np.asarray(returns, dtype=float)
    if x.ndim != 2 or x.shape[0] < 2:
        raise ValueError("returns must be days x names with at least 2 days")
    t, n = x.shape
    xc = x - x.mean(axis=0)
    s = xc.T @ xc / t
    mu = float(np.trace(s)) / n
    f = mu * np.eye(n)
    d2 = float(((s - f) ** 2).sum()) / n
    if d2 <= 0:
        return f, 1.0
    b2 = sum(float(((np.outer(row, row) - s) ** 2).sum()) for row in xc) / (t ** 2) / n
    delta = min(b2, d2) / d2
    return delta * f + (1.0 - delta) * s, float(delta)


def _simplex(v: np.ndarray) -> np.ndarray:
    u = np.sort(v)[::-1]
    css = np.cumsum(u)
    rho = np.nonzero(u * np.arange(1, len(v) + 1) > (css - 1))[0][-1]
    return np.maximum(v - (css[rho] - 1) / (rho + 1), 0.0)


def long_only(cov: np.ndarray, mu: np.ndarray | None = None, risk_aversion: float | None = None,
              iterations: int = 3000) -> np.ndarray:
    """argmin w' S w - (mu / risk_aversion)' w over w >= 0, sum w = 1. Without ``mu``: minimum variance."""
    s = np.asarray(cov, dtype=float)
    n = len(s)
    if mu is not None and not risk_aversion:
        raise ValueError("mean-variance needs a risk_aversion (UNCALIBRATED input, no default)")
    top = float(np.linalg.eigvalsh(s).max())
    if n == 1 or top <= 0:
        return np.full(n, 1.0 / n)
    step = 1.0 / (2.0 * top)
    w = np.full(n, 1.0 / n)
    for _ in range(int(iterations)):
        grad = 2.0 * s @ w - (np.asarray(mu, dtype=float) / risk_aversion if mu is not None else 0.0)
        w = _simplex(w - step * grad)
    return w


def weights(train: np.ndarray, method: str, risk_aversion: float | None = None) -> np.ndarray:
    """Weights (>= 0, sum 1) from a days x names training window."""
    x = np.asarray(train, dtype=float)
    n = x.shape[1]
    if method == "equal":
        return np.full(n, 1.0 / n)
    if method == "inverse_vol":
        sd = x.std(axis=0)
        w = np.where(sd > 0, 1.0 / np.where(sd > 0, sd, 1.0), 0.0)
        return w / w.sum() if w.sum() > 0 else np.full(n, 1.0 / n)
    if method in ("min_variance", "mean_variance"):
        cov, _ = ledoit_wolf(x)
        return long_only(cov, x.mean(axis=0) if method == "mean_variance" else None, risk_aversion)
    raise ValueError(f"unknown method {method!r}; one of {METHODS}")


def effective_n(w: Sequence[float]) -> float:
    """1 / sum w^2: how many equal names the weights are worth (50 for equal weight over 50, 1 for one name)."""
    v = np.asarray(w, dtype=float)
    v = v / v.sum()
    return float(1.0 / (v ** 2).sum())


def walk_forward(panel: np.ndarray, min_train: int, step: int, methods: Sequence[str] = METHODS,
                 risk_aversion: float | None = None) -> dict:
    """Expanding-window walk-forward of a days x names return panel. Refit at ``min_train``, ``min_train + step``, ...;
    each refit's weights apply to the NEXT ``step`` rows only. Per method: ``oos`` (the out-of-sample portfolio
    returns, concatenated), ``weights`` (refits x names), ``turnover`` (mean sum of absolute weight changes per refit,
    None with one refit) and ``refits``."""
    p = np.asarray(panel, dtype=float)
    if p.ndim != 2 or min_train < 2 or step < 1 or min_train >= len(p):
        raise ValueError("need a days x names panel with 2 <= min_train < days and step >= 1")
    out: dict = {"label": LABEL, "min_train": int(min_train), "step": int(step), "methods": {}}
    for method in methods:
        oos, ws = [], []
        for start in range(min_train, len(p), step):
            w = weights(p[:start], method, risk_aversion)
            ws.append(w)
            oos.append(p[start:start + step] @ w)
        w_all = np.array(ws)
        turnover = float(np.abs(np.diff(w_all, axis=0)).sum(axis=1).mean()) if len(w_all) > 1 else None
        out["methods"][method] = {"oos": np.concatenate(oos), "weights": w_all, "turnover": turnover,
                                  "refits": len(ws)}
    return out
