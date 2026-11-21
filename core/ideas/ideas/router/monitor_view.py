"""Ideas router: GET /api/ideas/monitor and its one-writer snapshot build (T-2146: moved out of ideas/router.py
build_router unchanged)."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

from ideas import stage_timing
from ideas.http_perf import etag_matches
from ideas.ideas.read_views import FULL_STATUSES, encode_monitor, list_row, shape_monitor
from ideas.ideas.router import shared
from ideas.inbox import SEGMENTS
from shared.observability.step_timing import SERVER_TIMING, StepTimer


MONITOR_VIEWS = "^(desk|alerts)$"   # T-2592: view=dashboard deleted (the Dashboard reads view=alerts, one read per tab)
# T-570 (desk polling load): a GET /monitor that names the last body's ETag (If-None-Match) is answered 304 at once,
# with no SQLite read, no Tracker read and no annotation, while (1) no change hint was published on the T-586 bus,
# (2) no write went through this router, (3) the last body held no open or closing position (prices move without a
# change hint) and (4) that body is younger than this window. Technical cache window (no trading value): what changes
# without a hint (a new Tracker position, a clock-driven gate check, a fresher option quote) shows at most this late;
# every committed idea / inbox / link / alert write is announced on the bus and ends the window at once.
MONITOR_IDLE_REVALIDATE_SECONDS = 30.0
# T-1380: the one-writer snapshot (ideas/ideas/desk_snapshot.py) serves every GET from the current build; these
# windows are its bounds. With an open position a snapshot is current for the price window (None: monitoring.poll_seconds,
# the screens' own poll cadence) and rebuilt just before it ends while a screen is open; quote ages are served as of now.
MONITOR_PRICE_REFRESH_SECONDS: float | None = None


# T-866 (live 16 Oct: a /monitor rebuild took 0.7-4.7 s): per-request stage timings (ideas/stage_timing.py).
# Rows annotated concurrently add up, so "annotate.row.*" is summed over rows; a build over MONITOR_SLOW_SECONDS logs
# one monitor_build_slow line naming every stage. Nothing else changes.
MONITOR_SLOW_SECONDS = 1.0   # owner 20 Oct: warn only above the Desk target (T-1134: p95 under 1 s), not every refresh
_lap = stage_timing.lap


def register(router: APIRouter, ctx: SimpleNamespace) -> None:
    config, live, catalogue_snapshot, monitor_writes = ctx.config, ctx.live, ctx.catalogue_snapshot, ctx.monitor_writes
    annotate_gate = ctx.annotate_gate

    # -- T-229 monitoring focus: one read model and the user's own link bookkeeping (no orders, no approvals) --

    @router.get("/api/ideas/monitor")
    async def monitor_view(request: Request, mode: str = "live", segment: str | None = None,
                           view: str | None = Query(default=None, pattern=MONITOR_VIEWS), hidden: bool = False):
        """Active trades (open personal positions, enriched when linked to an approved idea), approved ideas waiting
        for entry, the compact approval queue and the alerts feed, with a version hash for patch-only UIs.

        T-602: `view=desk` leaves each entry card's evidence (DESK_DETAIL_KEYS) out of the queue rows; the case file
        reads it from GET /api/ideas/inbox/{event_id}. T-570: every 200 carries an ETag; a request whose
        If-None-Match names it gets 304 with no body, at once and with no SQLite / Tracker work while nothing can have
        changed (see MONITOR_IDLE_REVALIDATE_SECONDS), else after the usual build when the new body is the same. A
        request without If-None-Match always gets the body.
        T-1267: `view=alerts` is the compact body for the global alerts poll (alerts_view), with its own ETag / 304.
        T-1380: every view is served from the one-writer snapshot (desk_snapshot.MonitorSnapshot: one build per change
        per (mode, segment), rendered once per view, quote ages as of the serve instant, `snapshot` block + headers);
        a new build is announced as `monitor_changed` on GET /api/ideas/events. T-3114: `hidden=1` is a hidden tab's safety
        read: served from the kept snapshot while one background build replaces it; it holds no viewer lease."""
        if mode != "live":
            raise HTTPException(422, "The monitor covers live positions only")
        if segment is not None and segment.upper() not in SEGMENTS:
            raise HTTPException(422, "segment must be STOCK or FNO")
        steps = StepTimer()
        body, etag, how, meta = await monitor_snapshot.serve((mode, segment.upper() if segment else None), view, hidden=hidden)
        steps.lap("serve")
        # T-3065: the read's wait, and the stages of the build it was served from (http_request steps_ms, T-1928)
        for stage, seconds in meta["stages"].items():
            if isinstance(seconds, (int, float)) and not stage.startswith(stage_timing.COUNT_PREFIX):   # T-4199: counts are not ms
                steps.steps[f"last_build_{stage}"] = seconds * 1000
        headers = {"ETag": etag, "Cache-Control": "no-cache", "X-Monitor-Built-At": meta["built_at"],
                   "X-Monitor-Snapshot-Age": str(meta["age_seconds"]), SERVER_TIMING: steps.header()}
        if etag_matches(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers={**headers, "X-Monitor-Revalidated": how})
        return Response(content=body, media_type="application/json", headers=headers)

    async def monitor_build(key: tuple) -> dict:
        """T-1380: one /monitor build for the snapshot (every view renders from it, T-1267). Runs in the snapshot's own
        build task, so its stage timings are never shared with another build."""
        from ideas.ideas import monitor, monitor_build
        from ideas import contract_validity
        _mode, seg = key
        # a push / price build has no request around it: it reads exactly like a GET (api.ReadOnlyRequests), so a build
        # never writes and never announces a change that would start another build
        contract_validity.read_only_requests().set(True)   # this build task's own context only
        stages = stage_timing.start()   # this task's own context (ensure_future copied it): never shared with another build
        started = time.monotonic()

        async def annotate(items: list[dict]) -> None:
            # T-566: the queue's ENTRY rows (the ones the desk approves or shows evidence for) get the full annotation
            # with a backtest summary. A watch row (index plan, watchlist: information, never approvable; the desk
            # reads its payload levels only) and a lifecycle notice (it only feeds the alerts feed, in its compact
            # form) get the light shape.
            t = time.monotonic()
            cfg = await asyncio.to_thread(monitor.load_monitoring)

            def entry(i: dict) -> bool:
                return i.get("status") in FULL_STATUSES and monitor.queue_kind(i, cfg) == "entry"
            await annotate_gate(live, items, "live", full=entry)
            for item in items:
                list_row(item, actionable=entry(item))
            _lap("annotate", t)
        try:
            from ideas.ideas import liquidity as _liq   # T-976: open option legs valued at the fresh best bid

            async def exit_quotes(contracts: list) -> dict:
                # T-1267: the GET never waits for Insight's quote fetch (cache / WebSocket, one background refresh)
                return await _liq.prefetch_contract_quotes(contracts, wait=False)
            result = await monitor_build.build_monitor(live, getattr(config, "trade_tracker_url", None), catalogue_snapshot(),
                                                 annotate, seg, quotes=exit_quotes)
        except monitor.MonitoringConfigError as exc:
            raise HTTPException(503, f"Monitoring config invalid: {exc}") from exc
        # T-826: one shared cause for every option idea without a quote (the desk shows a banner, not N BLOCKED rows)
        stages["build"] = round(time.monotonic() - started - stages.get("annotate", 0.0), 4)   # without the annotation
        # T-4199 / T-3589: the part of the build no step timed (the slow line could not name it: 2-4 s "building the list" with no step
        # over half of it); the steps directly under build are summed, the rest is build.other
        timed = sum(v for k, v in stages.items() if k.startswith("build.") and k.count(".") == 1 and isinstance(v, (int, float)))
        stages["build.other"] = round(max(stages["build"] - timed, 0.0), 4)
        from ideas.ideas import liquidity
        t = time.monotonic()
        # a copy: the computed body is shared. T-4077: the last known feed state, never a wait on a slow /health read
        result = {**result, "quote_feed": await liquidity.quote_feed_no_wait()}
        _lap("quote_feed", t)
        from ideas.ideas import paper_only
        for rows in (result.get("queue") or {}).values():   # T-2018: the held, watch and notice rows say PAPER ONLY too
            if isinstance(rows, list):
                paper_only.stamp_all(rows)
        total = time.monotonic() - started
        if total > MONITOR_SLOW_SECONDS:
            import logging
            logging.getLogger(__name__).warning("monitor_build_slow total_s=%.3f segment=%s %s", total, seg or "all",
                                                " ".join(f"{k}={v:.3f}" for k, v in sorted(stages.items())))
        return result

    # T-1380: the one writer of the /monitor view (see desk_snapshot.py for what triggers a build and the bounds)
    from ideas.ideas.desk_snapshot import MonitorSnapshot
    monitor_snapshot = MonitorSnapshot(
        monitor_build, shape_monitor, encode_monitor, monitor_writes,
        lambda: (shared.MONITOR_REUSE_SECONDS, MONITOR_IDLE_REVALIDATE_SECONDS, MONITOR_PRICE_REFRESH_SECONDS),
        getattr(live, "change_bus", None), slow_seconds=lambda: MONITOR_SLOW_SECONDS,
        wall=lambda: _monitor_clock())   # T-2252: off-market reads served from the kept build (monitor.clock)
    ctx.monitor_snapshot = monitor_snapshot   # T-3266: the Desk view (ideas/desk_view.py) is built from the same build


def _monitor_clock():
    from ideas.ideas import monitor
    return monitor.clock()
