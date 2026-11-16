"""Service token on every mutating route (T-1190, audit R-001/R-002).

Every process on the Docker `backend` network could POST/PUT/PATCH/DELETE to the decisions, trades and server write
routes (forged approvals, a wiped ban list, forged tracker events). This guard refuses every state-changing request
that does not carry the header `X-MarketMind-Service-Token` equal to the machine's service token. Reads (GET, HEAD,
OPTIONS) are unchanged.

* The token lives only in the file named by `MARKETMIND_SERVICE_TOKEN_FILE` (Docker: generated once by
  Run-Docker.ps1 under the data root, mounted read-only into the core services and the web server; the
  ai container does not get it, it only reads). The value is never logged, printed or returned.
* Fail CLOSED: no variable, a missing or empty file -> every write answers 401 and the service logs that once.
* T-3497: a few READS are guarded too (``require_service_token``: market-data's Kite account bodies and permission
  probe), since every container on the backend network (and the dev web on the market mirror) could otherwise read them.
* Callers: the Next.js server attaches the header server-side to proxied browser writes (the browser never sees the
  token); service-to-service writers use `service_headers()`.
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
from pathlib import Path
from typing import Mapping

from shared.observability.request_context import forwarded_headers


HEADER = "X-MarketMind-Service-Token"
ENV = "MARKETMIND_SERVICE_TOKEN_FILE"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
REFUSAL = {"detail": "service token required"}

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_cache: dict[str, tuple[tuple[int, int], str | None]] = {}
_warned: set[str] = set()


# T-3415 (owner scope rule: the narrowest): the telemetry token. A service that may not write anything else (ai: it
# holds no service token) gets this one only; with it a write is let through on the events intake alone, and the intake
# keeps only that writer's own service rows (ideas.operations TELEMETRY_ONLY_SERVICES). Generated once by Run-Docker.ps1
# beside the service token; never logged, printed or returned.
TELEMETRY_ENV = "MARKETMIND_TELEMETRY_TOKEN_FILE"
TELEMETRY_INTAKE = "/api/ideas/operations/events"


def token_path(env: Mapping[str, str] | None = None, variable: str = ENV) -> str:
    return str((os.environ if env is None else env).get(variable, "") or "").strip()


def read_token(env: Mapping[str, str] | None = None, variable: str = ENV) -> str | None:
    """The machine's service token (or with ``variable`` TELEMETRY_ENV the telemetry token), or None when it is not
    configured (unset variable, missing or empty file). Re-read when the file changes (size / mtime), so a token
    written after start is picked up without a restart."""
    path = token_path(env, variable)
    if not path:
        return None
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    key = (stat.st_mtime_ns, stat.st_size)
    with _lock:
        cached = _cache.get(path)
        if cached and cached[0] == key:
            return cached[1]
    try:
        token = Path(path).read_text(encoding="utf-8").strip() or None
    except (OSError, UnicodeDecodeError):
        token = None
    with _lock:
        _cache[path] = (key, token)
    return token


def service_headers(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Headers a service-to-service caller attaches: the service token (none when this machine has no token: the callee
    then refuses a write) and, T-3502, the correlation id of the request being answered (request_context), so the
    callee's rows join the caller's."""
    token = read_token(env)
    return {**forwarded_headers(), **({HEADER: token} if token else {})}


def telemetry_headers(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """T-3415: the headers the telemetry client attaches: the service token when this process has one, else the
    telemetry token (a telemetry-only writer such as ai); empty when it has neither (the intake then refuses)."""
    token = read_token(env) or read_token(env, TELEMETRY_ENV)
    return {HEADER: token} if token else {}


def telemetry_token_ok(path: str, headers, env: Mapping[str, str] | None = None) -> bool:
    """True when a write to the events intake carries the configured telemetry token (constant-time comparison)."""
    if path != TELEMETRY_INTAKE:
        return False
    expected = read_token(env, TELEMETRY_ENV)
    supplied = headers.get(HEADER) or headers.get(HEADER.lower()) or ""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


# T-1768: the web server's write proxy sets this ONLY on a write that came from this PC (loopback Host, not Tailscale
# Serve); middleware.js strips a browser copy. Approve / reject act on nothing without it (the phone is view only).
LOOPBACK_WRITE_HEADER = "X-MarketMind-Loopback-Write"
VIEW_ONLY_REFUSAL = "View only from this device"


def from_this_pc(headers) -> bool:
    """True when the web proxy marked the write as coming from this PC (only it can: it also holds the token)."""
    return (headers.get(LOOPBACK_WRITE_HEADER) or headers.get(LOOPBACK_WRITE_HEADER.lower()) or "") == "1"


def caller_token_ok(headers, env: Mapping[str, str] | None = None) -> bool:
    """True when the request carries the configured service token (constant-time comparison); False when this machine
    has none (fail closed)."""
    expected = read_token(env)
    supplied = headers.get(HEADER) or headers.get(HEADER.lower()) or ""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def token_ok(method: str, headers, env: Mapping[str, str] | None = None) -> bool:
    """True for a read, or a write that carries the configured token (constant-time comparison)."""
    if str(method or "").upper() in SAFE_METHODS:
        return True
    return caller_token_ok(headers, env)


def _require_service_token(request) -> None:
    from fastapi import HTTPException

    if read_token() is None:
        _warn_unconfigured("service-token read guard")
        raise HTTPException(status_code=401, detail=REFUSAL["detail"])
    if not caller_token_ok(request.headers):
        raise HTTPException(status_code=401, detail=REFUSAL["detail"])


def require_service_token():
    """T-3497: a FastAPI dependency (``Depends(require_service_token())``) for a READ that only the stack's own services
    may make (the Kite account bodies and the Kite permission probe): 401 without the machine's service token, also on
    GET; fail closed when it is not configured. The browser never sends it: the services attach it server-side
    (service_headers). FastAPI is imported only here, so this module stays importable without it."""
    from starlette.requests import Request

    def dependency(request) -> None:
        _require_service_token(request)
    dependency.__annotations__ = {"request": Request, "return": None}   # a real class: FastAPI injects the request
    return dependency


def _warn_unconfigured(service: str) -> None:
    if service in _warned:
        return
    _warned.add(service)
    _log.warning("service_token_unconfigured service=%s variable=%s: every write route answers 401 until the token "
                 "file exists (fail closed, T-1190)", service, ENV,
                 extra={"service_name": service, "event": "service_token_unconfigured"})


def install_service_token_guard(app, service: str) -> None:
    """App-wide middleware: a write without the right token answers 401 before any route code runs."""
    from starlette.responses import JSONResponse

    app.state.service_token_guard = True   # tests/ops and the router sweeps check it is installed

    @app.middleware("http")
    async def service_token_guard(request, call_next):
        if request.method.upper() in SAFE_METHODS:
            return await call_next(request)
        # T-3415: the telemetry token opens the events intake only, and marks the request so the intake keeps only
        # the telemetry-only writer's own rows (it can never write as another service or reach any other route)
        request.state.telemetry_only = False
        if telemetry_token_ok(request.url.path, request.headers):
            request.state.telemetry_only = True
            return await call_next(request)
        if read_token() is None:
            _warn_unconfigured(service)
            return JSONResponse(status_code=401, content=REFUSAL)
        if not token_ok(request.method, request.headers):
            return JSONResponse(status_code=401, content=REFUSAL)
        return await call_next(request)
