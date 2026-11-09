"""GET /api/trades/analytics?period=today|week|month|all — your own trading analytics over the Tracker's stored closed
legs (T-353), restored 9 Nov 2026 (owner: "refactor, not change"; the period buttons, the calendar, the trade R buckets,
the rule adherence and "What to fix" of Trades > Performance).

Read-only: reads the Tracker's own closed legs through ``closed_trades`` (the same per-leg figures the closed list
shows), each leg's recorded idea match (T-2512) and liquidity band (T-993 part 3). T-3089: the calendar's booked P&L
also reads the server's stored fills (read-only GET /kite/trade-journal, never a Kite call) and the day's open figure
from the positions read. Nothing written; never advice, never a block (D-006).
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from trades import analytics_review, booked_days, idea_match, order_history
from trades.personal_rules import advisory_limits
from trades.personal_trades import IST, PersonalTracker

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def compute(tracker: PersonalTracker, period: str, basis: str = "net", now: datetime | None = None,
            stored_fills: dict | None = None, open_day: dict | None = None) -> dict:
    """``stored_fills``: booked_days.booked_fills (None: not readable, the calendar says so and uses the closed trades);
    ``open_day``: the day block of the positions read, for today's open-leg figure on the calendar."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    start, end = analytics_review.period_bounds(period, today)
    lookback = advisory_limits().get("losing_types_lookback_days")
    # one read of the closed legs reaching back over the period and the trade-types lookback; the report keeps the
    # period's own trades for every other figure
    first = min(start, today - timedelta(days=int(lookback))) if lookback else start
    closed = tracker.closed_trades(first, end)
    with tracker.repo.connect() as conn:   # T-2512: the idea each leg came from (trades/idea_match.py)
        matches = idea_match.matches_for(conn, (i.get("id") for i in closed["items"]))
    bands = {str(i.get("id")): order_history.leg_band(i.get("execution")) for i in closed["items"]}   # T-993 part 3
    body = analytics_review.report(closed["items"], start, end, period, basis, now, closed.get("costs_config_version"),
                                   idea_matches=matches, bands=bands, losing_lookback_days=lookback,
                                   booked=None if stored_fills is None else booked_days.booked_days(tracker, stored_fills),
                                   open_day=open_day)
    # T-993: the per-session best, close and given back (keep_gains.gave_back_sessions, served with the day block)
    body["gave_back"] = (open_day or {}).get("gave_back_sessions") if isinstance(open_day, dict) else None
    return body


def open_figure(tracker: PersonalTracker, now: datetime) -> dict | None:
    """The day block of the positions read; without it the calendar has no open figure, the rest still reads."""
    try:
        return tracker.positions(now, "open").get("day")
    except Exception:  # noqa: BLE001 - the calendar says nothing about today's open legs; the rest is served
        _log.warning("analytics_open_figure_unavailable", exc_info=True)
        return None


def analytics_router(tracker: PersonalTracker) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/analytics")
    async def personal_analytics(period: str = Query(default="month", pattern="^(today|week|month|all)$"),
                                 basis: str = Query(default="net", pattern="^(net|gross)$")) -> dict[str, Any]:
        """Metrics with n, intervals and minimum samples; behaviour checks with their rule and flagged trades."""
        try:
            now = datetime.now(timezone.utc)
            stored = await booked_days.booked_fills(tracker, now)
            open_day = await asyncio.to_thread(open_figure, tracker, now)
            return await asyncio.to_thread(compute, tracker, period, basis, now, stored, open_day)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router

