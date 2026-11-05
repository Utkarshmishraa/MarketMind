"""GET /api/ideas/session-outcomes?date= : every idea MIA triggered on a session and how it ended (T-236, R-082).
Read model only; nothing here approves, alerts or orders. Contract: ideas/session_outcomes.py."""
from __future__ import annotations

import asyncio
import logging
from datetime import date as Date

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from shared.observability.step_timing import SERVER_TIMING, StepTimer

from ideas import clock as clk
from ideas import session_outcomes
from ideas.ideas import personal_match
from ideas.http_perf import json_body
from ideas.read_flights import KeptAnswers

_log = logging.getLogger(__name__)


def _costs() -> dict | None:
    try:
        from option_charges import load_costs
        return load_costs()
    except Exception as exc:   # no cost model: rupees stay null rather than guessed
        _log.warning("session_outcomes_cost_config_unavailable error=%s", type(exc).__name__)
        return None


async def _positions(tracker_url: str | None) -> tuple[list[dict] | None, str | None]:
    """T-861: the Tracker's personal positions (open and closed today) for the taken-vs-not match, or (None, reason).
    Slow list 31 Oct (browser p95 2.0 s, 13-46 ms warm): every read, even one answered from the kept report, first
    waited for its own Tracker round trip (up to monitoring.tracker_timeout_seconds, 5 s, while trades was starting
    or busy). It now reads the one kept Tracker positions answer the risk reads share (risk_budget_router.
    fetch_positions: the same status=all body, an identical read in flight joined, a failure never kept)."""
    from ideas.risk_budget_router import fetch_positions
    body, reason = await fetch_positions(tracker_url)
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
SETTLED_KEEP_SECONDS = 21600.0   # T-2939: 6 h, a settled session's report on an unchanged data stamp (technical)


def _settled_stamp(store, session: Date | None):
    """store.session_version of ``session`` when it is settled (day_review.settled), else None (today, the evening
    before the next pre-open, no date asked, or a store without the stamp)."""
    if session is None or not hasattr(store, "session_version"):
        return None
    from ideas import day_review
    return store.session_version(session.isoformat()) if day_review.settled(session) else None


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
    # T-2279: one kept report per query (date, limit, journal, Tracker match inputs) with the store version it was
    # built at, served through the shared read_flights.KeptAnswers (the whole version is "soft": any write may be
    # served up to SERVE_STALE_SECONDS late while one background build replaces it)
    kept = KeptAnswers(lambda: clk.monotonic(), lambda: KEEP_SECONDS, lambda: SERVE_STALE_SECONDS, KEEP_MAX,
                       on_error=lambda exc: _log.warning("session_outcomes_rebuild_failed error=%s",
                                                         type(exc).__name__))
    router.rebuilding = kept.rebuilding   # the background builds in flight (tests await them; nothing else reads it)
    # T-2939 (slow list 5 Nov: p95 1.3 s, the day review and evening reads of an earlier session): a settled
    # session's report was keyed on the decisions database's version too, which every write of TODAY moves, so each
    # read past the 120 s window rebuilt the whole earlier session. A settled session (day_review.settled: the next
    # session's pre-open has started) is kept on its own data stamp (store.session_version, hard) with no soft part:
    # rebuilt only when something stored about that session's ideas changes. Its Tracker match is never read (the
    # Tracker lists today's positions only), so the positions are not part of its key.
    settled_kept = KeptAnswers(lambda: clk.monotonic(), lambda: SETTLED_KEEP_SECONDS, 0.0, KEEP_MAX,
                               on_error=lambda exc: _log.warning("session_outcomes_rebuild_failed error=%s",
                                                                 type(exc).__name__))
    router.settled_kept = settled_kept

    @router.get("/api/ideas/session-outcomes")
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

        async def build() -> bytes:
            # T-1515: the cost YAML, the build and the 1 MB encode all in a worker thread (they held the event loop)
            def work() -> bytes:
                report = session_outcomes.build(store, date, _costs(), limit, positions=positions, positions_reason=reason)
                return json_body(report if journal == JOURNAL_FULL else slim(report)).body
            return await asyncio.to_thread(work)
        try:
            stamp = await asyncio.to_thread(_settled_stamp, store, date)
            if stamp is not None:
                how, body = await settled_kept.read((date, limit, journal), stamp, None, build)
            elif version is None:   # no store version to key on: nothing is kept
                how, body = "build", await build()
            else:
                how, body = await kept.read(query, None, version, build)
        except Exception as exc:
            _log.warning("session_outcomes_failed error=%s", type(exc).__name__)
            raise HTTPException(503, "Session outcomes unavailable; check Operations.") from exc
        steps.lap("build" if how == "built" else how)
        return _answer(body, steps)

    return router
