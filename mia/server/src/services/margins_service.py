"""T-400.1: the account's equity funds from Kite, read-only and minimised (review M6, M8).

One Kite call only: GET /user/margins/equity (Kite Connect v3), through the same read-only REST path as the personal
positions (``broker_positions._headers`` / ``_get_json``: ``kite_auth_service`` credentials and the shared
``kite_limiter`` budget). Not MCP.

Data minimisation (M6): the answer carries exactly five keys. ``opening_balance``, ``live_balance`` and ``collateral``
come from Kite's ``data.available``; every other Kite field is dropped. ``collateral`` is kept because, until the
live machine confirms whether ``opening_balance`` already includes pledged collateral (M8), the Orchestrator uses the
conservative base ``opening_balance - collateral``.

Unknown stays unknown: a missing, string, bool, NaN or infinite value is ``None``, never 0. Failures are fixed
outcome codes; no exception text and no Kite body ever reaches the response or the log.

The normalised answer (or the failure code) is kept for 10 s in process: at most one Kite call per 10 s. This is a
load control, not a market number.
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx

from src.services import broker_positions as bp

IST = ZoneInfo("Asia/Kolkata")
log = logging.getLogger(__name__)

SOURCE = "KITE_MARGINS"
PATH = "/user/margins/equity"
FIELDS = ("opening_balance", "live_balance", "collateral")
CACHE_SECONDS = 10.0

# Fixed outcome codes. They are the HTTP detail and the only thing logged.
OK = "OK"
SESSION_INVALID = "SESSION_INVALID"
UNAVAILABLE = "KITE_MARGINS_UNAVAILABLE"
UNCONFIGURED = "KITE_NOT_CONFIGURED"


class MarginsError(Exception):
    """Carries one fixed outcome code (never upstream text)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _timeout() -> float:
    try:
        return float(os.getenv("BROKER_MARGINS_TIMEOUT_SECONDS", "8"))
    except ValueError:
        return 8.0


def _new_client() -> httpx.Client:
    return httpx.Client(timeout=_timeout())


def _finite(value) -> float | None:
    """A real JSON number that is finite, else None. Strings and bools are not numbers here."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def normalise(data) -> dict:
    """Kite's segment object -> the five-key answer. A body without an ``available`` object is unusable."""
    available = data.get("available") if isinstance(data, dict) else None
    if not isinstance(available, dict):
        raise MarginsError(UNAVAILABLE)
    out = {name: _finite(available.get(name)) for name in FIELDS}
    out["fetched_at"] = datetime.now(IST).isoformat()
    out["source"] = SOURCE
    return out


def _read(client: httpx.Client | None) -> dict:
    from market_contracts import gateway_reads
    if client is None and gateway_reads.on():   # T-1555: through the market-data gateway (default off)
        from src.services import insight_data_client as gw
        try:
            return normalise(gw.account("margins"))
        except gw.GatewayReadError as error:
            code = {"TOKEN_EXPIRED": SESSION_INVALID, "UNCONFIGURED": UNCONFIGURED}.get(error.status, UNAVAILABLE)
            raise MarginsError(code) from None
    try:
        headers = bp._headers()
    except bp.KiteUnconfigured:
        raise MarginsError(UNCONFIGURED) from None
    owned = client is None
    client = client or _new_client()
    try:
        data = bp._get_json(client, PATH, headers)
    except bp.KiteSessionInvalid:
        raise MarginsError(SESSION_INVALID) from None
    except Exception:  # timeout, network, non-200, non-JSON, non-success: one fixed code, no upstream text
        raise MarginsError(UNAVAILABLE) from None
    finally:
        if owned:
            client.close()
    return normalise(data)


_lock = threading.Lock()
_cache: dict = {}   # {"at": monotonic seconds, "value": dict} or {"at": ..., "error": code}


def clear_cache() -> None:
    with _lock:
        _cache.clear()


def margins(client: httpx.Client | None = None, now=time.monotonic) -> dict:
    """The five-key answer. Raises MarginsError(code). At most one Kite call per CACHE_SECONDS (errors included)."""
    with _lock:
        if _cache and now() - _cache["at"] < CACHE_SECONDS:
            if "error" in _cache:
                raise MarginsError(_cache["error"])
            return dict(_cache["value"])
        try:
            value = _read(client)
        except MarginsError as error:
            _cache.clear()
            _cache.update(at=now(), error=error.code)
            log.warning("kite_margins_read status=%s", error.code)
            raise
        _cache.clear()
        _cache.update(at=now(), value=value)
        log.info("kite_margins_read status=%s", OK)
        return dict(value)
