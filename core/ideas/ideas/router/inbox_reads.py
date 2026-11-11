"""Ideas router: the approval inbox list and one row's case-file read (T-2146: moved out of ideas/router.py
build_router unchanged)."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from shared.observability.step_timing import SERVER_TIMING, StepTimer

from ideas import stage_timing
from ideas.http_perf import (INBOX_HISTORY_CHANGE_TYPES, READ_REVALIDATE_SECONDS, inbox_change_types, json_off_loop,
                             read_versions)
from ideas.ideas.read_views import (EVENTS_VIEW, HELD_WINDOW, HISTORY_VIEW, actionable_row, compact_hold,
                                           desk_lists_message, list_row, project)
from ideas.ideas.router import shared
from ideas.ideas.router.card_annotation import FACTS_CACHE_SECONDS
from ideas.ideas.store import IdeaStore
from ideas.inbox import SEGMENTS
from ideas.read_flights import ChangePrebuild, KeptAnswers


DETAIL_CACHE_SECONDS = FACTS_CACHE_SECONDS   # T-602: the case-file read reuses the card-facts window (technical)


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    live, store_for, bus_seq, annotate_gate = ctx.live, ctx.store_for, ctx.bus_seq, ctx.annotate_gate
    due_lapses, show_lapses, LAPSE_FIELDS = ctx.due_lapses, ctx.show_lapses, ctx.LAPSE_FIELDS
    detail_cache, detail_lock, detail_state = ctx.detail_cache, ctx.detail_lock, ctx.detail_state

    @router.get("/api/ideas/inbox")
    async def inbox(request: Request, mode: str = "live", status: str | None = None, category: str | None = None,
                    segment: str | None = None, limit: int = Query(default=100, ge=1, le=500),
                    view: str | None = Query(default=None, pattern="^(queue|all|full|history|events)$"),
                    include_quarantined: bool = False):   # T-365: REPLAYED_INTO_LIVE rows hidden by default
        store_for(mode)
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        args = (mode, status, category, segment, limit, view, include_quarantined)
        bus = getattr(live, "change_bus", None)
        versions = read_versions(request, bus, inbox_change_types(view))
        if versions is None:
            return await inbox_read(*args)
        app_state["state"] = request.app.state
        prebuild.remember(args, bus)
        _how, (body, timing, _failed) = await kept_read(args, versions)
        return _inbox_response(body, timing)

    app_state: dict = {}

    def _versions(args):
        """read_versions without a request (the prebuild): the app state the reads saw."""
        state = app_state.get("state")
        return read_versions(SimpleNamespace(app=SimpleNamespace(state=state)), getattr(live, "change_bus", None),
                             inbox_change_types(args[5])) if state is not None else None

    async def kept_read(args, versions):
        mode = args[0]
        # T-2195 / T-2239 (perf sweep 30 Oct: list p95 0.6-1.4 s, history 0.5-3.9 s in the session; rows + annotate
        # ~270 ms alone): every read rebuilt the list (only the start-up warm's body was kept, T-2198, and only while
        # the WHOLE store version was unchanged, which every commit moves). Now one body per read shape is kept
        # (read_flights.KeptAnswers): a change hint of a type the list reads (INBOX_CHANGE_TYPES) or a lapse falling
        # due is built at once; the same version is reused for READ_REVALIDATE_SECONDS (the window a 304 of this read
        # already reuses a body for, T-1564, so a row's display quote shows no later than it would there); any other
        # write inside that window is served from the kept body while one background build replaces it. Identical
        # concurrent builds are shared (T-1963), the start-up warm's build too (T-2198).
        due = await asyncio.to_thread(due_lapses, store_for(mode))
        hard = (versions[0], tuple(sorted(due)))

        async def build() -> tuple[bytes, str | None, bool]:
            from ideas.ideas import card_risk
            token = card_risk.FAILED_INPUTS.set([])
            try:
                response = await inbox_read(*args, due=due)
                failed = bool(card_risk.FAILED_INPUTS.get())
            finally:
                card_risk.FAILED_INPUTS.reset(token)
            return response.body, response.headers.get(SERVER_TIMING), failed
        return await (history_kept if args[5] == "history" else inbox_kept).read(args, hard, versions[1], build)

    async def _refresh(args) -> None:
        versions = _versions(args)
        if versions is not None:
            await kept_read(args, versions)

    def _inbox_response(body: bytes, timing: str | None) -> Response:
        response = Response(content=body, media_type="application/json")
        if timing:
            response.headers[SERVER_TIMING] = timing
        return response

    prebuild = ChangePrebuild(INBOX_HISTORY_CHANGE_TYPES, _refresh, on_error=lambda exc: logging.getLogger(__name__).warning(
        "inbox_list_prebuild_failed error=%s", type(exc).__name__))
    inbox_kept = KeptAnswers(lambda: shared.kept_clock(), READ_REVALIDATE_SECONDS, READ_REVALIDATE_SECONDS,
                             keepable=lambda answer: not answer[2],   # T-2422: never keep a list built on a failed read
                             on_error=lambda exc: logging.getLogger(__name__).warning(
                                 "inbox_list_rebuild_failed error=%s", type(exc).__name__))
    # T-3175 / T-3292 (perf probe 7-11 Nov: view=history 0.6-1.8 s, 1.2 s after a restart; timed 11 Nov off-market: the
    # read after a quiet minute 1,169 ms, annotate 1,057 ms, the next ones 10-25 ms): the kept body was served for at most
    # READ_REVALIDATE_SECONDS past its build, so a reader that came back after a quiet minute (the half-hourly probe, the
    # Charts Finished lane opened now and then; the Desk no longer polls it, T-3266) waited for a cold build: the light
    # cache, the annotation config and the held-window rules all expired by then. The history view's inputs are all in its
    # version: hard = the change-bus sequence of the types it reads (a new idea, an inbox or idea state change, rebuilt
    # behind the read by the prebuild below) and the lapses falling due; soft = the store file (an unannounced write).
    # What else ages (a display quote, a held card's window) is rebuilt behind the first read after keep_seconds, so the
    # body is served at once whatever its age and is at most one read behind; the quote keeps its own as_of.
    history_kept = KeptAnswers(lambda: shared.kept_clock(), READ_REVALIDATE_SECONDS, math.inf,
                               keepable=lambda answer: not answer[2],
                               on_error=lambda exc: logging.getLogger(__name__).warning(
                                   "inbox_history_rebuild_failed error=%s", type(exc).__name__))

    async def inbox_read(mode: str, status: str | None, category: str | None, segment: str | None, limit: int,
                         view: str | None, include_quarantined: bool, due: dict | None = None) -> Response:
        # T-566: rows the desk can act on (PENDING_APPROVAL, HELD) carry the full annotation with a backtest summary;
        # lapsed / decided rows the light shape. view=full: every row fully annotated with the full backtest block.
        # T-1928 (live 25 Oct: p95 738 ms over 142 reads while a cold run takes 35-110 ms off-market): each step's time
        # goes out as Server-Timing and into the request's http_request event (steps_ms), so a slow read names its step
        steps = StepTimer()
        store = store_for(mode)
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        # T-442: read-only. Due lapses are shown as the background sweep will store them; nothing is written here.
        if due is None:   # T-2198: the warm build computed it already (its body is kept against it)
            due = await asyncio.to_thread(due_lapses, store)
        steps.lap("lapses")
        if view == "queue":   # T-229: actionable pending ideas only, oldest first (fixed order)
            from ideas.ideas.monitor import MonitoringConfigError, load_monitoring
            try:
                categories = load_monitoring()["queue_categories"]
            except MonitoringConfigError as exc:
                raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
            items = await asyncio.to_thread(store.inbox.select, statuses=["PENDING_APPROVAL"], categories=categories,
                                            segment=segment.upper() if segment else None, limit=limit + len(due),
                                            include_quarantined=include_quarantined)
            items = [i for i in items if i["event_id"] not in due][:limit]
        else:
            items = await asyncio.to_thread(store.inbox.items, status, category, limit,
                                            segment.upper() if segment else None, include_quarantined)
            for item in items:
                if item["event_id"] in due:
                    item.update({k: due[item["event_id"]][k] for k in LAPSE_FIELDS})
            if status:   # a filtered read keeps only rows still in that status
                items = [i for i in items if i.get("status") == status]
            if status == "LAPSED" and due:   # T-948: due-but-unswept rows are LAPSED at read time (monitor.project_lapses)
                have = {i["event_id"] for i in items}
                extra = [dict(row) for row in due.values() if row["event_id"] not in have
                         and row.get("status") == "LAPSED"   # T-3111: a due lifecycle row is an update, not a lapse
                         and (not category or row.get("category") == category)
                         and (not segment or row.get("segment") == segment.upper())
                         and (include_quarantined or row.get("provenance") != "REPLAYED_INTO_LIVE")]
                items = sorted(items + extra, key=lambda i: str(i.get("event_at") or i.get("received_at") or ""),
                               reverse=True)[:limit]
        from ideas.inbox import latency_seconds
        for item in items:   # T-2402: bar close -> on the Desk, seconds, on every row this read returns
            item["latency_s"] = latency_seconds(item.get("received_at"), item.get("event_at"))
        steps.lap("rows")
        full = view == "full"
        if view == "events":   # T-1964: identity fields only (EVENTS_VIEW); no annotation, no quote, no gate
            items = [project(item, EVENTS_VIEW) for item in items]
            steps.lap("annotate")
            steps.lap("shape")
            return await _inbox_answer(store, mode, items, due, include_quarantined, "events", steps)
        # T-1316 (live 22 Oct: annotate.quote_prefetch sat at the full GET_QUOTE_WAIT_S 0.80 s on every read): this GET
        # reads card quotes like a Desk build (liquidity.build_read: stream + cache, one background batch, no wait);
        # the approval path and the detail read (use_cache=False) still wait for a fresh quote (fail closed)
        from ideas.ideas import liquidity as _liq
        # T-1964 (live 29 Oct 11:10: view=history 3.3 s with annotate 3,234 ms, browser p95 3.5 s): the history view's
        # readers (desk-rows decidedEntriesToday: the Desk's Done lane, the Charts Finished lane) drop PENDING_APPROVAL
        # rows and list an in-window held card from /monitor's held lane, and HISTORY_VIEW keeps no backtest, approval,
        # sizing or card fact. So every row gets the light shape here (rule limits on risk_gate.checks, display quote):
        # the ~70 in-window held cards no longer get the full annotation (backtest, quote batch, card facts) per read.
        # The full card stays on GET /inbox/{event_id}, /monitor and the default list.
        light = view == "history"
        with _liq.build_read():
            # T-3292: the history view keeps no readiness fact or news label (HISTORY_VIEW), so it reads neither
            await annotate_gate(store, items, mode, full=(lambda _item: True) if full
                                else (lambda _item: False) if light else None, card_facts=not light)
        steps.lap("annotate")
        if not full:
            for item in items:
                actionable = actionable_row(item)
                list_row(item, actionable=actionable, keep_message=actionable or desk_lists_message(item))
                if item.get(HELD_WINDOW):   # T-1731: the hold's figures stay on the case-file read
                    compact_hold(item)
        from ideas.ideas import paper_only
        paper_only.stamp_all(items)   # T-2018: every option idea row says PAPER ONLY (the approval read alone missed rows)
        if view == "history":   # T-1723: the Desk / Charts history lanes' fields only
            items = [project(item, HISTORY_VIEW) for item in items]
        steps.lap("shape")
        return await _inbox_answer(store, mode, items, due, include_quarantined,
                                   "full" if full else "history" if view == "history" else "list", steps)

    async def _inbox_answer(store: IdeaStore, mode: str, items: list[dict], due: dict, include_quarantined: bool,
                            view_name: str, steps: StepTimer) -> Response:
        """The inbox list body: the rows, the counts as they will be once the sweep has stored the due lapses, and
        the read's steps as Server-Timing (T-1928)."""
        counts, pending = await asyncio.to_thread(lambda: (store.inbox.counts(include_quarantined),
                                                                  store.inbox.pending_by_segment()))
        steps.lap("counts")
        for row in due.values():   # T-442: the counts as they will be once the sweep has stored these lapses
            quarantined = row.get("provenance") == "REPLAYED_INTO_LIVE"
            if include_quarantined or not quarantined:
                counts["PENDING_APPROVAL"] = counts.get("PENDING_APPROVAL", 0) - 1
                counts["LAPSED"] = counts.get("LAPSED", 0) + 1
                if counts["PENDING_APPROVAL"] <= 0:
                    counts.pop("PENDING_APPROVAL")
            if not quarantined and row.get("segment") in pending:
                pending[row["segment"]] = max(0, pending[row["segment"]] - 1)
        response = await json_off_loop({"mode": mode.upper(), "items": items,   # T-1515
                                        "counts": counts, "pending_by_segment": pending,
                                        "view": view_name})
        steps.lap("encode")
        response.headers[SERVER_TIMING] = steps.header()
        return response

    @router.get("/api/ideas/inbox/{event_id}")
    async def inbox_item(event_id: str, mode: str = "live", fresh: bool = False):
        """T-566: one inbox row with the full annotation (gate, liquidity, sizing, card facts, the full backtest
        block), whatever its status. Read-only; the lists carry the light / summary shapes.

        T-602: this is the desk case file's evidence read (/monitor?view=desk leaves DESK_DETAIL_KEYS out). A live row's
        body is reused for DETAIL_CACHE_SECONDS and dropped early by a T-586 change hint naming the row or its idea, by
        any position change and by any write through this router; `fresh=true` always recomputes. The body carries
        `computed_at`; the response has an ETag, so a repeat with If-None-Match is a 304 with no body.

        T-2274 (in-app timing 29 Oct 18:57 IST: 746 ms, while the same read alone takes 7-300 ms): the read names its
        steps as Server-Timing (T-1928; the request's http_request event records them as steps_ms): ``cache`` for a
        kept body, else ``row``, ``lapses``, ``annotate`` (then its annotation stages, slowest first, as
        ``a-<stage>``) and ``encode``, so the next slow case file names the input it waited for."""
        steps = StepTimer()
        store = store_for(mode)
        cacheable = mode == "live" and bus_seq() is not None
        if cacheable and not fresh:
            with detail_lock:
                hit = detail_cache.get(event_id)
            if hit is not None and time.monotonic() - hit[0] < DETAIL_CACHE_SECONDS:
                steps.lap("cache")
                return Response(content=hit[2], media_type="application/json",
                                headers={SERVER_TIMING: steps.header()})
        with detail_lock:
            epoch = detail_state["epoch"]
        item = await asyncio.to_thread(store.inbox.get, event_id)
        if item is None:
            raise HTTPException(404, "Inbox item not found")
        steps.lap("row")
        items = [dict(item)]
        await asyncio.to_thread(show_lapses, store, items)   # T-442: a due lapse reads LAPSED; nothing is written
        steps.lap("lapses")
        detail_state["computes"] += 1
        stages = stage_timing.start()   # this request's own context: the annotation's stages (ideas/stage_timing.py)
        await annotate_gate(store, items, mode, full=lambda _item: True, use_cache=False)
        steps.lap("annotate")
        result = {"mode": mode.upper(), "item": items[0], "view": "full",
                  "computed_at": datetime.now(timezone.utc).isoformat()}
        body = (await json_off_loop(result)).body
        steps.lap("encode")
        slowest = sorted(stages.items(), key=lambda kv: -kv[1])   # slowest first: the event keeps the first 12 entries
        timing = ", ".join([steps.header()] + [f"a-{name.removeprefix('annotate.').replace('.', '-')[:30]};dur="
                                               f"{seconds * 1000:.1f}" for name, seconds in slowest])
        if cacheable:
            with detail_lock:
                if detail_state["epoch"] == epoch:   # nothing changed while it was computed
                    idea_id = (items[0].get("payload") or {}).get("idea_id")
                    detail_cache[event_id] = (time.monotonic(), idea_id, body)
                    if len(detail_cache) > 500:
                        oldest = min(detail_cache, key=lambda k: detail_cache[k][0])
                        detail_cache.pop(oldest, None)
        return Response(content=body, media_type="application/json", headers={SERVER_TIMING: timing})
