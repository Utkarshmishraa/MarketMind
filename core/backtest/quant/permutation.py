"""Block-aware permutation tests against a naive benchmark (audit 16 Nov 2026, section 4.5). SIMULATED, a label only.

p = (1 + #{T_b >= T_obs}) / (1 + B), never 0. Nothing is permuted inside a session: outcomes are first summed per
session, and sessions move in contiguous blocks (``block`` sessions, default the one bootstrap's ``default_block``), so
serial dependence between neighbouring days is kept under the null.

* ``sign_flip_test``  H0: the strategy's excess over the benchmark has mean 0. Excess = value - benchmark per trade
                      (benchmark: a base rate / break-even figure in the value's unit, or one value per trade, e.g. the
                      matched control's mean). Each block of sessions gets one random sign.
* ``label_test``      H0: signal and control sessions are exchangeable. Session labels are shuffled in blocks.
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from backtest.quant import LABEL
from backtest.quant.resample import clusters_of, default_block
from backtest.quant.rng import generator


def _blocks(n: int, block: int) -> np.ndarray:
    return np.arange(n) // max(1, int(block))


def _p(null: np.ndarray, obs: float) -> float:
    return (1 + int((null >= obs - 1e-12).sum())) / (1 + len(null))


def sign_flip_test(values: Sequence[float], sessions: Sequence | None = None, benchmark=0.0, *, reps: int = 5000,
                   seed: int, block: int | None = None, hold: int = 1) -> dict:
    """One-sided test that the mean excess per trade is above 0. ``benchmark``: a number or one number per value."""
    v = np.asarray([float(x) if x is not None else math.nan for x in values], dtype=float)
    b = np.broadcast_to(np.asarray(benchmark, dtype=float), v.shape)
    excess = v - b
    sums, counts, _ = clusters_of(list(excess), sessions)
    n = len(sums)
    if n < 2:
        return {"label": LABEL, "state": "NOT ENOUGH DATA", "sessions": n, "p": None}
    blk = int(round(default_block(n, hold) if block is None else block))
    groups = _blocks(n, blk)
    k = int(groups.max()) + 1
    total = float(counts.sum())
    obs = float(sums.sum() / total)
    g = generator(seed)
    signs = g.choice(np.array([-1.0, 1.0]), size=(int(reps), k))
    null = (signs[:, groups] * sums).sum(axis=1) / total
    return {"label": LABEL, "state": "OK", "test": "block sign flip", "sessions": n, "block": blk, "blocks": k,
            "observed_mean_excess": round(obs, 6), "p": round(_p(null, obs), 6), "reps": int(reps), "seed": seed,
            "null_q95": round(float(np.quantile(null, 0.95)), 6)}


def label_test(signal: Sequence[float], signal_sessions: Sequence, control: Sequence[float], control_sessions: Sequence,
               *, reps: int = 5000, seed: int, block: int | None = None) -> dict:
    """One-sided test that the signal's mean per trade beats the control's. Sessions of both sides are merged in date
    order; labels are permuted in blocks of consecutive sessions."""
    s_sum, s_cnt, s_keys = clusters_of(signal, signal_sessions)
    c_sum, c_cnt, c_keys = clusters_of(control, control_sessions)
    if len(s_sum) < 2 or len(c_sum) < 2:
        return {"label": LABEL, "state": "NOT ENOUGH DATA", "p": None}
    rows = sorted([(k, 1, s, c) for k, s, c in zip(s_keys, s_sum, s_cnt)] + [(k, 0, s, c) for k, s, c in zip(c_keys, c_sum, c_cnt)])
    lab = np.array([r[1] for r in rows], dtype=bool)
    sums = np.array([r[2] for r in rows])
    cnts = np.array([r[3] for r in rows])
    n = len(rows)
    blk = int(round(default_block(n) if block is None else block))
    groups = _blocks(n, blk)
    k = int(groups.max()) + 1

    def stat(mask):
        a, b = cnts[mask].sum(), cnts[~mask].sum()
        return sums[mask].sum() / a - sums[~mask].sum() / b if a and b else 0.0
    obs = float(stat(lab))
    g = generator(seed)
    null = np.empty(int(reps))
    for i in range(int(reps)):
        perm = g.permutation(k)
        null[i] = stat(_move(lab, groups, perm))
    return {"label": LABEL, "state": "OK", "test": "block label shuffle", "sessions": n, "block": blk,
            "observed_difference": round(obs, 6), "p": round(_p(null, obs), 6), "reps": int(reps), "seed": seed}


def _move(lab: np.ndarray, groups: np.ndarray, perm: np.ndarray) -> np.ndarray:
    """Labels re-dealt block by block: block i takes the labels of block perm[i] (cut or padded to its length)."""
    out = np.empty_like(lab)
    for i in range(int(groups.max()) + 1):
        dst = np.nonzero(groups == i)[0]
        src = lab[groups == perm[i]]
        out[dst] = np.resize(src, len(dst))
    return out
