"""T-4131: one error shape for every HTTP answer that failed (the v2 standard, ADR-0002 section 5).

Every error body says what the service was doing, what happened, why, and what the user can do::

    {"action": "reading the option chain of NIFTY", "outcome": "failed" | "refused",
     "reason": "no instrument list for NFO in /opt/mia/data", "hint": "log in to Kite from System", "detail": ...}

``detail`` keeps what FastAPI answered before (a string or the validation errors), so a caller that reads ``detail``
keeps working while the services migrate to the chain (docs/ARCHITECTURE.md "Target map"); new code reads ``reason``.
No generic text: an unexpected exception is answered with the request it was serving and the exception's type and
(redacted) message, and is logged with the request's correlation id so the answer and the log line can be matched.

Services raise :class:`AppError`; ``install_error_shape(app)`` (called by shared.observability.http_chain) turns it,
an ``HTTPException``, a validation error and any other exception into this shape with a precise status.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from shared.observability.redact import redact_text
from shared.observability.request_context import CORRELATION_HEADER, correlation_id, request_id

OUTCOMES = ("failed", "refused")
SCOPE_IDS = "marketmind.ids"   # the scope key http_chain.RequestLog stores the request's ids under
REASON_MAX = 300
# a request cancelled before its answer started (the server is stopping): RequestTelemetry's and the chain's
# CancelledAnswer's 503 say these words
CANCELLED_DETAIL, CANCELLED_REASON = "request_cancelled", "server_shutting_down"
_log = logging.getLogger("http")

# a hint per status for the errors that carry none (what the user can do; '' = nothing useful to say)
STATUS_HINTS = {
    400: "check the values sent", 401: "sign in again", 403: "this caller may not do that",
    404: "check the name or the address", 405: "use the method this address accepts",
    409: "reload and try again", 413: "send a smaller request", 422: "check the fields named in the reason",
    429: "wait a moment and try again", 502: "an upstream service did not answer properly; try again shortly",
    503: "the service is starting or a dependency is down; try again shortly",
    504: "an upstream service took too long; try again shortly",
}


@dataclass
class AppError(Exception):
    """A failure the service can explain.

    Args:
        action: what the code was doing, e.g. "reading the F&O ban list of 2026-11-19".
        reason: why it failed, with the input that matters, e.g. "no list stored for 2026-11-19".
        hint: what the user can do about it, or None.
        status: the HTTP status (400 bad input, 403 refused, 404 not found, 409 conflict, 422 invalid value,
            502 a provider failed, 503 a dependency is missing).
        outcome: "failed", or "refused" when a rule stopped it on purpose.
    """

    action: str
    reason: str
    hint: str | None = None
    status: int = 400
    outcome: str = "failed"

    def __str__(self) -> str:
        """One plain line: '<action> <outcome>: <reason>'."""
        return f"{self.action} {self.outcome}: {self.reason}"


def error_body(action: str, outcome: str, reason: str, hint: str | None = None, *, detail: Any = None) -> dict:
    """The one error body. ``outcome`` must be one of OUTCOMES; ``reason`` is redacted and cut to REASON_MAX;
    ``detail`` (the pre-chain FastAPI field) defaults to the reason."""
    if outcome not in OUTCOMES:
        raise ValueError(f"error outcome {outcome!r} is not one of {OUTCOMES}")
    reason = redact_text(reason or "no reason given", REASON_MAX)
    body = {"action": action, "outcome": outcome, "reason": reason, "hint": hint}
    body["detail"] = reason if detail is None else detail
    return body


def request_action(method: str, route: str) -> str:
    """The action of a request when the service named none: 'answering GET /api/market/indices'."""
    return f"answering {method} {route}"


def outcome_of(status: int) -> str:
    """'refused' for a 4xx (the request was turned down), 'failed' for a 5xx."""
    return "refused" if 400 <= status < 500 else "failed"


def _route(request) -> str:
    """The matched route template (never a value) when known, else the path."""
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


def _reason_of_detail(detail: Any, status: int) -> str:
    """Plain words from an HTTPException detail: its text, a dict's own reason / message / detail, else the status."""
    if isinstance(detail, str) and detail.strip():
        return detail
    if isinstance(detail, dict):
        for key in ("reason", "message", "detail", "error"):
            if isinstance(detail.get(key), str) and detail[key].strip():
                return detail[key]
    try:
        return f"HTTP {status} {HTTPStatus(status).phrase}"
    except ValueError:
        return f"HTTP {status}"


def validation_reason(errors: list[dict]) -> str:
    """'query ts: field required; body symbol: string too long' from FastAPI's validation errors."""
    parts = []
    for err in errors[:5]:
        where = " ".join(str(p) for p in err.get("loc") or () if p != "body") or "request"
        parts.append(f"{where}: {err.get('msg') or 'invalid'}")
    more = len(errors) - len(parts)
    return "; ".join(parts) + (f" (+{more} more)" if more > 0 else "")


def install_error_shape(app) -> None:
    """Answer every error of ``app`` in the one shape: AppError, HTTPException (its headers kept), request validation
    (422) and any other exception (500, logged with its stack and the request's ids)."""
    from fastapi.encoders import jsonable_encoder
    from fastapi.exceptions import RequestValidationError
    from starlette.exceptions import HTTPException as StarletteHTTPException
    from starlette.responses import JSONResponse

    async def app_error(request, exc: AppError):
        return JSONResponse(error_body(exc.action, exc.outcome, exc.reason, exc.hint), status_code=exc.status)

    async def http_error(request, exc: StarletteHTTPException):
        status = exc.status_code
        body = error_body(request_action(request.method, _route(request)), outcome_of(status),
                          _reason_of_detail(exc.detail, status), STATUS_HINTS.get(status), detail=exc.detail)
        return JSONResponse(jsonable_encoder(body), status_code=status, headers=getattr(exc, "headers", None))

    async def invalid(request, exc: RequestValidationError):
        errors = jsonable_encoder(exc.errors())
        body = error_body(request_action(request.method, _route(request)), "refused", validation_reason(errors),
                          STATUS_HINTS[422], detail=errors)
        return JSONResponse(body, status_code=422)

    async def unexpected(request, exc: Exception):
        action = request_action(request.method, _route(request))
        reason = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
        # the chain's RequestLog keeps the ids on the scope: the request's context is already reset when Starlette's
        # outermost error middleware calls this handler
        ids = request.scope.get(SCOPE_IDS) or {"request_id": request_id.get(), "correlation_id": correlation_id.get()}
        _log.error("http_unhandled", exc_info=exc,
                   extra={"log_event": "http_unhandled", "log_fields": {"action": action, **ids}})
        hint = f"the error is logged with request id {ids['request_id']}" if ids["request_id"] else None
        # T-4132: Starlette answers this one outside the chain's middleware (ServerErrorMiddleware is outermost), so
        # the answer carries the chain's headers and ids itself
        from shared.observability.http_chain import SECURITY_HEADERS
        headers = {k.decode(): v.decode() for k, v in SECURITY_HEADERS}
        if ids["request_id"]:
            headers["x-request-id"] = ids["request_id"]
        if ids["correlation_id"]:
            headers[CORRELATION_HEADER] = ids["correlation_id"]
        return JSONResponse(error_body(action, "failed", reason, hint, detail="Internal Server Error"),
                            status_code=500, headers=headers)

    app.add_exception_handler(AppError, app_error)
    app.add_exception_handler(StarletteHTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid)
    app.add_exception_handler(Exception, unexpected)
