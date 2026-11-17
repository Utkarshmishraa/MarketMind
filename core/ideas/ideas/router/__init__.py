"""HTTP surface for stock / option ideas, the approval inbox and TEST / HISTORICAL REPLAY.

T-2146 (owner 29 Oct modular cleanup): build_router keeps the router's shared state (write generations, detail and
annotation memos, the catalogue, lapses, the mode check) and registers the route groups in their original order
(FastAPI matches in order): idea_lists, idea_review, inbox_reads, inbox_decisions, config_personal, monitor_view,
links, process_notes, paper_today_view, scorecard_view. card_annotation is built first (no routes). Each group reads the shared names from ctx."""
from __future__ import annotations

import logging
import threading
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from ideas.ideas.router import (card_annotation, config_personal, idea_lists, idea_review, inbox_decisions,
                                       inbox_reads, links, monitor_view, paper_today_view, process_notes,
                                       scorecard_view)
from ideas.ideas.service import IdeasService
from ideas.ideas.store import IdeaStore
from shared.observability.suppressed import log_suppressed


def build_router(config, service: IdeasService, live: IdeaStore) -> APIRouter:
    # T-262: /monitor single-flight state. A write request through this router (approve, reject, link enter / skip /
    # unlink, events, levels, scans) starts a new generation before and after it runs, so a /monitor read that follows
    # a write never joins or reuses a body computed before that write finished.
    # T-1380: the snapshot compares this generation; a build that overlapped a write is never kept.
    monitor_writes = {"generation": 0, "active": 0}
    # T-602: the case-file detail read (GET /inbox/{event_id}) per live row, for DETAIL_CACHE_SECONDS, dropped early by
    # a change hint that names the row or its idea (or any position / unnamed change) and by any write here.
    detail_cache: dict[str, tuple[float, Any, bytes]] = {}
    detail_state = {"epoch": 0, "computes": 0}
    detail_lock = threading.Lock()
    # T-1316: the shared card annotation (annotate_gate): row key -> {at, generation, idea_id, fields} for
    # MONITOR_REUSE_SECONDS, the in-flight computations by row key, and counters (tests, diagnosis). Dropped with the
    # detail reads (a change hint naming the row or its idea, any position change, any write through this router).
    annot_memo: dict[tuple, dict] = {}
    annot_flights: dict[tuple, dict] = {}
    annot_state = {"hits": 0, "joins": 0, "computed": 0}

    def drop_details(event_ids=None, idea_ids=None) -> None:
        with detail_lock:
            detail_state["epoch"] += 1
            if event_ids is None and idea_ids is None:
                detail_cache.clear()
                annot_memo.clear()
                return
            for key in [k for k, v in detail_cache.items()
                        if k in (event_ids or ()) or (idea_ids and v[1] in idea_ids)]:
                detail_cache.pop(key, None)
            for key in [k for k, v in annot_memo.items()
                        if k[0] in (event_ids or ()) or (idea_ids and v["idea_id"] in idea_ids)]:
                annot_memo.pop(key, None)

    def on_change(body: dict) -> None:
        """T-586 change hint (writer thread): drop the detail reads it may have changed."""
        kind, ids = body.get("type"), set(body.get("ids") or ())
        if kind in ("alert_acked", "monitor_changed", "desk_view_changed"):
            return                                  # none enters an inbox row's annotation (T-1380: our own push)
        if body.get("truncated") or not ids or kind in ("position_changed", "quote_freshness_changed"):
            drop_details()                          # sizing, risk day and exposure read your positions
        elif kind in ("inbox_changed", "alert_raised"):
            drop_details(event_ids=ids)
        elif kind in ("new_idea", "idea_state_changed"):
            drop_details(idea_ids=ids)
        else:
            drop_details()

    bus = getattr(live, "change_bus", None)
    if bus is not None and hasattr(bus, "add_listener"):
        bus.add_listener(on_change)

    def bus_seq() -> int | None:
        current = getattr(live, "change_bus", None)
        return getattr(current, "seq", None) if current is not None else None

    async def track_writes(request: Request):
        if request.method in ("GET", "HEAD", "OPTIONS") or request.url.path.startswith("/api/ideas/replay/"):
            yield   # reads, and TEST-mode replays (their own store, never the live monitor), leave the window alone
            return
        from ideas.ideas import monitor as _mon, monitor_cards
        monitor_writes["active"] += 1
        monitor_writes["generation"] += 1   # T-1380: every monitor snapshot is old from here on
        drop_details()
        monitor_cards.drop_feed_reads()   # T-1316: the alerts feed / statistics rows are read fresh after a write
        try:
            yield
        finally:
            monitor_writes["active"] -= 1
            monitor_writes["generation"] += 1
            drop_details()
            monitor_cards.drop_feed_reads()

    router = APIRouter(dependencies=[Depends(track_writes)])

    def catalogue_snapshot() -> tuple:
        """T-229: the cached Kite instrument list (rows, loaded_at) or (None, None); never a Kite call."""
        market = getattr(service, "watch_market", None)
        snapshot = getattr(market, "snapshot", None)
        if snapshot is None:
            return None, None
        try:
            return snapshot()
        except Exception:
            return None, None

    if getattr(live, "catalogue_source", None) is None:
        live.catalogue_source = catalogue_snapshot

    def _underlying_token(name):
        """NSE instrument token for an underlying or index name from the cached catalogue (no Kite call); None if unknown."""
        rows, _ = catalogue_snapshot()
        for r in rows or []:
            if r.get("symbol") == name and r.get("exchange") == "NSE":
                return r.get("instrument_token")
        return None

    try:   # T-331: closed 5m bars for the early-exit warning come from the idea passes' own cache, never a fetch
        from ideas.ideas import early_exit
        early_exit.set_bars_source(early_exit.cache_bars_source(service.cache, _underlying_token))
    except Exception as exc:  # noqa: BLE001 - without it the bar-based causes report "no bar source wired"
        log_suppressed("early_exit_bar_source_unwired", exc)   # T-3502: logged, never silent

    def show_lapses(store: IdeaStore, items: list[dict], cfg: dict | None = None) -> set[str]:
        """T-442: a GET never writes. The lapse sweep runs in the background (api.lapse_sweeper, sweep_seconds); a live
        read shows each due item exactly as the sweep will store it (monitor.project_lapses), so an expired item is
        never shown approvable. A rule that cannot be read leaves rows as stored and is logged. Returns the ids."""
        if store is not live:
            return set()
        import logging
        from ideas.ideas import monitor
        try:
            return {event_id for event_id, _ in monitor.project_lapses(live, items, None, catalogue_snapshot()[0],
                                                                       cfg=cfg)}
        except monitor.MonitoringConfigError as exc:
            logging.getLogger(__name__).warning("inbox_lapse_projection_skipped reason=%s", exc)
            return set()

    LAPSE_FIELDS = ("status", "decided_at", "decision_note", "history")

    def due_lapses(store: IdeaStore) -> dict[str, dict]:
        """T-442: every pending queue row the sweep would lapse now (the sweep's own selection), projected, by event_id."""
        if store is not live:
            return {}
        from ideas.ideas import monitor
        try:
            cfg = monitor.load_monitoring()   # T-1515: one read serves the selection and the projection
        except monitor.MonitoringConfigError as exc:   # rows stay as stored, as the sweep would leave them
            import logging
            logging.getLogger(__name__).warning("inbox_lapse_projection_skipped reason=%s", exc)
            return {}
        rows = store.inbox.select(statuses=[monitor.PENDING], categories=cfg["queue_categories"], limit=100000,
                                  include_quarantined=True)
        due = show_lapses(store, rows, cfg)
        return {row["event_id"]: row for row in rows if row["event_id"] in due}

    def store_for(mode: str) -> IdeaStore:
        if mode == "live":
            return live
        # T-1851: the old shared TEST store (mode=replay) is retired; TEST rows come from a Test-a-day run
        # (GET /api/ideas/test-day/runs/{id}/desk), each run in its own sandbox database
        raise HTTPException(422, "mode must be live (TEST rows: /api/ideas/test-day/runs)")

    ctx = SimpleNamespace(config=config, service=service, live=live, monitor_writes=monitor_writes,
                          detail_cache=detail_cache, detail_state=detail_state, detail_lock=detail_lock,
                          annot_memo=annot_memo, annot_flights=annot_flights, annot_state=annot_state,
                          catalogue_snapshot=catalogue_snapshot, bus_seq=bus_seq, show_lapses=show_lapses,
                          LAPSE_FIELDS=LAPSE_FIELDS, due_lapses=due_lapses, store_for=store_for)
    card_annotation.build(ctx)
    for group in (idea_lists, idea_review, inbox_reads, inbox_decisions, config_personal, monitor_view, links,
                  process_notes, paper_today_view, scorecard_view):
        group.register(router, ctx)
    router.monitor_snapshot = ctx.monitor_snapshot   # T-3266: the Desk view's one source (api.py)
    return router
