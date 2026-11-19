"""Conditional analysis and pre-registered filters for option BUYING trades. RESEARCH ONLY, SIMULATED.

``conditional`` splits a cell's trades by one pre-entry feature (time of day, day type, days to expiry, moneyness, IV percentile, distance beyond the
level, ...) into buckets whose EDGES are fixed on the development sessions only (terciles of the development trades) and reads every bucket on all
trades: n, mean net R with a session-clustered interval, win %, gross R, cost R, the share of the winning R from the best 5 % of trades.

``FILTERS`` are the pre-registered "what would a profitable discretionary buyer do" rules: each a boolean on the pre-entry features, with any
numeric threshold taken from the development sessions (``thresholds``). ``evaluate`` reads each filter on the development sessions and on the
holdout: kept share, mean net R kept versus all trades of the same period, and the DIFFERENCE with its session-clustered paired bootstrap interval
(the same resampled sessions for both means, so the difference is not inflated by the shared trades). A one-sided p (H0: no improvement) per read and
the Benjamini-Hochberg q over every filter x period read. A filter that improves the development sessions but not the holdout is reported as such.
Everything is measured on N trades, UNCALIBRATED; no verdict below ``MIN_KEPT`` kept trades.
"""
from __future__ import annotations

import math
from typing import Callable, Sequence

import numpy as np

from backtest.quant import resample
from backtest.research import buyer_stats
from backtest.research.oos_r2 import benjamini_hochberg

HOLDOUT_FROM = "2024-08-29"
MIN_KEPT = 300                   # UNCALIBRATED: a filtered read below this carries figures but no verdict
REPS = 500
SEED = 20261119
FDR_Q = 0.10


def _isnum(v) -> bool:
    return isinstance(v, (int, float)) and not (isinstance(v, float) and math.isnan(v))


def tercile_edges(values: Sequence, n: int = 3) -> list[float]:
    """Internal edges (n - 1 quantiles) of the finite ``values``."""
    v = np.array([x for x in values if _isnum(x)], dtype=float)
    if len(v) < n * 30:
        return []
    return [float(q) for q in np.quantile(v, [i / n for i in range(1, n)])]


def bucket_of(value, edges: Sequence[float]) -> str:
    if not _isnum(value) or not edges:
        return "NA"
    k = sum(1 for e in edges if value > e)
    lo = "-inf" if k == 0 else f"{edges[k - 1]:.4g}"
    hi = "+inf" if k == len(edges) else f"{edges[k]:.4g}"
    return f"({lo}, {hi}]"


def _bucket_row(rows: Sequence[dict]) -> dict:
    s = buyer_stats.summarise(rows, reps=200)
    wins = [r["net_r"] for r in rows]
    return {"n": s["n"], "mean_net_r": s.get("mean_net_r"), "ci_low": s.get("ci_low"), "ci_high": s.get("ci_high"), "win_pct": s.get("win_pct"),
            "mean_gross_r": s.get("mean_gross_r"), "mean_cost_r": s.get("mean_cost_r"), "profit_factor": s.get("profit_factor"),
            "top5_share_of_winning_r": buyer_stats.tail_share(wins)["share_of_winning_r"] if s["n"] >= 20 else None,
            "state": s["state"]}


def conditional(rows: Sequence[dict], numeric: Sequence[str], categorical: Sequence[str], holdout_from: str = HOLDOUT_FROM) -> dict:
    """{feature: {bucket: figures}}; numeric edges = terciles of the development trades (session < ``holdout_from``)."""
    out: dict = {}
    dev = [r for r in rows if r["session"] < holdout_from]
    for name in numeric:
        edges = tercile_edges([r.get(name) for r in dev])
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(bucket_of(r.get(name), edges), []).append(r)
        out[name] = {"edges_from_development": edges, "buckets": {k: _bucket_row(v) for k, v in sorted(groups.items())}}
    for name in categorical:
        groups = {}
        for r in rows:
            groups.setdefault(str(r.get(name)), []).append(r)
        out[name] = {"buckets": {k: _bucket_row(v) for k, v in sorted(groups.items())}}
    return out


# ── filters ───────────────────────────────────────────────────────────────────────────────────────────────────────

def thresholds(dev: Sequence[dict]) -> dict:
    """The numeric thresholds the filters use, from the development trades only."""
    def q(name: str, p: float) -> float | None:
        v = [r[name] for r in dev if _isnum(r.get(name))]
        return float(np.quantile(v, p)) if len(v) >= 100 else None
    return {"spread_pct_p33": q("entry_spread_pct", 1 / 3), "dist_ema44_p50": q("dist_ema44", 0.5), "vix_pct_p50": q("vix_pct", 0.5),
            "sig_vol_p50": q("sig_vol_x", 0.5)}


def _le(value, limit) -> bool:
    return _isnum(value) and limit is not None and value <= limit


FILTERS: dict[str, tuple[str, Callable[[dict, dict], bool]]] = {
    "narrow_spread": ("measured entry half-spread (% of premium) in the lowest development third",
                      lambda r, t: _le(r.get("entry_spread_pct"), t["spread_pct_p33"])),
    "first_90_minutes": ("entry within 90 minutes of the open", lambda r, t: _isnum(r.get("tod_min")) and r["tod_min"] <= 90),
    "before_1300": ("entry before 13:00 (time-of-day cutoff)", lambda r, t: _isnum(r.get("tod_min")) and r["tod_min"] <= 225),
    "volume_confirm": ("signal candle volume at or above the development median against its own 20-bar average (entry confirmation)",
                       lambda r, t: _isnum(r.get("sig_vol_x")) and t["sig_vol_p50"] is not None and r["sig_vol_x"] >= t["sig_vol_p50"]),
    "trend_day": ("the market's trend that day is not RANGE", lambda r, t: str(r.get("market_trend", r.get("regime", ""))).startswith("TREND")),
    "premium_5_plus": ("entry premium at least Rs 5 (tick and slippage drag)", lambda r, t: _isnum(r.get("premium")) and r["premium"] >= 5.0),
    "not_expiry_week": ("at least 3 days to expiry", lambda r, t: _isnum(r.get("dte_days")) and r["dte_days"] >= 3),
    "pullback_entry": ("distance from the 44 EMA at or below the development median", lambda r, t: _le(r.get("dist_ema44"), t["dist_ema44_p50"])),
    "not_far_otm": ("not out of the money by more than 0.5 %", lambda r, t: _isnum(r.get("moneyness_pct")) and r["moneyness_pct"] >= -0.5),
    "low_vix_percentile": ("VIX percentile at or below the development median", lambda r, t: _le(r.get("vix_pct"), t["vix_pct_p50"])),
    "trend_with_the_trade": ("EMA 9 above EMA 20 on 15 and 30 minutes, in the trade's direction",
                             lambda r, t: _isnum(r.get("trend15")) and _isnum(r.get("trend30")) and r["trend15"] > 0 and r["trend30"] > 0),
}
COMBOS = {
    "combo_A": ("first_90_minutes + trend_day + premium_5_plus", ("first_90_minutes", "trend_day", "premium_5_plus")),
    "combo_B": ("not_expiry_week + pullback_entry + low_vix_percentile", ("not_expiry_week", "pullback_entry", "low_vix_percentile")),
    "combo_C": ("narrow_spread + premium_5_plus + not_expiry_week (the cost-cutting stack)", ("narrow_spread", "premium_5_plus", "not_expiry_week")),
    "combo_D": ("trend_with_the_trade + volume_confirm + before_1300 (the confirmation stack)", ("trend_with_the_trade", "volume_confirm", "before_1300")),
}


def paired_difference(rows: Sequence[dict], keep: Sequence[bool], reps: int = REPS, seed: int = SEED) -> dict:
    """Mean net R of the kept trades minus the mean of all ``rows``, with the session-clustered paired bootstrap (the same resampled sessions
    for both means) and the one-sided p of 'no improvement'."""
    sessions = sorted({r["session"] for r in rows})
    index = {s: i for i, s in enumerate(sessions)}
    k = np.array(keep, dtype=bool)
    all_sum = np.zeros(len(sessions)); all_n = np.zeros(len(sessions)); sel_sum = np.zeros(len(sessions)); sel_n = np.zeros(len(sessions))
    for r, kp in zip(rows, k):
        i = index[r["session"]]
        all_sum[i] += r["net_r"]; all_n[i] += 1
        if kp:
            sel_sum[i] += r["net_r"]; sel_n[i] += 1
    if sel_n.sum() < 3 or len(sessions) < 3:
        return {"difference": None, "ci_low": None, "ci_high": None, "p": None}
    idx = resample.indices(len(sessions), reps, seed, "iid")
    sel_n_b = sel_n[idx].sum(axis=1)
    ok = sel_n_b > 0
    diff = sel_sum[idx].sum(axis=1)[ok] / sel_n_b[ok] - all_sum[idx].sum(axis=1)[ok] / all_n[idx].sum(axis=1)[ok]
    observed = float(sel_sum.sum() / sel_n.sum() - all_sum.sum() / all_n.sum())
    lo, hi = np.quantile(diff, [0.025, 0.975])
    p = (1 + int((diff <= 0).sum())) / (1 + len(diff))   # one-sided: share of replicates with no improvement
    return {"difference": observed, "ci_low": float(lo), "ci_high": float(hi), "p": float(p)}


def evaluate(rows: Sequence[dict], holdout_from: str = HOLDOUT_FROM, reps: int = REPS, seed: int = SEED, q: float = FDR_Q) -> dict:
    """Every filter and combo on the development sessions and on the holdout, with the BH q over all reads."""
    dev = [r for r in rows if r["session"] < holdout_from]
    hold = [r for r in rows if r["session"] >= holdout_from]
    t = thresholds(dev)
    out: dict = {"thresholds_from_development": t, "n_dev": len(dev), "n_holdout": len(hold), "filters": {}, "q": q,
                 "label": "pre-registered filters; thresholds from development sessions only; measured on N trades; UNCALIBRATED; never a gate"}
    masks: dict[str, Callable[[dict], bool]] = {name: (lambda r, f=f: bool(f(r, t))) for name, (_, f) in FILTERS.items()}
    for combo, (_, parts) in COMBOS.items():
        masks[combo] = (lambda r, ps=parts: all(bool(FILTERS[p][1](r, t)) for p in ps))
    out["descriptions"] = {**{k: d for k, (d, _) in FILTERS.items()}, **{k: d for k, (d, _) in COMBOS.items()}}
    pvals: dict = {}
    for name, fn in masks.items():
        entry: dict = {}
        for label, period in (("development", dev), ("holdout", hold)):
            keep = [fn(r) for r in period]
            kept = [r for r, k in zip(period, keep) if k]
            if not kept:
                entry[label] = {"n_kept": 0, "state": "EMPTY"}
                continue
            s = buyer_stats.summarise(kept, reps=200)
            base = buyer_stats.summarise(period, reps=200)
            diff = paired_difference(period, keep, reps, seed)
            entry[label] = {"n_kept": len(kept), "share_kept": round(len(kept) / len(period), 4), "mean_net_r_kept": s.get("mean_net_r"),
                            "ci_low": s.get("ci_low"), "ci_high": s.get("ci_high"), "win_pct_kept": s.get("win_pct"),
                            "mean_gross_r_kept": s.get("mean_gross_r"), "mean_cost_r_kept": s.get("mean_cost_r"),
                            "mean_net_r_all": base.get("mean_net_r"), "win_pct_all": base.get("win_pct"), "improvement": diff,
                            "state": "OK" if len(kept) >= MIN_KEPT else "INSUFFICIENT_SAMPLE"}
            pvals[(name, label)] = diff["p"]
        out["filters"][name] = entry
    bh = benjamini_hochberg(pvals)
    for (name, label), qv in bh.items():
        out["filters"][name][label]["q_bh"] = qv
        read = out["filters"][name][label]
        imp = read["improvement"]
        read["improves_after_fdr"] = bool(read["state"] == "OK" and imp["difference"] is not None and imp["difference"] > 0 and qv <= q)
    for name, entry in out["filters"].items():
        d, h = entry.get("development", {}), entry.get("holdout", {})
        entry["improves_both_periods"] = bool(d.get("improves_after_fdr") and h.get("improves_after_fdr"))
        # the question "does it move the interval above zero": the kept trades' own 95 % range above zero in each period, and in both
        entry["interval_above_zero"] = {"development": bool((d.get("ci_low") or -1) > 0), "holdout": bool((h.get("ci_low") or -1) > 0),
                                        "both": bool((d.get("ci_low") or -1) > 0 and (h.get("ci_low") or -1) > 0)}
        entry["positive_net_both_periods"] = bool((d.get("mean_net_r_kept") or -1) > 0 and (h.get("mean_net_r_kept") or -1) > 0)
    return out
