"""One rule for "the Kite session is no longer valid" across every caller of Kite or the shared Insight gateway (T-763).

Kite itself rejects an expired or replaced access token with HTTP 403 (TokenException), sometimes 401. The shared
gateway (``market_data/api.py``) reports the same condition as HTTP 503 with body ``status: TOKEN_EXPIRED``.
Callers that checked only 401/403 treated an expired session as an ordinary outage and kept retrying."""
from __future__ import annotations

import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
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
    from datetime import datetime, timedelta
    from shared.session import IST as ist   # the one IST zone
    local = now.astimezone(ist)
    reset = datetime(local.year, local.month, local.day, TOKEN_RESET_HOUR_IST, tzinfo=ist)
    return reset if local < reset else reset + timedelta(days=1)


PRIMARY_ACCOUNT = "primary"   # T-3311: the account the machine has always used; every older row belongs to it
ACCOUNTS_FILE = Path(__file__).resolve().parents[2] / "config" / "kite_limits.yaml"
_ACCOUNT_ID = re.compile(r"^[a-z][a-z0-9_]{0,15}$")


# T-3391 (owner 12 Nov 2026 18:30): an account's ROLE is apart from its id. ``book``: the main book (Trades, Room today,
# the Desk's position alerts and every day total); ``tracked``: read and shown labelled, never mixed into the book's
# totals. The id keeps naming the files and rows (``primary`` keeps the history rows it always had, whatever its role).
BOOK, TRACKED = "book", "tracked"
ROLES = (BOOK, TRACKED)


@dataclass(frozen=True)
class KiteAccount:
    """One Zerodha account this machine reads (T-3311): its MarketMind id, a label and its role (T-3391). Never a key,
    secret or token."""
    id: str
    label: str
    role: str = BOOK


def load_accounts(path: Path = ACCOUNTS_FILE) -> tuple[KiteAccount, ...]:
    """kite_limits.yaml ``accounts``: ids unique and lower-case (they name budget files and env variables), ``primary``
    first. A missing block is the one-account machine; a malformed one is an error, never a guess. T-3391: ``role`` is
    book or tracked, exactly one book; a row without a role is tracked, and with no book named the primary account is
    the book (the one-account machine, and T-3313's primary + tracked accounts, read exactly as before)."""
    import yaml
    rows = (yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}).get("accounts")
    if rows is None:
        return (KiteAccount(PRIMARY_ACCOUNT, "Account A", BOOK),)
    rows = list(rows or ())
    named_book = any(isinstance(r, dict) and r.get("role") == BOOK for r in rows)
    accounts = tuple(KiteAccount(str(r.get("id") or ""), str(r.get("label") or ""),
                                 str(r.get("role") or (BOOK if not named_book and r.get("id") == PRIMARY_ACCOUNT
                                                       else TRACKED)))
                     for r in rows if isinstance(r, dict))
    ids = [a.id for a in accounts]
    if (not accounts or len(accounts) != len(rows) or ids[0] != PRIMARY_ACCOUNT or len(set(ids)) != len(ids)
            or any(not _ACCOUNT_ID.match(a.id) or not a.label.strip() for a in accounts)
            or any(set(r) - {"id", "label", "role"} for r in rows)
            or any(a.role not in ROLES for a in accounts) or sum(a.role == BOOK for a in accounts) != 1):
        raise ValueError(f"{path}: accounts needs '{PRIMARY_ACCOUNT}' first, unique lower-case ids, a label each, a "
                         f"role of {' or '.join(ROLES)} with exactly one {BOOK}, and nothing else (never a key, secret "
                         "or token)")
    return accounts


ACCOUNTS: tuple[KiteAccount, ...] = load_accounts()


def account_ids() -> tuple[str, ...]:
    return tuple(a.id for a in ACCOUNTS)


def book_account(accounts: tuple[KiteAccount, ...] | None = None) -> KiteAccount:
    """T-3391: the main book's account (exactly one; ``primary`` on a one-account machine)."""
    return next(a for a in (accounts or ACCOUNTS) if a.role == BOOK)


def account_of(account_id: str | None, accounts: tuple[KiteAccount, ...] | None = None) -> KiteAccount | None:
    account_id = account_id or PRIMARY_ACCOUNT
    return next((a for a in (accounts or ACCOUNTS) if a.id == account_id), None)


# T-3419 (owner 12 Nov 2026: "both users' data managed properly with an A/B option"): the ONE account choice every
# money read takes as ``?account=``. A letter names a registered row by its place in kite_limits.yaml ``accounts`` (a =
# the first row, Account A; b = the second, Account B); ``both`` is every account, each with its own figures side by
# side (never one mixed total); a registered id is also accepted. No choice is the main book's. A letter this machine
# has no row for (b on a one-account machine) reads the book's, and the answer names the account it served.
BOTH = "both"
ACCOUNT_CHOICE_PATTERN = "^(both|[a-z][a-z0-9_]{0,15})$"


def account_of_key(key: str) -> str:
    """The account a trades position key belongs to (T-3311: ``<account>|exchange|symbol|product``; a three-part key is
    the primary account's). Shared (T-3419) so every service that splits a trade list by account reads it one way."""
    parts = str(key).split("|")
    return parts[0] if len(parts) == 4 else PRIMARY_ACCOUNT


def item_account(item: dict) -> str:
    """T-3419: the Kite account id of a trades item or row: its ``account`` tag (a tracked leg, or any leg of a
    per-account read), else its position key, else the main book's."""
    tag = item.get("account")
    if isinstance(tag, dict) and tag.get("id"):
        return str(tag["id"])
    key = item.get("position_key")
    return account_of_key(key) if key else book_account().id


def account_letter(account_id: str, accounts: tuple[KiteAccount, ...] | None = None) -> str:
    """The account's letter (a, b, ...): its place in the registry."""
    ids = [a.id for a in (accounts or ACCOUNTS)]
    return chr(ord("a") + ids.index(account_id)) if account_id in ids else account_id


def account_meta(account_id: str, accounts: tuple[KiteAccount, ...] | None = None) -> dict:
    """What a screen shows of an account: id, letter, label and role (never a key, secret or token). An id no longer
    registered reads as tracked: it is never part of the book."""
    row = account_of(account_id, accounts)
    return {"id": account_id, "letter": account_letter(account_id, accounts), "label": row.label if row else account_id,
            "role": row.role if row else TRACKED}


def account_scope(choice: str | None, accounts: tuple[KiteAccount, ...] | None = None) -> tuple[str, ...]:
    """The account ids one read covers: ``both`` every account (registry order: A, B); a letter or a registered id
    that one; none, or a letter with no row here, the main book's. Raises ValueError for anything else."""
    accounts = accounts or ACCOUNTS
    choice = (choice or "").strip().lower()
    if not choice:
        return (book_account(accounts).id,)
    if choice == BOTH:
        return tuple(a.id for a in accounts)
    if any(a.id == choice for a in accounts):
        return (choice,)
    if len(choice) == 1 and "a" <= choice <= "z":
        index = ord(choice) - ord("a")
        return (accounts[index].id,) if index < len(accounts) else (book_account(accounts).id,)
    raise ValueError("account must be a, b, both or a registered Kite account")


def key_order(lane: str | None = None, accounts: tuple[KiteAccount, ...] | None = None) -> tuple[str, ...]:
    """T-3391: the order in which a market-data read (quotes, history, instruments, the stream) tries the logged-in
    keys: the book's key first, then the tracked ones; the bulk lane (kite_limits.yaml ``lanes``: backfills, backtest
    fetches, archive re-reads) the tracked keys first, so the book's key keeps its budget for live reads. Every key is
    the same Kite feed under its own quota (https://kite.trade/docs/connect/v3/exceptions/, per API key). One account:
    ``(primary,)``, today's behaviour."""
    accounts = accounts or ACCOUNTS
    book = [a.id for a in accounts if a.role == BOOK]
    tracked = [a.id for a in accounts if a.role != BOOK]
    return tuple(tracked + book) if lane == "bulk" else tuple(book + tracked)


def session_env_var(account: str | None = None) -> str:
    """The NAME of the environment variable that holds an account's session file path: ``SERVER_KITE_ENV_FILE`` for
    the primary account, ``SERVER_KITE_ENV_FILE_<ID>`` for any other (T-3311)."""
    account = account or PRIMARY_ACCOUNT
    if not _ACCOUNT_ID.match(account):
        raise ValueError(f"not a Kite account id: {account!r}")
    return "SERVER_KITE_ENV_FILE" if account == PRIMARY_ACCOUNT else f"SERVER_KITE_ENV_FILE_{account.upper()}"


def sibling_session_file(primary: Path, account: str) -> Path:
    """T-3391: another account's session file beside the primary one, the account id before the last suffix:
    ``.env.local`` -> ``.env.<id>.local`` (the broker's folder), ``session.env`` -> ``session.<id>.env`` (the read-only
    copy the broker publishes to market-data, the collector, ideas and jobs). A path only; nothing is read here."""
    session_env_var(account)                     # validates the id (it names a file)
    primary = Path(primary)
    return primary.with_name(f"{primary.stem}.{account}{primary.suffix}")


def session_file(account: str | None = None) -> Path | None:
    """The server's Kite session file (``SERVER_KITE_ENV_FILE``; default ``core/server/.env.local``). T-3311: another
    account's file is ``SERVER_KITE_ENV_FILE_<ID>``; T-3391: without that variable, the file beside the primary one
    (``sibling_session_file``), so every service that mounts the primary file's folder finds each account's file."""
    default = BROKER_ENV_FILE   # T-2508: the file keeps its place (core/server/.env.local)
    primary = Path(os.getenv("SERVER_KITE_ENV_FILE", str(default)))
    if account and account != PRIMARY_ACCOUNT:
        value = os.getenv(session_env_var(account), "").strip()
        return Path(value) if value else sibling_session_file(primary, account)
    return primary


def read_session_credentials(env_file: Path | None = None, account: str | None = None) -> tuple[str | None, str | None]:
    """(api_key, access_token) from one snapshot of the server's session file, else the environment. Read-only; the
    values are returned to the caller only and never logged (the one reader for market-data and the collector).
    T-3311: ``account`` reads that account's own file only; a second account never falls back to the environment
    (which holds the primary account's values), so one key is never used as another's."""
    path = Path(env_file) if env_file else session_file(account)
    values: dict[str, str] = {}
    if path is None or (account not in (None, PRIMARY_ACCOUNT) and not path.is_file()):
        return None, None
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


def logged_in_keys(lane: str | None = None, reader: Callable[..., tuple] | None = None) -> list[tuple[str, str, str]]:
    """T-3391: (account, api_key, access_token) of every registered account with a stored session, in ``key_order``
    (the book's key first; the bulk lane the tracked keys first). The primary account is read exactly as before (no
    argument, so its environment fallback stays); another only from its own file. Values go to the caller only, never
    logged. One account: at most ``[("primary", key, token)]``."""
    reader = reader or read_session_credentials
    rows = []
    for account in key_order(lane):
        api_key, token = reader() if account == PRIMARY_ACCOUNT else reader(account=account)
        if api_key and token:
            rows.append((account, api_key, token))
    return rows


def active_session_credentials() -> tuple[str | None, str | None]:
    """T-3391: (api_key, access_token) of the key that runs the app now: the first logged-in key in ``key_order`` (the
    book's, else a tracked one), so whichever single key is logged in runs everything (the collector's stream re-reads
    it at every connection start). Nothing logged in: (None, None)."""
    rows = logged_in_keys()
    return (rows[0][1], rows[0][2]) if rows else (None, None)


def active_session_file() -> Path | None:
    """T-3391: the session file of the key that runs the app now (``active_session_credentials``), else the primary
    file. A path only; its login time line is what callers read from it."""
    rows = logged_in_keys()
    return session_file(rows[0][0]) if rows else session_file()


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
