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
load control, not a market number. T-2843: after that a good answer is served at once (labelled by its own
``fetched_at``) while one background read replaces it (``STALE_SECONDS`` in the watched hours, no limit outside).
"""
from __future__ import annotations

import logging
import math
import os
import threading
import time
from datetime import datetime

import httpx

from src.services import broker_positions as bp

from shared.session import IST   # T-2838: the one IST constant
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


def _book_key_account() -> str | None:
    """T-3408: the funds behind Room today and the risk budget are the MAIN BOOK's (T-3391, kite_limits.yaml role book):
    the book account while its session is stored, else the primary account (one logged-in key runs everything, as
    market-data's account reads do). Old code: always the primary account, so with account B as the book the day's
    room was read from account A's funds. None = the primary account (its old call shape)."""
    from shared.contracts.kite_session import PRIMARY_ACCOUNT, book_account
    from src.services import kite_auth_service as auth
    book = book_account().id
    if book != PRIMARY_ACCOUNT and all(auth.credentials(book)):
        return book
    return None


def _read(client: httpx.Client | None) -> dict:
    from shared.contracts import gateway_reads
    if client is None and gateway_reads.on():   # T-1555: through the market-data gateway (default off)
        from src.services import insight_data_client as gw
        try:
            return normalise(gw.account("margins"))
        except gw.GatewayReadError as error:
            code = {"TOKEN_EXPIRED": SESSION_INVALID, "UNCONFIGURED": UNCONFIGURED}.get(error.status, UNAVAILABLE)
            raise MarginsError(code) from None
    account = _book_key_account()
    try:
        headers = bp._headers(account) if account else bp._headers()
    except bp.KiteUnconfigured:
        raise MarginsError(UNCONFIGURED) from None
    owned = client is None
    client = client or _new_client()
    try:
        data = bp._get_json(client, PATH, headers, account) if account else bp._get_json(client, PATH, headers)
    except bp.KiteSessionInvalid:
        raise MarginsError(SESSION_INVALID) from None
    except Exception:  # timeout, network, non-200, non-JSON, non-success: one fixed code, no upstream text
        raise MarginsError(UNAVAILABLE) from None
    finally:
        if owned:
            client.close()
    return normalise(data)


# T-2843 (live 5 Nov 09:17: /kite/margins 514 ms p95 against 500 ms): every read after CACHE_SECONDS waited for Kite.
# Now a good answer older than that is served at once (its ``fetched_at`` says when Kite gave it) while ONE background
# read replaces it, for at most STALE_SECONDS while the answers are watched (no age limit outside them:
# market_state_service.stale_limit, the one rule); only a first read, an older answer or a failure waits for Kite. Still
# at most one Kite call per CACHE_SECONDS (config/kite_limits.yaml family "other"). Technical bound, not a market value.
#
# T-3277 / T-3278 (perf probe 11 Nov 05:05-07:07 IST: /api/ideas/risk-day and /risk-budget 2.5-3.0 s on every page
# while the dashboard's own read took 141 ms): before the owner's Kite login the held answer is a failure, and a held
# failure past CACHE_SECONDS made the next reader call Kite under ``_lock`` while every other reader queued on the lock
# (Kite and its shared budget answer slowly then); the decisions service gives up at its 3 s deadline. A failure is now
# held like a good answer (served at once, ONE background read retries) for the same Kite session only: a login writes
# a new access token, its fingerprint differs, and the held failure is dropped, so a login is seen on the next read.
STALE_SECONDS = 120.0

_lock = threading.Lock()
_cache: dict = {}   # {"at": monotonic seconds, "value": dict} or {"at": ..., "error": code}
_last_good: dict = {}   # T-3641: {"session": fingerprint, "value": dict}, the last good answer (kept across a failure)
_refreshing = False

# T-3641 (live Sunday 15 Nov 10:30-10:48 IST: 'kite_margins_read status=SESSION_INVALID' and 'GET /kite/margins answered
# 503' every 30-90 s): the decisions service's risk reads (risk_budget_router.kept_margins, behind every risk-day /
# risk-budget read of the open pages) reach this route, and each read past CACHE_SECONDS sent the rejected token to Kite
# again. A rejected Kite token never becomes valid (TokenException, https://kite.trade/docs/connect/v3/exceptions/,
# retrieved 2026-10-23); only a login (a new token, so a new _session fingerprint) changes it. Off-market
# (market_state_service.watched, shared.session) a held SESSION_INVALID is ONE "Kite login needed" state: no Kite call,
# the last good answer of the same session served labelled (its own fetched_at + kite_login_needed) until a login. In
# the watched hours the T-3277 retry stays (freshness rules apply there).
LOGIN_NEEDED = "kite_login_needed"


def _start_thread(fn) -> None:
    threading.Thread(target=fn, name="kite-margins-refresh", daemon=True).start()


_spawn = _start_thread


def _stale_seconds() -> float:
    from src.services import market_state_service as mss

    return mss.stale_limit(STALE_SECONDS)()


def _off_market() -> bool:
    """Outside the watched hours of shared.session's day (weekend, holiday, before / after the session)."""
    from src.services import market_state_service as mss

    return not mss.watched(mss.ist_now())


def clear_cache() -> None:
    global _refreshing
    with _lock:
        _cache.clear()
        _last_good.clear()
        _refreshing = False


def _outcome(client: httpx.Client | None) -> tuple[dict | None, str | None]:
    """One Kite read: (value, None) or (None, fixed code); logs the outcome code only."""
    try:
        value = _read(client)
    except MarginsError as error:
        log.warning("kite_margins_read status=%s", error.code)
        return None, error.code
    log.info("kite_margins_read status=%s", OK)
    return value, None


def _keep(value: dict | None, code: str | None, at: float, session: str | None) -> None:
    """Caller holds ``_lock``."""
    _cache.clear()
    _cache.update({"at": at, "value": value} if code is None else {"at": at, "error": code})
    _cache["session"] = session
    if code is None:
        _last_good.clear()
        _last_good.update({"session": session, "value": dict(value)})


def _login_needed(session: str | None) -> dict:
    """Caller holds ``_lock``; a SESSION_INVALID is held off-market: no Kite call. The last good answer of this session,
    labelled, else the fixed code."""
    if _last_good.get("session") == session and _last_good.get("value"):
        return {**_last_good["value"], LOGIN_NEEDED: True}
    raise MarginsError(SESSION_INVALID)


def _refresh(client: httpx.Client | None, now, session: str | None) -> None:
    global _refreshing
    try:
        value, code = _outcome(client)
        with _lock:
            _keep(value, code, now(), session)
    finally:
        with _lock:
            _refreshing = False


def _session() -> str | None:
    """T-3277 / T-3278: a one-way fingerprint of the Kite session the held answer belongs to (never logged or served),
    so a login (a new access token) never sees a failure held from the session before it. None: not configured or the
    gateway path (T-1555), which keeps its own session."""
    from shared.contracts import gateway_reads
    if gateway_reads.on():
        return None
    account = _book_key_account()   # T-3408: the session of the key the funds are read on
    try:
        auth = (bp._headers(account) if account else bp._headers())["Authorization"]
    except bp.KiteUnconfigured:
        return None
    import hashlib
    return hashlib.sha256(auth.encode()).hexdigest()


def margins(client: httpx.Client | None = None, now=time.monotonic) -> dict:
    """The five-key answer. Raises MarginsError(code). At most one Kite call per CACHE_SECONDS (errors included).
    T-2843: a good answer past CACHE_SECONDS (within the stale window) is served at once while one refresh runs.
    T-3277 / T-3278: so is a held failure of the SAME Kite session (see below)."""
    global _refreshing
    start = False
    session = _session()
    with _lock:
        if _cache and _cache.get("session") != session:
            _cache.clear()   # a new login (or a changed configuration): nothing held from before it is served
        if _cache.get("error") == SESSION_INVALID and _off_market():
            return _login_needed(session)   # T-3641: one "Kite login needed" state, no Kite call until a login
        age = now() - _cache["at"] if _cache else None
        if age is not None and age < CACHE_SECONDS:
            if "error" in _cache:
                raise MarginsError(_cache["error"])
            return dict(_cache["value"])
        servable = age is not None and age < _stale_seconds()
        held = dict(_cache["value"]) if servable and "value" in _cache else None
        held_error = _cache["error"] if servable and "error" in _cache else None
        if (held is not None or held_error is not None) and not _refreshing:
            _refreshing = start = True
    if held is not None or held_error is not None:
        if start:
            _spawn(lambda: _refresh(client, now, session))
        if held_error is not None:
            raise MarginsError(held_error)
        return held
    with _lock:   # nothing servable: this read waits for Kite (one at a time; a waiter reuses a fresh answer)
        if _cache and now() - _cache["at"] < CACHE_SECONDS:
            if "error" in _cache:
                raise MarginsError(_cache["error"])
            return dict(_cache["value"])
        value, code = _outcome(client)
        _keep(value, code, now(), session)
        if code is not None:
            raise MarginsError(code)
        return dict(value)
