"""Personal trading analytics (T-353, D-010): metrics over the user's OWN stored closed trades. Owner 9 Nov 2026: the
Trades view's results part (trades/view_results.py) is the one reader; the old Performance read and its calendar,
breakdowns and behaviour checks were deleted with GET /api/trades/analytics. T-3284: the equity curve, max drawdown
and streaks are back (the results part's Performance figures and the equity and drawdown chart).

Pure functions over normalised closed-trade rows (the Tracker's `_closed_view` shape: gross_pnl, net_pnl, costs,
r_multiple, entry_at, exit_at, lots, underlying, option_type, product, expiry, hold_minutes ...). Definitions follow
docs/designs/T-353-personal-analytics.md §3-4. Rules:
  * every metric carries its `n`; below its minimum sample the value is null with reason LOW_SAMPLE and `min_n`
    (owner 12 Nov 2026: the Trades figures also carry the early figure as `provisional_value`, shown with an
    "early" mark; the LOW_SAMPLE flag stays);
  * unknown stays unknown (null), never 0; nothing is imputed (R needs a recorded stop);
  * analytics describe the past: they approve nothing, raise no alert and train no model;
  * no broker call, no network, no randomness without a fixed seed.
"""
from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

from shared.session import IST

# Minimum samples (design §3) and the bootstrap's fixed resamples and seed.
RULES: dict[str, Any] = {
    "min_n": {"headline": 20, "side": 5, "equity": 2},
    "bootstrap": {"resamples": 2000, "seed": 20261006},
}


# ── small helpers ────────────────────────────────────────────────────────────────────────────────────────────────

def _num(v) -> float | None:
    if v is None or isinstance(v, bool):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def _dt(v) -> datetime | None:
    if not v:
        return None
    try:
        d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).astimezone(IST)


def _r2(v: float | None) -> float | None:
    return None if v is None else round(v, 2)


def low(n: int, min_n: int, **extra) -> dict:
    return {"value": None, "n": n, "reason": "LOW_SAMPLE", "min_n": min_n, **extra}


def wilson(k: int, n: int, z: float = 1.96) -> list[float] | None:
    """Wilson score 95% interval for k successes in n trials."""
    if n <= 0:
        return None
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def bootstrap_ci(values: list[float], stat=statistics.fmean, resamples: int | None = None,
                 seed: int | None = None) -> list[float] | None:
    """Percentile bootstrap 95% CI with a fixed seed (deterministic)."""
    if len(values) < 2:
        return None
    rng = random.Random(RULES["bootstrap"]["seed"] if seed is None else seed)
    b = resamples or RULES["bootstrap"]["resamples"]
    n = len(values)
    stats = sorted(stat([values[rng.randrange(n)] for _ in range(n)]) for _ in range(b))
    return [round(stats[int(0.025 * (b - 1))], 4), round(stats[int(0.975 * (b - 1))], 4)]


def _percentile(sorted_vals: list[float], q: float) -> float:
    """Linear interpolation percentile (q in 0..100) of an ascending list."""
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = (len(sorted_vals) - 1) * q / 100
    lo = math.floor(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


# ── normalisation ─────────────────────────────────────────────────────────────────────────────────────────────

def normalise(rows: Iterable[dict], basis: str = "net") -> list[dict]:
    """Closed-trade rows -> analysis rows sorted by exit time. `pnl` is the basis figure (net or gross); a row whose
    basis figure is unknown keeps pnl None and is excluded from P&L metrics (counted)."""
    out = []
    for r in rows:
        exit_at, entry_at = _dt(r.get("exit_at")), _dt(r.get("entry_at"))
        if exit_at is None:
            continue
        gross, net = _num(r.get("gross_pnl")), _num(r.get("net_pnl"))
        costs = r.get("costs")
        cost = _num(costs.get("total")) if isinstance(costs, dict) else _num(costs)
        out.append({
            "id": r.get("id"), "name": r.get("name") or r.get("tradingsymbol"), "tradingsymbol": r.get("tradingsymbol"),
            "entry_at": entry_at, "exit_at": exit_at, "gross": gross, "net": net, "cost": cost,
            "pnl": net if basis == "net" else gross, "r": _num(r.get("r_multiple")),
            "lots": _num(r.get("lots")), "quantity": _num(r.get("quantity")),
            "underlying": r.get("underlying") or "—", "option_type": r.get("option_type") or (r.get("kind") or "—"),
            "product": r.get("product") or "—", "kind": r.get("kind"), "expiry": r.get("expiry"),
            "hold": _num(r.get("hold_minutes")), "side": r.get("side"), "carried": bool(r.get("carried")),
        })
    out.sort(key=lambda t: (t["exit_at"], str(t["id"])))
    return out


# ── overview metrics ─────────────────────────────────────────────────────────────────────────────────────────────

def overview(trades: list[dict]) -> dict:
    m = RULES["min_n"]
    priced = [t for t in trades if t["pnl"] is not None]
    pnl = [t["pnl"] for t in priced]
    wins, losses = [p for p in pnl if p > 0], [p for p in pnl if p < 0]
    decided = len(wins) + len(losses)
    gross = [t["gross"] for t in trades if t["gross"] is not None]
    net_known = [t["net"] for t in trades if t["net"] is not None]
    costs = [t["cost"] for t in trades if t["cost"] is not None]
    out: dict[str, Any] = {"n_trades": len(trades), "n_priced": len(priced), "n_excluded": len(trades) - len(priced)}
    out["gross_pnl"] = {"value": _r2(sum(gross)) if gross else None, "n": len(gross),
                        "n_unknown": len(trades) - len(gross)}
    # net only when EVERY trade's charges are known (design: "n of N with costs"); otherwise null + counts
    out["net_pnl"] = {"value": _r2(sum(net_known)) if net_known and len(net_known) == len(trades) else None,
                      "n": len(net_known), "n_missing_costs": len(trades) - len(net_known),
                      "partial_value": _r2(sum(net_known)) if net_known else None}
    out["charges"] = {"value": _r2(sum(costs)) if costs else None, "n": len(costs),
                      "drag_pct_of_gross": _r2(100 * sum(costs) / sum(abs(g) for g in gross))
                      if costs and gross and sum(abs(g) for g in gross) else None}
    out["win_rate"] = {"value": round(len(wins) / decided, 4) if decided else None, "ci95": wilson(len(wins), decided),
                       "n": decided, "flat": len(pnl) - decided, "headline": decided >= m["headline"],
                       "min_n": m["headline"]}
    out["avg_win"] = {"value": _r2(statistics.fmean(wins)), "n": len(wins)} if len(wins) >= m["side"] \
        else low(len(wins), m["side"])
    out["avg_loss"] = {"value": _r2(statistics.fmean(losses)), "n": len(losses)} if len(losses) >= m["side"] \
        else low(len(losses), m["side"])
    if len(wins) >= m["side"] and len(losses) >= m["side"]:
        out["payoff_ratio"] = {"value": _r2(statistics.fmean(wins) / abs(statistics.fmean(losses))), "n": decided}
    else:
        out["payoff_ratio"] = low(min(len(wins), len(losses)), m["side"])
    if decided >= m["headline"]:
        out["profit_factor"] = ({"value": _r2(sum(wins) / abs(sum(losses))), "n": decided} if losses
                                else {"value": None, "n": decided, "reason": "NO_LOSSES"})
    else:
        out["profit_factor"] = low(decided, m["headline"],
                                   provisional_value=_r2(sum(wins) / abs(sum(losses))) if losses else None)
    out["expectancy"] = ({"value": _r2(statistics.fmean(pnl)), "ci95": bootstrap_ci(pnl), "n": len(pnl)}
                         if len(pnl) >= m["headline"]
                         else low(len(pnl), m["headline"], provisional_value=_r2(statistics.fmean(pnl)) if pnl else None))
    rs = [t["r"] for t in trades if t["r"] is not None]
    r_unknown = len(trades) - len(rs)
    out["expectancy_r"] = ({"value": _r2(statistics.fmean(rs)), "ci95": bootstrap_ci(rs), "n": len(rs),
                            "r_unknown": r_unknown} if len(rs) >= m["headline"]
                           else low(len(rs), m["headline"], r_unknown=r_unknown,
                                    provisional_value=_r2(statistics.fmean(rs)) if rs else None))
    return out


def equity_curve(trades: list[dict]) -> tuple[list[dict], dict]:
    """Realised equity in exit-time order (start 0), drawdown below the running peak, and the max drawdown with its
    peak / trough / recovery times. T-3284 (owner 9 Nov 2026): restored from the old Performance read for the Trades
    view's results part (the equity and drawdown chart)."""
    priced = [t for t in trades if t["pnl"] is not None]
    if len(priced) < RULES["min_n"]["equity"]:
        return [], low(len(priced), RULES["min_n"]["equity"])
    points, equity, peak, peak_at = [], 0.0, 0.0, None
    worst, worst_info = 0.0, None
    for t in priced:
        equity += t["pnl"]
        if equity > peak:
            peak, peak_at = equity, t["exit_at"]
        dd = equity - peak
        points.append({"at": t["exit_at"].isoformat(), "date": t["exit_at"].date().isoformat(),
                       "equity": round(equity, 2), "drawdown": round(dd, 2), "id": t["id"]})
        if dd < worst:
            worst, worst_info = dd, {"peak_at": peak_at.isoformat() if peak_at else None, "peak": round(peak, 2),
                                     "trough_at": t["exit_at"].isoformat()}
    recovered = None
    if worst_info:
        trough = worst_info["trough_at"]
        recovered = next((p["at"] for p in points if p["at"] > trough and p["equity"] >= worst_info["peak"]), None)
    mdd = {"value": round(worst, 2), "n": len(priced), **(worst_info or {"peak_at": None, "trough_at": None}),
           "recovered_at": recovered, "recovered": recovered is not None if worst_info else None}
    return points, mdd


def streaks(trades: list[dict]) -> dict:
    seq = [("W" if t["pnl"] > 0 else "L") for t in trades if t["pnl"] is not None and t["pnl"] != 0]
    best = {"W": 0, "L": 0}
    run, last = 0, None
    for s in seq:
        run = run + 1 if s == last else 1
        last = s
        best[s] = max(best[s], run)
    return {"longest_win": best["W"], "longest_loss": best["L"],
            "current": {"kind": last, "length": run} if last else None, "n": len(seq)}


def holding(trades: list[dict]) -> dict:
    def block(vals):
        if not vals:
            return {"median": None, "iqr": None, "n": 0}
        s = sorted(vals)
        return {"median": round(statistics.median(s), 1),
                "iqr": [round(_percentile(s, 25), 1), round(_percentile(s, 75), 1)], "n": len(s)}
    known = [t for t in trades if t["hold"] is not None]
    return {"all": block([t["hold"] for t in known]),
            "winners": block([t["hold"] for t in known if t["pnl"] is not None and t["pnl"] > 0]),
            "losers": block([t["hold"] for t in known if t["pnl"] is not None and t["pnl"] < 0]),
            "unit": "minutes"}


# ── results by idea type (T-2512) ─────────────────────────────────────────────────────────────────────────────────

def by_idea_type(trades: list[dict], matches: dict[str, dict] | None) -> dict:
    """Net result per idea type over the report's own trades (the same normalised rows and P&L basis as the
    overview). ``matches``: trades.idea_match.matches_for. One row per idea type (idea_type = the idea's family code;
    the web gives it its plain name), one "own_call" row for trades no idea matched, and ``not_checked`` for trades
    whose match is not recorded yet (never counted as Own call). net_pnl sums the trades with a known P&L; n_unpriced
    counts the others. Rows: the best net first, Own call last."""
    groups: dict[tuple[str, str | None], list[dict]] = defaultdict(list)
    not_checked = []
    for t in trades:
        m = (matches or {}).get(str(t["id"]))
        if m is None:
            not_checked.append(t)
        elif m.get("state") == "IDEA":
            groups[("IDEA", m.get("idea_type") or None)].append(t)
        else:
            groups[("OWN_CALL", None)].append(t)

    def row(kind: str, idea_type: str | None, rows: list[dict]) -> dict:
        r = _tally(rows)
        return {"kind": kind, "idea_type": idea_type, "trades": r["trades"], "wins": r["wins"], "losses": r["losses"],
                "net_pnl": r["net_pnl"], "n_unpriced": r["n_unpriced"]}
    rows = [row(kind, idea_type, items) for (kind, idea_type), items in groups.items()]
    rows.sort(key=lambda r: (r["kind"] == "OWN_CALL", r["net_pnl"] is None, -(r["net_pnl"] or 0), r["idea_type"] or ""))
    # T-993 part 5: the alert trades vs own calls scoreboard, the same groups summed (no second matching, same basis)
    ideas = [t for (kind, _), items in groups.items() if kind == "IDEA" for t in items]
    scoreboard = [{"kind": "IDEA", **_score(ideas)}, {"kind": "OWN_CALL", **_score(groups.get(("OWN_CALL", None), []))}]
    return {"rows": rows, "scoreboard": scoreboard, "not_checked": len(not_checked), "trades": len(trades)}


def _tally(rows: list[dict]) -> dict:
    """Trades, wins, losses, net (trades with a known P&L) and the unpriced count of a group of normalised rows."""
    priced = [t["pnl"] for t in rows if t["pnl"] is not None]
    return {"trades": len(rows), "priced": len(priced), "wins": sum(1 for p in priced if p > 0),
            "losses": sum(1 for p in priced if p < 0), "net_pnl": _r2(sum(priced)) if priced else None,
            "n_unpriced": len(rows) - len(priced)}


def _score(rows: list[dict]) -> dict:
    """T-993 part 5: a scoreboard row: trades, wins, win rate and average net over the trades with a known P&L."""
    r = _tally(rows)
    n = r["priced"]
    return {**r, "win_rate_pct": round(r["wins"] / n * 100, 1) if n else None,
            "avg_net": _r2(r["net_pnl"] / n) if n else None}


# ── trade types with a losing record (T-993 part 3) ───────────────────────────────────────────────────────────────

LOSING_TYPES_BASIS = ("your own closed trades over the lookback, on the same P&L basis as Performance. Thin contract = "
                      "the contract's recorded day volume at your entry order was below risk.yaml option_quality."
                      "min_option_volume (orders are recorded from T-977 on; a trade with no order record has no band "
                      "and is not counted as thin). Own call = no MarketMind idea matched the trade (Results by idea "
                      "type). Only a type whose net is below zero is listed.")
NOT_TOLD = [{"type": "BEFORE_TRIGGER",
             "reason": "an idea taken before it triggered cannot be told from the stored data: a trade is matched to "
                       "an idea only at or after the idea's alert, and the time a watched idea was first shown is not "
                       "recorded, so such a trade is counted as an own call"}]


def losing_types(trades: list[dict], matches: dict[str, dict] | None, bands: dict[str, str] | None,
                 lookback_days: float | None, today: date) -> dict:
    """T-993 part 3 (advisory, D-006): the trade types that lost him money over the last ``lookback_days`` calendar days
    up to ``today``: a thin contract (``bands``: position id -> THIN | LIQUID | UNKNOWN, trades.order_history.leg_band)
    and an own call (``matches``: the recorded idea match; a trade not checked yet is neither). Per type: trades, wins,
    net; only types with a net below zero are listed. Facts about his trades; never advice, never a block."""
    if lookback_days is None:
        return {"state": "UNAVAILABLE", "lookback_days": None, "from": None, "rows": [], "not_told": NOT_TOLD,
                "reason": "the lookback (guardrails.yaml losing_types_lookback_days) is not readable",
                "basis": LOSING_TYPES_BASIS}
    floor = today - timedelta(days=int(lookback_days))
    window = [t for t in trades if floor <= t["exit_at"].date() <= today]
    groups = {
        "THIN": [t for t in window if (bands or {}).get(str(t["id"])) == "THIN"],
        "OWN_CALL": [t for t in window if ((matches or {}).get(str(t["id"])) or {}).get("state") == "OWN_CALL"],
    }
    rows = [{"type": key, **_tally(items)} for key, items in groups.items()]
    rows = sorted((r for r in rows if r["net_pnl"] is not None and r["net_pnl"] < 0), key=lambda r: r["net_pnl"])
    return {"state": "OK", "lookback_days": int(lookback_days), "from": floor.isoformat(), "trades": len(window),
            "rows": rows, "not_told": NOT_TOLD,
            "band_unknown": sum(1 for t in window if (bands or {}).get(str(t["id"]), "UNKNOWN") == "UNKNOWN"),
            "not_checked": sum(1 for t in window if str(t["id"]) not in (matches or {})),
            "reason": None, "basis": LOSING_TYPES_BASIS}
