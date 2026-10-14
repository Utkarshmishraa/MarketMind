"""One clear failure for an invalid Kite session in the after-close batch jobs (session study 2026-10-05, Finding 4).

Kite keeps one access token per user: logging in on the other machine invalidates this machine's token, after
which every historical request answers HTTP 403 (TokenException). The batch jobs used to log that as hundreds of
per-symbol ``HTTPStatusError`` lines, keep requesting, and (replay_universe, minute_history) still exit 0 = SUCCESS.

Now the first 401/403 stops the job with exit code ``EXIT_KITE_SESSION``; the batch runner records the single
reason ``MESSAGE`` and does not retry (retrying cannot fix a token)."""
from __future__ import annotations

import sys

from market_contracts.kite_session import response_session_expired

# EX_NOPERM (sysexits.h). Reserved: batch_scheduler.runner maps it to MESSAGE and skips the retries.
EXIT_KITE_SESSION = 77
MESSAGE = "Kite session not valid on this machine: log in on the live machine"


class KiteSessionInvalid(RuntimeError):
    """Kite rejected the access token (HTTP 401/403); every further request would fail the same way."""


def _error_type(response) -> str:
    try:
        body = response.json()
    except Exception:  # noqa: BLE001 - any non-JSON body: the status code is enough
        return ""
    return str(body.get("error_type") or "") if isinstance(body, dict) else ""


def raise_if_session_invalid(response) -> None:
    """Raise KiteSessionInvalid for HTTP 401/403 from Kite, or the shared gateway's TOKEN_EXPIRED answer (HTTP 503,
    T-763). The body's error_type, e.g. TokenException, is kept; never the token."""
    code = getattr(response, "status_code", None)
    if response_session_expired(response):
        kind = _error_type(response)
        raise KiteSessionInvalid(f"{MESSAGE} (HTTP {code}{' ' + kind if kind else ''})")


def exit_session_invalid(exc: BaseException) -> None:
    """Print the one reason (stderr, so it reaches the journal) and exit with EXIT_KITE_SESSION."""
    print(str(exc) or MESSAGE, file=sys.stderr, flush=True)
    raise SystemExit(EXIT_KITE_SESSION)
