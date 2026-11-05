"""Local service URL guard (security review 20, SSRF note).

Local service URLs taken from the environment must point at this machine, or at an explicitly approved Compose
service origin when the private Docker network flag is enabled. Anything else falls back to the default and logs one
warning; the URL itself is never logged (it could carry credentials).
"""
from __future__ import annotations

import asyncio
import logging
import os
import ssl
import threading
from urllib.parse import urlparse

import httpx

_log = logging.getLogger(__name__)
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_DOCKER_SERVICES = {
    # T-1201 / T-2508: the compose service names (deploy/docker/compose.yaml), named by their job
    "ai": 8766,
    "broker": 8000,
    "collector": 8005,
    "ideas": 8001,
    "market-data": 8004,
    "trades": 8002,
}
_WARNED: set[str] = set()


def is_loopback_url(url: object) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
            return False
        parsed.port  # noqa: B018 - raises ValueError on a malformed port
        return (parsed.hostname or "").lower() in _LOOPBACK_HOSTS
    except ValueError:
        return False


def is_internal_service_url(url: object) -> bool:
    """Allow loopback URLs and, only on the private Compose network, exact service origins."""
    if not isinstance(url, str):
        return False
    if is_loopback_url(url):
        return True
    if os.environ.get("MARKETMIND_DOCKER_NETWORK", "").strip() != "1":
        return False
    try:
        parsed = urlparse(str(url).strip())
        if (parsed.scheme != "http" or parsed.username or parsed.password or parsed.path not in ("", "/")
                or parsed.query or parsed.fragment):
            return False
        port = parsed.port
        host = (parsed.hostname or "").lower()
        return host in _DOCKER_SERVICES and port == _DOCKER_SERVICES[host]
    except ValueError:
        return False


def market_data_url(url: str | None = None) -> str:
    """T-2643: market-data's base URL for ideas: ``url`` (a setting or an injected URL), else the one env rule
    (shared.contracts.market_data_client.base_url); a trusted local service only, else :8004 (the SSRF guard below)."""
    from shared.contracts import market_data_client as mdc
    return require_loopback(url or mdc.base_url() or None, mdc.DEFAULT_URL, mdc.BASE_URL_ENV)


def require_loopback(url: str | None, default: str, name: str = "service URL") -> str:
    """Return ``url`` (no trailing slash) if it points at a trusted local service, else ``default``."""
    if not url:
        return default
    if is_internal_service_url(url):
        return str(url).strip().rstrip("/")
    if name not in _WARNED:
        _WARNED.add(name)
        _log.warning("%s is not an approved local service URL; ignoring it and using %s", name, default)
    return default


# T-1349 (live 22 Oct 14:51: decisions loop stalled, watchdog restart 14:52:50). ``httpx.AsyncClient()`` builds a new
# TLS context per client: it loads the whole CA bundle synchronously, ~40 ms of loop-thread CPU and ~150 certificate
# objects for the garbage collector each time (measured on the runtime venv, httpx 0.28.1), although every local service
# URL is plain http. One verifying context is built once per process and shared, so a client costs ~0.5 ms.
_TLS: ssl.SSLContext | None = None
_TLS_LOCK = threading.Lock()
DEADLINE_GRACE_S = 0.5   # technical: total bound = the per-phase httpx timeout + this; no trading value


def _shared_tls() -> ssl.SSLContext:
    global _TLS
    with _TLS_LOCK:
        if _TLS is None:
            _TLS = httpx.create_ssl_context()   # exactly httpx's default (certifi / SSL_CERT_FILE), built once
        return _TLS


def service_client(timeout: float, **kwargs) -> httpx.AsyncClient:
    """An AsyncClient for a local service with the shared TLS context (T-1349); same timeout semantics as before."""
    return httpx.AsyncClient(timeout=timeout, verify=_shared_tls(), **kwargs)


# T-1313 / T-1557 / T-1620: market-data records which service used the Kite budget from this request header (its tag
# rule: market_data.kite CALLER_HEADER / caller_tag, lower-case [a-z0-9._-], at most 40 chars). The one helper every
# decisions -> market-data caller uses: ``service_client(t, headers=caller_headers("orchestrator-..."))``, or per
# request when the client is handed in.
CALLER_HEADER = "X-MarketMind-Caller"


def caller_headers(caller: str) -> dict[str, str]:
    return {CALLER_HEADER: caller}


async def within(awaitable, timeout: float):
    """T-1349: a TOTAL deadline for one local-service call. httpx's timeout is per phase (connect, write, each read), so
    a slow or dribbling peer could hold a reader for several timeouts; this bounds the whole call at ``timeout`` +
    DEADLINE_GRACE_S and raises ``asyncio.TimeoutError`` (an Exception), which every caller already treats like any
    other upstream failure."""
    return await asyncio.wait_for(awaitable, max(0.0, float(timeout)) + DEADLINE_GRACE_S)
