"""GET /api/ideas/desk/watch (user 9 Oct 2026): the stable NIFTY bias. READ-ONLY; logic in ideas/desk_watch.py.
Reads only the recorded NIFTY contexts (T-2144: nifty_contexts); it never approves, orders, alerts or changes anything.
T-3266: the staged rule's contract (Insight cross-check, truth checks, risk), the "why no index idea" line and the
scanner shortlist went with the staged lane.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Response
from shared.observability.step_timing import SERVER_TIMING, StepTimer

from ideas import desk_watch as dw

log = logging.getLogger(__name__)
HISTORY_TAIL = 12          # newest recorded contexts merged on each read once the day is loaded


class _History:
    """Today's NIFTY context readings (T-2144: the recorded contexts, storage nifty_contexts). The first read of a day
    loads the day once; later reads merge only the newest few (cheap)."""

    def __init__(self) -> None:
        self.day: date | None = None
        self.contexts: dict[str, dict] = {}

    def update(self, repo, today: date) -> list[dict]:
        if self.day != today:
            self.day, self.contexts = today, {}
            self._merge(repo.nifty_contexts_for_date(today.isoformat()))
        self._merge(repo.recent_nifty_contexts(HISTORY_TAIL))
        return list(self.contexts.values())

    def _merge(self, rows) -> None:
        for ctx in rows or []:
            if isinstance(ctx, dict) and ctx.get("as_of"):
                self.contexts[str(ctx["as_of"])] = ctx


def build_router(repo, settings) -> APIRouter:
    api = APIRouter()
    history = _History()

    @api.get("/api/ideas/desk/watch")
    async def desk_watch(response: Response) -> dict[str, Any]:
        # owner 5 Nov (slow list: Watch 3.5 s, p50 187 ms): each step goes out as Server-Timing and into the request's
        # http_request event (steps_ms), so a slow read names the step that waited (T-1928)
        steps = StepTimer()
        now = datetime.now(timezone.utc)
        today = now.astimezone(dw.IST).date()
        cfg = await asyncio.to_thread(dw.load_config)
        fresh_s = float(getattr(settings, "freshness_seconds", 60))
        out: dict[str, Any] = {"as_of": now.isoformat(), "information_only": True, "entry_alerts": False,
                               "note": "Read-only desk context: nothing here approves, orders or raises an alert."}
        try:
            contexts = await asyncio.to_thread(history.update, repo, today)
        except Exception as exc:  # noqa: BLE001
            log.warning("desk_watch_history_failed error=%s", type(exc).__name__)
            contexts = []
        bar = cfg.get("bar_minutes", 5) if cfg.get("valid") else 5
        readings = dw.bucket_readings(contexts, bar, today)
        out["bias"] = dw.bias_block(readings, cfg, now, fresh_s)
        steps.lap("bias")
        response.headers[SERVER_TIMING] = steps.header()
        return out

    return api
