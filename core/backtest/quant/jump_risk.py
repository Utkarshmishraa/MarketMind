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
* the worst and the largest up gap at the open, with dates (T-4294: said as the simple price move in percent, not the log return);
* realised volatility now (the last ``rv_sessions`` returns, annualised) against every EARLIER rolling value of the
  same length in the window: the share of them it is above (the value itself not counted) and their median.
Days the caller leaves out (``left_out``: a split or bonus day from NSE's own F&O adjustment record, where an unadjusted
bar would read as a jump) are dropped from every figure and listed with the reason.
Modelled (``merton_p``): the Merton jump-diffusion P law fitted by maximum likelihood to every stored close-to-close
return (``jump.fit_mle`` with a small parametric bootstrap). The pricing review of 17 Nov 2026
(local-data/reviews/2026-11-17-pricing-model-report.md) found it stable only for NIFTY (2,692 returns, confidence HIGH,
no bound hit); the job asks for it only for the names in its config and shows it only when the optimiser converged, no
bound was hit, the bootstrap separates jump rate from jump size (``identified``) and the confidence is HIGH or MEDIUM.
"""
from __future__ import annotations

import math
from typing import Mapping, Sequence

import numpy as np

from backtest.quant.jump import TRADING_DAYS, fit_mle, split_returns, threshold_jumps

MEASURED, MODELLED = "MEASURED", "MODELLED"
NOT_ENOUGH = "NOT ENOUGH DATA"
NOT_CONVERGED = "NOT_CONVERGED"
PARAM_WORDS = {"sigma": "volatility without jumps", "lam": "jump rate", "s": "jump size spread", "m": "average jump"}


def _pct(v: float | None, nd: int = 2) -> float | None:
    return None if v is None else round(100.0 * float(v), nd)


def _simple_pct(log_return: float) -> float:
    """T-4294 (live review 20 Nov 2026: eight names read -10.54 % on 7 Apr 2025): a day's move said in percent is the SIMPLE move
    a trader sees (exp(r) - 1); the log return of a 10 % fall is -10.54, which hid that those names opened exactly at the exchange's
    10 % floor, a real gap and not a data artefact."""
    return round(100.0 * (math.exp(float(log_return)) - 1.0), 2)


def _rows(bars: Sequence[Mapping]) -> list[Mapping]:
    """The rows ``split_returns`` uses (a positive close), in date order."""
    return [b for b in bars if b.get("close") and float(b["close"]) > 0]


def _returns(rows: Sequence[Mapping]) -> dict:
    """Close-to-close, overnight and intraday log returns with the session each belongs to (split_returns' rows)."""
    parts = split_returns(rows)
    return {"cc": np.asarray(parts["close_to_close"], dtype=float),
            "cc_days": [str(r["session"]) for r in rows[1:]],
            "on": np.asarray(parts["overnight"], dtype=float), "intra": np.asarray(parts["intraday"], dtype=float),
            "on_days": [str(r["session"]) for r in rows[1:] if r.get("open") and float(r["open"]) > 0]}


def measure(bars: Sequence[Mapping], *, window: int, k: float, rv_sessions: int, min_returns: int,
            left_out: Mapping[str, str] | None = None) -> dict:
    """The measured jump figures of the last ``window`` returns of ``bars`` (dicts with session, open, close in date
    order), without the sessions of ``left_out`` ({ISO day: reason}). State NOT ENOUGH DATA (with n) below
    ``min_returns`` returns."""
    rows = _rows(bars)[-(window + 1):]
    r = _returns(rows)
    skip = {d: why for d, why in (left_out or {}).items() if d in set(r["cc_days"])}
    keep_cc = np.asarray([d not in skip for d in r["cc_days"]], dtype=bool)
    keep_on = np.asarray([d not in skip for d in r["on_days"]], dtype=bool)
    cc = r["cc"][keep_cc] if r["cc"].size else r["cc"]
    cc_days = [d for d, keep in zip(r["cc_days"], keep_cc) if keep]
    on, intra = (r["on"][keep_on], r["intra"][keep_on]) if r["on"].size else (r["on"], r["intra"])
    on_days = [d for d, keep in zip(r["on_days"], keep_on) if keep]
    n = int(cc.size)
    base = {"label": MEASURED, "n": n, "window_sessions": window,
            "from": str(rows[1]["session"]) if len(rows) > 1 else None,
            "to": str(rows[-1]["session"]) if rows else None,
            "left_out": [{"day": d, "why": why} for d, why in sorted(skip.items())]}
    need = max(min_returns, rv_sessions + 2)
    if n < need:
        return {**base, "state": NOT_ENOUGH, "need": need}
    sd, med, mask = threshold_jumps(cc, k)
    sq = cc * cc
    total = float(sq.sum())
    jumps = cc[mask]
    big = int(np.argmax(np.abs(cc) * mask)) if mask.any() else None
    on_sq, in_sq = float((on * on).sum()), float((intra * intra).sum())
    rolling = np.asarray([cc[i - rv_sessions:i].std(ddof=1) for i in range(rv_sessions, n + 1)], dtype=float)
    ann = math.sqrt(TRADING_DAYS)
    rv_now, earlier = float(rolling[-1]), rolling[:-1]
    out = {**base, "state": "OK", "k_sd": k,
           "robust_vol_pct": _pct(sd * ann),
           "jumps": int(mask.sum()),
           "jumps_per_year": round(float(mask.sum()) / n * TRADING_DAYS, 2),
           "mean_jump_pct": _pct(float(np.abs(np.expm1(jumps)).mean())) if jumps.size else None,
           "largest_jump_pct": _simple_pct(cc[big]) if big is not None else None,
           "largest_jump_on": cc_days[big] if big is not None else None,
           "jump_share_pct": round(100.0 * float(sq[mask].sum()) / total, 1) if total > 0 else None,
           "overnight_n": int(on.size),
           "overnight_share_pct": round(100.0 * on_sq / (on_sq + in_sq), 1) if on.size and (on_sq + in_sq) > 0 else None,
           "rv_sessions": rv_sessions, "rv_now_pct": _pct(rv_now * ann),
           "rv_median_pct": _pct(float(np.median(earlier)) * ann),
           "rv_percentile": round(100.0 * float((earlier < rv_now).mean()), 0),
           "rv_history_n": int(earlier.size)}
    if on.size:
        lo, hi = int(np.argmin(on)), int(np.argmax(on))
        out.update({"worst_gap_pct": _simple_pct(on[lo]), "worst_gap_on": on_days[lo],
                    "largest_up_gap_pct": _simple_pct(on[hi]), "largest_up_gap_on": on_days[hi]})
    return out


def merton_p(bars: Sequence[Mapping], *, bootstrap: int, left_out: Mapping[str, str] | None = None, fit=fit_mle) -> dict:
    """The Merton P law fitted to every stored close-to-close return (without ``left_out`` days), with ``bootstrap``
    parametric refits; ``shown`` only when the optimiser converged, no bound was hit, the bootstrap identifies jump rate
    and size, and the confidence is HIGH or MEDIUM (else the reason in words). ``fit`` is jump.fit_mle (tests pass a
    wrapper of it)."""
    rows = _rows(bars)
    r = _returns(rows)
    skip = set(left_out or {})
    cc = [v for v, d in zip(r["cc"].tolist(), r["cc_days"]) if d not in skip]
    got = fit(cc, 1.0 / TRADING_DAYS, bootstrap=bootstrap, seed=0)
    base = {"label": MODELLED, "law": "P (from past returns)", "n": got.get("n", len(cc)),
            "from": str(rows[1]["session"]) if len(rows) > 1 else None, "to": str(rows[-1]["session"]) if rows else None,
            "confidence": got.get("confidence"), "validation": "UNCALIBRATED", "bootstrap_refits": got.get("bootstrap_refits", 0)}
    if got.get("state") != "OK":
        return {**base, "state": got.get("state"), "shown": False, "reason": "not enough returns for a model fit"}
    if not got.get("converged"):
        return {**base, "state": NOT_CONVERGED, "shown": False, "reason": "the model fit did not converge"}
    p = got["params"]
    var = p["sigma"] ** 2 + p["lam"] * (p["m"] ** 2 + p["s"] ** 2)
    body = {**base, "state": "OK", "jumps_per_year": round(p["lam"], 1), "mean_jump_pct": _pct(p["m"]),
            "jump_sd_pct": _pct(p["s"]), "diffusion_vol_pct": _pct(p["sigma"], 1), "total_vol_pct": _pct(math.sqrt(var), 1),
            "jump_variance_share_pct": round(100.0 * p["lam"] * (p["m"] ** 2 + p["s"] ** 2) / var, 1) if var > 0 else None,
            "bounds_hit": list(got.get("bounds_hit") or []), "identified": got.get("identified")}
    if body["bounds_hit"]:
        hit = ", ".join(dict.fromkeys(PARAM_WORDS.get(h, h) for h in body["bounds_hit"]))
        return {**body, "shown": False, "reason": f"the fit ended on a limit of the {hit}"}
    if got.get("identified") is not True:
        return {**body, "shown": False, "reason": "jump rate and jump size are not well separated in this sample"}
    if got.get("confidence") not in ("HIGH", "MEDIUM"):
        return {**body, "shown": False, "reason": f"model confidence {str(got.get('confidence')).lower()}"}
    return {**body, "shown": True}
