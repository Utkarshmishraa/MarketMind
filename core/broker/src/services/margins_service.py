"""T-400.1: the account's equity funds from Kite, read-only and minimised (review M6, M8).

One Kite call only: GET /user/margins/equity (Kite Connect v3), through the same read-only REST path as the personal
positions (``broker_positions._headers`` / ``_get_json``: ``kite_auth_service`` credentials and the shared
``kite_limiter`` budget). Not MCP.

Data minimisation (M6): the answer carries exactly five keys and (T-3850) the account they belong to (id, letter,
label, role: never a key, secret or token). ``opening_balance``, ``live_balance`` and ``collateral``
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
    """Carries one fixed outcome code (never upstream text) and, T-3850, the account whose funds were asked for."""

    def __init__(self, code: str, account: str | None = None):
        super().__init__(code)
        self.code = code
        self.account = account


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


def funds_account(account: str | None = None) -> str:
    """T-3408 / T-3850 (17 Nov 2026: with Account B not logged in, Room today and the risk budget silently used Account
    A's funds under the main book's name): the account whose funds one read is about. The asked account; none asked,
    the MAIN BOOK's (T-3391, kite_limits.yaml role book). Always that account's own key: with it not logged in (no
    session stored, or a stored token Kite rejects, T-3851) the read fails for THAT account and says so, never another
    account's money in its place. Another account's funds are asked for by name (``?account=``) and labelled."""
    from shared.contracts.kite_session import book_account
    return account or book_account().id


def account_label(account: str) -> dict:
    """What the answer says of the account (id, letter, label, role; never a key, secret or token)."""
    from shared.contracts.kite_session import account_meta
    return account_meta(account)


def failure_words(code: str, account: str | None) -> str:
    """The plain sentence a failed funds read is shown with (T-3850): which account and why."""
    label = account_label(funds_account(account))["label"]
    if code in (SESSION_INVALID, UNCONFIGURED):
        return f"{label} not logged in: cash not read."
    return f"{label}: Kite did not return the cash."


def _headers_of(account: str) -> dict:
    """``account``'s own Kite headers. Another account with no session stored is not logged in (SESSION_INVALID);
    the primary unconfigured stays UNCONFIGURED (a development PC)."""
    from shared.contracts.kite_session import PRIMARY_ACCOUNT
    try:
        return bp._headers(account) if account != PRIMARY_ACCOUNT else bp._headers()
    except bp.KiteUnconfigured:
        raise MarginsError(UNCONFIGURED if account == PRIMARY_ACCOUNT else SESSION_INVALID, account) from None


def _read(client: httpx.Client | None, account: str | None = None) -> dict:
    from shared.contracts import gateway_reads
    from shared.contracts.kite_session import PRIMARY_ACCOUNT, book_account
    account = funds_account(account)
    if client is None and gateway_reads.on() and account == book_account().id:   # T-1555: the gateway (default off)
        from src.services import insight_data_client as gw   # market-data reads account data on the book's key
        try:
            return {**normalise(gw.account("margins")), "account": account_label(account)}
        except gw.GatewayReadError as error:
            code = {"TOKEN_EXPIRED": SESSION_INVALID, "UNCONFIGURED": UNCONFIGURED}.get(error.status, UNAVAILABLE)
            raise MarginsError(code, account) from None
    headers = _headers_of(account)
    owned = client is None
    client = client or _new_client()
    try:
        data = bp._get_json(client, PATH, headers, account) if account != PRIMARY_ACCOUNT \
            else bp._get_json(client, PATH, headers)
    except bp.KiteSessionInvalid:
        raise MarginsError(SESSION_INVALID, account) from None
    except Exception:  # timeout, network, non-200, non-JSON, non-success: one fixed code, no upstream text
        raise MarginsError(UNAVAILABLE, account) from None
    finally:
        if owned:
            client.close()
    return {**normalise(data), "account": account_label(account)}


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
# T-3850: each account's own held answer ({account: ...}); the book's funds never stand in for another account's
_caches: dict[str, dict] = {}   # {"at": monotonic seconds, "value": dict} or {"at": ..., "error": code}
_last_goods: dict[str, dict] = {}   # T-3641: {"session": fingerprint, "value": dict}, kept across a failure
_refreshing: set[str] = set()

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
    with _lock:
        _caches.clear()
        _last_goods.clear()
        _refreshing.clear()


def _outcome(client: httpx.Client | None, account: str) -> tuple[dict | None, str | None]:
    """One Kite read: (value, None) or (None, fixed code); logs the outcome code and the account id only."""
    try:
        value = _read(client, account)
    except MarginsError as error:
        log.warning("kite_margins_read status=%s account=%s", error.code, account)
        return None, error.code
    log.info("kite_margins_read status=%s account=%s", OK, account)
    return value, None


def _keep(value: dict | None, code: str | None, at: float, session: str | None, account: str) -> None:
    """Caller holds ``_lock``."""
    cache = _caches.setdefault(account, {})
    cache.clear()
    cache.update({"at": at, "value": value} if code is None else {"at": at, "error": code})
    cache["session"] = session
    if code is None:
        _last_goods[account] = {"session": session, "value": dict(value)}


def _login_needed(session: str | None, account: str) -> dict:
    """Caller holds ``_lock``; a SESSION_INVALID is held off-market: no Kite call. The last good answer of this session,
    labelled, else the fixed code."""
    last = _last_goods.get(account) or {}
    if last.get("session") == session and last.get("value"):
        return {**last["value"], LOGIN_NEEDED: True}
    raise MarginsError(SESSION_INVALID, account)


def _refresh(client: httpx.Client | None, now, session: str | None, account: str) -> None:
    try:
        value, code = _outcome(client, account)
        with _lock:
            _keep(value, code, now(), session, account)
    finally:
        with _lock:
            _refreshing.discard(account)


def _session(account: str) -> str | None:
    """T-3277 / T-3278: a one-way fingerprint of the Kite session the held answer belongs to (never logged or served),
    so a login (a new access token) never sees a failure held from the session before it. None: not configured or the
    gateway path (T-1555), which keeps its own session."""
    from shared.contracts import gateway_reads
    if gateway_reads.on():
        return None
    try:
        auth = _headers_of(account)["Authorization"]   # T-3408: the session of the key the funds are read on
    except MarginsError:
        return None
    import hashlib
    return hashlib.sha256(auth.encode()).hexdigest()


def margins(client: httpx.Client | None = None, now=time.monotonic, *, account: str | None = None) -> dict:
    """The answer of ``account``'s funds (none: the main book's, ``funds_account``), naming the account. Raises
    MarginsError(code). At most one Kite call per CACHE_SECONDS per account (errors included).
    T-2843: a good answer past CACHE_SECONDS (within the stale window) is served at once while one refresh runs.
    T-3277 / T-3278: so is a held failure of the SAME Kite session (see below)."""
    account = funds_account(account)
    start = False
    session = _session(account)
    with _lock:
        cache = _caches.setdefault(account, {})
        if cache and cache.get("session") != session:
            cache.clear()   # a new login (or a changed configuration): nothing held from before it is served
        if cache.get("error") == SESSION_INVALID and _off_market():
            return _login_needed(session, account)   # T-3641: one "Kite login needed" state, no Kite call until a login
        age = now() - cache["at"] if cache else None
        if age is not None and age < CACHE_SECONDS:
            if "error" in cache:
                raise MarginsError(cache["error"], account)
            return dict(cache["value"])
        servable = age is not None and age < _stale_seconds()
        held = dict(cache["value"]) if servable and "value" in cache else None
        held_error = cache["error"] if servable and "error" in cache else None
        if (held is not None or held_error is not None) and account not in _refreshing:
            _refreshing.add(account)
            start = True
    if held is not None or held_error is not None:
        if start:
            _spawn(lambda: _refresh(client, now, session, account))
        if held_error is not None:
            raise MarginsError(held_error, account)
        return held
    with _lock:   # nothing servable: this read waits for Kite (one at a time; a waiter reuses a fresh answer)
        cache = _caches.setdefault(account, {})
        if cache and now() - cache["at"] < CACHE_SECONDS:
            if "error" in cache:
                raise MarginsError(cache["error"], account)
            return dict(cache["value"])
        value, code = _outcome(client, account)
        _keep(value, code, now(), session, account)
        if code is not None:
            raise MarginsError(code, account)
        return dict(value)
