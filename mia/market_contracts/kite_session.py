"""One rule for "the Kite session is no longer valid" across every caller of Kite or the shared Insight gateway (T-763).

Kite itself rejects an expired or replaced access token with HTTP 403 (TokenException), sometimes 401. The shared
gateway (``insight_data/api.py``) reports the same condition as HTTP 503 with body ``status: TOKEN_EXPIRED``.
Callers that checked only 401/403 treated an expired session as an ordinary outage and kept retrying."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

TOKEN_EXPIRED = "TOKEN_EXPIRED"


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
