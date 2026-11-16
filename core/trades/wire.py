"""The trades service's HTTP wire helpers and the closed-leg list facts (moved out of personal_trades.py for the
Trades page rebuild, owner 8 Nov 2026): a body's bytes and strong ETag, the conditional 200 / 304 answer, the exact bytes
FastAPI sends for a dict, the one caller rule of a service read, and the short hash of one closed leg."""
from __future__ import annotations

import json
from hashlib import sha256

from fastapi import Request, Response


def leg_rev(item: dict) -> str:
    """T-2241: a short hash of the whole closed-leg view (sorted keys), the same in the list and the per-trade read."""
    return sha256(json.dumps(item, sort_keys=True, default=str).encode()).hexdigest()[:12]


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """RFC 9110 weak comparison: any listed tag (or *) equal to ``etag`` ignoring the W/ prefix."""
    if not if_none_match:
        return False
    want = etag.removeprefix("W/")
    return any(t.strip() == "*" or t.strip().removeprefix("W/") == want for t in if_none_match.split(","))


def wire_of(body: dict, name: str) -> tuple[bytes, str]:
    """T-2241: the body's bytes and its strong ETag over them."""
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False).encode()
    return raw, f'"{name}-{sha256(raw).hexdigest()[:24]}"'


def conditional_wire(request: Request, raw: bytes, etag: str) -> Response:
    """T-2241: the bytes with their ETag, or 304 with no body when If-None-Match names it (an unchanged closed-trades
    list re-read every 30 s in session then costs ~200 bytes instead of the whole list).
    ``Cache-Control: no-cache``: the browser may keep it but must ask again each time."""
    headers = {"ETag": etag, "Cache-Control": "no-cache"}
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    return Response(content=raw, media_type="application/json", headers=headers)


def conditional_json(request: Request, body: dict, name: str) -> Response:
    return conditional_wire(request, *wire_of(body, name))


def json_bytes(body: dict) -> bytes:
    """T-2258: the exact bytes FastAPI sends for a dict answer (jsonable_encoder + JSONResponse), so a kept answer is
    byte-for-byte the one a per-request build sends."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.responses import JSONResponse
    return JSONResponse(jsonable_encoder(body)).body


SHARED_CALLERS_EXCLUDED = frozenset({"browser", "web-server", "other"})


def service_reader(request: Request) -> bool:
    """T-2258: another core service's read (a Python HTTP client or an explicit X-MarketMind-Caller tag), by the one
    caller rule of the request log (shared.observability.client.caller_class)."""
    from shared.observability.client import caller_class
    return caller_class(request.headers.get("x-marketmind-caller"),
                        request.headers.get("user-agent")) not in SHARED_CALLERS_EXCLUDED
