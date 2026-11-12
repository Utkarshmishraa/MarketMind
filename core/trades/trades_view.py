"""The Trades page's ONE prepared read (owner 8 Nov 2026, Trades rebuild): GET /api/trades/personal/view.

The trades service builds the whole first view when its data changes (a positions pass, a price tick at most once a
second, a plan write, a close: the tracker's ``changed`` hook) and serves it from memory; the route never builds on the
request path once a view exists. Each part (open positions, totals, closed trades, the check against Kite, the sync
line) carries its own version, so ``?since=<rev>`` answers only the parts that changed since that read, and an unchanged
view is a few bytes. A part that cannot be built says "could not be read" with the reason; the others still show.
Read-only: nothing here places, modifies or cancels an order.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from typing import Any, Callable

from fastapi import APIRouter, Query, Request, Response

from trades import gtt_plan, kite_check, view_lines, view_parts, view_results
from trades.kite_calcs import BasketMargins
from trades.personal_rules import advisory_limits
from trades.wire import conditional_wire

log = logging.getLogger(__name__)

PARTS = ("open", "totals", "closed", "kite", "sync", "results", "notes")
MIN_GAP_SECONDS = 1.0     # owner 8 Nov 2026: a rebuild at most once a second (price ticks)
STALE_SECONDS = 60.0      # a served view older than this asks for a rebuild (still served at once)


def _unreadable(part: str, exc: BaseException) -> dict:
    return {"state": "unreadable", "word": "could not be read",
            "reason": f"{part} could not be read: {type(exc).__name__}" + (f" ({str(exc)[:120]})" if str(exc) else "")}


class TradesView:
    def __init__(self, tracker, clock: Callable[[], datetime] | None = None,
                 monotonic: Callable[[], float] = time.monotonic, margins: BasketMargins | None = None):
        self.tracker = tracker
        # T-3397: each hedged pair's Kite basket margin, read in the background; its answer rebuilds the view
        self.margins = margins or BasketMargins(on_new=lambda: self.on_change("basket_margin"))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic
        self.epoch = uuid.uuid4().hex[:8]
        self.version = 0
        self.parts: dict[str, Any] = {}
        self.hashes: dict[str, str] = {}
        self.part_version: dict[str, int] = {}
        self.built_at: str | None = None
        self.builds = 0
        self._built_mono: float | None = None
        self._closed_key: tuple | None = None
        self._closed_rows: list[dict] | None = None
        self._results: dict | None = None
        self._lock = threading.Lock()
        self._pending = False
        self._loop: asyncio.AbstractEventLoop | None = None
        self.task: asyncio.Future | None = None   # the last build started by a change

    # ── building ──
    def build(self) -> int:
        """Build every part now (one thread at a time); returns the view's version."""
        with self._lock:
            now = self.clock()
            new: dict[str, Any] = {}
            positions = None
            try:
                positions = self.tracker.positions(now, "all")
                new["open"] = {"state": "ok", "rows": [view_parts.open_row(i) for i in positions.get("items") or []
                                                       if str(i.get("status")).upper() == "OPEN"],
                               # T-3356: protective hedges, one net each; T-3397: + each pair's Kite margin
                               "groups": self.margins.annotate(positions.get("hedges") or [], positions.get("items") or [])}
                new["sync"] = view_parts.sync_line(positions)
            except Exception as exc:  # noqa: BLE001 - this part says it could not be read; the others still show
                log.warning("trades_view_part_failed part=open", exc_info=True)
                new["open"] = new["sync"] = _unreadable("Your open positions", exc)
            try:   # owner 11 Nov 2026: the day's advisory lines and after-exit record (the old Trades lines)
                if positions is None:
                    raise RuntimeError("positions not read")
                new["notes"] = view_lines.day_notes(positions)
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=notes", exc_info=True)
                new["notes"] = _unreadable("Today's advisory lines", exc)
            try:
                new["closed"] = {"state": "ok", "rows": self._closed(now)}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=closed", exc_info=True)
                new["closed"] = _unreadable("Your closed trades", exc)
            try:   # T-3420: History's "System GTT plan vs you", per day of the closed legs that had a plan
                if new["closed"].get("state") != "ok":
                    raise RuntimeError("closed trades not read")
                new["gtt"] = {"state": "ok", "days": gtt_plan.day_summary(new["closed"]["rows"])}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=gtt", exc_info=True)
                new["gtt"] = _unreadable("The system GTT plan vs you", exc)
            try:
                if new["closed"].get("state") != "ok":
                    raise RuntimeError("closed trades not read")
                new["results"] = self._results
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=results", exc_info=True)
                new["results"] = _unreadable("Your results", exc)
            try:
                if positions is None:
                    raise RuntimeError("positions not read")
                closed = new["closed"]["rows"] if new["closed"].get("state") == "ok" else []
                new["totals"] = {"state": "ok", **view_parts.totals(positions, closed)}
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=totals", exc_info=True)
                new["totals"] = _unreadable("Today and week totals", exc)
            try:
                new["kite"] = kite_check.check(self.tracker.kite_read, positions)
            except Exception as exc:  # noqa: BLE001
                log.warning("trades_view_part_failed part=kite", exc_info=True)
                new["kite"] = _unreadable("The check against Kite", exc)
            self._commit(new, now)
            return self.version

    def _closed(self, now: datetime) -> list[dict]:
        """The closed legs' rows of the last 30 days and the results part, rebuilt only when the store's change marker
        moved (price ticks never rebuild them). One read reaches back over the trade-types lookback too."""
        today = now.astimezone(view_parts.IST).date()
        key = (self.tracker._closed_marker(), today)
        if key != self._closed_key or self._closed_rows is None:
            limits = advisory_limits()
            start = today - timedelta(days=view_parts.CLOSED_DAYS)
            lookback = limits.get("losing_types_lookback_days")
            first = min(start, today - timedelta(days=int(lookback))) if lookback else start
            legs = self.tracker.closed_trades(first, today).get("items") or []
            rows = [view_parts.closed_row(i) for i in legs if (view_parts._ist_day(i.get("exit_at")) or "") >= start.isoformat()]
            rows.sort(key=lambda r: r.get("exit_at") or "", reverse=True)
            self._results = view_results.results(self.tracker, legs, start, today, limits)
            self._closed_rows, self._closed_key = rows, key
        return self._closed_rows

    def _commit(self, new: dict, now: datetime) -> None:
        hashes = {k: sha256(json.dumps(v, sort_keys=True, default=str).encode()).hexdigest()[:16] for k, v in new.items()}
        changed = [k for k in PARTS if hashes.get(k) != self.hashes.get(k)]
        if changed or not self.version:
            self.version += 1
            for k in changed:
                self.part_version[k] = self.version
            self.parts, self.hashes = new, hashes
        self.built_at = now.isoformat()
        self._built_mono = self.monotonic()
        self.builds += 1

    # ── when to build (the tracker's change hook; no loop of its own) ──
    def attach(self, loop: asyncio.AbstractEventLoop | None = None) -> None:
        self._loop = loop
        self.tracker.on_change.append(self.on_change)

    def on_change(self, _reason: str) -> None:
        """A change the view shows: build once, at most once a second (later changes in that second join it)."""
        loop = self._loop
        if loop is None or self._pending:
            return
        self._pending = True
        gap = 0.0 if self._built_mono is None else max(0.0, MIN_GAP_SECONDS - (self.monotonic() - self._built_mono))
        loop.call_soon_threadsafe(loop.call_later, gap, self._start_build)

    def _start_build(self) -> None:
        self._pending = False
        self.task = asyncio.ensure_future(asyncio.to_thread(self.build))
        self.task.add_done_callback(_log_failure)

    # ── serving (memory only) ──
    def rev(self) -> str:
        return f"{self.epoch}-{self.version}"

    def body(self, since: str | None = None) -> dict:
        base = {"rev": self.rev(), "built_at": self.built_at, "source": "PERSONAL",
                "label": "Your trades — decision support only, no orders placed"}
        known = None
        if since and since.startswith(f"{self.epoch}-"):
            try:
                known = int(since.rsplit("-", 1)[1])
            except ValueError:
                known = None
        if known is None or known > self.version:
            return {**base, "full": True, "parts": dict(self.parts)}
        return {**base, "full": False,
                "parts": {k: v for k, v in self.parts.items() if self.part_version.get(k, 0) > known}}

    def stale(self) -> bool:
        return self._built_mono is None or self.monotonic() - self._built_mono > STALE_SECONDS

    def wire(self, since: str | None = None) -> tuple[bytes, str]:
        raw = json.dumps(self.body(since), sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()
        return raw, f'"trades-view-{self.rev()}-{since or "full"}"'


def _log_failure(task: asyncio.Future) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("trades_view_build_failed error=%s", type(task.exception()).__name__)


def trades_view_router(view: TradesView) -> APIRouter:
    router = APIRouter()

    @router.get("/api/trades/personal/view")
    async def personal_view(request: Request, since: str | None = Query(default=None, max_length=64)) -> Response:
        """The Trades page's whole first view from memory (``since``: only the parts changed after that rev). The first
        read of a fresh process builds it once; a view older than a minute asks for a rebuild and is served at once."""
        if not view.version:
            await asyncio.to_thread(view.build)
        elif view.stale():
            view.on_change("stale")
        raw, etag = view.wire(since)
        return conditional_wire(request, raw, etag)

    return router
