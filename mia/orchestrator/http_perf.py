"""HTTP performance helpers for the Orchestrator (T-250 WS-A; performance review V1, V5, V6).

* `SelectiveGZip` - gzip for JSON / JS / CSS / HTML, never for the decision SSE stream or binary images.
* `ChartCache` - candle cache whose lifetime follows the bar interval, keeps the last good result for stale
  serving when Kite fails (marked stale, never fabricated).
"""
from __future__ import annotations

import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from starlette.middleware.gzip import GZipMiddleware

IST = ZoneInfo("Asia/Kolkata")


class SelectiveGZip:
    """Wraps Starlette's GZipMiddleware but passes SSE and image routes straight through (gzip would buffer an
    event stream, and PNG is already compressed)."""

    def __init__(self, app, minimum_size: int = 1024, bypass_paths: tuple[str, ...] = ("/api/orchestrator/events",),
                 bypass_suffixes: tuple[str, ...] = ("/image", ".png")):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=minimum_size)
        self.bypass_paths, self.bypass_suffixes = bypass_paths, bypass_suffixes

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            accept = b""
            for key, value in scope.get("headers", []):
                if key == b"accept":
                    accept = value
                    break
            if (path in self.bypass_paths or path.endswith(self.bypass_suffixes) or b"text/event-stream" in accept):
                await self.app(scope, receive, send)
                return
            await self.gzip(scope, receive, send)
            return
        await self.app(scope, receive, send)


# Minutes per bar; "day" handled separately.
_BAR_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}


def chart_ttl_seconds(timeframe: str, now: datetime | None = None, grace: float = 3.0) -> float:
    """Seconds a fetched chart stays fresh: until the next bar boundary plus `grace` (a new closed bar can only
    appear then). NSE bars are anchored at 09:15 IST, so hourly bars close at :15; `day` bars change after the
    15:30 close, so they stay fresh until the next 15:35 IST."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    if timeframe == "day":
        target = now.replace(hour=15, minute=35, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return max(5.0, min((target - now).total_seconds(), 86400.0))
    minutes = _BAR_MINUTES.get(timeframe)
    if minutes is None:
        return 60.0
    anchor = now.replace(hour=9, minute=15, second=0, microsecond=0)
    since_anchor = (now - anchor).total_seconds()
    step = minutes * 60
    into_bar = since_anchor % step          # python modulo: valid before 09:15 too
    return max(5.0, step - into_bar + grace)


class ChartCache:
    def __init__(self, max_entries: int = 50):
        self.max_entries = max_entries
        self._items: OrderedDict[Any, tuple[float, float, dict]] = OrderedDict()   # key -> (expires, stored_at, result)

    def fresh(self, key) -> dict | None:
        item = self._items.get(key)
        if item and time.monotonic() < item[0]:
            self._items.move_to_end(key)
            return item[2]
        return None

    def stale(self, key, reason: str) -> dict | None:
        """Last good result for `key`, marked stale with its age. Never invents data."""
        item = self._items.get(key)
        if not item:
            return None
        return {**item[2], "stale": True, "stale_reason": reason[:200],
                "stale_age_seconds": round(time.monotonic() - item[1], 1)}

    def put(self, key, result: dict, timeframe: str) -> None:
        now = time.monotonic()
        self._items[key] = (now + chart_ttl_seconds(timeframe), now, result)
        self._items.move_to_end(key)
        while len(self._items) > self.max_entries:
            self._items.popitem(last=False)
