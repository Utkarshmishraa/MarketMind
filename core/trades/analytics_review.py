"""Owner 9 Nov 2026 ("refactor, not change"): the old Performance read's report over your OWN closed trades for one period
(today / week / month / all): the figures, the equity points, the day calendar, the booked calendar (after charges, by
trading day), the breakdowns, the trade R buckets, the rule adherence and the behaviour checks. Moved back from git
(trades/analytics.py before the 9 Nov Trades rebuild); served by GET /api/trades/analytics (trades/analytics_router.py).
Descriptive statistics of your own past trades: no prediction, no advice, never a block (D-006)."""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import shared.session
from shared.session import IST

from trades.analytics import (_num, _percentile, _r2, by_idea_type, equity_curve, holding, losing_types, low, normalise,
                              overview, streaks, wilson)
from trades.analytics_behaviour import CONFIG_VERSION, RULES, behaviour, top_fixes

METHODOLOGY = "pa-v1"
PERIODS = ("today", "week", "month", "all")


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
        "r_buckets": r_buckets(_in_period(rows, start, end)), "adherence": rule_adherence(_in_period(rows, start, end)),
        "limitations": [
            # T-2761: plain words on screen (no service names, file names or field codes)
            "Computed from your recorded trades (your fills, first in first out). Days before recording started, or "
            "days nothing was recorded, are missing, so an empty day means no trades recorded, not a confirmed zero.",
            "Net = gross minus charges; a trade whose charges are not known is left out of the net figures (and "
            "counted as charges unknown).",
            "R needs a recorded stop at entry; trades without one are counted as trade R unknown, never imputed.",
            "Descriptive statistics of your own past trades: no prediction, no model training, no advice.",
        ],
    }


# ── trade R buckets and rule adherence (owner 9 Nov 2026: were worked out in the browser, components/personal/model.js
#    rBuckets / ruleAdherence before the rebuild; the same rules, served with the report) ──
R_BUCKETS = (("lt-1", "< −1", lambda v: v < -1), ("-1-0", "−1 to 0", lambda v: -1 <= v < 0),
             ("0-1", "0 to 1", lambda v: 0 <= v < 1), ("1-2", "1 to 2", lambda v: 1 <= v < 2), ("gt2", "> 2", lambda v: v >= 2))
ADHERENCE_MIN_N = 20   # below it a rule's line says "needs n >= 20" (the old Performance note)


def _ist_day(value) -> date | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(shared.session.IST).date()
    except (TypeError, ValueError):
        return None


def _in_period(items: list[dict], start: date, end: date) -> list[dict]:
    return [i for i in items if (d := _ist_day(i.get("exit_at"))) is not None and start <= d <= end]


def _r_of(item: dict) -> float | None:
    return _num(item.get("r_net")) if _num(item.get("r_net")) is not None else _num(item.get("r_multiple"))


def r_buckets(items: list[dict]) -> dict:
    """Net trade R of each closed leg in five buckets; legs without a stop are counted apart, never imputed."""
    known = [r for r in (_r_of(i) for i in items) if r is not None]
    return {"rows": [{"key": k, "label": label, "n": sum(1 for v in known if test(v))} for k, label, test in R_BUCKETS],
            "n": len(known), "unknown": len(items) - len(known)}


def rule_adherence(items: list[dict]) -> list[dict]:
    """Kept x of n per rule over the closed legs' rule reviews (personal_rules.closed_rule_review); N/A is not counted
    and UNAVAILABLE is counted apart."""
    tally: dict[str, dict] = {}
    for i in items:
        for c in ((i.get("review") or {}).get("checks") or []):
            if not isinstance(c, dict) or not c.get("id"):
                continue
            label = str(c.get("label") or c["id"])
            label = label.split(" inside ")[0] + " inside the entry window" if " inside " in label else label
            row = tally.setdefault(c["id"], {"id": c["id"], "label": label, "kept": 0, "n": 0, "unavailable": 0,
                                             "min_n": ADHERENCE_MIN_N})
            status = c.get("status")
            row["kept"] += status == "KEPT"
            row["n"] += status in ("KEPT", "BROKEN")
            row["unavailable"] += status == "UNAVAILABLE"
    return list(tally.values())
