"""Jump risk of one underlying from its stored day bars (T-3801, Research > Jump risk). MEASURED figures from past
bars, plus the MODELLED Merton P law where the pricing review found it stable. Information only: never a gate, a size,
an alert or a trading word.

Measured, over the last ``window`` sessions (close-to-close log returns unless said):
* jumps: a return beyond ``k`` robust standard deviations (bipower variation) from the median
  (``jump.threshold_jumps``: Barndorff-Nielsen and Shephard 2004, J. Financial Econometrics 2(1):1-37; Mancini 2009,
  Scand. J. Statistics 36(2):270-296): their count, the count a year, the mean size and the largest one with its date;
* jump share: the share of the window's squared returns that came from those jump days, in percent (the ranking figure);
* overnight share: sum of squared overnight gaps ln(open / previous close) over that plus the squared intraday moves
  ln(close / open), in percent: how much of the movement happens while the market is shut;
* the worst and the largest up gap at the open, with dates;
* realised volatility now (the last ``rv_sessions`` returns, annualised) against every rolling value of the same length
  in the window: its percentile and the median.
Modelled (``merton_p``): the Merton jump-diffusion P law fitted by maximum likelihood to every stored close-to-close
return (``jump.fit_mle``). The pricing review of 17 Nov 2026 (local-data/reviews/2026-11-17-pricing-model-report.md)
found it stable only for NIFTY (2,692 returns, confidence HIGH, no bound hit); the job asks for it only for the names
in its config and shows it only when the fit is OK, confidence HIGH or MEDIUM and no bound was hit.
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np

from backtest.quant.jump import TRADING_DAYS, fit_mle, split_returns, threshold_jumps

MEASURED, MODELLED = "MEASURED", "MODELLED"
NOT_ENOUGH = "NOT ENOUGH DATA"


def _pct(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(100.0 * float(v), nd)


def _rows(bars: Sequence[Mapping]) -> list[Mapping]:
    """The rows ``split_returns`` uses (a positive close), in date order."""
    return [b for b in bars if b.get("close") and float(b["close"]) > 0]


def measure(bars: Sequence[Mapping], *, window: int, k: float, rv_sessions: int, min_returns: int) -> dict:
    """The measured jump figures of the last ``window`` returns of ``bars`` (dicts with session, open, close in date
    order). State NOT ENOUGH DATA (with n) below ``min_returns`` returns."""
    rows = _rows(bars)[-(window + 1):]
    parts = split_returns(rows)
    cc = np.asarray(parts["close_to_close"], dtype=float)
    n = int(cc.size)
    base = {"label": MEASURED, "n": n, "window_sessions": window,
            "from": str(rows[1]["session"]) if len(rows) > 1 else None,
            "to": str(rows[-1]["session"]) if rows else None}
    if n < max(min_returns, rv_sessions + 2):
        return {**base, "state": NOT_ENOUGH, "need": max(min_returns, rv_sessions + 2)}
    cc_dates = [str(r["session"]) for r in rows[1:]]
    on_dates = [str(cur["session"]) for cur in rows[1:] if cur.get("open") and float(cur["open"]) > 0]
    sd, med, mask = threshold_jumps(cc, k)
    sq = cc * cc
    total = float(sq.sum())
    jumps = cc[mask]
    big = int(np.argmax(np.abs(cc) * mask)) if mask.any() else None
    on = np.asarray(parts["overnight"], dtype=float)
    intra = np.asarray(parts["intraday"], dtype=float)
    on_sq, in_sq = float((on * on).sum()), float((intra * intra).sum())
    rolling = np.asarray([cc[i - rv_sessions:i].std(ddof=1) for i in range(rv_sessions, n + 1)], dtype=float)
    ann = math.sqrt(TRADING_DAYS)
    rv_now = float(rolling[-1])
    out = {**base, "state": "OK", "k_sd": k,
           "robust_vol_pct": _pct(sd * ann),
           "jumps": int(mask.sum()),
           "jumps_per_year": round(float(mask.sum()) / n * TRADING_DAYS, 2),
           "mean_jump_pct": _pct(float(np.abs(jumps).mean())) if jumps.size else None,
           "largest_jump_pct": _pct(float(cc[big])) if big is not None else None,
           "largest_jump_on": cc_dates[big] if big is not None else None,
           "jump_share_pct": round(100.0 * float(sq[mask].sum()) / total, 1) if total > 0 else None,
           "overnight_n": int(on.size),
           "overnight_share_pct": round(100.0 * on_sq / (on_sq + in_sq), 1) if on.size and (on_sq + in_sq) > 0 else None,
           "rv_sessions": rv_sessions, "rv_now_pct": _pct(rv_now * ann),
           "rv_median_pct": _pct(float(np.median(rolling)) * ann),
           "rv_percentile": round(100.0 * float((rolling <= rv_now).mean()), 0),
           "rv_history_n": int(rolling.size)}
    if on.size:
        lo, hi = int(np.argmin(on)), int(np.argmax(on))
        out.update({"worst_gap_pct": _pct(float(on[lo])), "worst_gap_on": on_dates[lo],
                    "largest_up_gap_pct": _pct(float(on[hi])), "largest_up_gap_on": on_dates[hi]})
    return out


def merton_p(bars: Sequence[Mapping]) -> dict:
    """The Merton P law fitted to every stored close-to-close return; ``shown`` only when the fit is OK, its
    confidence HIGH or MEDIUM and no bound was hit (else the reason)."""
    rows = _rows(bars)
    cc = split_returns(rows)["close_to_close"]
    fit = fit_mle(cc, 1.0 / TRADING_DAYS)
    base = {"label": MODELLED, "law": "P (from past returns)", "n": fit.get("n", len(cc)),
            "from": str(rows[1]["session"]) if len(rows) > 1 else None, "to": str(rows[-1]["session"]) if rows else None,
            "confidence": fit.get("confidence"), "validation": "UNCALIBRATED"}
    if fit.get("state") != "OK":
        return {**base, "shown": False, "reason": "not enough returns for a model fit"}
    p = fit["params"]
    var = p["sigma"] ** 2 + p["lam"] * (p["m"] ** 2 + p["s"] ** 2)
    body = {**base, "jumps_per_year": round(p["lam"], 1), "mean_jump_pct": _pct(p["m"]), "jump_sd_pct": _pct(p["s"]),
            "diffusion_vol_pct": _pct(p["sigma"], 1), "total_vol_pct": _pct(math.sqrt(var), 1),
            "jump_variance_share_pct": round(100.0 * p["lam"] * (p["m"] ** 2 + p["s"] ** 2) / var, 1) if var > 0 else None,
            "bounds_hit": list(fit.get("bounds_hit") or [])}
    if body["bounds_hit"]:
        return {**body, "shown": False, "reason": "the fit ended on a bound (" + ", ".join(body["bounds_hit"]) + ")"}
    if fit.get("confidence") not in ("HIGH", "MEDIUM"):
        return {**body, "shown": False, "reason": f"model confidence {str(fit.get('confidence')).lower()}"}
    return {**body, "shown": True}
