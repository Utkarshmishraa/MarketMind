"""Reporting baseline (T-293; docs/reviews/2026-10/05-trading-domain.md change 1 and section 14).

REPORTING ONLY: nothing here changes how ideas are generated, gated or labelled. A T1 / hit rate means nothing
without (a) how many trades it rests on, (b) what a trader with no skill would score on the same stop/target
geometry, (c) the break-even rate after costs and (d) an interval. This module is the one place that computes and
formats those, so every report prints them the same way. A rate without its n and baseline is refused.

Definitions (units of the initial risk R; reward/risk ``rr`` = target distance / stop distance):

* break-even rate = 1 / (1 + rr)                     (zero costs)
* break-even after costs = (1 + c) / (1 + rr)        (c = round-trip cost / risk; same formula as backtest/stats.py)
* no-skill baseline: for a driftless random walk the chance of touching +rr before -1 is 1 / (1 + rr), i.e. the
  zero-cost break-even rate. :func:`shuffle_baseline` measures the same thing empirically by entering at random
  bars of the stored series with the same absolute stop/target distances.
"""
from __future__ import annotations

import math
import random
from statistics import median
from typing import Iterable, Sequence

DEFAULTS = {"min_n": 30, "ci_level": 0.95, "bootstrap_samples": 2000, "bootstrap_seed": 293,
            "shuffle_max_starts": 2000}
LABELLED = {"T1_BEFORE_STOP", "STOP_FIRST", "NEITHER"}


_cached: dict = {}


def settings(validation: dict | None = None) -> dict:
    """``validation.yaml: reporting`` over the documented defaults (never raises; file read once per process)."""
    if validation is None:
        if "v" not in _cached:
            try:
                from backtest.splits import load_validation
                _cached["v"] = load_validation()
            except Exception:
                _cached["v"] = {}
        validation = _cached["v"]
    return {**DEFAULTS, **((validation or {}).get("reporting") or {})}


def _z(ci_level: float) -> float:
    from statistics import NormalDist
    return NormalDist().inv_cdf(0.5 + float(ci_level) / 2.0)


def wilson_interval(k: float, n: int, ci_level: float = 0.95) -> list[float] | None:
    if not n or n <= 0:
        return None
    z = _z(ci_level)
    p = min(max(k / n, 0.0), 1.0)
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def two_proportion_p(k1: int, n1: int, k2: int, n2: int) -> float | None:
    """Two-sided p of "the two rates are equal" (pooled two-proportion z test, normal approximation; Agresti,
    Categorical Data Analysis 3rd ed. section 3.1.3). None when either side is empty or the pooled rate is 0 or 1."""
    if not n1 or not n2 or n1 <= 0 or n2 <= 0:
        return None
    pooled = (k1 + k2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    if se <= 0:
        return None
    from statistics import NormalDist
    z = (k1 / n1 - k2 / n2) / se
    return round(2 * (1 - NormalDist().cdf(abs(z))), 6)


# ── break-even and no-skill ─────────────────────────────────────────────────────────────────────────────────────
def break_even_rate(rr: float | None) -> float | None:
    """T1-before-stop rate at which a trade with reward/risk ``rr`` has zero expectancy, ignoring costs."""
    if rr is None or rr <= 0:
        return None
    return round(1.0 / (1.0 + float(rr)), 4)


def cost_in_r(cost_rupees: float | None, risk_rupees: float | None) -> float | None:
    if cost_rupees is None or not risk_rupees or risk_rupees <= 0:
        return None
    return float(cost_rupees) / float(risk_rupees)


def cost_rupees_from_model(entry: float, exit: float, lot_size: int, lots: int = 1, costs_cfg: dict | None = None,
                           symbol: str | None = None) -> float:
    """Round-trip cost in rupees from config/costs.yaml (charges plus slippage), via option_charges.costs_for."""
    from option_charges import costs_for
    from option_charges import load_costs
    return float(costs_for(entry, exit, lot_size, lots, costs_cfg or load_costs(), symbol=symbol)["total"])


def break_even_rate_after_costs(rr: float | None, cost_r: float | None) -> float | None:
    """(1 + c) / (1 + rr), capped at 1. ``cost_r`` is the round-trip cost in units of the initial risk."""
    if rr is None or rr <= 0 or cost_r is None:
        return None
    return round(min(1.0, (1.0 + float(cost_r)) / (1.0 + float(rr))), 4)


def no_skill_baseline(rr: float | None) -> float | None:
    """Closed form for a driftless walk: P(touch +rr before -1) = 1 / (1 + rr)."""
    return break_even_rate(rr)


def shuffle_baseline(bars: Sequence[tuple[float, float, float]], risk_points: float, reward_points: float,
                     direction: str = "long", horizon_bars: int | None = None, max_starts: int = 2000,
                     seed: int = 293) -> dict:
    """Empirical no-skill rate: enter at (up to ``max_starts`` seeded random) bar closes of a stored series and
    count how often +reward_points trades before -risk_points. ``bars`` holds (close, high, low) per bar; the
    entry is bar i's close and the walk starts at bar i+1. A bar touching both
    levels counts as a stop (the project's stop_first labelling rule). Unresolved starts count as no-hit."""
    n_bars = len(bars)
    if risk_points <= 0 or reward_points <= 0 or n_bars < 3:
        return {"p": None, "starts": 0, "hits": 0, "method": "shuffle"}
    sign = 1.0 if direction.lower() in ("long", "buy", "ce") else -1.0
    idx = list(range(n_bars - 1))
    if len(idx) > max_starts:
        idx = random.Random(seed).sample(idx, max_starts)
    hits = starts = 0
    for i in idx:
        entry = bars[i][0]
        stop, target = entry - sign * risk_points, entry + sign * reward_points
        end = n_bars if horizon_bars is None else min(n_bars, i + 1 + int(horizon_bars))
        outcome = None
        for _, high, low in bars[i + 1:end]:
            stop_hit = low <= stop if sign > 0 else high >= stop
            target_hit = high >= target if sign > 0 else low <= target
            if stop_hit:
                outcome = False
                break
            if target_hit:
                outcome = True
                break
        starts += 1
        hits += bool(outcome)
    return {"p": round(hits / starts, 4) if starts else None, "starts": starts, "hits": hits, "method": "shuffle"}


# ── expectancy, MAE / MFE ───────────────────────────────────────────────────────────────────────────────────────
def expectancy_interval(values: Sequence[float], sessions: Sequence[str] | None = None, samples: int = 2000,
                        ci_level: float = 0.95, seed: int = 293) -> dict:
    """Mean per trade with a seeded bootstrap interval; whole sessions are resampled when ``sessions`` is given
    (trades of one day are not independent), else single trades."""
    vals = [float(v) for v in values]
    if not vals:
        return {"n": 0, "mean": None, "ci": None}
    mean = sum(vals) / len(vals)
    if len(vals) < 2:
        return {"n": len(vals), "mean": round(mean, 4), "ci": None}
    means, unit = _resampled_means(vals, sessions, samples, seed)
    alpha = (1.0 - float(ci_level)) / 2.0
    lo = means[min(len(means) - 1, int(alpha * len(means)))]
    hi = means[min(len(means) - 1, int((1.0 - alpha) * len(means)))]
    return {"n": len(vals), "mean": round(mean, 4), "ci": [round(lo, 4), round(hi, 4)], "resampled": unit}


def expectancy_p_value(values: Sequence[float], sessions: Sequence[str] | None = None, samples: int = 2000,
                       seed: int = 293) -> float | None:
    """One-sided bootstrap p of "mean <= 0" from the SAME resamples as :func:`expectancy_interval` (share of
    resampled means <= 0, floor 1 / (samples + 1)). None below two values (T-831 REPLAY variant comparisons)."""
    vals = [float(v) for v in values]
    if len(vals) < 2:
        return None
    means, _ = _resampled_means(vals, sessions, samples, seed)
    return round((sum(1 for m in means if m <= 0) + 1) / (len(means) + 1), 6)


def holm(pvals: dict, alpha: float = 0.05, m: int | None = None) -> dict:
    """Holm step-down over the compared variants: {key: (adjusted p, rejected)}. Keys with p None are not tested
    (Holm 1979, Scand. J. Statist. 6:65-70: adjusted p_(i) = max over j <= i of min(1, (m - j + 1) p_(j))).
    ``m``: the family size when it is larger than ``pvals`` (tries counted but not scored here, each at p = 1: they sort
    after every p < 1, so only the multiplier changes). Audit 13 Nov 2026: research_rules built 11.9 M p = 1 entries
    to say this (4.3 GB, ~70 s a night)."""
    items = sorted(((k, p) for k, p in pvals.items() if p is not None), key=lambda kv: (kv[1], str(kv[0])))
    m = max(len(items), int(m or 0))
    out, running, stop = {}, 0.0, False
    for i, (k, p) in enumerate(items):
        running = max(running, min(1.0, (m - i) * float(p)))
        out[k] = (round(running, 6), (not stop) and running <= alpha)
        stop = stop or running > alpha
    return out


def _resampled_means(vals: list[float], sessions: Sequence[str] | None, samples: int, seed: int
                     ) -> tuple[list[float], str]:
    """Sorted bootstrap means: whole sessions resampled when ``sessions`` has >= 2 distinct values, else trades."""
    rng = random.Random(seed)
    if sessions is not None and len(set(sessions)) >= 2:
        groups: dict[str, list[float]] = {}
        for s, v in zip(sessions, vals):
            groups.setdefault(str(s), []).append(v)
        keys = sorted(groups)
        sums = [sum(groups[k]) for k in keys]
        cnts = [len(groups[k]) for k in keys]
        m = len(keys)
        means = []
        for _ in range(int(samples)):
            pick = [rng.randrange(m) for _ in range(m)]
            total = sum(cnts[j] for j in pick)
            means.append(sum(sums[j] for j in pick) / total)
        unit = "session"
    else:
        n = len(vals)
        means = [sum(vals[rng.randrange(n)] for _ in range(n)) / n for _ in range(int(samples))]
        unit = "trade"
    means.sort()
    return means, unit


def excursion_summary(rows: Iterable[dict]) -> dict:
    """Median MAE and MFE in R, winners and losers separately (rows carry outcome, mfe_r, mae_r)."""
    rows = list(rows)
    out: dict = {}
    for name, pick in (("winners", lambda r: r.get("outcome") == "T1_BEFORE_STOP"),
                       ("losers", lambda r: r.get("outcome") == "STOP_FIRST")):
        grp = [r for r in rows if pick(r)]
        mfe = [float(r["mfe_r"]) for r in grp if r.get("mfe_r") is not None]
        mae = [float(r["mae_r"]) for r in grp if r.get("mae_r") is not None]
        out[name] = {"n": len(grp), "median_mfe_r": round(median(mfe), 3) if mfe else None,
                     "median_mae_r": round(median(mae), 3) if mae else None}
    return out


# ── the block every report carries ──────────────────────────────────────────────────────────────────────────────
def format_rate(k: float | None, n: int | None, no_skill: float | None, interval: list[float] | None = None,
                break_even_after_costs: float | None = None, min_n: int | None = None, label: str = "T1 rate") -> str:
    """The ONLY way a hit rate is turned into text. Refuses (returns an explanation, never the figure) when n is
    missing, below ``min_n`` (default from validation.yaml reporting.min_n, 30) or when there is no baseline."""
    floor = int(min_n if min_n is not None else settings()["min_n"])
    if not n:
        return f"{label}: not measurable (n=0)"
    if n < floor:
        return f"{label}: n too small (n={n}, minimum {floor}); rate not shown"
    if k is None or no_skill is None:
        return f"{label}: not shown without a no-skill baseline (n={n})"
    text = f"{label} {k / n * 100:.1f}% (n={n}"
    if interval:
        text += f", {interval[0] * 100:.0f}-{interval[1] * 100:.0f}% interval"
    text += f") vs no-skill {no_skill * 100:.1f}%"
    if break_even_after_costs is not None:
        text += f", break-even after costs {break_even_after_costs * 100:.1f}%"
    return text


def rate_block(k: float | None, n: int | None, rr: float | None = None, cost_r: float | None = None,
               no_skill: float | None = None, empirical: dict | None = None, validation: dict | None = None,
               label: str = "T1 rate") -> dict:
    """Additive ``baseline`` object for JSON endpoints: n, minimum, sufficiency, no-skill (closed form and optional
    empirical), break-even (zero cost and after costs), Wilson interval and the ready text from format_rate."""
    cfg = settings(validation)
    n = int(n or 0)
    ns = no_skill if no_skill is not None else no_skill_baseline(rr)
    interval = wilson_interval(k, n, cfg["ci_level"]) if (k is not None and n) else None
    be_costs = break_even_rate_after_costs(rr, cost_r)
    return {"n": n, "min_n": int(cfg["min_n"]), "sufficient": n >= int(cfg["min_n"]),
            "rate": round(k / n, 4) if (k is not None and n) else None,
            "interval": interval, "ci_level": cfg["ci_level"], "reward_risk": None if rr is None else round(float(rr), 3),
            "no_skill_rate": ns, "no_skill_empirical": empirical,
            "break_even_rate": break_even_rate(rr), "break_even_after_costs": be_costs,
            "text": format_rate(k, n, ns, interval, be_costs, int(cfg["min_n"]), label)}


def block_from_trades(trades: Iterable[dict], validation: dict | None = None, expectancy: bool = True) -> dict:
    """``baseline`` block for rows carrying outcome, net_rupees, risk_rupees, reward_rupees, cost_rupees, session,
    mfe_r, mae_r (the backtest and scoreboard trade shape). Only labelled trades count; median geometry is used."""
    cfg = settings(validation)
    rows = [r for r in trades if r.get("outcome") in LABELLED and r.get("net_rupees") is not None]
    k = sum(r["outcome"] == "T1_BEFORE_STOP" for r in rows)
    rr = [float(r["reward_rupees"]) / float(r["risk_rupees"]) for r in rows
          if r.get("risk_rupees") and r.get("reward_rupees") is not None and float(r["risk_rupees"]) > 0]
    cr = [c for c in (cost_in_r(r.get("cost_rupees"), r.get("risk_rupees")) for r in rows) if c is not None]
    block = rate_block(k, len(rows), median(rr) if rr else None, median(cr) if cr else None, validation=validation)
    block["excursion"] = excursion_summary(rows)
    if not expectancy:   # bulk callers (backtest stats: thousands of cells) skip the bootstrap
        return block
    nets = [float(r["net_rupees"]) for r in rows]
    block["expectancy_rupees"] = expectancy_interval(
        nets, [r.get("session") for r in rows] if all(r.get("session") for r in rows) else None,
        int(cfg["bootstrap_samples"]), float(cfg["ci_level"]), int(cfg["bootstrap_seed"]))
    if not block["sufficient"]:
        block["expectancy_rupees"]["note"] = f"n too small (n={len(rows)}, minimum {cfg['min_n']}): treat as noise"
    return block
