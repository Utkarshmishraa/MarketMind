"""GET /api/trades/analytics — personal trading analytics over the Tracker's stored closed legs (T-353).

Read-only: reads the Tracker's own `personal_positions` table through `PersonalTracker.closed_trades` (the same
per-leg figures the closed-trades table shows) and each leg's recorded idea match (`personal_idea_match`, T-2512) and liquidity band (T-993 part 3). T-3089: the calendar's booked P&L also reads the server's stored fills (read-only
GET /kite/trade-journal, never a Kite call) and the day's open figure from the shared positions read. Nothing written.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from trades import analytics, idea_match, order_history
from trades.personal_rules import advisory_limits
from trades.personal_trades import IST, PersonalTracker

_log = logging.getLogger(__name__)


def compute(tracker: PersonalTracker, period: str, basis: str = "net", now: datetime | None = None,
            stored_fills: dict | None = None, open_day: dict | None = None) -> dict:
    """``stored_fills``: PersonalTracker.booked_fills (None: not readable, the calendar says so and uses the closed
    trades); ``open_day``: the day block of the positions read, for today's open-leg figure on the calendar."""
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    start, end = analytics.period_bounds(period, today)
    if PersonalTracker._adv_limits is None:
        PersonalTracker._adv_limits = advisory_limits()
    lookback = PersonalTracker._adv_limits.get("losing_types_lookback_days")
    # one read of the closed legs reaching back over the period and the T-993 checklist's lookback; report() keeps the
    # period's own trades for every other figure
    first = min(start, today - timedelta(days=int(lookback))) if lookback else start
    closed = tracker.closed_trades(first, end)
    with tracker.repo.connect() as conn:   # T-2512: the idea each leg came from (trades/idea_match.py)
        matches = idea_match.matches_for(conn, (i.get("id") for i in closed["items"]))
    bands = {str(i.get("id")): order_history.leg_band(i.get("execution")) for i in closed["items"]}   # T-993 part 3
    return analytics.report(closed["items"], start, end, period, basis, now, closed.get("costs_config_version"),
                            idea_matches=matches, bands=bands, losing_lookback_days=lookback,
                            booked=None if stored_fills is None else tracker.booked_days(stored_fills),
                            open_day=open_day)


async def open_figure(tracker: PersonalTracker) -> dict | None:
    """The day block of the positions read; without it the calendar has no open figure, the rest of the page still reads."""
    try:
        return json.loads(await tracker.shared_positions("open")).get("day")
    except Exception:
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
            stored = await tracker.booked_fills(now)
            open_day = await open_figure(tracker)
            return await asyncio.to_thread(compute, tracker, period, basis, now, stored, open_day)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    return router
