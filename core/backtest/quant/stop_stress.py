"""Stop-loss fills under jumps and gaps: how far past 1 R a stopped trade can lose (folded from the v2 overnight quant
study, T-4116, 20 Nov 2026). SIMULATED research output only: information, never a gate, a size or an alert (D-006).

A stop is a target exit price, not a guaranteed loss cap. A long trade is entered at 0 (log price), has its stop
``stop_sigmas`` total daily standard deviations below, and is held at most ``max_sessions`` sessions. Each session after
the first starts with an overnight step; inside a session the price moves in ``steps`` equal pieces. A piece that
touches the stop fills AT the stop (no intraday slippage is modelled, so the figure is a lower bound); an overnight step
that lands through the stop fills at the open, beyond it. Loss and gain are in R = log move / stop distance.

* the diffusion and jump law is a ``jump.MertonParams`` (P law): the same Merton model the Research jump-risk read fits.
  A Merton law with ``lam = 0`` is the GBM comparison at the same diffusion volatility; build it with the total volatility
  (``total_sigma``) of the Merton law to compare like with like.
* ``overnight_share`` (the share of the daily variance that arrives overnight; the Research jump-risk read measures
  it per name) and the optional ``results`` day are INPUTS, UNCALIBRATED here. The v2 study measured an overnight share of
  26-58 % on Kite day bars and a results-day gap RMS of 1.9 % on 15 results days (small n, an own measurement).
* ``drawdown_paths`` bootstraps a trade sequence at a fixed fraction of equity risked per 1 R (the report sizing rule of
  ``backtest.core.sizing``) and returns each path's maximum drawdown.
The study's result for a stop at 1.5 daily sigma, 5 sessions (own measurement, NIFTY): GBM loses more than 2 R in 0.03 %
of trades; a Merton law with a results-day gap does in 1.7-2.0 % of them, and the worst 1 % of trades is 2.3-2.5 R, not 1.5 R.
"""
from __future__ import annotations

import math

import numpy as np

from backtest.quant import LABEL
from backtest.quant.jump import TRADING_DAYS, MertonParams
from backtest.quant.rng import generator


def total_sigma(p: MertonParams) -> float:
    """The annual total volatility of the law: sqrt(sigma^2 + lam (m^2 + s^2))."""
    return math.sqrt(p.sigma ** 2 + p.lam * (p.m ** 2 + p.s ** 2))


def stopped_trades(p: MertonParams, *, stop_sigmas: float, max_sessions: int, overnight_share: float, steps: int,
                   n_trades: int, seed: int, results_session: int | None = None, results_sd: float = 0.0) -> np.ndarray:
    """The R multiple of ``n_trades`` long trades (negative: a loss, -1 a stop filled at its price)."""
    if p.measure != "P":
        raise ValueError("a stop stress uses the physical (P) law")
    if stop_sigmas <= 0 or max_sessions < 1 or steps < 1 or n_trades < 1:
        raise ValueError("need stop_sigmas > 0, max_sessions >= 1, steps >= 1 and n_trades >= 1")
    if not 0 <= overnight_share < 1:
        raise ValueError("overnight_share must be in [0, 1)")
    if results_session is not None and not 1 <= results_session < max_sessions:
        raise ValueError("results_session must be an overnight step: 1 .. max_sessions - 1")
    g = generator(seed)
    dt = 1.0 / TRADING_DAYS
    stop = -float(stop_sigmas) * total_sigma(p) * math.sqrt(dt)
    diff = p.sigma * math.sqrt(dt)
    x = np.zeros(int(n_trades))
    fill = np.full(int(n_trades), np.nan)
    for session in range(int(max_sessions)):
        if session > 0:   # the overnight step: diffusion share, a jump chance, the results-day gap
            gap = g.normal(0.0, diff * math.sqrt(overnight_share), x.size)
            k = g.poisson(p.lam * dt, x.size)
            gap += k * p.m + np.sqrt(k) * p.s * g.standard_normal(x.size)
            if results_session == session:
                gap += g.normal(0.0, results_sd, x.size)
            x = np.where(np.isnan(fill), x + gap, x)
            hit = np.isnan(fill) & (x <= stop)
            fill[hit] = x[hit]                         # filled at the open, through the stop
        for _ in range(int(steps)):
            x = np.where(np.isnan(fill), x + g.normal(0.0, diff * math.sqrt((1 - overnight_share) / steps), x.size), x)
            hit = np.isnan(fill) & (x <= stop)
            fill[hit] = stop                           # an intraday touch fills at the stop
    out = np.where(np.isnan(fill), x, fill)
    return out / -stop


def summary(r: np.ndarray) -> dict:
    """Mean R, the share of trades stopped, P(loss > 2 R), P(loss > 1.25 R) and the worst 1 % of trades (R, a loss is
    negative)."""
    x = np.asarray(r, dtype=float)
    return {"trades": int(x.size), "mean_r": float(x.mean()), "share_stopped": float((x <= -1.0 + 1e-9).mean()),
            "p_loss_over_1_25r": float((x < -1.25).mean()), "p_loss_over_2r": float((x < -2.0).mean()),
            "worst_1pct_r": float(np.quantile(x, 0.01)), "worst_r": float(x.min()), "label": LABEL}


def drawdown_paths(r: np.ndarray, *, risk_fraction: float, n_trades: int, n_paths: int, seed: int) -> np.ndarray:
    """Maximum drawdown (a fraction of the peak) of each of ``n_paths`` sequences of ``n_trades`` trades drawn with
    replacement from ``r`` and compounded at ``risk_fraction`` of the running equity per 1 R."""
    if not 0 < risk_fraction < 1 or n_trades < 1 or n_paths < 1:
        raise ValueError("need 0 < risk_fraction < 1, n_trades >= 1 and n_paths >= 1")
    draws = generator(seed).choice(np.asarray(r, dtype=float), size=(int(n_paths), int(n_trades)))
    wealth = np.cumprod(np.maximum(1.0 + risk_fraction * draws, 0.0), axis=1)
    wealth = np.concatenate([np.ones((wealth.shape[0], 1)), wealth], axis=1)   # the start counts as a peak
    peak = np.maximum.accumulate(wealth, axis=1)
    return (1.0 - wealth / peak).max(axis=1)
