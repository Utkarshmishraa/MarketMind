"""Cross-site request guard shared by MIA's HTTP services (T-089, T-214).

CORS only stops a foreign page from *reading* responses; a browser still sends "simple" cross-site POSTs
(forms, text/plain) to 127.0.0.1. This guard refuses every state-changing request (POST/PUT/PATCH/DELETE)
that a browser marks as coming from another site: a foreign `Origin`, or `Sec-Fetch-Site: cross-site`.
Requests without browser headers (server-to-server calls, curl, the Next.js proxy) are unaffected; the
services listen on loopback only.

WebSockets (T-214): HTTP middleware does not run for websocket scope and CORS does not apply to them, so each
websocket route calls `refuse_cross_site_websocket(ws)` before `accept()`. A handshake whose `Origin` is present
and not allowed is closed with 1008 (policy violation); no `Origin` (non-browser clients) is allowed.

Host header (T-214 / F-5, DNS rebinding): `is_foreign_host()` refuses a *browser* request (one that carries
`Origin` or `Sec-Fetch-*`) whose Host is not loopback or a configured host. Enforcement in the HTTP guard is
opt-in with `MIA_HOST_GUARD=on` until the services' tests address the apps as 127.0.0.1 instead of
TestClient's default `testserver`.
"""
from __future__ import annotations

import os
import hmac
from typing import Iterable
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
DEFAULT_PORTS = (3000, 3100, 8000, 8001, 8002, 8003)
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})
WS_POLICY_VIOLATION = 1008


def _env_list(name: str) -> list[str]:
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


def allowed_origins(extra: Iterable[str] = ()) -> frozenset[str]:
    hosts = ("127.0.0.1", "localhost")
    origins = {f"http://{h}:{p}" for h in hosts for p in DEFAULT_PORTS}
    origins.update(o.rstrip("/") for o in _env_list("MIA_ALLOWED_ORIGINS"))
    origins.update(o.rstrip("/") for o in extra)
    return frozenset(origins)


def hostname(host_header: str) -> str:
    """Host header without the port, lower-case; IPv6 literals keep their brackets."""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        return host.split("]", 1)[0] + "]"
    return host.split(":", 1)[0]


def allowed_hosts(origins: Iterable[str] = ()) -> frozenset[str]:
    """Loopback, `MIA_ALLOWED_HOSTS`, and the hosts of the allowed origins (so a configured origin keeps working)."""
    hosts = set(LOOPBACK_HOSTS)
    hosts.update(hostname(h) for h in _env_list("MIA_ALLOWED_HOSTS"))
    for origin in origins:
        netloc = urlsplit(origin).netloc
        if netloc:
            hosts.add(hostname(netloc))
    return frozenset(hosts)


def is_browser_request(headers) -> bool:
    return bool(headers.get("origin")) or any(headers.get(h) for h in ("sec-fetch-site", "sec-fetch-mode", "sec-fetch-dest"))


def is_foreign_host(headers, hosts: frozenset[str]) -> bool:
    """True for a browser request addressed to a Host outside the allowlist (DNS rebinding)."""
    host = headers.get("host")
    return bool(host) and is_browser_request(headers) and hostname(host) not in hosts


def is_cross_site(method: str, headers, allowed: frozenset[str]) -> bool:
    if method.upper() in SAFE_METHODS:
        return False
    origin = (headers.get("origin") or "").rstrip("/")
    if origin and origin not in allowed:
        return True  # includes "null" (sandboxed/file pages)
    return (headers.get("sec-fetch-site") or "").lower() == "cross-site"


def host_guard_enabled() -> bool:
    return os.getenv("MIA_HOST_GUARD", "off").strip().lower() in {"1", "on", "true", "yes"}


def local_api_token_refusal(headers) -> tuple[int, str] | None:
    """Require the server-only capability token for mutations when configured (T-367).

    Production Orchestrator and Athena apps opt in explicitly. A missing secret fails closed on those apps;
    services that do not opt in retain their existing behavior.
    """
    expected = os.getenv("MARKETMIND_API_TOKEN", "")
    required = os.getenv("MARKETMIND_API_TOKEN_REQUIRED", "").strip().lower() in {"1", "true", "yes", "on"}
    if not expected:
        return (503, "Local API token is not configured") if required else None
    supplied = headers.get("x-marketmind-api-token", "")
    if not hmac.compare_digest(supplied, expected):
        return 401, "Local API token required"
    return None


def _app_origins(app) -> frozenset[str]:
    state = getattr(app, "state", None)
    return getattr(state, "web_guard_origins", None) or allowed_origins()


def websocket_origin_ok(ws, extra_origins: Iterable[str] = ()) -> bool:
    """No Origin (non-browser client) is allowed; a present Origin must be in the app's allowed set."""
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if not origin:
        return True
    try:
        app = ws.app
    except (KeyError, AttributeError):
        app = None
    allowed = _app_origins(app) | {o.rstrip("/") for o in extra_origins}
    return origin in allowed


async def refuse_cross_site_websocket(ws, extra_origins: Iterable[str] = ()) -> bool:
    """Close a foreign-Origin handshake with 1008 before accept(); returns True when the caller must stop."""
    if websocket_origin_ok(ws, extra_origins):
        return False
    await ws.close(code=WS_POLICY_VIOLATION)
    return True


def install_cross_site_guard(app, extra_origins: Iterable[str] = (), *, require_api_token: bool = False) -> None:
    allowed = allowed_origins(extra_origins)
    hosts = allowed_hosts(allowed)
    app.state.web_guard_origins = allowed  # read by websocket routes (refuse_cross_site_websocket)
    app.state.web_guard_hosts = hosts
    check_host = host_guard_enabled()

    @app.middleware("http")
    async def cross_site_guard(request, call_next):
        if check_host and is_foreign_host(request.headers, hosts):
            return JSONResponse(status_code=403, content={"detail": "Host not allowed"})
        if is_cross_site(request.method, request.headers, allowed):
            return JSONResponse(status_code=403, content={"detail": "Cross-site request refused"})
        if require_api_token and request.method.upper() not in SAFE_METHODS:
            refusal = local_api_token_refusal(request.headers)
            if refusal:
                status, detail = refusal
                return JSONResponse(status_code=status, content={"detail": detail})
        return await call_next(request)
