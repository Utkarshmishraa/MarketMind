"""Service token on every mutating route (T-1190, audit R-001/R-002).

Every process on the Docker `backend` network could POST/PUT/PATCH/DELETE to the decisions, trades and server write
routes (forged approvals, a wiped ban list, forged tracker events). This guard refuses every state-changing request
that does not carry the header `X-MarketMind-Service-Token` equal to the machine's service token. Reads (GET, HEAD,
OPTIONS) are unchanged.

* The token lives only in the file named by `MARKETMIND_SERVICE_TOKEN_FILE` (Docker: generated once by
  Run-Docker.ps1 / run-docker.sh under the data root, mounted read-only into the MIA services and the web server; the
  ai container does not get it, it only reads). The value is never logged, printed or returned.
* Fail CLOSED: no variable, a missing or empty file -> every write answers 401 and the service logs that once.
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


HEADER = "X-MarketMind-Service-Token"
ENV = "MARKETMIND_SERVICE_TOKEN_FILE"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
REFUSAL = {"detail": "service token required"}

_log = logging.getLogger(__name__)
_lock = threading.Lock()
_cache: dict[str, tuple[tuple[int, int], str | None]] = {}
_warned: set[str] = set()


def token_path(env: Mapping[str, str] | None = None) -> str:
    return str((os.environ if env is None else env).get(ENV, "") or "").strip()


def read_token(env: Mapping[str, str] | None = None) -> str | None:
    """The machine's service token, or None when it is not configured (unset variable, missing or empty file).
    Re-read when the file changes (size / mtime), so a token written after start is picked up without a restart."""
    path = token_path(env)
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
    """Headers a service-to-service writer attaches; empty when this machine has no token (the callee then refuses)."""
    token = read_token(env)
    return {HEADER: token} if token else {}


# T-1768: the web server's write proxy sets this ONLY on a write that came from this PC (loopback Host, not Tailscale
# Serve); middleware.js strips a browser copy. Approve / reject act on nothing without it (the phone is view only).
LOOPBACK_WRITE_HEADER = "X-MarketMind-Loopback-Write"
VIEW_ONLY_REFUSAL = "View only from this device"


def from_this_pc(headers) -> bool:
    """True when the web proxy marked the write as coming from this PC (only it can: it also holds the token)."""
    return (headers.get(LOOPBACK_WRITE_HEADER) or headers.get(LOOPBACK_WRITE_HEADER.lower()) or "") == "1"


def token_ok(method: str, headers, env: Mapping[str, str] | None = None) -> bool:
    """True for a read, or a write that carries the configured token (constant-time comparison)."""
    if str(method or "").upper() in SAFE_METHODS:
        return True
    expected = read_token(env)
    supplied = headers.get(HEADER) or headers.get(HEADER.lower()) or ""
    if not expected or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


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
        if read_token() is None:
            _warn_unconfigured(service)
            return JSONResponse(status_code=401, content=REFUSAL)
        if not token_ok(request.method, request.headers):
            return JSONResponse(status_code=401, content=REFUSAL)
        return await call_next(request)
