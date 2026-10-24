"""One rule for "the Kite session is no longer valid" across every caller of Kite or the shared Insight gateway (T-763).

Kite itself rejects an expired or replaced access token with HTTP 403 (TokenException), sometimes 401. The shared
gateway (``insight_data/api.py``) reports the same condition as HTTP 503 with body ``status: TOKEN_EXPIRED``.
Callers that checked only 401/403 treated an expired session as an ordinary outage and kept retrying."""
from __future__ import annotations

import time
from collections.abc import Callable, Mapping
from typing import Any

TOKEN_EXPIRED = "TOKEN_EXPIRED"
# Live 24 Oct (Kite logged out): decisions asked market-data for the same answer every ~24 s (index strip) and every
# Desk open (market context: 3 reads each), ~9 requests a minute, each one a 503. market-data now says how long to wait
# (Retry-After on its Kite-login answers); LoginBackoff is the one way a caller honours it.
LOGIN_BACKOFF_DEFAULT_S = 60.0
LOGIN_BACKOFF_MAX_S = 300.0


def kite_session_expired(status_code: int | None, body: Any = None) -> bool:
    """True when a failed response means the Kite session must be renewed by logging in again."""
    if status_code in (401, 403):
        return True
    return bool(status_code and status_code != 200 and isinstance(body, Mapping) and body.get("status") == TOKEN_EXPIRED)


def response_session_expired(response: Any) -> bool:
    """``kite_session_expired`` for an httpx-like response (``status_code`` and ``json()``); unreadable bodies are
    judged by the status code alone."""
    code = getattr(response, "status_code", None)
    if code in (401, 403):
        return True
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - a non-JSON body cannot carry the gateway's status field
        body = None
    return kite_session_expired(code, body)


KITE_LOGIN_TAG = "kite-login"   # market-data's X-MarketMind-Unavailable value (insight_data.api), also for UNCONFIGURED


def _login_tagged(response: Any) -> bool:
    headers = getattr(response, "headers", None) or {}
    return str(headers.get("x-marketmind-unavailable") or "").strip().lower() == KITE_LOGIN_TAG


def retry_after_seconds(response: Any, default: float = LOGIN_BACKOFF_DEFAULT_S, cap: float = LOGIN_BACKOFF_MAX_S) -> float:
    """The response's Retry-After in seconds (delta form), else ``default``; bounded to 1 .. ``cap``."""
    headers = getattr(response, "headers", None) or {}
    try:
        value = float(headers.get("retry-after") or headers.get("Retry-After") or default)
    except (TypeError, ValueError):
        value = default
    return max(1.0, min(float(cap), value))


class LoginBackoff:
    """One caller's pause after market-data (or Kite) said the Kite session must be renewed: until the answer's
    Retry-After has passed, ``waiting()`` is the seconds left and the caller answers its own "Kite login needed" state
    without asking again. Any other answer clears it. After a login the pause ends at most Retry-After later."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._until = 0.0

    def waiting(self) -> float:
        return max(0.0, self._until - self._clock())

    def note(self, response: Any) -> bool:
        """Record one market-data answer; True when it was a Kite-login answer (the pause starts)."""
        if getattr(response, "status_code", None) != 200 and (response_session_expired(response)
                                                              or _login_tagged(response)):
            self._until = self._clock() + retry_after_seconds(response)
            return True
        self.clear()
        return False

    def clear(self) -> None:
        self._until = 0.0
