"""Personal trading analytics (T-353, D-010): metrics and behaviour checks over the user's OWN stored closed trades.

Pure functions over normalised closed-trade rows (the Tracker's `_closed_view` shape: gross_pnl, net_pnl, costs,
r_multiple, entry_at, exit_at, lots, underlying, option_type, product, expiry, hold_minutes ...). Definitions follow
docs/designs/T-353-personal-analytics.md §3-4. Rules:
  * every metric carries its `n`; below its minimum sample the value is null with reason LOW_SAMPLE and `min_n`;
  * unknown stays unknown (null), never 0; nothing is imputed (R needs a recorded stop);
  * analytics describe the past: they approve nothing, raise no alert and train no model;
  * no broker call, no network, no randomness without a fixed seed.
"""
from __future__ import annotations

import json
import math
import random
import statistics
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from hashlib import sha256
from typing import Any, Iterable

import shared.session

from shared.session import IST
METHODOLOGY = "pa-v1"
CAPTION = "A pattern in your records, not a diagnosis. Correlation only; small samples mislead."

# Minimum samples (design §3) and behaviour-check thresholds (design §4). Versioned by hash; a change is visible.
RULES: dict[str, Any] = {
    "min_n": {"headline": 20, "side": 5, "bucket": 5, "equity": 2, "frequency_days": 5, "concentration": 10},
    "bootstrap": {"resamples": 2000, "seed": 20261006},
    "revenge": {"window_minutes": 30, "lots_multiple": 1.5, "min_losing_exits_followed": 10},
    "disposition": {"min_each_side": 10},
    "overtrading": {"percentile": 90, "min_sessions": 20},
    "opening": {"minutes": 5, "min_flagged": 10},        # T-492: first N minutes after the schedule open (09:15)
    "late_day": {"after": "14:45", "min_flagged": 10},
    "oversizing": {"lots_multiple": 2.0, "window": 60, "min_flagged": 5, "min_total": 30},
    "stop_discipline": {"worse_than_stop_r": 0.25, "min_with_stops": 10},
}
CONFIG_VERSION = sha256(json.dumps(RULES, sort_keys=True).encode()).hexdigest()[:12]
PERIODS = ("today", "week", "month", "all")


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


def _brief(t: dict) -> dict:
    return {"id": t["id"], "name": t["name"], "entry_at": t["entry_at"].isoformat() if t["entry_at"] else None,
            "exit_at": t["exit_at"].isoformat(), "pnl": t["pnl"], "lots": t["lots"], "r": t["r"]}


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
        out["profit_factor"] = low(decided, m["headline"])
    out["expectancy"] = ({"value": _r2(statistics.fmean(pnl)), "ci95": bootstrap_ci(pnl), "n": len(pnl)}
                         if len(pnl) >= m["headline"] else low(len(pnl), m["headline"]))
    rs = [t["r"] for t in trades if t["r"] is not None]
    r_unknown = len(trades) - len(rs)
    out["expectancy_r"] = ({"value": _r2(statistics.fmean(rs)), "ci95": bootstrap_ci(rs), "n": len(rs),
                            "r_unknown": r_unknown} if len(rs) >= m["headline"]
                           else low(len(rs), m["headline"], r_unknown=r_unknown))
    return out


def equity_curve(trades: list[dict]) -> tuple[list[dict], dict]:
    """Realised equity in exit-time order (start 0), drawdown below the running peak, and the max drawdown with its
    peak / trough / recovery times."""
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


def calendar(trades: list[dict], start: date, end: date) -> list[dict]:
    """One cell per calendar day in the period that has trades. Capture coverage per day is NOT recorded yet
    (design §2.1 capture_runs, T-353b), so a day without trades is NO_TRADES_RECORDED, never 'MISSING' and never 0."""
    by_day: dict[str, list[dict]] = defaultdict(list)
    for t in trades:
        by_day[t["exit_at"].date().isoformat()].append(t)
    cells = []
    for day, rows in sorted(by_day.items()):
        if not start.isoformat() <= day <= end.isoformat():
            continue
        priced = [t["pnl"] for t in rows if t["pnl"] is not None]
        cells.append({"date": day, "net_pnl": _r2(sum(priced)) if len(priced) == len(rows) else None,
                      "n_trades": len(rows), "n_unknown": len(rows) - len(priced), "status": "RECORDED"})
    return cells


BOOKED_FROM_FILLS = "FILLS"
BOOKED_FROM_CLOSED_TRADES = "CLOSED_TRADES"
OPEN_TODAY_LABEL = "open legs now, not booked"


def booked_calendar(trades: list[dict], booked: dict[str, dict] | None, start: date, end: date,
                    open_day: dict | None = None) -> dict:
    """T-3089 (owner 6 Nov): the Trades calendar: per day the P&L BOOKED that day after charges (fills_basis.booked_by_day:
    every sell on its own day, part-sales included), each month's total the sum of its cells. A closed trade with no
    exit in the stored fills on its exit day (before fills were recorded, a capture that missed them) keeps its old
    closed-trade value, counted in ``n_older`` and labelled; one with no known value is ``n_unpriced``, never 0. A day
    with an unknown price shows the known part. ``open_today`` (the positions read's open P&L from each leg's entry) is
    a separate figure of today only. Other analytics figures (overview, equity, breakdowns) stay per closed trade."""
    in_range = lambda day: start.isoformat() <= day <= end.isoformat()  # noqa: E731 - small local test
    days = {day: {**{k: v for k, v in cell.items() if k != "sold"}, "n_older": 0}
            for day, cell in (booked or {}).items() if in_range(day)}
    for t in trades:
        day = t["exit_at"].date().isoformat()
        if not in_range(day) or f"{t['tradingsymbol']}|{t['product']}" in ((booked or {}).get(day) or {}).get("sold", ()):
            continue
        cell = days.setdefault(day, {"gross": 0.0, "charges": 0.0, "n_sells": 0, "n_part_sales": 0, "n_unpriced": 0,
                                     "n_charges_unknown": 0, "n_older": 0})
        if t["gross"] is None or t["net"] is None:
            cell["n_unpriced"] += 1
            continue
        cell["gross"] = round(cell["gross"] + t["gross"], 2)
        cell["charges"] = round(cell["charges"] + t["gross"] - t["net"], 2)
        cell["n_sells"] += 1
        cell["n_older"] += 1
    cells = [{"date": day, **cell, "net_pnl": round(cell["gross"] - cell["charges"], 2),
              "source": BOOKED_FROM_CLOSED_TRADES if cell["n_older"] and cell["n_older"] == cell["n_sells"]
              else BOOKED_FROM_FILLS} for day, cell in sorted(days.items())]
    months: dict[str, dict] = {}
    for cell in cells:
        month = months.setdefault(cell["date"][:7], {"month": cell["date"][:7], "gross": 0.0, "charges": 0.0,
                                                     "net_pnl": 0.0, "n_unpriced": 0, "days": 0})
        for name in ("gross", "charges", "net_pnl"):
            month[name] = round(month[name] + cell[name], 2)
        month["n_unpriced"] += cell["n_unpriced"]
        month["days"] += 1
    value = _num((open_day or {}).get("unrealised_since_entry"))
    return {"days": cells, "months": [months[m] for m in sorted(months)],
            "state": "NO_FILLS" if booked is None else "OK",
            "reason": "your recorded fills could not be read now: closed trades only, part-sales missing"
            if booked is None else None,
            "open_today": None if not (open_day or {}).get("date") or not (open_day or {}).get("open_legs") else
            {"date": open_day["date"], "gross": value, "open_legs": open_day["open_legs"], "label": OPEN_TODAY_LABEL}}


def streaks(trades: list[dict]) -> dict:
    seq =[("W" if t["pnl"] > 0 else "L") for t in trades if t["pnl"] is not None and t["pnl"] != 0]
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


# ── breakdowns ───────────────────────────────────────────────────────────────────────────────────────────────

def _tod(t: dict) -> str | None:
    e = t["entry_at"]
    if e is None:
        return None
    minutes = e.hour * 60 + e.minute
    opened = shared.session.session_open_at(e.date())      # T-492: open from config/session_schedule.yaml
    if opened is None:
        return None
    start = opened.hour * 60 + opened.minute
    if minutes < start:
        return f"pre-{opened:%H:%M}"
    b = start + (minutes - start) // 15 * 15
    return f"{b // 60:02d}:{b % 60:02d}"


def _dte(t: dict) -> str | None:
    if not t["expiry"] or t["entry_at"] is None:
        return None
    try:
        d = (date.fromisoformat(str(t["expiry"])[:10]) - t["entry_at"].date()).days
    except ValueError:
        return None
    return "0" if d <= 0 else "1" if d == 1 else "2-3" if d <= 3 else "4-7" if d <= 7 else ">7"


def _lots_bucket(t: dict) -> str | None:
    lots = t["lots"]
    return None if lots is None else "1" if lots <= 1 else "2-3" if lots <= 3 else "4+"


WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
DIMENSIONS = {
    "time_of_day": _tod,
    "weekday": lambda t: WEEKDAYS[t["entry_at"].weekday()] if t["entry_at"] else None,
    "underlying": lambda t: t["underlying"],
    "option_type": lambda t: t["option_type"],
    "product": lambda t: t["product"],
    "dte_bucket": _dte,
    "lots": _lots_bucket,
}


def _bucket_row(key: str, rows: list[dict]) -> dict:
    priced = [t["pnl"] for t in rows if t["pnl"] is not None]
    w = sum(1 for p in priced if p > 0)
    decided = sum(1 for p in priced if p != 0)
    lowflag = len(priced) < RULES["min_n"]["bucket"]
    return {"key": key, "n": len(rows), "n_priced": len(priced), "net_pnl": _r2(sum(priced)) if priced else None,
            "win_rate": None if lowflag or not decided else round(w / decided, 4),
            "win_rate_ci95": None if lowflag else wilson(w, decided),
            "expectancy": None if lowflag else _r2(statistics.fmean(priced)), "low_sample": lowflag}


def _day_context(trades: list[dict]) -> list[dict]:
    """T-460 (06 iii, expert panel Q2): each trade gets its number in the IST day (by entry time) and whether it was
    entered within 30 minutes after a LOSING exit the same day. Unknown entry time stays unknown."""
    def local(d):
        return d.astimezone(IST) if d is not None and d.tzinfo else d
    by_day: dict = defaultdict(list)
    for t in trades:
        if t["entry_at"] is not None:
            by_day[local(t["entry_at"]).date()].append(t)
    ctx = {}
    for day_trades in by_day.values():
        day_trades.sort(key=lambda t: (t["entry_at"], str(t["id"])))
        for n, t in enumerate(day_trades, 1):
            entry = t["entry_at"]
            losses = [o for o in day_trades if o is not t and o["pnl"] is not None and o["pnl"] < 0
                      and o["exit_at"] is not None and o["exit_at"] <= entry
                      and (entry - o["exit_at"]).total_seconds() < 1800]
            ctx[id(t)] = ("1-5" if n <= 5 else "6-15" if n <= 15 else "16+", "yes" if losses else "no")
    return [{**t, "_trade_no": ctx.get(id(t), (None, None))[0], "_after_loss": ctx.get(id(t), (None, None))[1]}
            for t in trades]


# Context dimensions: the keys are filled by _day_context(), which breakdowns() runs before grouping.
DIMENSIONS["trade_no_of_day"] = lambda t: t.get("_trade_no")
DIMENSIONS["after_loss_30m"] = lambda t: t.get("_after_loss")


def breakdowns(trades: list[dict]) -> dict:
    out = {}
    trades = _day_context(trades)
    for name, fn in DIMENSIONS.items():
        groups: dict[str, list[dict]] = defaultdict(list)
        for t in trades:
            k = fn(t)
            groups[k if k is not None else "unknown"].append(t)
        rows = [_bucket_row(k, v) for k, v in groups.items()]
        if name in ("time_of_day", "lots", "dte_bucket", "after_loss_30m"):
            out[name] = sorted(rows, key=lambda r: r["key"])
        elif name == "trade_no_of_day":
            out[name] = sorted(rows, key=lambda r: ["1-5", "6-15", "16+", "unknown"].index(r["key"]))
        else:
            out[name] = sorted(rows, key=lambda r: (WEEKDAYS.index(r["key"]) if r["key"] in WEEKDAYS else 9, -r["n"],
                                                    r["key"]))
    return out


def frequency(trades: list[dict]) -> dict:
    per_day: dict[str, int] = defaultdict(int)
    for t in trades:
        if t["entry_at"]:
            per_day[t["entry_at"].date().isoformat()] += 1
    if len(per_day) < RULES["min_n"]["frequency_days"]:
        return low(len(per_day), RULES["min_n"]["frequency_days"])
    counts = sorted(per_day.values())
    return {"median_per_day": statistics.median(counts), "max_per_day": counts[-1], "n": len(per_day)}


# ── behaviour checks ("what to fix") ───────────────────────────────────────────────────────────────────────────

def _finding(cid: str, title: str, rule: str, flagged: list[dict], base: list[dict], status: str = "OK",
             have: int | None = None, need: int | None = None, extra: dict | None = None) -> dict:
    out = {"id": cid, "title": title, "rule": rule, "config_version": CONFIG_VERSION, "caption": CAPTION,
           "status": status, "n_base": len(base), "n_flagged": len(flagged)}
    if status != "OK":
        out.update(have=have, need=need, impact_inr=None, effect=None, trades=[])
        return out
    flagged_ids = {t["id"] for t in flagged}
    rest = [t["pnl"] for t in base if t["id"] not in flagged_ids and t["pnl"] is not None]
    fp = [t["pnl"] for t in flagged if t["pnl"] is not None]
    exp_f = statistics.fmean(fp) if fp else None
    exp_r = statistics.fmean(rest) if rest else None
    impact = (sum(fp) - (exp_r or 0.0) * len(fp)) if fp else None
    out.update(effect={"expectancy_flagged": _r2(exp_f), "n_flagged_priced": len(fp), "expectancy_rest": _r2(exp_r),
                       "n_rest": len(rest), "sum_flagged": _r2(sum(fp)) if fp else None},
               impact_inr=_r2(impact), trades=[_brief(t) for t in flagged], **(extra or {}))
    return out


def _hhmm(text: str) -> time:
    return time.fromisoformat(text)


def behaviour(trades: list[dict]) -> list[dict]:
    rules = RULES
    priced = [t for t in trades if t["pnl"] is not None]
    lots_known = [t["lots"] for t in trades if t["lots"] is not None]
    median_lots = statistics.median(lots_known) if lots_known else None
    out = []

    # Revenge: entry within N min after a losing exit on the same day, with lots > k x median lots.
    rv = rules["revenge"]
    by_entry = sorted([t for t in trades if t["entry_at"]], key=lambda t: t["entry_at"])
    losing_exits = [t for t in priced if t["pnl"] < 0]
    followed, flagged = 0, []
    for loss in losing_exits:
        nxt = [t for t in by_entry if t["entry_at"] >= loss["exit_at"]
               and t["entry_at"].date() == loss["exit_at"].date() and t["id"] != loss["id"]]
        if nxt:
            followed += 1
        for t in nxt:
            if (t["entry_at"] - loss["exit_at"]) <= timedelta(minutes=rv["window_minutes"]) and median_lots \
                    and t["lots"] is not None and t["lots"] > rv["lots_multiple"] * median_lots and t not in flagged:
                flagged.append(t)
    rule = (f"entry within {rv['window_minutes']} min after a losing exit the same day with lots > "
            f"{rv['lots_multiple']}x your median ({median_lots if median_lots is not None else '—'})")
    if followed < rv["min_losing_exits_followed"]:
        out.append(_finding("REVENGE", "Bigger entries right after a loss", rule, [], trades, "LOW_SAMPLE", followed,
                            rv["min_losing_exits_followed"]))
    else:
        out.append(_finding("REVENGE", "Bigger entries right after a loss", rule, flagged, trades,
                            extra={"losing_exits_followed": followed}))

    # Averaging down needs each add's price vs the running average; the stored leg keeps order values, not
    # per-fill prices with sides, so it is not measurable yet (never guessed).
    out.append({**_finding("AVERAGING_DOWN", "Adding to a losing position",
                           "add price worse than the position's running average (long)", [], trades,
                           "NOT_MEASURABLE", 0, 5), "reason": "per-fill prices are not stored with each closed leg yet"})

    # Disposition: losers held longer than winners (median ratio > 1, bootstrap CI excluding 1).
    ds = rules["disposition"]
    w_h = [t["hold"] for t in priced if t["pnl"] > 0 and t["hold"] is not None]
    l_h = [t["hold"] for t in priced if t["pnl"] < 0 and t["hold"] is not None]
    rule = "median holding time of losers / winners > 1.0 with the bootstrap 95% CI above 1"
    if min(len(w_h), len(l_h)) < ds["min_each_side"]:
        out.append(_finding("DISPOSITION", "Holding losers longer than winners", rule, [], trades, "LOW_SAMPLE",
                            min(len(w_h), len(l_h)), ds["min_each_side"]))
    else:
        ratio = statistics.median(l_h) / statistics.median(w_h) if statistics.median(w_h) else None
        rng = random.Random(rules["bootstrap"]["seed"])
        boots = []
        for _ in range(rules["bootstrap"]["resamples"]):
            wm = statistics.median([w_h[rng.randrange(len(w_h))] for _ in w_h])
            lm = statistics.median([l_h[rng.randrange(len(l_h))] for _ in l_h])
            if wm:
                boots.append(lm / wm)
        boots.sort()
        ci = [round(boots[int(0.025 * (len(boots) - 1))], 3), round(boots[int(0.975 * (len(boots) - 1))], 3)] \
            if boots else None
        hit = ratio is not None and ratio > 1 and ci is not None and ci[0] > 1
        med_w = statistics.median(w_h)
        flagged = [t for t in priced if hit and t["pnl"] < 0 and t["hold"] is not None and t["hold"] > med_w]
        out.append(_finding("DISPOSITION", "Holding losers longer than winners", rule, flagged, trades,
                            extra={"ratio": _r2(ratio), "ratio_ci95": ci, "detected": hit}))

    # Overtrading: days above the p90 of trades/day.
    ot = rules["overtrading"]
    per_day: dict[date, list[dict]] = defaultdict(list)
    for t in trades:
        if t["entry_at"]:
            per_day[t["entry_at"].date()].append(t)
    rule = f"days with more trades than your {ot['percentile']}th percentile of trades per day"
    if len(per_day) < ot["min_sessions"]:
        out.append(_finding("OVERTRADING", "Busy days", rule, [], trades, "LOW_SAMPLE", len(per_day),
                            ot["min_sessions"]))
    else:
        cut = _percentile(sorted(len(v) for v in per_day.values()), ot["percentile"])
        flagged = [t for v in per_day.values() if len(v) > cut for t in v]
        out.append(_finding("OVERTRADING", "Busy days", rule + f" ({cut:g})", flagged, trades,
                            extra={"threshold_trades_per_day": cut}))

    # Opening minutes / late-day entries.
    op = rules["opening"]

    def _opening_window(day: date) -> tuple[time, time] | None:
        opened = shared.session.session_open_at(day)      # T-492: the open comes from the session schedule
        return (opened.time(), (opened + timedelta(minutes=op["minutes"])).time()) if opened else None

    def _in_opening(t: dict) -> bool:
        window = _opening_window(t["entry_at"].date())
        return window is not None and window[0] <= t["entry_at"].time() < window[1]

    flagged = [t for t in trades if t["entry_at"] and _in_opening(t)]
    latest = max((t["entry_at"].date() for t in trades if t["entry_at"]), default=None)
    shown = _opening_window(latest) if latest else None
    rule = (f"entries {shown[0]:%H:%M}-{shown[1]:%H:%M} IST" if shown
            else f"entries in the first {op['minutes']} minutes after the open")
    out.append(_finding("OPENING_MINUTES", "Entries in the first minutes", rule, flagged, trades)
               if len(flagged) >= op["min_flagged"] else
               _finding("OPENING_MINUTES", "Entries in the first minutes", rule, [], trades, "LOW_SAMPLE",
                        len(flagged), op["min_flagged"]))
    ld = rules["late_day"]
    flagged = [t for t in trades if t["entry_at"] and t["entry_at"].time() > _hhmm(ld["after"])
               and t["exit_at"].date() == t["entry_at"].date()]
    rule = f"intraday entries after {ld['after']} IST"
    out.append(_finding("LATE_DAY", "Late-day entries", rule, flagged, trades)
               if len(flagged) >= ld["min_flagged"] else
               _finding("LATE_DAY", "Late-day entries", rule, [], trades, "LOW_SAMPLE", len(flagged),
                        ld["min_flagged"]))

    # Oversizing: lots > k x the median lots of the previous `window` trades (entry order).
    ov = rules["oversizing"]
    flagged = []
    sized = [t for t in by_entry if t["lots"] is not None]
    for i, t in enumerate(sized):
        prev = [p["lots"] for p in sized[max(0, i - ov["window"]):i]]
        if len(prev) >= 5 and t["lots"] > ov["lots_multiple"] * statistics.median(prev):
            flagged.append(t)
    rule = f"lots > {ov['lots_multiple']}x the median lots of your previous {ov['window']} trades"
    if len(sized) < ov["min_total"] or len(flagged) < ov["min_flagged"]:
        have, need = (len(sized), ov["min_total"]) if len(sized) < ov["min_total"] else (len(flagged), ov["min_flagged"])
        out.append(_finding("OVERSIZING", "Oversized trades", rule, [], trades, "LOW_SAMPLE", have, need))
    else:
        losses = sum(t["pnl"] for t in priced if t["pnl"] < 0)
        share = sum(t["pnl"] for t in flagged if t["pnl"] is not None and t["pnl"] < 0) / losses if losses else None
        out.append(_finding("OVERSIZING", "Oversized trades", rule, flagged, trades,
                            extra={"share_of_total_loss": _r2(share)}))

    # Stop discipline: exit worse than the recorded stop by more than x R (R <= -(1 + x)).
    sd = rules["stop_discipline"]
    with_r = [t for t in trades if t["r"] is not None]
    rule = f"exit worse than the recorded stop by more than {sd['worse_than_stop_r']}R (R < -{1 + sd['worse_than_stop_r']})"
    if len(with_r) < sd["min_with_stops"]:
        out.append(_finding("STOP_DISCIPLINE", "Exits past the stop", rule, [], trades, "LOW_SAMPLE", len(with_r),
                            sd["min_with_stops"]))
    else:
        flagged = [t for t in with_r if t["r"] < -(1 + sd["worse_than_stop_r"])]
        out.append(_finding("STOP_DISCIPLINE", "Exits past the stop", rule, flagged, with_r))
    return out


def top_fixes(findings: list[dict], k: int = 3) -> list[dict]:
    """Top findings by rupee impact (most negative first); only measured ones with a cost."""
    ranked = [f for f in findings if f["status"] == "OK" and f["n_flagged"] and f.get("impact_inr") is not None
              and f["impact_inr"] < 0]
    return sorted(ranked, key=lambda f: f["impact_inr"])[:k]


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


# ── period + report ──────────────────────────────────────────────────────────────────────────────────────────

def period_bounds(period: str, today: date) -> tuple[date, date]:
    if period == "today":
        return today, today
    if period == "week":
        return today - timedelta(days=today.weekday()), today
    if period == "month":
        return today.replace(day=1), today
    if period == "all":
        return date(2000, 1, 1), today
    raise ValueError(f"period must be one of {', '.join(PERIODS)}")


def report(rows: list[dict], start: date, end: date, period: str, basis: str = "net",
           now: datetime | None = None, costs_config_version: str | None = None,
           idea_matches: dict[str, dict] | None = None, bands: dict[str, str] | None = None,
           losing_lookback_days: float | None = None, booked: dict[str, dict] | None = None,
           open_day: dict | None = None) -> dict:
    """``rows`` may reach back before ``start``: the trade-type checklist (``losing_types``) counts its own lookback.
    ``booked`` / ``open_day``: the calendar's booked P&L by day and today's open figure (``booked_calendar``)."""
    every = normalise(rows, basis)
    trades = [t for t in every if start <= t["exit_at"].date() <= end]
    points, mdd = equity_curve(trades)
    findings = behaviour(trades)
    over = overview(trades)
    over["max_drawdown"] = mdd
    over["streaks"] = streaks(trades)
    over["holding"] = holding(trades)
    over["frequency"] = frequency(trades)
    first = min((t["exit_at"].date() for t in trades), default=None)
    return {
        "as_of": (now or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
        "period": {"name": period, "from": (first if period == "all" and first else start).isoformat(),
                   "to": end.isoformat()},
        "basis": basis, "methodology_version": METHODOLOGY, "config_version": CONFIG_VERSION,
        "costs_config_version": costs_config_version,
        "coverage": {"trades": len(trades), "sessions": len({t["exit_at"].date() for t in trades}),
                     "pnl_unknown": sum(1 for t in trades if t["pnl"] is None),
                     "r_unknown": sum(1 for t in trades if t["r"] is None),
                     "capture_runs": "NOT_RECORDED"},
        "overview": over, "equity": points,
        "calendar": calendar(trades, start if period != "all" else (first or start), end),
        "booked_calendar": booked_calendar(trades, booked, start if period != "all" else (first or start), end, open_day),
        "breakdowns": breakdowns(trades), "behaviour": findings, "fixes": top_fixes(findings),
        "by_idea_type": by_idea_type(trades, idea_matches),   # T-2512
        "losing_types": losing_types(every, idea_matches, bands, losing_lookback_days, end),   # T-993 part 3
        "limitations": [
            # T-2761: plain words on screen (no service names, file names or field codes)
            "Computed from your recorded trades (your fills, first in first out). Days before recording started, or "
            "days nothing was recorded, are missing, so an empty day means no trades recorded, not a confirmed zero.",
            "Net = gross minus charges; a trade whose charges are not known is left out of the net figures (and "
            "counted as charges unknown).",
            "R needs a recorded stop at entry; trades without one are counted as r_unknown, never imputed.",
            "Descriptive statistics of your own past trades: no prediction, no model training, no advice.",
        ],
    }
