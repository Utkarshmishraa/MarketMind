"""Ideas router: the idea list reads, top / scan / status / stock profiles and the test-mode status (T-2146: moved
out of ideas/router.py build_router unchanged, same routes in the same order)."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import date, datetime, timedelta
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from ideas import clock as clk
from ideas import runtime_switches, test_mode
from ideas.http_perf import IDEAS_CHANGE_TYPES, READ_REVALIDATE_SECONDS, json_body, read_versions
from ideas.ideas.barcache import read_closed
from ideas.ideas.ranking import idea_segment, top_view
from ideas.ideas.router import shared
from shared.session import IST
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.ideas.store_rows import ended_in_session
from ideas.ideas.store_schema import CARRY_ENDED, LATEST_SESSION
from ideas.inbox import SEGMENTS
from ideas.read_flights import KeptAnswers, ReadFlights
from shared.observability.step_timing import SERVER_TIMING, StepTimer


DISCLAIMER = ("Decision support only — not investment advice. Ideas are rule-based observations and require "
              "approval before any notification is forwarded. No orders are placed.")


SESSION_PATTERN = rf"^(\d{{4}}-\d{{2}}-\d{{2}}|{LATEST_SESSION})$"   # T-1723: /ideas?session= is a date or `latest`


def _session_arg(session: str | None) -> str | None:
    """T-1723: the /ideas session argument as the store reads it (a real YYYY-MM-DD date or ``latest``)."""
    if session is None or session == LATEST_SESSION:
        return session
    try:
        return date.fromisoformat(session).isoformat()
    except ValueError as exc:
        raise HTTPException(422, "session must be a date (YYYY-MM-DD) or latest") from exc


# T-1680: an unchanged live idea list (same store version, date and instrument list) is reused at most this long;
# technical bound only (the version key decides), so a forgotten input can never keep a body longer than this
IDEAS_LIST_CACHE_SECONDS = 300.0


# T-2623 (in-app timing: GET /ideas p95 820 ms while a cold build alone takes 55-75 ms): a list build or a read slower
# than SLOW_BUILD_MS keeps its step timings, so a slow cold build names the step that took the time. A build over it is
# kept in memory (the newest SLOW_BUILDS_KEPT, background rebuilds included) and shown on GET /api/ideas/list/status
# (timeliness.ideas_list); a read over it sends them as Server-Timing, which RequestTelemetry records as steps_ms on the
# read's http_request event. A faster build or read records and sends nothing. Measurement only: nothing is decided
# from it. Half the ideas service's read budget (core/config/ui/perf-budget.json apiP95Ms.ideas 500 ms).
SLOW_BUILD_MS = 250.0
SLOW_BUILDS_KEPT = 20
step_clock = time.perf_counter   # the step timer's clock (tests pin it; no test asserts elapsed time)
QUERY_KEYS = ("status", "limit", "notified_only", "segment", "session", "carry", "include_quarantined", "offset",
              "events")
# T-3068: GET /api/ideas/list?mode=live&limit=400&session=latest&carry=true as that read's kept-body key (QUERY_KEYS' order)
DESK_SESSION_QUERY = (None, 400, False, None, LATEST_SESSION, True, False, 0, "compact")


def slow_steps(steps: StepTimer, threshold_ms: float = SLOW_BUILD_MS) -> dict | None:
    """T-2623: {total_ms, slowest, steps_ms} of a build or read at or over ``threshold_ms``, else None."""
    total = steps.total()
    if total < threshold_ms or not steps.steps:
        return None
    return {"total_ms": round(total, 1), "slowest": max(steps.steps.items(), key=lambda kv: kv[1])[0],
            "steps_ms": {name: round(ms, 1) for name, ms in steps.steps.items()}}


# T-927: the event fields the desk's idea list readers use (desk-model.js, desk-v2.js, desk-review.js, desk-format.js,
# ideas-view.js: type, time, price, id; the opening event's detail stop, targets, reasons; an APPROACHING event's
# level / spot / distance_atr). Everything else of an event (later events' detail, notification texts, provenance
# stamps) stays available with events=full on the same list.
DESK_EVENT_KEYS = ("event_id", "type", "at", "price", "void_reason")
DESK_APPROACH_DETAIL = ("level", "spot", "distance_atr")
DESK_OPENING_DETAIL = ("stop", "targets", "reasons")


def desk_events(items: list[dict]) -> None:
    """Trim each idea's events to DESK_EVENT_KEYS (the first event keeps DESK_OPENING_DETAIL; APPROACHING events keep
    DESK_APPROACH_DETAIL). Used for GET /ideas?notified_only=true and the Desk's carry=true session list, in place."""
    for item in items:
        events = item.get("events")
        if not isinstance(events, list):
            continue
        out = []
        for index, event in enumerate(events):
            slim = {k: event[k] for k in DESK_EVENT_KEYS if k in event}
            detail = event.get("detail") if isinstance(event.get("detail"), dict) else {}
            if index == 0:
                slim["detail"] = {k: detail[k] for k in DESK_OPENING_DETAIL if k in detail}
                if str(event.get("type") or "").upper() == "APPROACHING":
                    slim["detail"].update({k: detail[k] for k in DESK_APPROACH_DETAIL if k in detail})
            elif str(event.get("type") or "").upper() == "APPROACHING":
                slim["detail"] = {k: detail[k] for k in DESK_APPROACH_DETAIL if k in detail}
            out.append(slim)
        item["events"] = out


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    live, service, catalogue_snapshot, store_for = ctx.live, ctx.service, ctx.catalogue_snapshot, ctx.store_for
    slow_builds: deque = deque(maxlen=SLOW_BUILDS_KEPT)   # T-2623: the newest slow list builds (thread-safe appends)

    @router.get("/api/ideas/test-mode")
    async def test_mode_status():
        return test_mode.status()

    @router.get("/api/ideas/list/top")
    def top(n: int = Query(default=5, ge=1, le=20)):   # T-250 V2: sync def = Starlette threadpool, not the event loop
        scan = live.latest_scan()
        view = top_view(scan, live.ideas(limit=300), n)
        return {"mode": "LIVE", "as_of": view["as_of"], "buy": view["buy"], "sell": view["sell"],
                "stocks": view["stocks"], "fno": view["fno"],
                "scan": {k: scan.get(k) for k in ("scan_id", "created_at", "as_of", "universe", "config_version",
                                                  "algorithm_version", "all_candidates")} if scan else None,
                "state": service.state, "test_mode": test_mode.status(), "disclaimer": DISCLAIMER}

    @router.post("/api/ideas/list/scan")
    async def scan_now():
        if service.state["state"] != "RUNNING":
            asyncio.create_task(service.scan())
            await asyncio.sleep(0)
        return service.state

    @router.get("/api/ideas/list/status")
    async def scan_status():
        # T-2430: timeliness.bar_source.switches = the live option-bar switches as the next pass reads them (the owner's
        # value or the yaml default, with its source), shown off-market too, when no pass runs
        timeliness = service.state.get("timeliness") or {}
        switches = await asyncio.to_thread(runtime_switches.view)
        try:   # T-2402: bar close -> on the Desk from the session's inbox rows (survives a restart); never fails the read
            latency = await asyncio.to_thread(service.alert_latency_view)
        except Exception as exc:  # noqa: BLE001 - shown as unavailable, the rest of the status still answers
            logging.getLogger(__name__).warning("idea_alert_latency_view_failed error=%s", type(exc).__name__)
            latency = {"state": "UNAVAILABLE", "error": type(exc).__name__}
        return {**service.state,
                "timeliness": {**timeliness, "alert_latency": latency,
                               "bar_source": {**(timeliness.get("bar_source") or {}), "switches": switches},
                               # T-2623: the idea list builds slower than slow_build_ms, newest last
                               "ideas_list": {"slow_build_ms": SLOW_BUILD_MS, "slow_builds": list(slow_builds)}}}

    @router.get("/api/ideas/list/stock-profiles")
    async def stock_profiles(symbols: str = Query(default="", max_length=4000)):
        # T-018: sector + market-cap bucket for stock cards (display only; cached niftyindices lists, no network).
        from ideas.ideas.stock_profile import stock_profiles as profiles
        wanted = [s for s in symbols.split(",") if s.strip()][:200]
        return await asyncio.to_thread(profiles, wanted)

    @router.get("/api/ideas/list/index-near-misses")
    async def index_near_misses(mode: str = "live",
                                session: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")):
        """T-2898: the session's index near misses (T-2040 journal.near_misses: the index staged watch rule's closest
        approaches and the one condition that blocked each, oldest first). Read only; recording, never a decision.
        ``session`` defaults to the session now belongs to (shared.session; the IST date on an unverified day)."""
        import shared.session
        from ideas.ideas import journal
        store = store_for(mode)
        now = clk.now()
        day = date.fromisoformat(session) if session else (shared.session.session_of(now) or now.astimezone(IST).date())
        rows = await asyncio.to_thread(journal.near_misses, store, day)
        return {"session": day.isoformat(), "mode": str(store.mode).upper(), "count": len(rows), "items": rows,
                "note": "Closest approaches of the index watch rule and what blocked each; information only."}

    @router.get("/api/ideas/list")
    async def ideas(request: Request, mode: str = "live", status: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                    notified_only: bool = False, segment: str | None = None,
                    session: str | None = Query(default=None, pattern=SESSION_PATTERN),
                    carry: bool = False,
                    include_quarantined: bool = False,   # T-365: REPLAYED_INTO_LIVE ideas are hidden by default
                    offset: int = Query(default=0, ge=0),
                    events: str = Query(default="compact", pattern="^(full|compact|none)$")):
        # T-252: `events=compact` (default) leaves out notification texts and heavy detail keys except on the first
        # and last event (list payload well under 200 KB); `full` is the old shape; `offset` + `limit` paginate.
        # T-1723: `session` is a date or `latest` (the newest stored session up to today IST, so a list URL never names a
        # date); `carry=true` with a session adds earlier sessions' ideas that have not ended (the Desk's carried rows).
        store = store_for(mode)
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        session = _session_arg(session)
        steps = StepTimer(clock=step_clock)   # T-2623: this read's own steps (sent only when the read is slow)
        # T-1680: a live list is a pure function of the stored rows (ideas, events, inbox statuses, links, kept contract
        # checks: all in the live database), the IST date and the loaded instrument list, so its body is reused while
        # none of them changed.
        # T-1963 / T-1891 / T-2300 (perf sweep 30 Oct: p95 0.8-1.4 s in the session, ~100 ms alone): the body was keyed
        # on the whole store version, which moves on EVERY commit to the database and every change hint (monitor
        # rebuilds, decision cycles), so nearly every read rebuilt the ~0.9 MB list. Now (read_flights.KeptAnswers) a
        # change hint of a type the list reads (IDEAS_CHANGE_TYPES), a new IST day or a new instrument list is built
        # at once; any other write is served from the kept body for at most READ_REVALIDATE_SECONDS while one
        # background build replaces it (the same window a 304 of this read already reuses a body for, T-1564).
        query = (status, limit, notified_only, segment, session, carry, include_quarantined, offset, events)
        how, (body, built) = await _kept_list(request, store, mode, query, steps)
        steps.lap("read")
        return _list_response(body, steps, built if how == "built" else None, how)

    async def _kept_list(request: Request, store: IdeaStore, mode: str, query: tuple, steps: StepTimer) -> tuple:
        """One list read through the kept bodies: (how, (body, build steps)), keyed by ``query`` (QUERY_KEYS' values)."""
        status, limit, notified_only, segment, session, carry, include_quarantined, offset, events = query
        bus = getattr(live, "change_bus", None)
        versions = read_versions(request, bus, IDEAS_CHANGE_TYPES) if mode == "live" else None

        async def build() -> tuple[bytes, dict]:
            # T-250 V2 / T-1963: the build runs in a worker thread, never on the event loop
            built = StepTimer(clock=step_clock)
            response = await asyncio.to_thread(_ideas_body, store, mode, status, limit, notified_only, segment,
                                               session, include_quarantined, offset, events, carry, built)
            slow = slow_steps(built)
            if slow is not None:
                slow_builds.append({"at": clk.now().isoformat(), "mode": mode, **dict(zip(QUERY_KEYS, query)), **slow})
            return response.body, built.steps

        if versions is None:
            return "built", await build()
        rows, loaded_at = catalogue_snapshot()
        hard = (versions[0], datetime.now(IST).date(), loaded_at, len(rows) if rows is not None else None)
        steps.lap("versions")
        return await ideas_kept.read(query, hard, versions[1], build)

    async def desk_session_list(request: Request) -> bytes:
        """T-3068: the kept body of the Desk's session list (session=latest&carry=true&limit=400), so another read of
        the session's ideas shares the Desk's build instead of adding its own."""
        _how, (body, _built) = await _kept_list(request, live, "live", DESK_SESSION_QUERY, StepTimer(clock=step_clock))
        return body

    ctx.desk_session_list = desk_session_list

    def _list_response(body: bytes, steps: StepTimer, built: dict | None, how: str) -> Response:
        """T-2623: the list body; a read at or over SLOW_BUILD_MS names its steps as Server-Timing: ``versions``, then
        the build's own steps when this read waited for one (``wait`` = the rest of the read: a shared build already
        running, the worker-thread hand-back), else ``kept`` / ``stale`` for a kept body."""
        response = Response(content=body, media_type="application/json")
        if slow_steps(steps) is None:
            return response
        read_ms = steps.steps.pop("read")
        if built is not None:
            steps.steps.update(built)
            steps.steps["wait"] = max(0.0, read_ms - sum(built.values()))
        else:
            steps.steps[how] = read_ms
        response.headers[SERVER_TIMING] = steps.header()
        return response

    ideas_kept = KeptAnswers(lambda: shared.kept_clock(), IDEAS_LIST_CACHE_SECONDS, READ_REVALIDATE_SECONDS,
                             on_error=lambda exc: logging.getLogger(__name__).warning(
                                 "ideas_list_rebuild_failed error=%s", type(exc).__name__))
    read_flights = ReadFlights()   # T-1963: one build per identical concurrent read (the idea review)

    def _ideas_body(store: IdeaStore, mode: str, status, limit, notified_only, segment, session, include_quarantined,
                    offset, events, carry: bool = False, steps: StepTimer | None = None) -> Response:
        # T-2623: ``steps`` (made on the event loop) times the build: ``queue`` (waiting for a worker thread), ``rows``
        # (store.ideas: its connection and query), ``levels``, annotate_ideas' ``contracts`` / ``inbox`` / ``links`` /
        # ``annotate``, then ``shape`` and ``encode``
        steps = steps if steps is not None else StepTimer(clock=step_clock)
        steps.lap("queue")
        # T-927: notified_only is applied in the query (store.ideas), before LIMIT / OFFSET; only a segment filter
        # (computed from the contract) still reads the newest 5000 and filters here.
        filtered = segment is not None
        items = store.ideas(status=status, limit=5000 if filtered else limit, session=session, events=events,
                            offset=0 if filtered else offset, include_quarantined=include_quarantined,
                            notified_only=notified_only, carry_open=carry)
        steps.lap("rows")
        from ideas.ideas import paper_only
        items = [i for i in items if not paper_only.refused_paper(i)]   # T-4012: refused setups are paper-ledger rows, not Desk cards
        from ideas.ideas.level_check import annotate_levels   # T-335: read-time only, nothing is rewritten
        for item in items:
            item["segment"] = idea_segment(item)
            annotate_levels(item)
        if segment is not None:
            items = [i for i in items if i["segment"] == segment.upper()]
        items = items[offset:offset + limit] if filtered else items[:limit]
        steps.lap("levels")
        if mode == "live":
            annotate_ideas(items, steps)
        if carry and session:   # T-1760: a carried idea whose shown status ended (e.g. its contract EXPIRED) is not carried
            day = store.resolve_session(session)
            items = [i for i in items if i.get("opened_session") == day or i.get("status") not in CARRY_ENDED
                     or ended_in_session(i, day)]   # T-1752: ended in this session: kept, as on the undated list
        # T-927: the desk list's event shape (events=full keeps every event field). T-2877: the Desk's session list
        # (carry=true) lists every idea, notified or not (owner 5 Nov), and keeps the same slim events
        if (notified_only or carry) and events == "compact":
            desk_events(items)
        from ideas.ideas import paper_only
        paper_only.stamp_all(items)   # T-2018: every option idea row says PAPER ONLY on the Desk's ideas read
        steps.lap("shape")
        response = json_body({"mode": mode.upper(), "items": items, "offset": offset,   # T-1515
                              "events": events,
                              "disclaimer": DISCLAIMER})
        steps.lap("encode")
        return response

    def annotate_ideas(items: list[dict], steps: StepTimer) -> None:
        """T-229 2.5: contract_state on each live idea, a display status (an ACTIVE / PENDING idea on an EXPIRED or
        INVALID_CONTRACT contract is reported with that state; the stored status is kept as stored_status and never
        rewritten) and approval {inbox_status, link_state, close_kind}. UNVERIFIED keeps the status but is never called valid."""
        from ideas.contract_validity import NOT_LIVE, contract_check, prime_kept
        rows, _ = catalogue_snapshot()
        today = clk.today()   # T-2108: the engine clock (live: the wall clock), so a test can pin the day
        prime_kept((i.get("contract") for i in items), today)   # T-1680: one read for every kept check below
        steps.lap("contracts")
        event_ids = [e["event_id"] for i in items for e in i.get("events") or []]
        inbox_status = live.inbox.statuses(event_ids) if event_ids else {}   # T-1680: the status column only
        steps.lap("inbox")
        links = {}
        # T-2760 (live 3 Nov 11:57: 'links' 497 ms once, p50 8 ms): the one link read memo of the /monitor feed
        # (monitor_cards._feed_reads: kept while no change hint names a row or link, at most FEED_REUSE_MAX_SECONDS; every
        # link write announces idea_state_changed), so a repeat list read does not open the store again
        from ideas.ideas.monitor_cards import _feed_reads
        for link in _feed_reads(live).links(sorted({i["idea_id"] for i in items})):
            links[link["idea_id"]] = link   # ordered by approval time: the latest link wins
        steps.lap("links")
        for item in items:
            check = contract_check(item.get("contract"), rows if item.get("opened_session") == today.isoformat()
                                   else None, today)
            item["contract_state"] = check["state"] if check else None
            item["contract_reason"] = check["reason"] if check else None
            item["stored_status"] = item.get("status")
            if check and check["state"] in NOT_LIVE and item.get("status") in ("ACTIVE", "PENDING", "WATCH",
                                                                                 "WATCH_ONLY", "APPROACHING"):
                item["status"] = check["state"]
            statuses = [inbox_status[e["event_id"]] for e in item.get("events") or [] if e["event_id"] in inbox_status]
            link = links.get(item["idea_id"])
            item["approval"] = {"inbox_status": statuses[-1] if statuses else None,
                                "approved": "APPROVED" in statuses,
                                "link_state": link["state"] if link else None,
                                "link_id": link["link_id"] if link else None,
                                # T-2928: the Tracker leg the link holds (or held), so a closed trade keeps its idea
                                "position_id": link.get("position_id") if link else None,
                                # T-1931: how a tracked trade ended (T-1038, set when the link closes; None otherwise)
                                "close_kind": link.get("close_kind") if link else None}
        steps.lap("annotate")

    def find_idea(store: IdeaStore, idea_id: str) -> dict:
        found = store.idea(idea_id)   # T-252: indexed lookup (was a scan of the newest 1000 ideas)
        if found is None:
            raise HTTPException(404, "Idea not found")
        return found

    async def idea_token(idea: dict, use_contract: bool) -> int:
        contract = idea.get("contract") or {}
        token = contract.get("instrument_token") if use_contract else None
        if token is None:
            tokens, _ = await service.catalogue()
            token = tokens.get(idea["symbol"])
        if token is None:
            raise HTTPException(503, "Instrument token unavailable")
        return int(token)

    async def idea_bars(idea: dict, mode: str, use_contract: bool, timeframe: str,
                        since: datetime | None = None) -> tuple[list[Bar], int, str]:
        """Bars for the idea's own instrument from Kite (live ideas only; T-1851 retired the replay store); closed bars
        only, read on the bar grid (T-1976, barcache.read_closed) so market-data serves the bars it holds."""
        minutes = {"5m": 5, "15m": 15, "60m": 60, "day": 375}[timeframe]
        token = await idea_token(idea, use_contract)
        now = clk.now()
        start = since if since is not None else now - timedelta(days=365 if timeframe == "day" else 20)
        bars = await read_closed(service._history, int(token), timeframe, start, now)
        return bars, minutes, timeframe

    ctx.find_idea = find_idea
    ctx.idea_token = idea_token
    ctx.idea_bars = idea_bars
    ctx.read_flights = read_flights
