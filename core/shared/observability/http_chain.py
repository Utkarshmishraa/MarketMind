"""T-4131: the ONE middleware chain every FastAPI service of this repository installs (``install_http_chain``).

Owner, 19 Nov 2026: one role per module and service, and the v2 standards (docs/architecture: ADR-0002 section 5 and 8,
ADR-0003 section 4) on every service. It extends what already exists, it is not a second logging system: the lines
go through ``logging`` to shared.observability's handlers (client.configure), the ids are request_context's, the
structured request row stays RequestTelemetry's ``http_request`` event, the budgets are page_timing's.

Outermost first, what every request passes:

1. ``RequestTelemetry`` (shared.observability.client, when the service passes its telemetry client): the request id
   and correlation id (taken from the caller or made here, returned as X-Request-Id / X-Correlation-Id and forwarded
   on the service's own calls), the ``http_request`` row of the Operations log.
2. ``RequestLog``: one plain console line per request and its answer, with the correlation id, the route's time and
   its budget (shared.observability.route_timing), coloured when the console shows colour. Secrets never reach it:
   secret-named query parameters and JSON fields are hidden, the bodies of the portfolio and account routes
   (PRIVATE_BODY_PATHS: positions, holdings, P&L, funds, orders, GTTs, the trades journal, accounts, the Kite
   session) are never shown, bodies are cut.
3. ``SecurityHeaders``: no-sniff, frame deny, no referrer, a strict Content-Security-Policy, same-site resources.
4. ``BodyLimit``: a request body over ``max_body_bytes`` (DEFAULT_MAX_BODY_BYTES unless the service sets its own) is
   refused with 413 in the error shape, before the handler reads it.
5. the existing cross-site guard (shared.observability.web_guard.install_cross_site_guard), unchanged.
6. ``CancelledAnswer``: innermost, a request cancelled before its answer started (the server stopping) answers 503.
7. the one error shape (shared.observability.errors.install_error_shape) for every failed answer.

Auth is not part of the chain: each service keeps its own (service tokens, the web proxy's session) as it is.
Guard: tests/ops/architecture/test_t4131_layers.py (every FastAPI app installs this chain, or is a listed, ticketed
exception until its migration; docs/ARCHITECTURE.md "Target map").
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import time
import uuid
from typing import Iterable
from urllib.parse import parse_qsl

from shared.observability import route_timing
from shared.observability.client import SENSITIVE, sanitize
from shared.observability.errors import (CANCELLED_DETAIL, CANCELLED_REASON, SCOPE_IDS, STATUS_HINTS, error_body,
                                         install_error_shape, request_action)
from shared.observability.redact import redact_text
from shared.observability.request_context import CORRELATION_HEADER, correlation_id, request_id

DEFAULT_MAX_BODY_BYTES = 1024 * 1024   # ADR-0003 section 4: 1 MiB unless a service declares a larger upload
CAPTURE_BYTES = 4096                   # body bytes kept per request and per answer for the console line
CONSOLE_BODY = 160                     # body characters shown on the console line
# T-4132: the characters of a body that are redacted before the cut: twice the shown part, so a secret that starts
# in the shown part is redacted whole; redacting all CAPTURE_BYTES cost ~0.3 ms on every 4 KB market-data quote answer
REDACT_WINDOW = 2 * CONSOLE_BODY
HIDDEN = "[hidden]"
# T-4220 (live 19 Nov 2026: 124 'GET /health' lines in 10 minutes in market-data's docker logs): a health or readiness probe
# that answered fine and within its budget says nothing on the console; the heartbeat still counts it, and a slow,
# refused or failed probe is still a line. Probes are the stack's own checks (watchdog, compose), not a user's reads.
QUIET_PROBE_PATHS = frozenset({"/health", "/health/live", "/health/ready", "/healthz", "/ready", "/live"})
EVENT = "http_answer"                  # the console line's event (console only: RequestTelemetry keeps the row)
# T-4132: every trades route (/api/trades/...) and every broker route that carries the owner's positions, holdings,
# margins, orders, GTTs, fills, portfolios, accounts or the Kite session (all of /kite/ but the index dashboard reads),
# and market-data's account reads, Kite margin / charges calculations and its Kite diagnostics (the account's profile
# and margins probe); the routes are listed in core/trades/tests/test_t4132_http_chain.py,
# core/broker/tests/test_t4132_http_chain.py and core/market_data/tests/test_t4132_http_chain.py
PRIVATE_BODY_PATHS = re.compile(
    r"/(trades|tracker|journal|trade-journal|tradebook|portfolios?|portfolio-analysis|positions|holdings|funds|"
    r"margins|orders|gtts?|pnl|accounts?|active|credentials|personal|mine|notes|screenshots)(/|$)"
    r"|/kite/(?!dashboard/)|/diagnostics/kite(/|$)"
    # T-4132 (ideas): the owner's capital and risk figures (cash at the start of the day, the daily budget, the size a trade
    # would take, the day review and the pre-trade read)
    r"|/(risk-day|risk-budget|day-review|pretrade)(/|$)", re.I)
SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
    (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'"),
    (b"cross-origin-resource-policy", b"same-site"),
)
_ID = re.compile(r"[A-Za-z0-9_-]{1,80}")
_log = logging.getLogger("http")
_RESET, _DIM, _CYAN = "\x1b[0m", "\x1b[2m", "\x1b[36m"


def console_colour(stream=None) -> bool:
    """Colour on the console line: MIA_LOG_COLOUR=1 forces it, NO_COLOR or MIA_LOG_COLOUR=0 turns it off, otherwise
    only when the console is a terminal (docker logs files stay plain)."""
    forced = os.environ.get("MIA_LOG_COLOUR", "").strip().lower()
    if forced in ("0", "off", "false", "no") or os.environ.get("NO_COLOR"):
        return False
    if forced in ("1", "on", "true", "yes"):
        return True
    stream = stream or sys.stderr
    return bool(getattr(stream, "isatty", lambda: False)())


def hidden_query(query: str) -> str:
    """A raw query string with every secret-named parameter's value hidden."""
    pairs = parse_qsl(query, keep_blank_values=True)
    return "&".join(f"{k}={HIDDEN if SENSITIVE.search(k) else v}" for k, v in pairs)


def body_text(raw: bytes, path: str, *, total: int | None = None) -> str:
    """The loggable text of a body: '' when empty, HIDDEN on a private route, secret fields hidden in JSON, cut to
    CONSOLE_BODY characters (``total``: the full size when only part was captured)."""
    if not raw:
        return ""
    if PRIVATE_BODY_PATHS.search(path):
        return HIDDEN
    size = total if total is not None else len(raw)
    window = raw[:REDACT_WINDOW].decode("utf-8", "replace")
    text, more = None, len(raw) > REDACT_WINDOW or size > len(raw)
    # T-4132 (hot reads): a body is parsed and its secret-named JSON fields hidden by name when it was captured whole
    # and is short, or when such a name is in the part that is shown; otherwise only the shown window is redacted
    # (parsing and walking every 4 KB market-data quote answer cost ~0.3 ms per request)
    if size <= len(raw) and (not more or SENSITIVE.search(window.replace("instrument_token", ""))):
        try:
            text = json.dumps(sanitize(json.loads(raw)), ensure_ascii=False, separators=(",", ":"))
            more = len(text) > REDACT_WINDOW
        except (ValueError, UnicodeDecodeError):
            text = None
    if text is None:
        text = window
    shown = redact_text(text[:REDACT_WINDOW])
    if more or len(shown) > CONSOLE_BODY:
        return shown[:CONSOLE_BODY] + f"... ({size:,} bytes)"
    return shown


def quiet_probe(method: str, path: str, status: int, over: bool) -> bool:
    """True for a successful, in-budget GET or HEAD of a health / readiness route: no console line (T-4220)."""
    return method in ("GET", "HEAD") and path.rstrip("/") in QUIET_PROBE_PATHS and status < 400 and not over


# T-4220 / T-4132 (live 19 Nov 2026: "broker, trades and market-data request lines are still raw HTTP access lines";
# market-data 3,806 lines in 15 minutes; ideas would add the busiest app): MM_HTTP_LINES chooses which answers say a
# console line. "all" (the code default: development, tests) = every one; "notable" (the Docker stack sets it) = only what
# a reader acts on: a write (POST, PUT, PATCH, DELETE), a 4xx or 5xx answer, one over its budget. A fast successful read
# is no line: the heartbeat ("Working: answered 749 requests in the last 15 min (9 slow, 0 failed)") counts it.
HTTP_LINES_ENV = "MM_HTTP_LINES"
_LEGACY_HTTP_LINES_ENV = "MIA_HTTP_LINES"


def says_line(method: str, status: int, over: bool, mode: str | None = None) -> bool:
    """Whether this answer writes a console line under ``mode`` (default: MM_HTTP_LINES, then legacy MIA_HTTP_LINES)."""
    mode = ((os.environ.get(HTTP_LINES_ENV) or os.environ.get(_LEGACY_HTTP_LINES_ENV, "")) if mode is None else mode).strip().lower()
    if mode != "notable":
        return True
    return method not in ("GET", "HEAD", "OPTIONS") or status >= 400 or over


def answer_line(method: str, target: str, status: int, ms: float, budget: float, rid: str, *,
                sent: str = "", answered: str = "", colour: bool = False) -> str:
    """'GET /api/market/indices answered 200 in 12 ms (budget 500 ms) #3f9a1c sent {..} answered {..}'; an answer
    over its budget says 'slow'."""
    slow = ms > budget
    code = str(status)
    if colour:
        tint = "\x1b[32m" if status < 300 else "\x1b[33m" if status < 500 else "\x1b[31m"
        code = f"{tint}{code}{_RESET}"
        target = f"{_CYAN}{target}{_RESET}"
    words = f"{method} {target} answered {code} in {ms:.0f} ms"
    words += f" (slow: budget {budget:.0f} ms)" if slow else f" (budget {budget:.0f} ms)"
    tag = f"#{rid[:6]}"
    words += f" {_DIM}{tag}{_RESET}" if colour else f" {tag}"
    if sent:
        words += f" sent {sent}"
    if answered:
        words += f" answered {answered}"
    return words


class RequestLog:
    """ASGI middleware: the console line of every request and its answer, and its route timing against the budget."""

    def __init__(self, app, service: str):
        """Wrap ``app``; ``service`` names the budget owner (perf-budget.json ``apiReads`` service names)."""
        self.app, self.service = app, service

    async def __call__(self, scope, receive, send):
        """Pass the request on; log its answer (status, time, budget, ids, short bodies) when it ends."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        rid, cid, tokens = request_id.get(), correlation_id.get(), None
        if rid is None:   # no RequestTelemetry outside this layer: the chain gives the ids itself
            headers = dict(scope.get("headers") or [])
            supplied = headers.get(CORRELATION_HEADER.encode(), b"").decode("ascii", "ignore")
            rid = uuid.uuid4().hex
            cid = supplied if _ID.fullmatch(supplied) else rid
            tokens = request_id.set(rid), correlation_id.set(cid)
        scope[SCOPE_IDS] = {"request_id": rid, "correlation_id": cid}
        state = {"status": 500, "stream": False, "in": bytearray(), "out": bytearray(), "in_n": 0, "out_n": 0}

        async def logged_receive():
            message = await receive()
            if message["type"] == "http.request":
                body = message.get("body", b"")
                state["in_n"] += len(body)
                if len(state["in"]) < CAPTURE_BYTES:
                    state["in"].extend(body[:CAPTURE_BYTES - len(state["in"])])
            return message

        async def logged_send(message):
            if message["type"] == "http.response.start":
                state["status"] = message["status"]
                headers = dict(message.get("headers") or [])
                state["stream"] = b"text/event-stream" in headers.get(b"content-type", b"")
                if tokens is not None:
                    message = {**message, "headers": [*message.get("headers", []), (b"x-request-id", rid.encode()),
                                                      (CORRELATION_HEADER.encode(), cid.encode())]}
            elif message["type"] == "http.response.body" and not state["stream"]:
                body = message.get("body", b"")
                state["out_n"] += len(body)
                if len(state["out"]) < CAPTURE_BYTES:
                    state["out"].extend(body[:CAPTURE_BYTES - len(state["out"])])
            await send(message)

        try:
            await self.app(scope, logged_receive, logged_send)
        finally:
            try:
                self._say(scope, state, (time.perf_counter() - started) * 1000, rid)
            finally:
                if tokens is not None:
                    correlation_id.reset(tokens[1])
                    request_id.reset(tokens[0])

    def _say(self, scope, state: dict, ms: float, rid: str) -> None:
        """Record the route's time and write its console line (WARNING when it failed with a 5xx or was slow)."""
        path, method = scope["path"], scope["method"]
        route = getattr(scope.get("route"), "path", None) or path
        budget, over = route_timing.record(self.service, route, ms)
        query = scope.get("query_string", b"").decode("latin-1")
        target = path + (f"?{hidden_query(query)}" if query else "")
        line = answer_line(method, target, state["status"], ms, budget, rid, colour=console_colour(),
                           sent=body_text(bytes(state["in"]), path, total=state["in_n"]),
                           answered="(stream)" if state["stream"] else
                           body_text(bytes(state["out"]), path, total=state["out_n"]))
        if quiet_probe(method, path, state["status"], over) or not says_line(method, state["status"], over):
            return
        level = logging.WARNING if state["status"] >= 500 or over else logging.INFO
        _log.log(level, EVENT, extra={"log_event": EVENT, "log_fields": {"line": line}, "mm_console_only": True})


class SecurityHeaders:
    """ASGI middleware: the security headers on every answer (a header the handler set itself is kept)."""

    def __init__(self, app):
        """Wrap ``app``."""
        self.app = app

    async def __call__(self, scope, receive, send):
        """Add SECURITY_HEADERS to the response start."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                headers += [(k, v) for k, v in SECURITY_HEADERS if k not in present]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, with_headers)


class BodyTooLarge(Exception):
    """A streamed request body went over the limit (raised to the handler's body read)."""


class BodyLimit:
    """ASGI middleware: a request body over ``max_bytes`` is refused with 413 in the error shape."""

    def __init__(self, app, max_bytes: int = DEFAULT_MAX_BODY_BYTES):
        """Wrap ``app`` with the limit ``max_bytes``."""
        self.app, self.max_bytes = app, int(max_bytes)

    async def __call__(self, scope, receive, send):
        """Refuse at once on a declared Content-Length over the limit; count a streamed body as it is read."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = dict(scope.get("headers") or []).get(b"content-length", b"").decode("latin-1")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await self._refuse(scope, send, int(declared))
            return
        state = {"seen": 0, "too_big": False, "refused": False}

        async def counted():
            message = await receive()
            if message["type"] == "http.request":
                state["seen"] += len(message.get("body", b""))
                if state["seen"] > self.max_bytes:
                    state["too_big"] = True
                    raise BodyTooLarge()
            return message

        async def tracked(message):
            # FastAPI answers a failed body read itself (400 "error parsing the body"): that answer is replaced by
            # the 413 that says why
            if state["too_big"]:
                if not state["refused"]:
                    state["refused"] = True
                    await self._refuse(scope, send, state["seen"])
                return
            await send(message)

        try:
            await self.app(scope, counted, tracked)
        except Exception:   # BodyTooLarge, or wrapped by an inner BaseHTTPMiddleware's task group
            if not state["too_big"]:
                raise
            # answered below with the 413
        if state["too_big"] and not state["refused"]:
            state["refused"] = True
            await self._refuse(scope, send, state["seen"])

    async def _refuse(self, scope, send, size: int) -> None:
        """Answer 413 with the error shape."""
        body = json.dumps(error_body(f"reading the request {scope['method']} {scope['path']}", "refused",
                                     f"the body has {size:,} bytes; the limit is {self.max_bytes:,}",
                                     "send a smaller request")).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})


class CancelledAnswer:
    """ASGI middleware, the innermost layer of the chain: a request cancelled before its answer started (the server is
    stopping) is answered 503 in the error shape (detail CANCELLED_DETAIL, reason CANCELLED_REASON). RequestTelemetry
    answers the same, but only when nothing sits between it and the route: a BaseHTTPMiddleware in between (the
    cross-site guard, a service-token guard) turns the cancellation into "No response returned" and a 500."""

    def __init__(self, app):
        """Wrap ``app`` (the router)."""
        self.app = app

    async def __call__(self, scope, receive, send):
        """Pass the request on; answer 503 when it is cancelled before its answer started, re-raise after."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state = {"started": False}

        async def tracked(message):
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, receive, tracked)
        except asyncio.CancelledError:
            if state["started"]:
                raise
            body = json.dumps(error_body(request_action(scope["method"], scope["path"]), "failed", CANCELLED_REASON,
                                         STATUS_HINTS[503], detail=CANCELLED_DETAIL)).encode()
            await send({"type": "http.response.start", "status": 503,
                        "headers": [(b"content-type", b"application/json"),
                                    (b"content-length", str(len(body)).encode())]})
            await send({"type": "http.response.body", "body": body})


def install_http_chain(app, *, service: str, telemetry=None, max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
                       cross_site_origins: Iterable[str] = ()) -> None:
    """Install the chain on ``app`` (once, at creation, before it serves). ``service`` names the route budgets'
    owner; ``telemetry`` is the service's shared.observability.client.configure(...) client (None: no Operations
    row, e.g. a REPLAY or test app; the ids and console lines still work). The service's own auth is untouched."""
    if getattr(app.state, "http_chain", None):
        raise RuntimeError(f"the HTTP chain is already installed on {service}")
    from shared.observability.web_guard import install_cross_site_guard
    install_error_shape(app)
    install_cross_site_guard(app, cross_site_origins)       # innermost of the chain (Starlette: last added = outermost)
    app.add_middleware(BodyLimit, max_bytes=max_body_bytes)
    app.add_middleware(SecurityHeaders)
    app.add_middleware(RequestLog, service=service)
    if telemetry is not None:
        from shared.observability.client import RequestTelemetry
        app.add_middleware(RequestTelemetry, client=telemetry)
    # innermost of every middleware, also inside a guard the service installed before the chain (Starlette builds
    # app.user_middleware first to last, outermost to innermost)
    from starlette.middleware import Middleware
    app.user_middleware.append(Middleware(CancelledAnswer))
    app.state.http_chain = service
