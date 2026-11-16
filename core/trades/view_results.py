"""The Trades view's results part (owner 9 Nov 2026, Trades rebuild round 2): your last 30 days in one row of numbers
(trades, win %, net, best, worst, average hold) and, folded, the result by idea type and the trade types that lost you
money over the lookback. Built server-side from the same closed legs the closed list shows (trades.analytics is the
one computation; trades.idea_match and trades.order_history give each leg's idea and liquidity band). Facts about your
own trades only: never advice, never a block (D-006). Replaces GET /api/trades/analytics (the old Performance view)."""
from __future__ import annotations

import statistics
from datetime import date

from trades import analytics, idea_match, order_history
from trades.personal_rules import advisory_limits
from shared.contracts.numeric import parse_number


def _row(kind: str, family: str | None, tally: dict) -> dict:
    """``kind``: IDEA (``family``: the idea's family code, the web names it), OWN_CALL or THIN."""
    return {"kind": kind, "family": family, "trades": tally.get("trades"), "won": tally.get("wins"),
            "lost": tally.get("losses"), "net": parse_number(tally.get("net_pnl"))}


PERFORMANCE_FIGURES = ("net_pnl", "win_rate", "expectancy", "expectancy_r", "profit_factor", "charges")


def performance(window: list[dict]) -> dict:
    """T-3284 (owner 9 Nov 2026: the rebuild dropped them): the old Performance figures and the equity and drawdown
    chart's points, over the same closed trades as the row. Each figure carries its n (and its LOW_SAMPLE reason)."""
    over = analytics.overview(window)
    points, mdd = analytics.equity_curve(window)
    days: dict[str, dict] = {}
    for p in points:   # the old "Daily figures": the day's net, the running total at its last exit and its drawdown
        prev = days.get(p["date"])
        days[p["date"]] = {"date": p["date"], "cumulative": p["equity"], "drawdown": p["drawdown"],
                           "trades": (prev["trades"] if prev else 0) + 1}
    start = 0.0
    for d in days.values():
        d["net"], start = round(d["cumulative"] - start, 2), d["cumulative"]
    return {"figures": {k: over[k] for k in PERFORMANCE_FIGURES}, "max_drawdown": mdd,
            "streaks": analytics.streaks(window), "equity": points, "days": list(days.values()),
            "r_unknown": sum(1 for t in window if t["r"] is None)}


def results(tracker, legs: list[dict], start: date, today: date, limits: dict | None = None) -> dict:
    """``legs``: the whole closed legs of [start, today] (the closed part's read). The types table counts its own
    lookback (guardrails.yaml losing_types_lookback_days) within the legs it is given."""
    rows = analytics.normalise(legs)
    window = [t for t in rows if start <= t["exit_at"].date() <= today]
    over = analytics.overview(window)
    priced = [t["pnl"] for t in window if t["pnl"] is not None]
    holds = [t["hold"] for t in window if t["hold"] is not None]
    win = over["win_rate"]["value"]
    row = {"from": start.isoformat(), "to": today.isoformat(), "trades": over["n_trades"],
           "win_pct": None if win is None else round(win * 100, 1), "net": over["net_pnl"]["value"],
           "net_partial": over["net_pnl"]["partial_value"], "net_unknown": over["net_pnl"]["n_missing_costs"],
           "best": max(priced) if priced else None, "worst": min(priced) if priced else None,
           "avg_hold_min": round(statistics.fmean(holds), 1) if holds else None}
    with tracker.repo.connect() as conn:
        matches = idea_match.matches_for(conn, (str(t["id"]) for t in rows))
    bands = {str(leg.get("id")): order_history.leg_band(leg.get("execution")) for leg in legs}
    ideas = analytics.by_idea_type(window, matches)
    lookback = (limits if limits is not None else advisory_limits()).get("losing_types_lookback_days")
    losing = analytics.losing_types(rows, matches, bands, lookback, today)
    by_type = [_row(r["kind"], r.get("idea_type"), r) for r in ideas["rows"]]
    lost = [_row(r["type"], None, r) for r in losing.get("rows") or []]
    return {"state": "ok", "row": row, "performance": performance(window), "by_type": by_type, "not_checked": ideas["not_checked"],
            "losing": lost, "losing_days": losing.get("lookback_days"),
            "losing_help": losing.get("reason") or "Only a type whose net is below zero is listed.",
            "help": "Your closed trades of the last 30 days, after charges, from your fills."}
