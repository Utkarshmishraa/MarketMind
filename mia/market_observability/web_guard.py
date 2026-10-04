"""Cross-site request guard shared by MIA's HTTP services (T-089).

CORS only stops a foreign page from *reading* responses; a browser still sends "simple" cross-site POSTs
(forms, text/plain) to 127.0.0.1. This guard refuses every state-changing request (POST/PUT/PATCH/DELETE)
that a browser marks as coming from another site: a foreign `Origin`, or `Sec-Fetch-Site: cross-site`.
Requests without browser headers (server-to-server calls, curl, the Next.js proxy) are unaffected; the
services listen on loopback only.
"""
from __future__ import annotations

import os
from typing import Iterable

from starlette.responses import JSONResponse

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
DEFAULT_PORTS = (3000, 3100, 8000, 8001, 8002, 8003)


def allowed_origins(extra: Iterable[str] = ()) -> frozenset[str]:
    hosts = ("127.0.0.1", "localhost")
    origins = {f"http://{h}:{p}" for h in hosts for p in DEFAULT_PORTS}
    origins.update(o.strip().rstrip("/") for o in os.getenv("MIA_ALLOWED_ORIGINS", "").split(",") if o.strip())
    origins.update(o.rstrip("/") for o in extra)
    return frozenset(origins)


def is_cross_site(method: str, headers, allowed: frozenset[str]) -> bool:
    if method.upper() in SAFE_METHODS:
        return False
    origin = (headers.get("origin") or "").rstrip("/")
    if origin and origin not in allowed:
        return True  # includes "null" (sandboxed/file pages)
    return (headers.get("sec-fetch-site") or "").lower() == "cross-site"


def install_cross_site_guard(app, extra_origins: Iterable[str] = ()) -> None:
    allowed = allowed_origins(extra_origins)

    @app.middleware("http")
    async def cross_site_guard(request, call_next):
        if is_cross_site(request.method, request.headers, allowed):
            return JSONResponse(status_code=403, content={"detail": "Cross-site request refused"})
        return await call_next(request)
