"""HTTP performance helpers for the Orchestrator (T-250 WS-A; performance review V1, V5, V6).

* `SelectiveGZip` - gzip for JSON / JS / CSS / HTML, never for the decision SSE stream or binary images.
* `JsonETag` - (T-570) an ETag on every 200 JSON GET under /api/ and 304 Not Modified when the request's
  If-None-Match names it, so an unchanged poll sends no body. SelectiveGZip wraps it (hash of the plain body).
* `json_body` / `json_off_loop` - (T-1515) a large JSON body encoded the way FastAPI encodes a returned dict, but
  in a worker thread, so a 1 MB list read does not hold the event loop while every other read waits.
* `ChartCache` - candle cache whose lifetime follows the bar interval, keeps the last good result for stale
  serving when Kite fails (marked stale, never fabricated).
"""
from __future__ import annotations

import asyncio
import hashlib
import time
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, Response
from starlette.middleware.gzip import GZipMiddleware

import market_schedule

IST = ZoneInfo("Asia/Kolkata")


class SelectiveGZip:
    """Wraps Starlette's GZipMiddleware but passes SSE and image routes straight through (gzip would buffer an
    event stream, and PNG is already compressed)."""

    def __init__(self, app, minimum_size: int = 1024, bypass_paths: tuple[str, ...] = ("/api/orchestrator/events",),
                 bypass_suffixes: tuple[str, ...] = ("/image", ".png")):
        self.app = app
        self.gzip = GZipMiddleware(JsonETag(app), minimum_size=minimum_size)   # T-570: ETag inside the gzip layer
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


def json_body(content: Any) -> Response:
    """``content`` rendered exactly as FastAPI renders a returned dict (jsonable_encoder, then JSONResponse). Call it
    from a sync (threadpool) handler; an async handler awaits ``json_off_loop``."""
    return Response(content=JSONResponse(jsonable_encoder(content)).body, media_type="application/json")


async def json_off_loop(content: Any) -> Response:
    """T-1515 (owner 23 Oct 2026: every page too slow): FastAPI encodes a returned dict ON the event loop, also for a
    sync handler. The Desk's list reads (inbox 0.8 MB, ideas 0.85 MB, session outcomes 1 MB live) each held the loop
    0.2-0.7 s, so the Desk's ~40 parallel load reads queued behind them (3-6 s each). Same bytes, worker thread."""
    return await asyncio.to_thread(json_body, content)


def etag_matches(if_none_match: str | None, etag: str | None) -> bool:
    """RFC 9110 13.1.2 weak comparison: any listed entity tag (or ``*``) equal to ``etag`` ignoring the W/ prefix."""
    if not if_none_match or not etag:
        return False
    want = etag.strip().removeprefix("W/")
    for tag in if_none_match.split(","):
        tag = tag.strip()
        if tag == "*" or tag.removeprefix("W/") == want:
            return True
    return False


class JsonETag:
    """T-570 (desk polling load): a weak ETag on every 200 ``application/json`` GET under ``/api/`` and a 304 with no
    body when If-None-Match names it. The handler still runs (this saves bytes and browser JSON parsing, not server
    work; GET /monitor has its own cheaper path and sets its own ETag, which is left alone). Event streams, other
    media types, non-GET methods and responses that already carry an ETag pass through untouched."""

    def __init__(self, app, prefix: str = "/api/"):
        self.app, self.prefix = app, prefix

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") != "GET" or not scope.get("path", "").startswith(self.prefix):
            await self.app(scope, receive, send)
            return
        inm = None
        for key, value in scope.get("headers", []):
            if key == b"if-none-match":
                inm = value.decode("latin-1")
                break
        start: dict | None = None
        chunks: list[bytes] = []
        passthrough = False

        async def wrapped(message):
            nonlocal start, passthrough
            if passthrough:
                await send(message)
                return
            if message["type"] == "http.response.start":
                headers = {k.lower(): v for k, v in message.get("headers", [])}
                ctype = headers.get(b"content-type", b"")
                if (message.get("status") != 200 or b"etag" in headers or not ctype.startswith(b"application/json")):
                    passthrough = True
                    await send(message)
                    return
                start = message
                return
            if message["type"] == "http.response.body" and start is not None:
                chunks.append(message.get("body", b""))
                if message.get("more_body", False):
                    return
                body = b"".join(chunks)
                etag = 'W/"' + hashlib.blake2b(body, digest_size=12).hexdigest() + '"'
                headers = [(k, v) for k, v in start.get("headers", []) if k.lower() != b"content-length"]
                headers.append((b"etag", etag.encode("latin-1")))
                if etag_matches(inm, etag):
                    keep = [(k, v) for k, v in headers if k.lower() != b"content-type"]
                    await send({"type": "http.response.start", "status": 304, "headers": keep})
                    await send({"type": "http.response.body", "body": b""})
                    return
                headers.append((b"content-length", str(len(body)).encode("latin-1")))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": body})
                return
            await send(message)

        await self.app(scope, receive, wrapped)


# Minutes per bar; "day" handled separately.
_BAR_MINUTES = {"1m": 1, "3m": 3, "5m": 5, "15m": 15, "60m": 60}


def chart_ttl_seconds(timeframe: str, now: datetime | None = None, grace: float = 3.0) -> float:
    """Seconds a fetched chart stays fresh: until the next bar boundary plus `grace` (a new closed bar can only
    appear then). Bars are anchored at the session open and `day` bars change once the official close is known;
    both come from the session schedule (T-492: market_schedule, CM_CAS: open 09:15, official close 15:35 in the
    closing-auction era from 3 Aug 2026, 15:30 before; NSE/CMTR/74466). No schedule row -> 60 s."""
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    schedule = market_schedule.load()
    if timeframe == "day":
        known = schedule.at(now.date(), schedule.official_close_known_at(now.date(), "CM_CAS"))
        if known is None:
            return 60.0
        if known <= now:
            tomorrow = now.date() + timedelta(days=1)
            known = schedule.at(tomorrow, schedule.official_close_known_at(tomorrow, "CM_CAS"))
            if known is None:
                return 60.0
        return max(5.0, min((known - now).total_seconds(), 86400.0))
    minutes = _BAR_MINUTES.get(timeframe)
    if minutes is None:
        return 60.0
    anchor = market_schedule.session_open_at(now.date())
    if anchor is None:
        return 60.0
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
