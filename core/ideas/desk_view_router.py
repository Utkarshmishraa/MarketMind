"""T-3266: GET /api/ideas/desk/view, the Desk's one prepared read (rows: ideas/desk_view.py).

The view is built from the one /monitor build (ideas/ideas/desk_snapshot.py MonitorSnapshot.latest) and kept in memory
with its version:

* built when its data changes: a change hint on the T-586 bus (new idea, idea state, inbox row, alert, position, the
  monitor's own rebuild) while a Desk read this view in the last DESK_LEASE_SECONDS, one build after COALESCE_SECONDS;
  with an open position, again every monitoring poll period (prices move without a hint);
* served from memory: a GET whose monitor build is the one the view was made from returns the kept bytes (an
  If-None-Match of its ETag gets 304); only a newer monitor build makes a new view;
* a new version is announced as ``desk_view_changed`` on GET /api/ideas/events, so the Desk re-reads it at once.

A monitor build that fails is served as every part "could not be read" with the reason (and retried on the next read).
Decision support only: nothing here writes, approves or orders anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import Response

from ideas import desk_view
from ideas.http_perf import etag_matches

_log = logging.getLogger(__name__)   # routed to the central Operations collector by shared.observability

monotonic = time.monotonic       # tests replace it
KEY = ("live", None)             # the Desk reads every segment of the live monitor
DESK_LEASE_SECONDS = 150.0       # a Desk read within this is "open" (above the stream's 120 s safety re-read)
COALESCE_SECONDS = 0.3           # a burst of change hints becomes one build
QUIET = frozenset({"desk_view_changed", "nifty_context_recorded", "observed_changed"})   # never enter the view


class DeskView:
    """The kept Desk view and the one build of it at a time."""

    def __init__(self, latest, bus=None, indices=None) -> None:
        self.latest = latest                 # async (key) -> (monitor result, meta)
        self.indices = indices or (lambda: None)   # the last index answer the service already read (no read here)
        self.bus = bus if bus is not None and hasattr(bus, "add_listener") else None
        self.entry: dict | None = None       # {body, etag, version, inputs, built_at, build_ms}
        self.viewed = -1e18
        self.loop: asyncio.AbstractEventLoop | None = None
        self.lock = asyncio.Lock()
        self.stats = {"builds": 0, "served": 0, "pushed": 0}
        self._push = self._timer = None
        if self.bus is not None:
            self.bus.add_listener(self.on_change)

    def leased(self) -> bool:
        return monotonic() - self.viewed < DESK_LEASE_SECONDS

    # ---------------------------------------------------------------- push (any thread -> event loop)
    def on_change(self, body: dict) -> None:
        loop = self.loop
        if body.get("type") in QUIET or loop is None or loop.is_closed() or not self.leased():
            return
        try:
            loop.call_soon_threadsafe(self._arm)
        except RuntimeError:   # the loop closed between the check and the call
            pass

    def _arm(self, delay: float = COALESCE_SECONDS) -> None:
        if self._push is None and self.loop is not None:
            self._push = self.loop.call_later(delay, self._fire)

    def _fire(self) -> None:
        self._push = None
        if self.leased():
            task = asyncio.ensure_future(self.ensure())
            task.add_done_callback(lambda t: t.cancelled() or t.exception())

    def _arm_refresh(self, result: dict | None) -> None:
        """An open position: build again after the monitoring poll period while a Desk is open."""
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        active = (result or {}).get("active") or []
        live = [r for r in active if isinstance(r, dict) and r.get("quote_state") != "MARKET_CLOSED"]
        if not live or self.loop is None or not self.leased():
            return
        period = float(((result or {}).get("config") or {}).get("poll_seconds") or 15.0)
        self._timer = self.loop.call_later(period, self._fire)

    # ---------------------------------------------------------------- build / serve (event loop)
    async def ensure(self) -> dict:
        """The current view: the kept one when it was made from the monitor build a read is served now, else a new one."""
        self.loop = asyncio.get_running_loop()
        async with self.lock:
            try:
                result, meta = await self.latest(KEY)
            except Exception as exc:  # noqa: BLE001 - served as "could not be read", retried on the next read
                detail = getattr(exc, "detail", None) or str(exc) or type(exc).__name__
                _log.warning("desk_view_monitor_failed reason=%s", detail)
                return await self._store(None, None, str(detail), keep=False, indices=self.indices())
            indices = self.indices()
            inputs = (meta.get("version"), _stamp_of(indices))
            if self.entry is not None and self.entry["inputs"] == inputs and meta.get("version"):
                return self.entry
            entry = await self._store(result, meta, None, keep=True, indices=indices, inputs=inputs)
            self._arm_refresh(result)
            return entry

    async def _store(self, result, meta, error, keep: bool, indices=None, inputs=None) -> dict:
        started = time.perf_counter()
        body = await asyncio.to_thread(desk_view.build, result, meta, error, indices)
        build_ms = round((time.perf_counter() - started) * 1000, 1)
        built_at = datetime.now(timezone.utc).isoformat()
        raw = json.dumps({**body, "built_at": built_at, "build_ms": build_ms}, separators=(",", ":")).encode()
        entry = {"body": raw, "etag": f'"desk-{body["version"]}"', "version": body["version"],
                 "inputs": inputs if keep else None, "built_at": built_at,
                 "build_ms": build_ms}
        self.stats["builds"] += 1
        old, self.entry = self.entry, entry
        if old is not None and old["version"] != entry["version"]:
            self._publish(entry)
        return entry

    def _publish(self, entry: dict) -> None:
        if self.bus is None or not hasattr(self.bus, "change"):
            return
        self.stats["pushed"] += 1
        self.bus.change("desk_view_changed", ["desk"], version=entry["version"], built_at=entry["built_at"])

    async def serve(self) -> dict:
        self.viewed = monotonic()
        self.stats["served"] += 1
        return await self.ensure()


def _stamp_of(indices) -> str | None:
    """When the index answer was received (a new answer makes a new view)."""
    return ((indices or {}).get("orchestrator") or {}).get("received_at") if isinstance(indices, dict) else None


def build_router(monitor_snapshot, bus=None, indices=None) -> APIRouter:
    router = APIRouter()
    view = DeskView(monitor_snapshot.latest, bus, indices)
    router.desk_view = view

    @router.get("/api/ideas/desk/view")
    async def desk_view_read(request: Request):
        """The Desk's whole first view, ranked act now / watch / info (ideas/desk_view.py), from memory."""
        started = time.perf_counter()
        entry = await view.serve()
        headers = {"ETag": entry["etag"], "Cache-Control": "no-cache", "X-Desk-View-Built-At": entry["built_at"],
                   "Server-Timing": f"serve;dur={(time.perf_counter() - started) * 1000:.1f}, build;dur={entry['build_ms']}"}
        if etag_matches(request.headers.get("if-none-match"), entry["etag"]):
            return Response(status_code=304, headers=headers)
        return Response(content=entry["body"], media_type="application/json", headers=headers)

    return router
