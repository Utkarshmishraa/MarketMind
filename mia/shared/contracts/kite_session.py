"""One rule for "the Kite session is no longer valid" across every caller of Kite or the shared Insight gateway (T-763).

Kite itself rejects an expired or replaced access token with HTTP 403 (TokenException), sometimes 401. The shared
gateway (``market_data/api.py``) reports the same condition as HTTP 503 with body ``status: TOKEN_EXPIRED``.
Callers that checked only 401/403 treated an expired session as an ordinary outage and kept retrying."""
from __future__ import annotations

import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from shared.data_dirs import BROKER_ENV_FILE
from typing import Any

TOKEN_EXPIRED = "TOKEN_EXPIRED"
# Live 24 Oct (Kite logged out): decisions asked market-data for the same answer every ~24 s (index strip) and every
# Desk open (market context: 3 reads each), ~9 requests a minute, each one a 503. market-data now says how long to wait
# (Retry-After on its Kite-login answers); LoginBackoff is the one way a caller honours it.
LOGIN_BACKOFF_DEFAULT_S = 60.0
LOGIN_BACKOFF_MAX_S = 300.0

# T-2509: when a Kite access token stops working. Kite Connect v3 "User" (https://kite.trade/docs/connect/v3/user/,
# retrieved 2026-10-31): the access_token "will expire at 6 AM on the next day (regulatory requirement)"; the exchange
# day is IST. The one value for market-data's token day and the header's "Kite OK until".
TOKEN_RESET_HOUR_IST = 6


def token_day(now: Any) -> str:
    """The Kite token day of an IST-aware instant: a token checked before 06:00 IST belongs to the previous day."""
    from datetime import timedelta
    return (now - timedelta(hours=TOKEN_RESET_HOUR_IST)).date().isoformat()


def token_valid_until(now: Any) -> Any:
    """The next 06:00 IST at or after ``now`` (an aware datetime): when a token that works now stops working."""
    from datetime import datetime, timedelta, timezone
    ist = timezone(timedelta(hours=5, minutes=30), "IST")
    local = now.astimezone(ist)
    reset = datetime(local.year, local.month, local.day, TOKEN_RESET_HOUR_IST, tzinfo=ist)
    return reset if local < reset else reset + timedelta(days=1)


def session_file() -> Path:
    """The server's Kite session file (``SERVER_KITE_ENV_FILE``; default ``mia/server/.env.local``)."""
    default = BROKER_ENV_FILE   # T-2508: the file keeps its place (mia/server/.env.local)
    return Path(os.getenv("SERVER_KITE_ENV_FILE", str(default)))


def read_session_credentials(env_file: Path | None = None) -> tuple[str | None, str | None]:
    """(api_key, access_token) from one snapshot of the server's session file, else the environment. Read-only; the
    values are returned to the caller only and never logged (the one reader for market-data and the collector)."""
    path = Path(env_file) if env_file else session_file()
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep:
                values[key.strip().removeprefix("export ").strip()] = value.strip().strip("\"'")
    else:
        values = dict(os.environ)
    api_key = values.get("ZERODHA_API_KEY") or values.get("KITE_API_KEY") or None
    token = values.get("ZERODHA_ACCESS_TOKEN") or values.get("KITE_ACCESS_TOKEN") or None
    return api_key, token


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


KITE_LOGIN_TAG = "kite-login"   # the X-MarketMind-Unavailable value of a Kite-login answer, also for UNCONFIGURED
# The response header a service sets on an EXPECTED unavailable answer; the request telemetry records it as
# data.unavailable (shared.observability.client), so the Operations 5xx figures count it apart from faults.
UNAVAILABLE_HEADER = "X-MarketMind-Unavailable"


def kite_login_headers() -> dict[str, str]:
    """T-1883: the one set of headers on a "Kite login needed" answer (market-data's TOKEN_EXPIRED / UNCONFIGURED, the
    server's SESSION_INVALID / not configured): Retry-After (callers back off, LoginBackoff) and the unavailable tag."""
    return {"Retry-After": str(int(LOGIN_BACKOFF_DEFAULT_S)), UNAVAILABLE_HEADER: KITE_LOGIN_TAG}


def _login_tagged(response: Any) -> bool:
    headers = getattr(response, "headers", None) or {}
    return str(headers.get(UNAVAILABLE_HEADER.lower()) or "").strip().lower() == KITE_LOGIN_TAG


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
