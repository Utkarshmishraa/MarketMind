"""T-4333 (owner 21 Nov 2026: "also include R and R-squared, Kelly criterion, martingale and Monte Carlo"): the risk figures of one
strategy's trade record. RESEARCH / SIMULATED only: nothing here approves, sizes, gates or places anything (D-006), and the
live sizing rules stay ``backtest.core.sizing`` (fixed fraction, a quarter of the win/loss Kelly figure, martingale refused).

Input is one strategy's net results in TIME ORDER, in R (``backtest.core.sizing.trade_r``: net rupees over the rupees risked to the
stop at entry) or, where a record keeps no stop (a research-library line stored as a daily net %), in units of its own average
losing result (``unit`` says which, on every figure and on screen). Pure NumPy, no data root, no clock, every draw seeded.

* ``r_record``          n, mean R (the expectancy of one trade), win rate, average win and loss, gain/loss ratio (profit factor),
                        the worst peak-to-trough fall of the cumulative R and the longest losing run.
* ``line_fit``          R-squared of a straight line through a curve: of the cumulative R against the trade count ("R-squared of
                        cumulative R") and of the rupee equity curve against time ("equity linearity"). Both are said by name:
                        1.0 is a perfectly straight climb, near 0 is no trend, and it is NOT a measure of profit (a straight
                        line down also scores 1.0).
* ``win_payoff_fractions``  the win/loss Kelly fraction f* = p - (1 - p) / b of equity risked per 1 R (Kelly 1956, Bell System
                        Technical Journal 35(4), https://doi.org/10.1002/j.1538-7305.1956.tb03809.x), its half and its quarter,
                        and f* over resamples of the record (the estimation error): a noisy edge overbets, so the spread is
                        shown beside the point.
* ``monte_carlo``       >= 5,000 seeded paths of a stated number of trades drawn from the record: iid, and stationary-block (the
                        one bootstrap ``backtest.quant.resample``: runs of trades stay together), compounded at a fixed
                        fraction of equity per 1 R. Final return, maximum drawdown, the share of paths that lose and the share
                        that fall to ruin (equity at or below ``ruin_floor`` of the start at any time).
* ``sizing_table``      the Monte Carlo at full, half and quarter Kelly (and at the repo's own fixed risk): the drawdown at each.
* ``doubling_compare``  doubling-after-a-loss ("martingale") against fixed risk on the same record, through the one simulation
                        ``backtest.quant.growth.simulate_sizing``. SIMULATED ONLY to put a number on its ruin: it cannot create an
                        edge, on a record with no edge its ruin is the point, and it is never a sizing to use (the repo refuses it).
"""
from __future__ import annotations

import math
from typing import Sequence

import numpy as np

from backtest.quant import growth
from backtest.quant.resample import default_block, indices
from backtest.quant.rng import generator, keyed_seed

LABEL = "RESEARCH · SIMULATED · NOT CERTIFIED"
PATHS = 5000                # the owner's floor of Monte Carlo paths
SEED = 20261121
HORIZON_TRADES = 250        # the trades one path draws (a stated, shared horizon so strategies compare)
RUIN_FLOOR = 0.5            # ruin = equity at or below half the start at any time (UNCALIBRATED, said on screen)
KELLY_REPS = 2000
MIN_TRADES = 20             # fewer results than this: the figures are not shown (None)
UNIT_R = "R"
UNIT_LOSS = "average loss"


def _clean(values: Sequence[float]) -> np.ndarray:
    x = np.asarray([float(v) for v in values if v is not None and math.isfinite(float(v))], dtype=float)
    return x


def to_loss_units(values: Sequence[float]) -> tuple[np.ndarray, str]:
    """A record with no stop, in units of its own average losing result (so 1.0 = a typical loss). A record with no loss
    returns its values unchanged with unit ``percent`` (no scale exists); the caller treats it as having no figures."""
    x = _clean(values)
    losses = x[x < 0]
    if losses.size == 0:
        return x, "percent"
    return x / float(-losses.mean()), UNIT_LOSS


def r_record(r: Sequence[float]) -> dict:
    """The R figures of an ordered record."""
    x = _clean(r)
    n = int(x.size)
    out = {"n": n, "unit": UNIT_R, "mean_r": None, "win_rate": None, "avg_win_r": None, "avg_loss_r": None, "gain_loss_ratio": None,
           "max_drawdown_r": None, "longest_losing_run": None, "total_r": None}
    if n == 0:
        return out
    wins, losses = x[x > 0], x[x < 0]
    cum = np.cumsum(x)
    peak = np.maximum.accumulate(np.concatenate([[0.0], cum]))
    fall = peak[1:] - cum
    run = best = 0
    for v in x:
        run = run + 1 if v < 0 else 0
        best = max(best, run)
    gain, loss = float(wins.sum()), float(-losses.sum())
    return {**out, "mean_r": float(x.mean()), "win_rate": float((x > 0).mean()),
            "avg_win_r": float(wins.mean()) if wins.size else None, "avg_loss_r": float(losses.mean()) if losses.size else None,
            "gain_loss_ratio": (gain / loss) if loss > 0 else None, "max_drawdown_r": float(fall.max()) if fall.size else 0.0,
            "longest_losing_run": int(best), "total_r": float(cum[-1])}


def line_fit(y: Sequence[float]) -> float | None:
    """R-squared of an ordinary straight line of ``y`` against its index (1 = a perfectly straight curve); None below 3
    points or for a flat curve."""
    v = _clean(y)
    n = int(v.size)
    if n < 3:
        return None
    t = np.arange(n, dtype=float)
    tc, vc = t - t.mean(), v - v.mean()
    ss = float((vc ** 2).sum())
    if ss <= 0:
        return None
    slope = float((tc * vc).sum()) / float((tc ** 2).sum())
    resid = vc - slope * tc
    return float(1.0 - float((resid ** 2).sum()) / ss)


def curve_fits(r: Sequence[float], net_rupees: Sequence[float] | None = None) -> dict:
    """The two R-squared figures, each named: cumulative R against the trade count, and the rupee equity curve (cumulative
    net rupees of the record, one lot as traded) against time. ``net_rupees`` None: only the first is given."""
    x = _clean(r)
    out = {"r2_cumulative_r": line_fit(np.cumsum(x)) if x.size else None, "r2_equity": None,
           "r2_words": "R-squared of the cumulative R against the trade count (1.0 = a straight climb or fall); R-squared of the "
                       "rupee equity curve against time (equity linearity). Neither says whether it made money."}
    if net_rupees is not None:
        out["r2_equity"] = line_fit(np.cumsum(_clean(net_rupees)))
    return out


def win_payoff_fractions(r: Sequence[float], groups: Sequence | None = None, *, seed: int = SEED, reps: int = KELLY_REPS) -> dict:
    """Full, half and quarter win/loss Kelly fractions (of equity risked per 1 R), and f* over ``reps`` resamples of the
    record (whole groups, e.g. sessions, when ``groups`` is given). f* <= 0 means no bet. ``share_no_bet``: the share of
    resamples with f* <= 0; ``overbet_risk``: True when that share is above 5 % or the 5th percentile is not positive."""
    x = _clean(r)
    out = {"n": int(x.size), "win_rate": None, "payoff": None, "full": None, "half": None, "quarter": None, "p05": None, "p50": None,
           "p95": None, "share_no_bet": None, "overbet_risk": None, "reps": int(reps), "seed": int(seed),
           "basis": "p - (1 - p) / b with b = average win / average loss, per 1 R risked; a ceiling of what a noisy record supports, "
                    "information only"}
    if x.size < MIN_TRADES:
        return out

    def f_star(v: np.ndarray) -> float:
        w, l = v[v > 0], -v[v < 0]
        if w.size == 0 or l.size == 0:
            return 0.0 if w.size == 0 else 1.0
        p, b = w.size / v.size, float(w.mean() / l.mean())
        return float(p - (1 - p) / b)

    point = f_star(x)
    w, l = x[x > 0], -x[x < 0]
    out.update(win_rate=float((x > 0).mean()), payoff=(float(w.mean() / l.mean()) if w.size and l.size else None),
               full=max(point, 0.0), half=max(point, 0.0) / 2, quarter=max(point, 0.0) / 4, raw_full=point)
    if groups is not None and len(set(map(str, groups))) >= 2:
        by: dict[str, list[float]] = {}
        for k, v in zip(groups, r):
            if v is not None and math.isfinite(float(v)):
                by.setdefault(str(k), []).append(float(v))
        keys = sorted(by)
        pools = [np.asarray(by[k]) for k in keys]
        idx = indices(len(pools), reps, seed, "iid")
        est = np.array([f_star(np.concatenate([pools[i] for i in row])) for row in idx])
        out["resample_unit"] = "session"
    else:
        idx = indices(len(x), reps, seed, "iid")
        wins = np.where(x[idx] > 0, x[idx], 0.0)
        loss = np.where(x[idx] < 0, -x[idx], 0.0)
        nw, nl = (x[idx] > 0).sum(axis=1), (x[idx] < 0).sum(axis=1)
        p = nw / x.size
        with np.errstate(divide="ignore", invalid="ignore"):
            b = (wins.sum(axis=1) / np.maximum(nw, 1)) / (loss.sum(axis=1) / np.maximum(nl, 1))
            est = np.where((nw == 0) | (nl == 0), np.where(nw == 0, 0.0, 1.0), p - (1 - p) / b)
        out["resample_unit"] = "trade"
    q = np.quantile(est, [0.05, 0.5, 0.95])
    share = float((est <= 0).mean())
    return {**out, "p05": float(q[0]), "p50": float(q[1]), "p95": float(q[2]), "share_no_bet": share,
            "overbet_risk": bool(share > 0.05 or q[0] <= 0)}


def _paths(x: np.ndarray, fraction: float, n_trades: int, n_paths: int, seed: int, scheme: str, block: float | None) -> np.ndarray:
    """Equity paths (n_paths x (n_trades + 1)), start 1.0, compounded at ``fraction`` of equity per 1 R."""
    idx = indices(len(x), n_paths, seed, scheme, block, length=n_trades)
    step = np.maximum(1.0 + fraction * x[idx], 0.0)
    wealth = np.cumprod(step, axis=1)
    return np.concatenate([np.ones((n_paths, 1)), wealth], axis=1)


def monte_carlo(r: Sequence[float], *, risk_fraction: float, n_trades: int = HORIZON_TRADES, n_paths: int = PATHS, seed: int = SEED,
                scheme: str = "iid", block: float | None = None, ruin_floor: float = RUIN_FLOOR, hold: int = 1) -> dict:
    """The Monte Carlo of one record at one risk fraction. ``scheme`` iid or stationary (block). Returns the final return, the
    maximum drawdown (a fraction of the running peak), P(loss) and P(ruin), each with its percentiles."""
    x = _clean(r)
    base = {"scheme": scheme, "paths": int(n_paths), "trades": int(n_trades), "seed": int(seed), "risk_fraction": float(risk_fraction),
            "ruin_floor": float(ruin_floor), "label": LABEL}
    if x.size < MIN_TRADES or n_paths < PATHS and n_paths < 1:
        return {**base, "state": "TOO_FEW_TRADES"}
    if scheme == "stationary" and block is None:
        block = default_block(int(x.size), hold)
    w = _paths(x, float(risk_fraction), int(n_trades), int(n_paths), int(seed), scheme, block)
    final = w[:, -1] - 1.0
    peak = np.maximum.accumulate(w, axis=1)
    dd = (1.0 - w / peak).max(axis=1)
    low = w.min(axis=1)
    fq = np.quantile(final, [0.05, 0.5, 0.95])
    dq = np.quantile(dd, [0.5, 0.95, 0.99])
    return {**base, "state": "OK", "block": (None if scheme == "iid" else float(block)),
            "final_return": {"p05": float(fq[0]), "p50": float(fq[1]), "p95": float(fq[2]), "mean": float(final.mean())},
            "max_drawdown": {"p50": float(dq[0]), "p95": float(dq[1]), "p99": float(dq[2])},
            "p_loss": float((final < 0).mean()), "p_ruin": float((low <= ruin_floor).mean())}


def sizing_table(r: Sequence[float], fractions: dict, *, seed: int = SEED, n_paths: int = PATHS, n_trades: int = HORIZON_TRADES) -> list[dict]:
    """The Monte Carlo (block bootstrap, the more careful of the two) at each named fraction: {"name", "fraction", ...}.
    ``fractions``: name -> fraction of equity per 1 R (0 is skipped: no bet has no drawdown to show)."""
    out = []
    for name, f in fractions.items():
        if f is None or f <= 0:
            out.append({"name": name, "fraction": 0.0, "state": "NO_BET"})
            continue
        out.append({"name": name, "fraction": float(f),
                    **monte_carlo(r, risk_fraction=min(float(f), 0.99), n_trades=n_trades, n_paths=n_paths, seed=keyed_seed(seed, name),
                                  scheme="stationary")})
    return out


def doubling_compare(r: Sequence[float], *, base_fraction: float, n_trades: int = HORIZON_TRADES, n_paths: int = PATHS,
                     seed: int = SEED, ruin_level: float = 0.10) -> dict:
    """Fixed risk against doubling after every loss, on the same record and the same draws (the one growth simulation).
    SIMULATED ONLY (module note): a ruin figure, never a recommendation."""
    x = _clean(r)
    if x.size < MIN_TRADES:
        return {"state": "TOO_FEW_TRADES"}
    fixed = growth.simulate_sizing(x, "fixed", base_fraction=base_fraction, n_trades=n_trades, n_paths=n_paths, seed=seed, ruin_level=ruin_level)
    dbl = growth.simulate_sizing(x, "doubling_after_loss", base_fraction=base_fraction, n_trades=n_trades, n_paths=n_paths, seed=seed,
                                 ruin_level=ruin_level)
    keep = ("p_end_below_start", "p_drawdown_over_half", "p_below_ruin_level", "median_end_equity", "max_drawdown_p95")
    return {"state": "OK", "base_fraction": float(base_fraction), "trades": int(n_trades), "paths": int(n_paths), "seed": int(seed),
            "fixed": {k: fixed[k] for k in keep}, "doubling_after_loss": {k: dbl[k] for k in keep}, "ruin_level": float(ruin_level),
            "words": "doubling after every loss on the same trades: it cannot make an edge, it only sizes up into the losing run. "
                     "Shown to put a number on its ruin. Never a recommendation; the repo refuses it.",
            "label": LABEL}


def risk_block(r: Sequence[float], *, unit: str, net_rupees: Sequence[float] | None = None, groups: Sequence | None = None,
               risk_fraction: float, seed: int = SEED, n_paths: int = PATHS) -> dict:
    """Everything above for one record at the repo's fixed risk fraction: the figures a Strategies row shows."""
    x = _clean(r)
    if x.size < MIN_TRADES:
        return {"state": "TOO_FEW_TRADES", "n": int(x.size), "unit": unit, "label": LABEL}
    rec = r_record(x)
    kelly = win_payoff_fractions(x, groups, seed=keyed_seed(seed, "kelly"))
    fractions = {"full Kelly": kelly["full"], "half Kelly": kelly["half"], "quarter Kelly": kelly["quarter"], "fixed risk": risk_fraction}
    return {"state": "OK", "unit": unit, **{k: rec[k] for k in rec if k != "unit"}, **curve_fits(x, net_rupees), "kelly": kelly,
            "monte_carlo": {
                "iid": monte_carlo(x, risk_fraction=risk_fraction, seed=keyed_seed(seed, "iid"), n_paths=n_paths, scheme="iid"),
                "block": monte_carlo(x, risk_fraction=risk_fraction, seed=keyed_seed(seed, "block"), n_paths=n_paths, scheme="stationary")},
            "by_fraction": sizing_table(x, fractions, seed=seed, n_paths=n_paths),
            "doubling": doubling_compare(x, base_fraction=risk_fraction, seed=keyed_seed(seed, "doubling"), n_paths=n_paths),
            "label": LABEL}
