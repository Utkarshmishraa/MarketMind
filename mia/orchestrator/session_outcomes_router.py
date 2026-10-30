"""GET /api/orchestrator/session-outcomes?date= : every idea MIA triggered on a session and how it ended (T-236, R-082).
Read model only; nothing here approves, alerts or orders. Contract: orchestrator/session_outcomes.py."""
from __future__ import annotations

import asyncio
import logging
from collections import OrderedDict
from datetime import date as Date

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from market_observability.step_timing import SERVER_TIMING, StepTimer

from orchestrator import clock as clk
from orchestrator import session_outcomes
from orchestrator.ideas import personal_match
from orchestrator.http_perf import json_body
from orchestrator.read_flights import ReadFlights

_log = logging.getLogger(__name__)


def _costs() -> dict | None:
    try:
        from replay_lab.outcomes import load_costs
        return load_costs()
    except Exception as exc:   # no cost model: rupees stay null rather than guessed
        _log.warning("session_outcomes_cost_config_unavailable error=%s", type(exc).__name__)
        return None


async def _positions(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    """T-861: the Tracker's personal positions (open and closed today) for the taken-vs-not match, or (None, reason)."""
    from orchestrator.ideas import monitor
    try:
        timeout = monitor.load_monitoring()["tracker_timeout_seconds"]
    except monitor.MonitoringConfigError as exc:
        return None, f"monitoring config invalid: {exc}"
    with monitor.shared_tracker_read():   # T-2263: a read model; joins the Desk's identical Tracker read in flight
        body, reason = await monitor.tracker_positions(tracker_url, timeout)
    return (body["items"], None) if body is not None else (None, reason)


# T-2247 (live 29 Oct: 765 KB, p95 3.0 s): 64 % of the body was each row's journal `cards` (the entry cards' quote,
# risk checks and status history, 433 KB of 114 rows) which no page reads (the Desk, Day review and Evening recap read
# the row's outcome, levels, gates, rupees and the journal's taken / link / decision). They stay in the build (the
# day review and the paper ledger read them in-process) and on request: ?journal=full.
JOURNAL_FULL = "full"
# The built report is kept per (query, Tracker match inputs) with the store version it was built at. Inside
# KEEP_SECONDS on the same version a repeat read (a 60 s Desk poll, a tab opened) skips the build and the 0.4 s encode.
# Technical window, the T-1564 read-revalidate window (no trading value).
# T-2279 (perf probe 29 Oct: p95 4.5 s, 524-612 ms against 500 ms at night): the store version moves on EVERY write to
# the decisions database (the change-bus sequence and the file's size and mtime: any idea of any session, the inbox,
# monitor state), so in the session nearly every read found a new version and waited for the full ~1 MB rebuild.
# Now a kept report younger than SERVE_STALE_SECONDS is answered at once (its own `as_of` says when it was built,
# Server-Timing says `stale`) while ONE background build for the new version replaces it (read_flights: identical
# builds are shared); only an older or missing report is built while the read waits. 120 s = two Desk polls: a write
# shows at the latest on the poll after next (the premarket plan already serves this report up to 120 s old, T-1194).
# Technical window, no trading value.
KEEP_SECONDS = 30.0
SERVE_STALE_SECONDS = 120.0
KEEP_MAX = 8


def slim(report: dict) -> dict:
    """The report without each row's journal `cards` (a copy; the built report is untouched)."""
    rows = [{**row, "journal": {k: v for k, v in row["journal"].items() if k != "cards"}}
            if isinstance(row.get("journal"), dict) and "cards" in row["journal"] else row
            for row in report.get("items", [])]
    return {**report, "items": rows}


def _answer(body: bytes, steps: StepTimer) -> Response:
    response = Response(content=body, media_type="application/json")
    response.headers[SERVER_TIMING] = steps.header()
    return response


def build_router(store, tracker_url: str | None = None) -> APIRouter:
    router = APIRouter()
    # query -> (monotonic instant the build started, store version, body)
    kept: OrderedDict[tuple, tuple[float, object, bytes]] = OrderedDict()
    flights = ReadFlights()
    rebuilding: dict[tuple, asyncio.Task] = {}   # T-2279: at most one background build per query

    async def built(query: tuple, version, date, limit, journal, positions, reason) -> bytes:
        """One build of the report for ``query`` at ``version`` (shared by identical concurrent reads), kept unless a
        build that started later is kept already."""
        async def build() -> bytes:
            started = clk.monotonic()
            # T-1515: the cost YAML, the build and the 1 MB encode all in a worker thread (they held the event loop)
            def work() -> bytes:
                report = session_outcomes.build(store, date, _costs(), limit, positions=positions, positions_reason=reason)
                return json_body(report if journal == JOURNAL_FULL else slim(report)).body
            body = await asyncio.to_thread(work)
            newer = kept.get(query)
            if version is not None and (newer is None or newer[0] <= started):
                kept[query] = (started, version, body)
                kept.move_to_end(query)
                while len(kept) > KEEP_MAX:
                    kept.popitem(last=False)
            return body
        return await flights.run((query, version), build)

    def rebuild_behind(query: tuple, *args) -> None:
        """T-2279: the background build that replaces a report served stale; a failure keeps the served one."""
        if query in rebuilding:
            return

        async def run() -> None:
            try:
                await built(query, *args)
            except Exception as exc:   # noqa: BLE001 - logged; the next read builds or tries again
                _log.warning("session_outcomes_rebuild_failed error=%s", type(exc).__name__)
            finally:
                rebuilding.pop(query, None)
        rebuilding[query] = asyncio.ensure_future(run())

    router.rebuilding = rebuilding   # the background builds in flight (tests await them; nothing else reads it)

    @router.get("/api/orchestrator/session-outcomes")
    async def session_outcomes_view(request: Request, date: Date | None = Query(default=None),
                                    limit: int = Query(default=500, ge=1, le=2000),
                                    journal: str = Query(default="summary", pattern="^(summary|full)$")):
        steps = StepTimer()
        positions, reason = await _positions(tracker_url)
        steps.lap("positions")
        version_fn = getattr(request.app.state, "read_version", None)
        version = version_fn() if callable(version_fn) else None
        # T-2263 (live 29 Oct: p95 3.3 s in the session, 64 ms alone): the key held the whole Tracker body, whose
        # price and P&L move on every tick, so no read in the session ever reused a kept report. The report reads
        # only the match inputs of each position (personal_match.match_inputs) and their count.
        query = (date, limit, journal, personal_match.match_inputs(positions), reason)
        hit = kept.get(query) if version is not None else None
        if hit is not None:
            age = clk.monotonic() - hit[0]
            if hit[1] == version and age < KEEP_SECONDS:
                steps.lap("kept")
                return _answer(hit[2], steps)
            if age < SERVE_STALE_SECONDS:   # T-2279: answer now, one background build replaces it
                rebuild_behind(query, version, date, limit, journal, positions, reason)
                steps.lap("stale")
                return _answer(hit[2], steps)
        try:
            body = await built(query, version, date, limit, journal, positions, reason)
        except Exception as exc:
            _log.warning("session_outcomes_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Session outcomes unavailable; check Operations.") from exc
        steps.lap("build")
        return _answer(body, steps)

    return router
