"""The statistics of the channel study: one cell (a rule x plan x slice) as numbers, with a session-clustered bootstrap,
the deflated Sharpe over the registered trials, and the grade. RESEARCH, PURE (numpy in, dicts out).

A trial = one registered (rule, plan) pair (``channel_study``: 7 rules x 46 plans). The deflated Sharpe of a cell is judged
against ALL registered trials (``trials``), with the variance of the trials' per-session Sharpe ratios (``sharpe_variance``);
a conditional slice (a day type, a DTE bucket, ...) is an extra look and is counted on top (``extra_looks``).

Minimum sample: a cell with fewer than ``MIN_TRADES`` trades or ``MIN_SESSIONS`` sessions gets NO verdict
(``INSUFFICIENT``), whatever its mean. The grade never says PROVEN: a comparison on recorded history is a development
reading (backtest.research.grading.PROVEN needs a forward record).
"""
from __future__ import annotations

import math

import numpy as np

MIN_TRADES, MIN_SESSIONS = 100, 50          # UNCALIBRATED convention
BOOT_REPS, BOOT_SEED = 2000, 20261119
DSR_MIN = 0.95                              # config/validation.yaml backtest_gate.dsr_min (settings registry ops.backtest_dsr_min)
INSUFFICIENT, NO_EDGE, SMALL_EDGE = "INSUFFICIENT (no verdict)", "NO EDGE", "SMALL EDGE (development reading)"


def _session_sums(values: np.ndarray, sessions: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(session ids, per-session sums, per-session counts) of ``values``."""
    ids, inv = np.unique(sessions, return_inverse=True)
    sums = np.bincount(inv, weights=values, minlength=len(ids))
    counts = np.bincount(inv, minlength=len(ids)).astype(float)
    return ids, sums, counts


def bootstrap_mean(values: np.ndarray, sessions: np.ndarray, reps: int = BOOT_REPS, seed: int = BOOT_SEED) -> dict:
    """The session-clustered bootstrap of the mean per trade: whole sessions are resampled with replacement (a session's
    trades stay together), 95 % percentile interval and the share of resamples at or below zero."""
    if not len(values):
        return {"lo": None, "hi": None, "p_le_zero": None}
    _ids, sums, counts = _session_sums(values, sessions)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(sums), size=(reps, len(sums)))
    means = sums[idx].sum(axis=1) / counts[idx].sum(axis=1)
    lo, hi = np.quantile(means, [0.025, 0.975])
    return {"lo": round(float(lo), 4), "hi": round(float(hi), 4), "p_le_zero": round(float((means <= 0).mean()), 4)}


def max_drawdown(net: np.ndarray, order: np.ndarray) -> float:
    """The largest peak-to-trough fall of the cumulative net of one lot per signal, in entry order (rupees)."""
    if not len(net):
        return 0.0
    cum = np.cumsum(net[np.argsort(order, kind="stable")])
    peak = np.maximum.accumulate(np.concatenate([[0.0], cum]))[1:]
    return round(float((peak - cum).max()), 2)


def moments(r: np.ndarray, sessions: np.ndarray) -> dict | None:
    """The deflated-Sharpe inputs on per-session summed R (sessions with a trade only), as backtest.core.stats.session_pnl_moments."""
    from strategy_lab.stats import return_moments
    _ids, sums, _c = _session_sums(r, sessions)
    got = return_moments([float(x) for x in sums])
    return None if got is None else {"sr_session": got["sharpe"], "sr_n": got["n"], "sr_skew": got["skew"], "sr_kurtosis": got["kurtosis"]}


def cell(r, net, ret_pct, sessions, order, boot: bool = True) -> dict:
    """One cell: trades, sessions, win share (net > 0), mean and median R, mean net rupees per lot, total, max drawdown,
    mean return on the premium (percent), the clustered bootstrap of the mean R, and the sufficiency flag."""
    r, net, sessions = (np.asarray(x, dtype=float) for x in (r, net, sessions))
    keep = np.isfinite(r) & np.isfinite(net)
    r, net, sessions = r[keep], net[keep], sessions[keep]
    order = np.asarray(order)[keep]
    ret = np.asarray(ret_pct, dtype=float)[keep]
    n, ns = len(r), len(np.unique(sessions))
    out = {"trades": n, "sessions": ns, "sufficient": n >= MIN_TRADES and ns >= MIN_SESSIONS}
    if not n:
        return out
    out.update({"win": round(float((net > 0).mean()), 4), "mean_r": round(float(r.mean()), 4), "median_r": round(float(np.median(r)), 4),
                "mean_net": round(float(net.mean()), 2), "total_net": round(float(net.sum()), 2),
                "max_dd": max_drawdown(net, order), "mean_ret_pct": round(float(ret[np.isfinite(ret)].mean()), 3) if np.isfinite(ret).any() else None})
    if boot and n >= 10:
        out["boot_r"] = bootstrap_mean(r, sessions)
    mo = moments(r, sessions)
    out["sr_session"] = None if mo is None else round(mo["sr_session"], 5)
    out["_moments"] = mo
    return out


def sharpe_variance(cells: list[dict]) -> float:
    from backtest.research.grading import sharpe_variance as sv
    return sv([c["sr_session"] for c in cells if c.get("sr_session") is not None])


def dsr(c: dict, trials: int, variance: float, extra_looks: int = 0) -> dict:
    """The Deflated Sharpe of a cell against ``trials`` (+ ``extra_looks``) registered trials."""
    from backtest.core.certify import dsr_block
    mo = c.get("_moments")
    if not mo:
        return {"state": "UNAVAILABLE", "grade": "no proven edge"}
    return dsr_block(mo, trials + extra_looks, variance if variance and variance > 0 else None, DSR_MIN)


def grade(dev: dict, oos: dict, dsr_dev: dict) -> str:
    """INSUFFICIENT when either window is below the minimum; SMALL EDGE (development reading) only when BOTH windows are
    positive on the mean R, the development interval excludes zero and the development DSR passes; otherwise NO EDGE."""
    if not dev.get("sufficient") or not oos.get("sufficient"):
        return INSUFFICIENT
    lo = (dev.get("boot_r") or {}).get("lo")
    if dev["mean_r"] > 0 and oos["mean_r"] > 0 and lo is not None and lo > 0 and dsr_dev.get("grade") == "passes the deflated Sharpe test":
        return SMALL_EDGE
    return NO_EDGE


def strip(c: dict) -> dict:
    return {k: v for k, v in c.items() if not k.startswith("_")}


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float | None, float | None]:
    from backtest.research.channel_audit import wilson as w
    return w(k, n, z)


def paired_diff(a: np.ndarray, b: np.ndarray, sessions: np.ndarray, reps: int = BOOT_REPS, seed: int = BOOT_SEED) -> dict:
    """The session-clustered bootstrap of mean(a - b): the same trades under two plans (or a rule against a control)."""
    return bootstrap_mean(np.asarray(a, dtype=float) - np.asarray(b, dtype=float), sessions, reps, seed)
