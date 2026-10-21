"""Local service URL guard (security review 20, SSRF note).

Local service URLs taken from the environment must point at this machine, or at an explicitly approved Compose
service origin when the private Docker network flag is enabled. Anything else falls back to the default and logs one
warning; the URL itself is never logged (it could carry credentials).
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlparse

_log = logging.getLogger(__name__)
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_DOCKER_SERVICES = {
    # T-1201: the compose service names (deploy/docker/compose.yaml), named by their role
    "ai": 8766,
    "decisions": 8001,
    "live-signals": 8005,
    "market-data": 8004,
    "server": 8000,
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
