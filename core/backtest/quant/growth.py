"""Money-management maths folded from the v2 quant study (T-4116, 20 Nov 2026): the growth-optimal fraction of equity
risked per 1 R, how badly a short record estimates it, and what a sizing policy does to the drawdown and the risk of
ruin. SIMULATED research output only: information, never a gate, a size or an approval (D-006). The live sizing
rules and the report sizing block are ``backtest.core.sizing`` (fixed fraction, a quarter of the win/loss Kelly figure
and 0 without a proven edge, martingale refused); this module is the tested maths a longer record will use to replace
that win/loss approximation, and the study that shows why the refusal stands.

* ``optimal_fraction``   f* = argmax mean(log(1 + f R)) over f in [0, 1/|worst R|): the continuous growth-optimal
                         fraction (Kelly, "A new interpretation of information rate", Bell System Technical Journal
                         35(4), 1956, https://doi.org/10.1002/j.1538-7305.1956.tb03809.x, retrieved 2026-11-21). 0
                         when the mean R is not positive: no edge, no bet.
* ``fraction_spread``    f* over resamples of whole SESSIONS (trades of one day share the market move), the percentiles
                         and the share of resamples with f* = 0. A month of trades gives a spread from 0 to several
                         times the typical value: full Kelly from a short record is unusable.
* ``fraction_ceiling``   a CEILING, not a target: ``share`` (a quarter, the bound ``sizing.family_sizing`` enforces on
                         its cap) of the ``quantile`` percentile of that spread; 0 while the record's mean R is not
                         positive. ``share`` and ``quantile`` are UNCALIBRATED (the study chose a quarter and the 25th
                         percentile; neither is a primary-source rule).
* ``simulate_sizing``    bootstrap of a record under ``fixed`` risk per trade or ``doubling_after_loss`` (the REFUSED
                         policy, simulated only to put a number on its ruin: ``sizing.refuse_martingale`` still stops
                         any config that asks for it).
* ``simulate_drawdown_halt``  fixed-fraction risk with a drawdown stop: sit out ``pause_trades`` trades once equity
                         is ``halt_drawdown`` below its high-water mark (both UNCALIBRATED inputs), then resume; reports
                         the drawdown against the TRUE peak, the halts per path and the share of trades skipped.

Function names avoid the ``statistics`` and ``risk`` family patterns of docs/architecture/owners.yaml on purpose: the
win/loss Kelly figure stays owned by ``backtest.core.sizing``.
"""
from __future__ import annotations

import numpy as np

from backtest.quant import LABEL
from backtest.quant.resample import indices
from backtest.quant.rng import generator

POLICIES = ("fixed", "doubling_after_loss")
MIN_TRADES = 5


def log_growth(r, f: float) -> float:
    """Mean log growth per trade at risk fraction ``f`` of equity per 1 R."""
    x = np.asarray(r, dtype=float)
    return float(np.log1p(f * x).mean())


def optimal_fraction(r) -> float:
    """The continuous growth-optimal fraction of equity risked per 1 R (see the module note). 0 below ``MIN_TRADES``
    finite values, when the mean R is not positive, or when no trade loses (a bet with no loss has no finite optimum)."""
    x = np.asarray(r, dtype=float)
    x = x[np.isfinite(x)]
    if len(x) < MIN_TRADES or x.mean() <= 0 or x.min() >= 0:
        return 0.0
    lo, hi = 0.0, min(0.999 / -float(x.min()), 1.0)
    phi = (1 + 5 ** 0.5) / 2
    for _ in range(60):   # golden-section search: the mean log growth is concave in f
        a, b = hi - (hi - lo) / phi, lo + (hi - lo) / phi
        if log_growth(x, a) < log_growth(x, b):
            lo = a
        else:
            hi = b
    return float((lo + hi) / 2)


def _by_session(r, sessions) -> list[np.ndarray]:
    x = np.asarray(r, dtype=float)
    keys = [str(s) for s in sessions]
    if len(keys) != len(x):
        raise ValueError("r and sessions must have the same length")
    groups: dict[str, list[float]] = {}
    for k, v in zip(keys, x):
        if np.isfinite(v):
            groups.setdefault(k, []).append(float(v))
    return [np.asarray(groups[k]) for k in sorted(groups)]


def _resampled(groups: list[np.ndarray], reps: int, seed: int) -> np.ndarray:
    idx = indices(len(groups), reps, seed, "iid")
    return np.array([optimal_fraction(np.concatenate([groups[i] for i in row])) for row in idx])


def fraction_spread(r, sessions, *, reps: int, seed: int) -> dict:
    """f* on ``reps`` resamples of whole sessions. ``{"point", "p05", "p25", "p50", "p95", "share_zero", "sessions"}``;
    needs at least 2 sessions (below that the spread is None)."""
    groups = _by_session(r, sessions)
    flat = np.concatenate(groups) if groups else np.empty(0)
    out = {"point": optimal_fraction(flat), "sessions": len(groups), "trades": int(flat.size), "reps": int(reps),
           "seed": int(seed), "unit": "session", "label": LABEL}
    if len(groups) < 2:
        return {**out, "p05": None, "p25": None, "p50": None, "p95": None, "share_zero": None}
    est = _resampled(groups, reps, seed)
    q = np.quantile(est, [0.05, 0.25, 0.5, 0.95])
    return {**out, "p05": float(q[0]), "p25": float(q[1]), "p50": float(q[2]), "p95": float(q[3]),
            "share_zero": float((est == 0).mean())}


def fraction_ceiling(r, sessions, *, reps: int, seed: int, share: float = 0.25, quantile: float = 0.25) -> dict:
    """``share`` of the ``quantile`` percentile of the session-resampled f*, 0 while the record's mean R is not
    positive. A ceiling for a hard cap, never a target (the module note)."""
    if not 0 < share <= 0.25:
        raise ValueError("share must be above 0 and at most a quarter (the bound of backtest.core.sizing)")
    if not 0 <= quantile <= 1:
        raise ValueError("quantile must be between 0 and 1")
    groups = _by_session(r, sessions)
    flat = np.concatenate(groups) if groups else np.empty(0)
    spread = fraction_spread(r, sessions, reps=reps, seed=seed)
    base = {"share": share, "quantile": quantile, "status": "UNCALIBRATED", "information_only": True,
            "spread": spread, "label": LABEL}
    if len(groups) < 2 or flat.mean() <= 0:
        return {**base, "fraction": 0.0, "reason": "the record's mean R is not positive, or it is too short: no ceiling"}
    return {**base, "fraction": float(share * np.quantile(_resampled(groups, reps, seed), quantile))}


def simulate_sizing(r, policy: str, *, base_fraction: float, n_trades: int, n_paths: int, seed: int,
                    ruin_level: float = 0.10) -> dict:
    """``n_paths`` paths of ``n_trades`` trades drawn with replacement from the record ``r`` (R multiples), equity 1.
    ``fixed`` risks ``base_fraction`` of the running equity per 1 R. ``doubling_after_loss`` doubles the stake after
    every losing trade and resets after a win, never above the whole account: the refused policy, here only to
    measure it. Returns the share of paths ending below the start, with a drawdown above 50 %, ending below
    ``ruin_level`` of the start, the median end equity and the 50 / 95 / 99 percentiles of the maximum drawdown."""
    if policy not in POLICIES:
        raise ValueError(f"unknown policy {policy!r}; one of {POLICIES}")
    pool = np.asarray(r, dtype=float)
    pool = pool[np.isfinite(pool)]
    if len(pool) == 0 or not 0 < base_fraction <= 1 or n_trades < 1 or n_paths < 1:
        raise ValueError("need a non-empty record, 0 < base_fraction <= 1, n_trades >= 1 and n_paths >= 1")
    draws = generator(seed).choice(pool, size=(int(n_paths), int(n_trades)))
    wealth = np.ones(int(n_paths))
    peak = np.ones(int(n_paths))
    worst = np.zeros(int(n_paths))
    stake = np.full(int(n_paths), float(base_fraction))
    for i in range(int(n_trades)):
        bet = np.minimum(stake, 1.0)
        wealth = np.maximum(wealth * (1.0 + bet * draws[:, i]), 0.0)
        peak = np.maximum(peak, wealth)
        worst = np.maximum(worst, 1.0 - wealth / peak)
        if policy == "doubling_after_loss":
            stake = np.where(draws[:, i] < 0, stake * 2.0, float(base_fraction))
    return {"policy": policy, "refused_policy": policy == "doubling_after_loss",
            **_figures(wealth, worst, base_fraction, n_trades, seed, ruin_level)}


def _figures(wealth: np.ndarray, worst: np.ndarray, base_fraction: float, n_trades: int, seed: int,
             ruin_level: float) -> dict:
    dd = np.quantile(worst, [0.5, 0.95, 0.99])
    return {"base_fraction": float(base_fraction), "trades": int(n_trades), "paths": int(wealth.size), "seed": int(seed),
            "p_end_below_start": float((wealth < 1.0).mean()), "p_drawdown_over_half": float((worst > 0.5).mean()),
            "p_below_ruin_level": float((wealth < ruin_level).mean()), "ruin_level": float(ruin_level),
            "median_end_equity": float(np.median(wealth)),
            "max_drawdown_p50": float(dd[0]), "max_drawdown_p95": float(dd[1]), "max_drawdown_p99": float(dd[2]),
            "label": LABEL}


def simulate_drawdown_halt(r, *, base_fraction: float, halt_drawdown: float, pause_trades: int, n_trades: int,
                           n_paths: int, seed: int, ruin_level: float = 0.10) -> dict:
    """A drawdown stop on top of fixed-fraction risk: once equity is ``halt_drawdown`` (a fraction, e.g. 0.1) below its
    high-water mark the account stops taking trades for ``pause_trades`` trades of the record (the trades still happen
    in the market; this account just sits out), then resumes at ``base_fraction`` with the high-water mark reset to the
    equity it resumes at. ``halt_drawdown`` and ``pause_trades`` are UNCALIBRATED inputs with no default. The drawdown
    reported is against the true peak, so a halt that merely resets the baseline cannot hide a loss. Also returns the
    average number of halts per path and the share of trades skipped: the price of the stop."""
    pool = np.asarray(r, dtype=float)
    pool = pool[np.isfinite(pool)]
    if len(pool) == 0 or not 0 < base_fraction <= 1 or n_trades < 1 or n_paths < 1:
        raise ValueError("need a non-empty record, 0 < base_fraction <= 1, n_trades >= 1 and n_paths >= 1")
    if not 0 < halt_drawdown < 1 or pause_trades < 1:
        raise ValueError("need 0 < halt_drawdown < 1 and pause_trades >= 1")
    draws = generator(seed).choice(pool, size=(int(n_paths), int(n_trades)))
    wealth = np.ones(int(n_paths))
    ref = np.ones(int(n_paths))          # the high-water mark the stop watches (reset on resuming)
    true_peak = np.ones(int(n_paths))
    worst = np.zeros(int(n_paths))
    pause = np.zeros(int(n_paths), dtype=int)
    halts = np.zeros(int(n_paths))
    skipped = 0
    for i in range(int(n_trades)):
        active = pause == 0
        skipped += int((~active).sum())
        wealth = np.where(active, np.maximum(wealth * (1.0 + base_fraction * draws[:, i]), 0.0), wealth)
        ref = np.maximum(ref, wealth)
        true_peak = np.maximum(true_peak, wealth)
        worst = np.maximum(worst, 1.0 - wealth / true_peak)
        trip = active & (wealth <= ref * (1.0 - halt_drawdown))
        halts += trip
        resuming = (~active) & (pause == 1)
        ref = np.where(resuming, wealth, ref)
        pause = np.where(trip, int(pause_trades), np.maximum(pause - 1, 0))
    out = _figures(wealth, worst, base_fraction, n_trades, seed, ruin_level)
    return {"policy": "fixed_with_drawdown_halt", "refused_policy": False, "halt_drawdown": float(halt_drawdown),
            "halt_status": "UNCALIBRATED", "pause_trades": int(pause_trades), "halts_per_path": float(halts.mean()),
            "share_of_trades_skipped": skipped / (int(n_paths) * int(n_trades)), **out}
