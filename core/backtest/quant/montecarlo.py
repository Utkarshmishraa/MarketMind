"""Monte Carlo paths of a strategy's P&L (audit 16 Nov 2026, section 4.3). Every output is SIMULATED.

A ``Paths`` holds ``steps`` (n_paths x horizon, the P&L of each step in rupees or R) and ``trades`` (trades per step,
used to charge an extra cost exactly once in a cost-sensitivity run). Nothing here gates, sizes or approves anything.

* ``empirical``  resamples a strategy's RECORDED outcomes. With ``sessions`` each step is one session's total (trades of
                 one day stay together); blocks of sessions are drawn by the one bootstrap (``backtest.quant.resample``:
                 iid, stationary or circular). Values must be NET of costs: costs are charged once, where the outcome was
                 recorded; ``extra_cost_per_trade`` adds a stated further cost per trade, once.
* parametric     ``normal``, ``student_t``, ``lognormal`` (step return exp(N) - 1), ``poisson`` (counts),
                 ``compound_poisson`` (N ~ Poisson, sum of N normal jumps) and ``multivariate_normal`` (correlated
                 assets through a Cholesky factor). Each block of paths has its own spawned stream (``rng.path_blocks``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

import numpy as np

from backtest.quant import LABEL
from backtest.quant.resample import clusters_of, indices
from backtest.quant.rng import path_blocks


@dataclass
class Paths:
    steps: np.ndarray                         # (n_paths, horizon) P&L per step
    trades: np.ndarray | None = None          # (n_paths, horizon) trades per step, or None (parametric)
    kind: str = "parametric"
    unit: str = "step"
    meta: dict = field(default_factory=dict)
    label: str = LABEL

    @property
    def n_paths(self) -> int:
        return int(self.steps.shape[0])

    @property
    def horizon(self) -> int:
        return int(self.steps.shape[1]) if self.steps.ndim > 1 else 0

    def with_extra_cost(self, cost_per_trade: float) -> "Paths":
        """The same paths with ``cost_per_trade`` taken off once for every trade of every step."""
        if self.trades is None:
            raise ValueError("these paths carry no trade counts: an extra per-trade cost cannot be charged")
        return Paths(self.steps - float(cost_per_trade) * self.trades, self.trades, self.kind, self.unit,
                     {**self.meta, "extra_cost_per_trade": float(cost_per_trade)}, self.label)


def from_array(steps, trades=None, unit: str = "step", kind: str = "given") -> Paths:
    s = np.asarray(steps, dtype=float)
    if s.ndim != 2:
        raise ValueError("steps must be 2-D (paths x horizon)")
    return Paths(s, None if trades is None else np.asarray(trades, dtype=float), kind, unit)


def empirical(values: Sequence[float], sessions: Sequence | None = None, *, n_paths: int, horizon: int | None = None,
              seed: int, scheme: str = "stationary", block: float | None = None, hold: int = 1,
              extra_cost_per_trade: float = 0.0, values_are: str = "net") -> Paths:
    """Paths of ``horizon`` steps (default: as many steps as recorded) drawn from the recorded outcomes ``values``.
    ``values_are`` must be "net" (after costs): a gross series is refused, so a cost is never charged twice or zero
    times by accident. Non-finite values are dropped. Empty input raises ValueError("no recorded outcomes")."""
    if values_are != "net":
        raise ValueError("values must be net of costs (values_are='net'); costs are charged where outcomes are recorded")
    sums, counts, keys = clusters_of(values, sessions)
    if len(sums) == 0:
        raise ValueError("no recorded outcomes")
    h = int(horizon or len(sums))
    steps, trades = [], []
    for g, size in path_blocks(seed, n_paths):
        idx = indices(len(sums), size, g, scheme, block, length=h, hold=hold)
        steps.append(sums[idx])
        trades.append(counts[idx])
    p = Paths(np.vstack(steps), np.vstack(trades), "empirical", "session" if sessions is not None else "trade",
              {"scheme": scheme, "block": block, "recorded_units": len(sums), "recorded_trades": int(counts.sum()),
               "seed": seed, "n_paths": int(n_paths), "horizon": h})
    return p.with_extra_cost(extra_cost_per_trade) if extra_cost_per_trade else p


def _draw(seed: int, n_paths: int, fn) -> np.ndarray:
    return np.vstack([fn(g, size) for g, size in path_blocks(seed, n_paths)])


def _check(n_paths: int, horizon: int) -> None:
    if int(n_paths) < 1 or int(horizon) < 1:
        raise ValueError("n_paths and horizon must be >= 1")


def normal(mu: float, sigma: float, *, n_paths: int, horizon: int, seed: int) -> Paths:
    _check(n_paths, horizon)
    s = _draw(seed, n_paths, lambda g, k: g.normal(mu, sigma, size=(k, horizon)))
    return Paths(s, None, "normal", meta={"mu": mu, "sigma": sigma, "seed": seed})


def student_t(mu: float, scale: float, df: float, *, n_paths: int, horizon: int, seed: int) -> Paths:
    """mu + scale * T(df) per step (variance scale^2 df / (df - 2) for df > 2)."""
    _check(n_paths, horizon)
    if df <= 0:
        raise ValueError("df must be > 0")
    s = _draw(seed, n_paths, lambda g, k: mu + scale * g.standard_t(df, size=(k, horizon)))
    return Paths(s, None, "student_t", meta={"mu": mu, "scale": scale, "df": df, "seed": seed})


def lognormal(mu: float, sigma: float, *, n_paths: int, horizon: int, seed: int) -> Paths:
    """Step simple returns exp(N(mu, sigma^2)) - 1."""
    _check(n_paths, horizon)
    s = _draw(seed, n_paths, lambda g, k: np.expm1(g.normal(mu, sigma, size=(k, horizon))))
    return Paths(s, None, "lognormal", unit="return", meta={"mu": mu, "sigma": sigma, "seed": seed})


def poisson(lam: float, *, n_paths: int, horizon: int, seed: int) -> Paths:
    _check(n_paths, horizon)
    s = _draw(seed, n_paths, lambda g, k: g.poisson(lam, size=(k, horizon)).astype(float))
    return Paths(s, None, "poisson", unit="count", meta={"lam": lam, "seed": seed})


def compound_poisson(lam: float, jump_mean: float, jump_sd: float, *, n_paths: int, horizon: int, seed: int) -> Paths:
    """Per step: N ~ Poisson(lam), total = sum of N jumps ~ Normal(jump_mean, jump_sd^2), drawn exactly as
    Normal(N jump_mean, N jump_sd^2)."""
    _check(n_paths, horizon)

    def fn(g, k):
        n = g.poisson(lam, size=(k, horizon))
        return n * jump_mean + np.sqrt(n) * jump_sd * g.standard_normal((k, horizon))
    s = _draw(seed, n_paths, fn)
    return Paths(s, None, "compound_poisson", meta={"lam": lam, "jump_mean": jump_mean, "jump_sd": jump_sd, "seed": seed})


def multivariate_normal(mean: Sequence[float], cov, *, n_paths: int, horizon: int, seed: int) -> np.ndarray:
    """(n_paths, horizon, k) correlated normal steps; ``cov`` must be symmetric positive semi-definite."""
    _check(n_paths, horizon)
    m = np.asarray(mean, dtype=float)
    c = np.asarray(cov, dtype=float)
    if c.shape != (len(m), len(m)) or not np.allclose(c, c.T):
        raise ValueError("cov must be a symmetric k x k matrix")
    w, v = np.linalg.eigh(c)
    if w.min() < -1e-12 * max(1.0, abs(w).max()):
        raise ValueError("cov is not positive semi-definite")
    factor = v * np.sqrt(np.clip(w, 0.0, None))
    k = len(m)
    return np.concatenate([m + g.standard_normal((size, horizon, k)) @ factor.T for g, size in path_blocks(seed, n_paths)])


def portfolio(steps: np.ndarray, weights: Sequence[float]) -> Paths:
    """Collapse (n_paths, horizon, k) asset steps to one P&L path set with fixed ``weights``."""
    return Paths(np.asarray(steps) @ np.asarray(weights, dtype=float), None, "multivariate_normal")


def std_error_of_mean(x: np.ndarray) -> float:
    x = np.asarray(x, dtype=float)
    return float(x.std(ddof=1) / math.sqrt(len(x))) if len(x) > 1 else float("nan")
