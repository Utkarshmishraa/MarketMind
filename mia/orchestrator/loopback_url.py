"""Loopback-only URL guard (security review 20, SSRF note).

Local service URLs taken from the environment must point at this machine. Anything else falls back to the
default and logs one warning; the URL itself is never logged (it could carry credentials).
"""
from __future__ import annotations

import logging
from urllib.parse import urlparse

_log = logging.getLogger(__name__)
_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}
_WARNED: set[str] = set()


def is_loopback_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url).strip())
        if parsed.scheme not in ("http", "https") or parsed.username or parsed.password:
            return False
        parsed.port  # noqa: B018 - raises ValueError on a malformed port
        return (parsed.hostname or "").lower() in _LOOPBACK_HOSTS
    except ValueError:
        return False


def require_loopback(url: str | None, default: str, name: str = "service URL") -> str:
    """Return ``url`` (no trailing slash) if it is a loopback http(s) URL, else ``default``."""
    if not url:
        return default
    if is_loopback_url(url):
        return str(url).strip().rstrip("/")
    if name not in _WARNED:
        _WARNED.add(name)
        _log.warning("%s is not a loopback address; ignoring it and using %s", name, default)
    return default
