"""GET /api/trades/analytics?period=today|week|month|all — your own trading analytics over the Tracker's stored closed
legs (T-353), restored 9 Nov 2026 (owner: "refactor, not change"; the period buttons, the calendar, the trade R buckets,
the rule adherence and "What to fix" of Trades > Performance).

Read-only: reads the Tracker's own closed legs through ``closed_trades`` (the same per-leg figures the closed list
shows), each leg's recorded idea match (T-2512) and liquidity band (T-993 part 3). T-3089: the calendar's booked P&L
also reads the server's stored fills (read-only GET /kite/trade-journal, never a Kite call) and the day's open figure
from the positions read. Nothing written; never advice, never a block (D-006).

Owner 10 Nov 2026 (Slow pages: Trades analytics 744 ms, budget 500 ms): served as a PREPARED part, as the Trades view.
``PreparedAnalytics`` keeps each period's last report in memory, keyed by the store's closed-trades marker and the IST day;
the tracker's change hook rebuilds the kept periods when a trade closes (price ticks never do), a report older than
REFRESH_SECONDS is served at once and refreshed behind it (today's open figure and the stored fills), and only the very
first read of a period in a process builds on the request path.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Query

from trades import analytics_review, booked_days, idea_match, order_history
from shared.contracts.kite_session import (ACCOUNT_CHOICE_PATTERN, account_ids, account_meta, account_scope,
                                           book_account)
from trades.personal_config import account_of_key
from trades.personal_rules import advisory_limits
from trades.personal_trades import IST, PersonalTracker

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability


def compute(tracker: PersonalTracker, period: str, basis: str = "net", now: datetime | None = None,
            stored_fills: dict | None = None, open_day: dict | None = None, account: str | None = None) -> dict:
    """``stored_fills``: booked_days.booked_fills (None: not readable, the calendar says so and uses the closed trades);
    ``open_day``: the day block of the positions read, for today's open-leg figure on the calendar. T-3398 (owner
    12 Nov 2026: no mixed totals): the report is ONE Kite ``account``'s (default the main book's): its closed legs, its
    stored fills and its carried records only."""
    account = account or book_account().id
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(IST).date()
    start, end = analytics_review.period_bounds(period, today)
    lookback = advisory_limits().get("losing_types_lookback_days")
    # one read of the closed legs reaching back over the period and the trade-types lookback; the report keeps the
    # period's own trades for every other figure
    first = min(start, today - timedelta(days=int(lookback))) if lookback else start
    closed = tracker.closed_trades(first, end)
    closed = {**closed, "items": [i for i in closed["items"] if account_of_key(i.get("position_key") or "") == account]}
    with tracker.repo.connect() as conn:   # T-2512: the idea each leg came from (trades/idea_match.py)
        matches = idea_match.matches_for(conn, (i.get("id") for i in closed["items"]))
    bands = {str(i.get("id")): order_history.leg_band(i.get("execution")) for i in closed["items"]}   # T-993 part 3
    body = analytics_review.report(closed["items"], start, end, period, basis, now, closed.get("costs_config_version"),
                                   idea_matches=matches, bands=bands, losing_lookback_days=lookback,
                                   booked=None if stored_fills is None else booked_days.booked_days(tracker, stored_fills, account),
                                   open_day=open_day)
    # T-993: the per-session best, close and given back; T-3432: this account's own (never the book's best against
    # another account's close)
    try:
        body["gave_back"] = tracker.gave_back_record(account, now, closed)   # T-4221: its closed column = the list
    except Exception:  # noqa: BLE001 - the card says it is not readable; the rest of the report is served
        _log.warning("analytics_gave_back_unavailable", exc_info=True)
        body["gave_back"] = None
    body["account"] = account_meta(account)   # T-3419: id, letter, label and role
    return body


def open_figure(tracker: PersonalTracker, now: datetime) -> dict | None:
    """The day block of the positions read; without it the calendar has no open figure, the rest still reads."""
    try:
        return tracker.positions(now, "open").get("day")
    except Exception:  # noqa: BLE001 - the calendar says nothing about today's open legs; the rest is served
        _log.warning("analytics_open_figure_unavailable", exc_info=True)
        return None


REFRESH_SECONDS = 60.0   # a kept report older than this is refreshed behind the read (the Trades view's stale rule)


async def build(tracker: PersonalTracker, period: str, basis: str, now: datetime, account: str) -> dict:
    """One report, as the route always built it (the stored fills, today's open figure, then the figures), of one
    Kite ``account`` (T-3398). Today's open figure is the book's day block, so a tracked account's report has none."""
    stored = await booked_days.booked_fills(tracker, now, account)
    open_day = await asyncio.to_thread(open_figure, tracker, now) if account == book_account().id else None
    return await asyncio.to_thread(compute, tracker, period, basis, now, stored, open_day, account)


class PreparedAnalytics:
    """The analytics reports kept in memory per (period, basis, account), rebuilt when the closed trades change."""

    def __init__(self, tracker: PersonalTracker, clock: Callable[[], datetime] | None = None,
                 monotonic: Callable[[], float] = time.monotonic, builder=build):
        self.tracker, self.builder = tracker, builder
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic
        self.kept: dict[tuple[str, str, str], dict] = {}
        self.building: dict[tuple[str, str, str], asyncio.Task] = {}
        self.builds = 0
        self.checking: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def key(self) -> tuple:
        return (self.tracker._closed_marker(), self.clock().astimezone(IST).date())

    async def _build(self, report: tuple[str, str, str]) -> dict:
        key, now = await asyncio.to_thread(self.key), self.clock()
        body = await self.builder(self.tracker, *report[:2], now, report[2])
        self.builds += 1
        self.kept[report] = {"key": key, "body": body, "at": self.monotonic()}
        return body

    def _refresh(self, report: tuple[str, str, str]) -> asyncio.Task:
        task = self.building.get(report)
        if task is None or task.done():   # single flight per period and account
            task = asyncio.ensure_future(self._build(report))
            task.add_done_callback(_log_failure)
            self.building[report] = task
        return task

    async def get(self, period: str, basis: str, account: str | None = None) -> dict:
        """T-3398: ``account`` (a registered Kite account id; None = the main book's) picks whose report."""
        report = (period, basis, account or book_account().id)
        entry = self.kept.get(report)
        if entry is None or entry["key"] != await asyncio.to_thread(self.key):
            return await self._refresh(report)       # first read of the period, or the trades changed under it
        if self.monotonic() - entry["at"] > REFRESH_SECONDS:
            self._refresh(report)                     # served at once; today's open figure follows behind it
        return entry["body"]

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.tracker.on_change.append(self.on_change)

    def on_change(self, _reason: str) -> None:
        """The tracker changed (a pass, a tick, a plan write): the kept periods are rebuilt only when the closed trades
        or the day moved, never for a price tick."""
        loop = self._loop
        if loop is None:
            return
        loop.call_soon_threadsafe(self._check_changed)

    def _check_changed(self) -> None:
        if self.kept and (self.checking is None or self.checking.done()):
            self.checking = asyncio.ensure_future(self._rebuild_changed())
            self.checking.add_done_callback(_log_failure)

    async def _rebuild_changed(self) -> None:
        # T-4204 (live 9 Dec 2026, "_closed_marker took 7.1 s ... thread MainThread"): the marker is six SQLite reads;
        # on the event loop they held every other answer of the service while the store was busy
        key = await asyncio.to_thread(self.key)
        for report, entry in list(self.kept.items()):
            if entry["key"] != key:
                self._refresh(report)


def _log_failure(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        _log.warning("trades_analytics_build_failed error=%s", type(task.exception()).__name__)


def analytics_router(prepared: PreparedAnalytics) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/analytics")
    async def personal_analytics(period: str = Query(default="month", pattern="^(today|week|month|all)$"),
                                 basis: str = Query(default="net", pattern="^(net|gross)$"),
                                 account: str | None = Query(default=None, pattern=ACCOUNT_CHOICE_PATTERN)) -> dict[str, Any]:
        """Metrics with n, intervals and minimum samples; behaviour checks with their rule and flagged trades.
        T-3398: one Kite account's report. T-3419: ``account`` a | b | both (or a registered id; default the main
        book's); both = each account's own report side by side under ``accounts`` (never one mixed report)."""
        try:
            ids = account_scope(account)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        choices = [account_meta(a) for a in account_ids()]
        try:
            reports = [await prepared.get(period, basis, a) for a in ids]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if len(ids) == 1:
            return {**reports[0], "account_choices": choices}
        return {"period": period, "basis": basis, "accounts": reports, "account_choices": choices}

    return router

