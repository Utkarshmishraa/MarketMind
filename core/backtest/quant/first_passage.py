"""P(target before stop within the hold) for one option-buying alert (owner 16 Nov 2026, optimisation workstream B).
SIMULATED research output: it never approves, rejects, sizes or changes an alert.

Two bases, always named on the result:
* ``option_premium``  (preferred) the alert's own entry, stop and T1 ON THE PREMIUM, simulated forward from recorded
                      OPTION bars (the quote tape's or the option 1-minute store's OHLC, oldest first, before the alert):
                      each recorded bar becomes a relative bar (high, low, close against the previous close) and whole
                      runs of them are drawn by the one block bootstrap (``backtest.quant.resample``), so the premium's
                      own reaction to delta, gamma, theta, IV and liquidity is in the sample.
* ``underlying_approximation`` (fallback when no option history exists) the underlying's bars (block bootstrap) or a
                      Merton law (``backtest.quant.jump``) mapped to the premium with a fixed delta: premium ~ entry +
                      delta (U - U0). It misses gamma, theta, IV change and liquidity (``MISSING_EFFECTS``).
A simulated bar that touches both the stop and the target is resolved by the house rule ``ambiguous_bar_rule``
(config/ideas.yaml, stop_first); simulated bars have no finer data. The hold is counted in bars of the input interval.
Thin history returns state "NOT ENOUGH DATA" with the count behind it.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Sequence

import numpy as np

from backtest.quant import LABEL
from backtest.quant.resample import indices
from backtest.quant.rng import path_blocks

OPTION_PREMIUM = "option_premium"
UNDERLYING = "underlying_approximation"
MISSING_EFFECTS = ("gamma (delta changes as the underlying moves)", "theta (time decay over the hold)",
                   "implied volatility changes", "liquidity and the bid/ask spread")
CONFIG = Path(__file__).resolve().parents[2] / "config" / "ideas.yaml"


def ambiguous_bar_rule() -> str:
    """The one house rule for a bar touching both levels (config/ideas.yaml ``ambiguous_bar_rule``)."""
    import yaml
    try:
        rule = (yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}).get("ambiguous_bar_rule", "stop_first")
    except (OSError, yaml.YAMLError):
        rule = "stop_first"
    return str(rule)


def relative_bars(bars: Sequence[dict]) -> np.ndarray:
    """(n - 1) x 3 log moves (high, low, close) of each bar against the previous close; rows with a missing or
    non-positive price are skipped (and break the chain)."""
    out = []
    prev = None
    for b in bars:
        try:
            h, lo, c = float(b["high"]), float(b["low"]), float(b["close"])
        except (KeyError, TypeError, ValueError):
            prev = None
            continue
        if not (h > 0 and lo > 0 and c > 0 and math.isfinite(h + lo + c)):
            prev = None
            continue
        if prev is not None:
            out.append((math.log(max(h, c) / prev), math.log(min(lo, c) / prev), math.log(c / prev)))
        prev = c
    return np.asarray(out, dtype=float).reshape(-1, 3)


def _first_hits(high: np.ndarray, low: np.ndarray, target: float, stop: float, rule: str) -> dict:
    """Per path: which level was reached first along (n_paths, hold) bar highs and lows of the PREMIUM."""
    t_hit = high >= target
    s_hit = low <= stop
    hold = high.shape[1]
    big = hold + 1
    t_at = np.where(t_hit.any(axis=1), t_hit.argmax(axis=1), big)
    s_at = np.where(s_hit.any(axis=1), s_hit.argmax(axis=1), big)
    both = (t_at == s_at) & (t_at < big)
    target_first = (t_at < s_at) | (both & (rule == "target_first"))
    stop_first = (s_at < t_at) | (both & (rule != "target_first"))
    return {"target": target_first, "stop": stop_first, "neither": ~(target_first | stop_first), "ambiguous": both,
            "bars_to_exit": np.minimum(t_at, s_at)}


def _summary(h: dict, basis: str, n_hist: int, rule: str, extra: dict) -> dict:
    n = int(h["target"].size)
    out = {"label": LABEL, "state": "OK", "basis": basis, "paths": n, "history_bars": n_hist, "ambiguous_rule": rule}
    for k in ("target", "stop", "neither"):
        p = float(h[k].mean())
        out[f"p_{k}_first" if k != "neither" else "p_neither_in_hold"] = round(p, 4)
        out[f"se_{k}"] = round(math.sqrt(p * (1 - p) / n), 4)
    out["share_ambiguous_bars"] = round(float(h["ambiguous"].mean()), 4)
    exits = h["bars_to_exit"][~h["neither"]]
    out["median_bars_to_exit"] = float(np.median(exits)) + 1 if exits.size else None
    if basis == UNDERLYING:
        out["note"] = "underlying-based approximation"
        out["missing_effects"] = list(MISSING_EFFECTS)
    out.update(extra)
    return out


def _check_levels(entry: float, stop: float, target: float, hold_bars: int) -> str | None:
    if not (entry > 0 and stop < entry < target):
        return "levels must satisfy stop < entry < target on the premium"
    if int(hold_bars) < 1:
        return "the hold must be at least one bar"
    return None


def target_before_stop(*, entry: float, stop: float, target: float, hold_bars: int, option_bars: Sequence[dict],
                       n_paths: int = 20000, seed: int, scheme: str = "stationary", block: float | None = None,
                       min_bars: int = 300, rule: str | None = None) -> dict:
    """The premium basis. ``option_bars``: recorded OHLC bars of the option premium (same interval as the hold count),
    oldest first, all BEFORE the alert. ``min_bars`` (input, UNCALIBRATED): fewer relative bars = NOT ENOUGH DATA."""
    bad = _check_levels(entry, stop, target, hold_bars)
    if bad:
        return {"label": LABEL, "state": "INVALID", "reason": bad}
    rel = relative_bars(option_bars)
    if len(rel) < max(int(min_bars), 2):
        return {"label": LABEL, "state": "NOT ENOUGH DATA", "basis": OPTION_PREMIUM, "history_bars": int(len(rel)),
                "needed": int(min_bars)}
    rule = rule or ambiguous_bar_rule()
    highs, lows = [], []
    for g, k in path_blocks(seed, n_paths):
        idx = indices(len(rel), k, g, scheme, block, length=int(hold_bars))
        r = rel[idx]                                    # (k, hold, 3)
        prev = np.concatenate([np.zeros((k, 1)), np.cumsum(r[:, :-1, 2], axis=1)], axis=1)
        highs.append(entry * np.exp(prev + r[:, :, 0]))
        lows.append(entry * np.exp(prev + r[:, :, 1]))
    h = _first_hits(np.vstack(highs), np.vstack(lows), target, stop, rule)
    return _summary(h, OPTION_PREMIUM, len(rel), rule, {"scheme": scheme, "hold_bars": int(hold_bars), "seed": seed})


def target_before_stop_underlying(*, entry: float, stop: float, target: float, hold_bars: int, delta: float,
                                  underlying_price: float, underlying_bars: Sequence[dict] | None = None,
                                  merton=None, bar_years: float | None = None, n_paths: int = 20000, seed: int,
                                  scheme: str = "stationary", block: float | None = None, min_bars: int = 300,
                                  rule: str | None = None) -> dict:
    """The fallback basis: the underlying simulated (block bootstrap of ``underlying_bars``, or a P-measure Merton law
    ``merton`` with ``bar_years`` per bar, closes only) and mapped to the premium with ``delta`` (negative for a put).
    Always labelled an underlying-based approximation with its missing effects."""
    bad = _check_levels(entry, stop, target, hold_bars)
    if bad:
        return {"label": LABEL, "state": "INVALID", "reason": bad}
    if not delta or not underlying_price or underlying_price <= 0:
        return {"label": LABEL, "state": "INVALID", "reason": "delta and the underlying price are required"}
    rule = rule or ambiguous_bar_rule()
    u0 = float(underlying_price)

    def premium(u_hi, u_lo):
        p_hi = entry + delta * ((u_hi if delta > 0 else u_lo) - u0)
        p_lo = entry + delta * ((u_lo if delta > 0 else u_hi) - u0)
        return p_hi, p_lo
    if merton is not None:
        from backtest.quant.jump import simulate
        if not bar_years:
            return {"label": LABEL, "state": "INVALID", "reason": "bar_years is required with a Merton law"}
        sim = simulate(merton, measure="P", s0=u0, dt=float(bar_years), steps=int(hold_bars), n_paths=n_paths, seed=seed)
        u = sim["prices"][:, 1:]
        hi, lo = premium(u, u)
        h = _first_hits(hi, lo, target, stop, rule)
        return _summary(h, UNDERLYING, 0, rule, {"model": "merton (closes only)", "hold_bars": int(hold_bars),
                                                  "delta": delta, "seed": seed})
    rel = relative_bars(underlying_bars or [])
    if len(rel) < max(int(min_bars), 2):
        return {"label": LABEL, "state": "NOT ENOUGH DATA", "basis": UNDERLYING, "history_bars": int(len(rel)),
                "needed": int(min_bars)}
    highs, lows = [], []
    for g, k in path_blocks(seed, n_paths):
        idx = indices(len(rel), k, g, scheme, block, length=int(hold_bars))
        r = rel[idx]
        prev = np.concatenate([np.zeros((k, 1)), np.cumsum(r[:, :-1, 2], axis=1)], axis=1)
        hi, lo = premium(u0 * np.exp(prev + r[:, :, 0]), u0 * np.exp(prev + r[:, :, 1]))
        highs.append(hi)
        lows.append(lo)
    h = _first_hits(np.vstack(highs), np.vstack(lows), target, stop, rule)
    return _summary(h, UNDERLYING, len(rel), rule, {"model": "block bootstrap of underlying bars", "scheme": scheme,
                                                     "hold_bars": int(hold_bars), "delta": delta, "seed": seed})
