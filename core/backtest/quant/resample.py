"""The ONE bootstrap of MarketMind research (audit 16 Nov 2026, F4: five copies merged here). SIMULATED.

Index draws (``reps`` x ``length`` positions into a series of ``n``):
* ``iid``        positions uniform with replacement;
* ``stationary`` Politis and Romano (1994), "The Stationary Bootstrap", JASA 89(428):1303-1313: a block starts at a
                 uniform position, its length is Geometric(p) with mean 1/p, wrapping round the end;
* ``circular``   fixed-length blocks from uniform starts, wrapping round the end (Politis and Romano 1992).
Block length: ``default_block`` = max(hold, round(n^(1/3)), 1) (the research library's rule since T-3444) and
``auto_block`` = Politis and White (2004), Econometric Reviews 23(1):53-70, with the correction of Patton, Politis and
White (2009), Econometric Reviews 28(4):372-375 (flat-top lag window, the two-standard-error lag cut).

Clustered means (``cluster_means``): whole clusters (sessions) are drawn, so trades of one day stay together; the
replicate is the pooled mean sum(values) / count. Every bootstrap in core/backtest and strategy_lab calls this.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from backtest.quant.rng import generator

SCHEMES = ("iid", "stationary", "circular")


def default_block(n: int, hold: int = 1) -> float:
    return float(max(int(hold), round(n ** (1 / 3)), 1))


def _flat_top(t: np.ndarray) -> np.ndarray:
    a = np.abs(t)
    return np.where(a <= 0.5, 1.0, np.where(a <= 1.0, 2.0 * (1.0 - a), 0.0))


def auto_block(series: Sequence[float]) -> dict:
    """Politis-White automatic block lengths {"stationary", "circular", "lag_m"} of a series (None below 8 values or no
    spread). Values are clipped to [1, min(3 sqrt(n), n / 3)]."""
    x = np.asarray([float(v) for v in series if v is not None and math.isfinite(float(v))], dtype=float)
    n = len(x)
    if n < 8 or float(x.std()) == 0.0:
        return {"stationary": None, "circular": None, "lag_m": None}
    e = x - x.mean()
    kn = max(5, int(math.ceil(math.sqrt(math.log10(n)))))
    mmax = min(n - 1, int(math.ceil(math.sqrt(n))) + kn)
    bmax = max(1.0, min(3.0 * math.sqrt(n), n / 3.0))
    gamma = np.array([float(e[: n - k] @ e[k:]) / n for k in range(mmax + 1)])
    rho = gamma / gamma[0]
    crit = 2.0 * math.sqrt(math.log10(n) / n)
    m_hat = None
    for m in range(1, mmax - kn + 2):
        if np.all(np.abs(rho[m: m + kn]) < crit):
            m_hat = m - 1
            break
    if m_hat is None:
        m_hat = mmax
    big_m = int(min(max(2 * m_hat, 1), mmax))
    k = np.arange(-big_m, big_m + 1)
    lam = _flat_top(k / big_m)
    r = gamma[np.abs(k)]
    g = float((lam * np.abs(k) * r).sum())
    s0 = float((lam * r).sum())
    if g == 0.0 or s0 == 0.0:
        return {"stationary": 1.0, "circular": 1.0, "lag_m": big_m}
    d_sb, d_cb = 2.0 * s0 ** 2, (4.0 / 3.0) * s0 ** 2
    b_sb = (2.0 * g ** 2 / d_sb) ** (1 / 3) * n ** (1 / 3)
    b_cb = (2.0 * g ** 2 / d_cb) ** (1 / 3) * n ** (1 / 3)
    return {"stationary": float(min(max(b_sb, 1.0), bmax)), "circular": float(min(max(b_cb, 1.0), bmax)), "lag_m": big_m}


def iid_indices(n: int, reps: int, seed, length: int | None = None) -> np.ndarray:
    return generator(seed).integers(0, n, size=(int(reps), int(length or n)))


def stationary_indices(n: int, reps: int, mean_block: float, seed, length: int | None = None) -> np.ndarray:
    """``reps`` x ``length`` stationary-bootstrap positions (vectorised over replicates). With length n and an int seed
    the draws equal the research library's former ``inference.stationary_index_matrix`` (parity kept)."""
    rng = generator(seed)
    length = int(length or n)
    p = 1.0 / max(float(mean_block), 1.0)
    start = rng.integers(0, n, size=(int(reps), length))
    new = rng.random((int(reps), length)) < p
    new[:, 0] = True
    idx = np.empty((int(reps), length), dtype=np.int64)
    cur = start[:, 0].copy()
    idx[:, 0] = cur
    for i in range(1, length):
        cur = np.where(new[:, i], start[:, i], (cur + 1) % n)
        idx[:, i] = cur
    return idx


def circular_indices(n: int, reps: int, block: float, seed, length: int | None = None) -> np.ndarray:
    rng = generator(seed)
    length = int(length or n)
    b = max(1, int(round(float(block))))
    nb = -(-length // b)
    starts = rng.integers(0, n, size=(int(reps), nb))
    idx = (starts[:, :, None] + np.arange(b)[None, None, :]) % n
    return idx.reshape(int(reps), nb * b)[:, :length]


def indices(n: int, reps: int, seed, scheme: str = "iid", block: float | None = None, length: int | None = None,
            hold: int = 1) -> np.ndarray:
    """The one dispatcher: ``scheme`` in SCHEMES; ``block`` None = ``default_block(n, hold)``."""
    if n < 1:
        raise ValueError("nothing to resample")
    if scheme == "iid":
        return iid_indices(n, reps, seed, length)
    b = default_block(n, hold) if block is None else float(block)
    if scheme == "stationary":
        return stationary_indices(n, reps, b, seed, length)
    if scheme == "circular":
        return circular_indices(n, reps, b, seed, length)
    raise ValueError(f"unknown scheme {scheme!r}; one of {SCHEMES}")


def clusters_of(values: Sequence[float], clusters: Sequence | None = None) -> tuple[np.ndarray, np.ndarray, list]:
    """(sums, counts, keys) per cluster in sorted key order, finite values only; no ``clusters`` = one per value."""
    if clusters is None:
        vals = [float(v) for v in values if v is not None and math.isfinite(float(v))]
        return np.asarray(vals, dtype=float), np.ones(len(vals)), list(range(len(vals)))
    sums: dict = {}
    counts: dict = {}
    for c, v in zip(clusters, values):
        if v is None or not math.isfinite(float(v)):
            continue
        k = str(c)
        sums[k] = sums.get(k, 0.0) + float(v)
        counts[k] = counts.get(k, 0) + 1
    keys = sorted(sums)
    return (np.asarray([sums[k] for k in keys], dtype=float), np.asarray([counts[k] for k in keys], dtype=float), keys)


def cluster_means(values: Sequence[float], clusters: Sequence | None = None, *, reps: int, seed, scheme: str = "iid",
                  block: float | None = None, hold: int = 1) -> tuple[np.ndarray, str]:
    """(pooled-mean replicates, unit). Whole clusters are drawn when ``clusters`` has >= 2 distinct keys (unit
    "session"), else single values (unit "trade"). Empty input gives an empty array."""
    use = clusters is not None and len({str(c) for c in clusters}) >= 2
    sums, counts, _ = clusters_of(values, clusters if use else None)
    if len(sums) == 0:
        return np.empty(0), "session" if use else "trade"
    idx = indices(len(sums), reps, seed, scheme, block, hold=hold)
    return sums[idx].sum(axis=1) / counts[idx].sum(axis=1), "session" if use else "trade"


def mean_interval(series: Sequence[float], reps: int, seed, mean_block: float | None = None, hold: int = 1,
                  level: float = 0.95) -> dict:
    """A daily series' mean with its stationary-bootstrap interval, bootstrap t (mean / bootstrap sd) and the one-sided
    p of mean <= 0 ((1 + #centred replicates >= observed) / (1 + reps)). Below 3 values every figure is None."""
    x = np.asarray([float(v) for v in series], dtype=float)
    n = len(x)
    if n < 3:
        return {"n": n, "reps": reps, "seed": seed, "lo": None, "hi": None, "t": None, "p": None, "mean_block": None}
    block = default_block(n, hold) if mean_block is None else float(mean_block)
    means = x[stationary_indices(n, reps, block, seed)].mean(axis=1)
    mu = float(x.mean())
    sd = float(means.std(ddof=1))
    lo, hi = np.quantile(means, [(1 - level) / 2, (1 + level) / 2])
    p = (1 + int(((means - mu) >= mu).sum())) / (1 + reps)
    return {"n": n, "reps": reps, "seed": seed, "mean_block": block, "lo": float(lo), "hi": float(hi),
            "t": (mu / sd if sd > 0 else None), "p": p}
