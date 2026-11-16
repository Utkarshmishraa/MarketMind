"""Personal trades (source PERSONAL): the user's own Kite positions and fill history, read-only.

Kite calls here are GET only (/portfolio/positions, /instruments/{exchange}, /user/profile, /gtt/triggers, and T-977's
/orders and /orders/{order_id}). Raw broker bodies
are never logged or stored: positions are normalised to the fields below and fills are stored through
``trade_journal``'s ``broker_fills`` table (the same store the daily fill capture uses).

Unknown numbers stay ``None`` (T-154), never 0. A Kite 403 means this machine's session is not valid today
(T-207): callers turn it into HTTP 503 with that message.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import logging
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
from shared.contracts import market_data_client

try:  # T-374: shared per-key Kite budget; absent in a standalone checkout = no extra spacing
    import kite_limiter as _kite_limiter
    _kite_wait = _kite_limiter.acquire_sync
    _in_lane = _kite_limiter.in_lane
    from shared.contracts.kite_history import lane_for as _lane_for
except ImportError:  # pragma: no cover
    def _kite_wait(family, account=None):
        return None

    def _in_lane(lane):
        return contextlib.nullcontext()

    def _lane_for(caller):
        return None

from src.services import kite_auth_service, trade_journal

from shared.session import IST   # T-2838: the one IST constant
log = logging.getLogger(__name__)

SESSION_INVALID = "Kite session not valid on this machine today (T-207)"
DERIVATIVE_EXCHANGES = {"NFO", "BFO"}
# T-2434: the exchanges whose sessions the one session owner (shared.session) knows: NSE / BSE cash and their F&O.
# MCX (commodities, trades to ~23:30 IST) and CDS / BCD (currency) have no session schedule here, and none appeared in
# the owner's recorded positions or orders (tracker store backup of 30 Oct 2026, 15-30 Oct: positions NFO 171, NSE 1;
# orders NFO 417, BFO 1, NSE 1). Their rows are not counted as positions; they are listed apart (``other_exchanges``),
# never silently dropped.
SESSION_EXCHANGES = frozenset({"NSE", "BSE", "NFO", "BFO"})
CSV_REQUIRED = ("symbol", "trade_date", "exchange", "trade_type", "quantity", "price", "trade_id", "order_id",
                "order_execution_time")


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


def _base() -> str:
    return os.getenv("KITE_API_BASE_URL", "https://api.kite.trade").rstrip("/")


def _timeout() -> float:
    return _env_float("BROKER_POSITIONS_TIMEOUT_SECONDS", 8.0)


class KiteUnconfigured(Exception):
    pass


class KiteSessionInvalid(Exception):
    pass


class KiteUnavailable(Exception):
    pass


def _known(value) -> float | None:
    """A finite number, or None when missing/invalid (never a silent 0)."""
    if value is None or isinstance(value, bool) or value == "":
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _int_or_none(value) -> int | None:
    number = _known(value)
    return int(number) if number is not None and number == int(number) else None


def _headers(account: str | None = None) -> dict:
    if account and account != kite_auth_service.PRIMARY_ACCOUNT:   # T-3313: that account's own session file only
        key, token = kite_auth_service.credentials(kite_auth_service.known_account(account))
    else:
        key = (kite_auth_service._read_env("ZERODHA_API_KEY") or kite_auth_service._read_env("KITE_API_KEY")).strip()
        token = (kite_auth_service._read_env("ZERODHA_ACCESS_TOKEN")
                 or kite_auth_service._read_env("KITE_ACCESS_TOKEN")).strip()
    if not key or not token:
        raise KiteUnconfigured("Kite API key/access token not configured")
    return {"Authorization": f"token {key}:{token}", "X-Kite-Version": "3"}


def _family(path: str) -> str:
    try:
        return _kite_limiter.family_for_path(path)          # T-1520: the one path -> endpoint-class mapping
    except NameError:  # pragma: no cover - standalone checkout without the shared limiter
        return "other"


# T-1520: identical Kite reads in flight at the same time share ONE upstream call (single flight). The route handlers
# run in the server's thread pool, so the Desk, the tracker's 3 s positions poll and a page refresh asking for
# /portfolio/positions in the same instant used to make one Kite call each. Nothing is cached after the call ends:
# a read that starts after the shared call finished asks Kite again (positions drive the stop alerts; no staleness).
_flight_lock = threading.Lock()
_in_flight: dict[tuple[str, str], "_Flight"] = {}
READS = {"kite_calls": 0, "merged": 0, "errors": 0, "by_family": {}}


class _Flight:
    def __init__(self) -> None:
        self.done = threading.Event()
        self.response: httpx.Response | None = None
        self.error: Exception | None = None


def read_stats() -> dict:
    """Counters of the server's Kite REST reads since start (T-1520): upstream calls per endpoint class, reads that
    shared an in-flight call (merged) and failed calls."""
    with _flight_lock:
        return {**READS, "by_family": dict(READS["by_family"]), "in_flight": len(_in_flight)}


def _shared_error(error: Exception) -> Exception:
    """A follower's own copy of the leader's failure (same class and message; never the same instance)."""
    if isinstance(error, (KiteSessionInvalid, KiteUnavailable, KiteUnconfigured)):
        return type(error)(str(error))
    return KiteUnavailable(f"Kite unreachable ({type(error).__name__})")


# T-2391 / T-2317 (live 30 Oct: /kite/gtts 0.68 s in session): every read built a new httpx.Client, which loads
# the CA bundle (~35 ms of CPU holding the GIL, in the shared route thread pool) and opens a new TLS connection to Kite.
# The server's Kite REST reads now share ONE long-lived client (thread-safe; keep-alive connections are reused).
_kite_client: httpx.Client | None = None


def kite_client() -> httpx.Client:
    """The server's one Kite REST client (created on first use, recreated if closed)."""
    global _kite_client
    with _flight_lock:
        if _kite_client is None or _kite_client.is_closed:
            _kite_client = httpx.Client(timeout=_timeout())
        return _kite_client


def _get(client: httpx.Client, path: str, headers: dict, account: str | None = None) -> httpx.Response:
    """Read-only GET. 403 -> KiteSessionInvalid; any other failure -> KiteUnavailable (class name only). Identical
    concurrent reads (same URL, same session) share one Kite call (T-1520)."""
    import hashlib
    key = (f"{_base()}{path}", hashlib.sha256(str(headers.get("Authorization", "")).encode()).hexdigest())
    with _flight_lock:
        flight = _in_flight.get(key)
        leader = flight is None
        if leader:
            flight = _in_flight[key] = _Flight()
        else:
            READS["merged"] += 1
    if not leader:
        # The leader's call is bounded by the client timeout plus its limiter wait; never wait forever on it.
        if not flight.done.wait(timeout=_timeout() * 2 + 10):
            raise KiteUnavailable("Kite unreachable (shared read did not finish)")
        if flight.error is not None:
            raise _shared_error(flight.error)
        return flight.response
    try:
        flight.response = _get_once(client, path, headers, account)
        return flight.response
    except Exception as exc:
        flight.error = exc
        raise
    finally:
        with _flight_lock:
            _in_flight.pop(key, None)
        flight.done.set()


def _get_once(client: httpx.Client, path: str, headers: dict, account: str | None = None) -> httpx.Response:
    family = _family(path)
    # T-3507: the open-positions read waits in the urgent lane against every process's waiters (kite_limits.yaml lanes)
    lane = _lane_for("server-positions") if path.startswith("/portfolio/positions") else None
    try:
        with _in_lane(lane):
            if account and account != kite_auth_service.PRIMARY_ACCOUNT:
                _kite_wait(family, account=account)   # T-3313: that account's own API key budget
            else:
                _kite_wait(family)   # T-374: the shared per-key budget (core/kite_limiter.py); a caller waits, never refused
        with _flight_lock:
            READS["kite_calls"] += 1
            READS["by_family"][family] = READS["by_family"].get(family, 0) + 1
        response = client.get(f"{_base()}{path}", headers=headers)
    except httpx.HTTPError as exc:
        with _flight_lock:
            READS["errors"] += 1
        raise KiteUnavailable(f"Kite unreachable ({type(exc).__name__})") from exc
    if response.status_code != 200:
        with _flight_lock:
            READS["errors"] += 1
    if response.status_code == 403:
        raise KiteSessionInvalid(SESSION_INVALID)
    if response.status_code == 429:
        _note_429(account, family, response)
    if response.status_code != 200:
        raise KiteUnavailable(f"Kite returned HTTP {response.status_code}")
    return response


def _note_429(account: str | None, family: str, response: httpx.Response) -> None:
    """T-3408: an account read Kite answered 429 is counted on that account's key (the System line per key).
    T-3441: and that key rests in its shared slot file (kite_limiter.rest_after_429), so market-data and every other
    process stop spending it until the rest ends. The read is never moved to another key."""
    key = None if account in (None, kite_auth_service.PRIMARY_ACCOUNT) else account
    try:
        _kite_limiter.note_event("http_429", key)
    except Exception:  # noqa: BLE001 - counting never changes the read's answer (NameError: no shared limiter here)
        pass
    try:
        _kite_limiter.rest_after_429(family, response, key)
    except Exception:  # noqa: BLE001 - the rest never changes the read's answer (NameError: no shared limiter here)
        pass


def _get_json(client: httpx.Client, path: str, headers: dict, account: str | None = None) -> Any:
    """Kite's ``data`` as Kite returned it: an empty list stays a list (T-2057: ``data or {}`` turned a day with no
    trades / orders yet into ``{}``, so the T-1830 shadow saw ``{}`` vs the gateway's ``[]``); only a missing
    ``data`` is ``{}``."""
    response = _get(client, path, headers, account)
    try:
        body = response.json()
    except ValueError as exc:
        raise KiteUnavailable("Kite returned a non-JSON body") from exc
    if body.get("status") != "success":
        raise KiteUnavailable("Kite rejected the read")
    data = body.get("data")
    return {} if data is None else data


# ── instruments (lot size, expiry, strike) ───────────────────────────────────────────────────────────────────

# T-963 (T-912 #10): this is the server's ONE reader of the shared Insight instrument dump
# (``GET {INSIGHT_DATA_BASE_URL}/api/market/instruments/{exchange}``) and its ONE cache policy:
#   * one fetch per exchange and SESSION day (``_list_day``: a weekend or holiday reuses the last session's list),
#     reused by every caller (positions, chart history, live-price stream, candle token lookup, the index catalogue
#     and the offline equity copy);
#   * ``refresh=True`` (``refresh_instruments``) refetches explicitly;
#   * every answer carries ``as_of`` (fetch time) and ``ist_day``; an earlier session's list is never served as today's;
#   * a failed fetch is not cached as a list; repeat failures are short-circuited for a few seconds only.
# No other server module may call that endpoint (tests/test_t963_instrument_list_policy.py guards it).

INSTRUMENT_SOURCE = "KITE_INSTRUMENTS via Insight data"
_INSTRUMENT_FAILURE_BACKOFF_SECONDS = 30.0
_instrument_lock = threading.Lock()
_instrument_fetch_locks: dict[str, threading.Lock] = {}
# exchange -> {"exchange", "ist_day", "as_of", "source", "rows", "by_token", "indexes"}; a day mismatch is a miss.
_instrument_cache: dict[str, dict] = {}
_instrument_failures: dict[str, tuple[float, str]] = {}


class InstrumentsUnavailable(ValueError):
    """Today's instrument list for an exchange could not be read."""




def _ist_day() -> str:
    return datetime.now(IST).date().isoformat()


def _list_day() -> str:
    """The session day a list read now belongs to (the cache key, ``ist_day`` in every answer): today on a trading day
    or an unverified one (UNKNOWN fails closed: one list per calendar day, as before); on a weekend or holiday the last
    session, whose contracts are the ones that exist until the next session, so Saturday, Sunday and a holiday reuse
    Friday's list instead of reading it again every calendar day."""
    from src.services import market_state_service as ms

    today = date.fromisoformat(_ist_day())
    if ms.is_trading_day(today) is False:
        return ms.previous_session(today).isoformat()
    return today.isoformat()


def parse_instruments(text: str) -> dict[int, dict]:
    out: dict[int, dict] = {}
    for row in csv.DictReader(io.StringIO(text)):
        token = _int_or_none(row.get("instrument_token"))
        if token is None:
            continue
        out[token] = {"tradingsymbol": row.get("tradingsymbol") or None, "name": (row.get("name") or "").strip() or None,
                      "expiry": (row.get("expiry") or "").strip() or None, "strike": _known(row.get("strike")),
                      "lot_size": _int_or_none(row.get("lot_size")),
                      "instrument_type": (row.get("instrument_type") or "").strip() or None,
                      "segment": (row.get("segment") or "").strip() or None}
    return out


def _fetch_catalogue(exchange: str, client: httpx.Client | None = None) -> list[dict]:
    """The single HTTP read of the Insight instrument dump. Raises InstrumentsUnavailable on any failure."""
    url = market_data_client.instruments_url(exchange)
    timeout = max(_timeout(), 15.0)
    try:
        if client is not None:
            response = client.get(url, timeout=timeout)
        else:
            with httpx.Client(timeout=timeout) as own:
                response = own.get(url)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise InstrumentsUnavailable(f"Insight data instrument list unreadable ({type(exc).__name__})") from exc
    try:
        return market_data_client.instrument_rows(payload, exchange)   # T-2643: the one body check
    except ValueError as exc:
        raise InstrumentsUnavailable(str(exc)) from exc


def _by_token(rows: list[dict]) -> dict[int, dict]:
    return {token: {"tradingsymbol": row.get("tradingsymbol"), "name": row.get("name") or None,
                    "expiry": row.get("expiry") or None, "strike": _known(row.get("strike")),
                    "lot_size": _int_or_none(row.get("lot_size")),
                    "instrument_type": row.get("instrument_type") or None, "segment": row.get("segment") or None}
            for row in rows
            if isinstance(row, dict) and (token := _int_or_none(row.get("instrument_token"))) is not None}


def instrument_catalogue(exchange: str, *, client: httpx.Client | None = None, refresh: bool = False) -> dict:
    """The current session day's Kite instrument list for ``exchange``: {exchange, ist_day, as_of, source, rows,
    by_token}. Cached per exchange and session day (``_list_day``); ``refresh`` refetches. Raises InstrumentsUnavailable (never an older list)."""
    exchange = str(exchange or "").strip().upper()
    today = _list_day()
    with _instrument_lock:
        entry = _instrument_cache.get(exchange)
        if entry is not None and entry["ist_day"] == today and not refresh:
            return entry
        failed = _instrument_failures.get(exchange)
        if failed and not refresh and time.monotonic() - failed[0] < _INSTRUMENT_FAILURE_BACKOFF_SECONDS:
            raise InstrumentsUnavailable(failed[1])
        fetch_lock = _instrument_fetch_locks.setdefault(exchange, threading.Lock())
    with fetch_lock:
        if not refresh:
            with _instrument_lock:   # another thread may have fetched while this one waited
                entry = _instrument_cache.get(exchange)
                if entry is not None and entry["ist_day"] == today:
                    return entry
        try:
            rows = _fetch_catalogue(exchange, client)
        except InstrumentsUnavailable as exc:
            with _instrument_lock:
                _instrument_failures[exchange] = (time.monotonic(), str(exc))
                stale = _instrument_cache.get(exchange)
                if stale is not None and stale["ist_day"] != today:
                    _instrument_cache.pop(exchange, None)   # an earlier day's list is never served as today's
            raise
        entry = {"exchange": exchange, "ist_day": today, "as_of": datetime.now(timezone.utc).isoformat(),
                 "source": INSTRUMENT_SOURCE, "rows": rows, "by_token": _by_token(rows), "indexes": {}}
        with _instrument_lock:
            _instrument_cache[exchange] = entry
            _instrument_failures.pop(exchange, None)
        return entry


def cached_instrument_catalogue(exchange: str) -> dict | None:
    """Today's cached list for ``exchange`` (the entry instrument_catalogue returns) or None; never fetches or waits
    on a fetch in progress (T-2657: a read that must not block uses this, then rebuilds in the background)."""
    exchange = str(exchange or "").strip().upper()
    today = _list_day()
    with _instrument_lock:
        entry = _instrument_cache.get(exchange)
    return entry if entry is not None and entry["ist_day"] == today else None


def instrument_rows(exchange: str, *, client: httpx.Client | None = None, refresh: bool = False) -> list[dict]:
    """Raw Insight rows of today's list (see instrument_catalogue). Raises InstrumentsUnavailable."""
    return instrument_catalogue(exchange, client=client, refresh=refresh)["rows"]


def symbol_index(exchange: str, instrument_type: str | None = None, *,
                 client: httpx.Client | None = None) -> dict[str, int]:
    """UPPER tradingsymbol -> token for today's list (optionally one instrument_type), built once per list."""
    entry = instrument_catalogue(exchange, client=client)
    key = instrument_type or "*"
    with _instrument_lock:
        hit = entry["indexes"].get(key)
    if hit is not None:
        return hit
    index: dict[str, int] = {}
    for token, row in entry["by_token"].items():
        if instrument_type and row.get("instrument_type") != instrument_type:
            continue
        symbol = str(row.get("tradingsymbol") or "").strip().upper()
        if symbol:
            index.setdefault(symbol, token)
    with _instrument_lock:
        entry["indexes"][key] = index
    return index


def refresh_instruments(exchange: str) -> dict:
    """Explicit refresh of today's list; returns its label (exchange, ist_day, as_of, source, count)."""
    entry = instrument_catalogue(exchange, refresh=True)
    return {"exchange": entry["exchange"], "ist_day": entry["ist_day"], "as_of": entry["as_of"],
            "source": entry["source"], "count": len(entry["rows"])}


def instrument_cache_status() -> list[dict]:
    """Label of each cached list: exchange, ist_day, as_of, source, count and whether it is today's."""
    today = _list_day()
    with _instrument_lock:
        return [{"exchange": e["exchange"], "ist_day": e["ist_day"], "as_of": e["as_of"], "source": e["source"],
                 "count": len(e["rows"]), "is_today": e["ist_day"] == today} for e in _instrument_cache.values()]


def instruments_for(client: httpx.Client, exchange: str, headers: dict, *, refresh: bool = False) -> dict[int, dict]:
    """Token -> fields of today's list for one exchange (the same object all day, so callers can key derived
    indexes on it). Failure -> {} (fields stay null)."""
    try:
        return instrument_catalogue(exchange, client=client, refresh=refresh)["by_token"]
    except InstrumentsUnavailable as exc:
        log.warning("personal_positions_instruments_unavailable exchange=%s reason=%s", exchange, exc)
        return {}


_OPTION_RE = re.compile(r"^(?P<root>[A-Z0-9&\-]+?)\d{2}(?:[A-Z]{3}|[1-9OND]\d{2})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$")
_FUTURE_RE = re.compile(r"^(?P<root>[A-Z0-9&\-]+?)\d{2}[A-Z]{3}FUT$")


# ── Zerodha Kite display names ─────────────────────────────────────────────────────────────────────────────
# Copy of shared/contracts/kite_names.py::kite_display_name (the server is standalone and does not import the
# shared package). tests/test_broker_positions.py asserts both copies agree on the same cases; change both.

_KITE_MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
_KITE_WEEKLY_CODES = {**{str(n): n for n in range(1, 10)}, "O": 10, "N": 11, "D": 12}
_KITE_WEEKLY = r"(?P<yy>\d{2})(?P<m>[1-9OND])(?P<dd>\d{2})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$"
_KITE_MONTHLY = r"(?P<yy>\d{2})(?P<mon>[A-Z]{3})(?P<strike>\d+(?:\.\d+)?)(?P<type>CE|PE)$"
_KITE_FUTURE = r"(?P<yy>\d{2})(?P<mon>[A-Z]{3})FUT$"


def _kite_ordinal(day: int) -> str:
    return f"{day}{'th' if 11 <= day % 100 <= 13 else {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')}"


def _kite_parse(tradingsymbol: str, underlying: str | None) -> dict | None:
    symbol = (tradingsymbol or "").strip().upper().split(":")[-1]
    root = (underlying or "").strip().upper()
    tails = [(root, symbol[len(root):])] if root and symbol.startswith(root) else []
    for pattern in (_KITE_WEEKLY, _KITE_MONTHLY, _KITE_FUTURE):
        if m := re.match(r"(?P<root>[A-Z0-9&\-]+?)" + pattern, symbol):
            tails.append((m["root"], symbol[len(m["root"]):]))
    for name, tail in tails:
        if m := re.fullmatch(_KITE_WEEKLY, tail):
            return {"style": "WEEKLY", "underlying": name, "month": _KITE_WEEKLY_CODES[m["m"]], "day": int(m["dd"]),
                    "strike": float(m["strike"]), "option_type": m["type"]}
        for style, pattern in (("MONTHLY", _KITE_MONTHLY), ("FUTURE", _KITE_FUTURE)):
            if (m := re.fullmatch(pattern, tail)) and m["mon"] in _KITE_MONTHS:
                return {"style": style, "underlying": name, "month": _KITE_MONTHS.index(m["mon"]) + 1, "day": None,
                        "strike": float(m["strike"]) if style == "MONTHLY" else None,
                        "option_type": m["type"] if style == "MONTHLY" else "FUT"}
    return None


def kite_display_name(underlying, expiry, strike, option_type, tradingsymbol=None, monthly=None) -> str:
    """'NIFTY 6th w OCT 22400 CE' (weekly), 'NIFTY OCT 22400 CE' (monthly), 'NIFTY OCT FUT'; equity unchanged."""
    parsed = _kite_parse(tradingsymbol, underlying) if tradingsymbol else None
    kind = str(option_type or (parsed or {}).get("option_type") or "").upper()
    name = str(underlying or (parsed or {}).get("underlying") or tradingsymbol or "").strip().upper()
    if kind not in {"CE", "PE", "FUT"}:
        return str(underlying or tradingsymbol or "").strip()
    when = None
    if isinstance(expiry, datetime):
        when = expiry.date()
    elif isinstance(expiry, date):
        when = expiry
    elif expiry:
        try:
            when = date.fromisoformat(str(expiry)[:10])
        except ValueError:
            when = None
    month = _KITE_MONTHS[when.month - 1] if when else (_KITE_MONTHS[parsed["month"] - 1] if parsed else None)
    if kind == "FUT":
        return " ".join(p for p in (name, month, "FUT") if p)
    day = when.day if when else (parsed or {}).get("day")
    if parsed and parsed["style"] in {"WEEKLY", "MONTHLY"}:
        is_monthly = parsed["style"] == "MONTHLY"
    else:
        is_monthly = bool(monthly) if monthly is not None else False
    if strike is None and parsed:
        strike = parsed["strike"]
    parts = [name]
    if month:
        parts.append(month if is_monthly or day is None else f"{_kite_ordinal(day)} w {month}")
    if strike is not None:
        value = float(strike)
        parts.append(str(int(value)) if value == int(value) else f"{value:.2f}".rstrip("0").rstrip("."))
    parts.append(kind)
    return " ".join(parts)


def derive(row: dict, instrument: dict | None) -> dict:
    """kind / underlying / expiry / strike / option_type / lot_size from the instrument (else symbol pattern)."""
    exchange, symbol = str(row.get("exchange") or ""), str(row.get("tradingsymbol") or "")
    out = {"kind": None, "underlying": None, "expiry": None, "strike": None, "option_type": None, "lot_size": None,
           "instrument_resolved": instrument is not None}
    if instrument:
        itype = instrument.get("instrument_type")
        out.update(expiry=instrument.get("expiry"), lot_size=instrument.get("lot_size"),
                   underlying=instrument.get("name"))
        if itype in {"CE", "PE"}:
            out.update(kind="OPTION", option_type=itype, strike=instrument.get("strike"))
        elif itype == "FUT":
            out["kind"] = "FUTURE"
        elif itype == "EQ":
            out.update(kind="EQUITY", underlying=symbol, expiry=None)
        return out
    if exchange in DERIVATIVE_EXCHANGES:
        option, future = _OPTION_RE.match(symbol), _FUTURE_RE.match(symbol)
        if option:  # strike/expiry from the symbol are ambiguous for weekly contracts: underlying + type only
            out.update(kind="OPTION", underlying=option.group("root"), option_type=option.group("type"))
        elif future:
            out.update(kind="FUTURE", underlying=future.group("root"))
        return out
    if exchange in {"NSE", "BSE"}:
        out.update(kind="EQUITY", underlying=symbol, lot_size=1)
    return out


def normalise_position(row: dict, instrument: dict | None) -> dict:
    """Only the fields core needs. Missing numbers stay None."""
    quantity = _int_or_none(row.get("quantity"))
    out = {"tradingsymbol": row.get("tradingsymbol"), "exchange": row.get("exchange"),
           "instrument_token": _int_or_none(row.get("instrument_token")), "product": row.get("product"),
           "quantity": quantity, "overnight_quantity": _int_or_none(row.get("overnight_quantity")),
           "buy_quantity": _int_or_none(row.get("buy_quantity")), "sell_quantity": _int_or_none(row.get("sell_quantity")),
           "average_price": _known(row.get("average_price")), "buy_price": _known(row.get("buy_price")),
           "sell_price": _known(row.get("sell_price")), "last_price": _known(row.get("last_price")),
           "pnl": _known(row.get("pnl")), "unrealised": _known(row.get("unrealised")),
           "realised": _known(row.get("realised")), "multiplier": _known(row.get("multiplier")),
           # T-539: "Closing price of the instrument from the last trading day" (kite.trade/docs/connect/v3/portfolio,
           # read 9 Oct 2026): the Tracker marks a carried quantity from it for today's P&L (Kite's m2m basis)
           "close_price": _known(row.get("close_price")),
           # T-3584: Kite's own m2m, "Mark to market returns (computed based on the last close and the last traded
           # price)" (https://kite.trade/docs/connect/v3/portfolio/, retrieved 2026-11-14): today's move of the
           # row, a carried quantity from the previous close. The Trades M2M tile prefers its sum; 0 is a real value
           # here (a flat row), a missing field stays None.
           "m2m": _known(row.get("m2m"))}
    if out["close_price"] == 0:   # 0 is Kite's "unknown", never a real close
        out["close_price"] = None
    if out["average_price"] == 0 and quantity:  # Kite sends 0 when the basis is unknown; never a real price
        out["average_price"] = None
    if out["last_price"] == 0:
        out["last_price"] = None
    out.update(derive(row, instrument))
    option_type = out["option_type"] or ("FUT" if out["kind"] == "FUTURE" else None)
    out["display_name"] = kite_display_name(out["underlying"], out["expiry"], out["strike"], option_type,
                                            out["tradingsymbol"]) or out["tradingsymbol"]
    out["side"] = None if not quantity else ("BUY" if quantity > 0 else "SELL")
    out["lots"] = (abs(quantity) // out["lot_size"]
                   if quantity and out["lot_size"] and abs(quantity) % out["lot_size"] == 0 else None)
    return out


_fills_signature: tuple | None = None
_fills_signatures: dict[str, tuple] = {}   # T-3313: each further account's own last book (the primary keeps the global)


def _note_fills_change(net: list, account: str | None = None) -> None:
    """A changed quantity, day buy or day sell quantity on any contract means a new fill: the trade journal's fills
    cache is shortened for a while (trade_journal.mark_changed) so the Tracker's next read carries that fill. T-3313:
    each account's book is compared with its own last read (two accounts' books are never a "change")."""
    global _fills_signature
    signature = tuple(sorted((str(r.get("exchange")), str(r.get("tradingsymbol")), str(r.get("product")),
                              _known(r.get("quantity")), _known(r.get("buy_quantity")), _known(r.get("sell_quantity")))
                             for r in net if isinstance(r, dict)))
    if account and account != kite_auth_service.PRIMARY_ACCOUNT:
        before = _fills_signatures.get(account)
        if signature != before:
            if before is not None:
                trade_journal.mark_changed()
            _fills_signatures[account] = signature
        return
    if signature != _fills_signature:
        if _fills_signature is not None:
            trade_journal.mark_changed()
        _fills_signature = signature


def gtts(client: httpx.Client | None = None) -> dict:
    """Read-only GTT snapshot; omit account metadata and execution results.

    Contract: https://kite.trade/docs/connect/v3/gtt/ (verified 14 Oct 2026).
    Trigger values and limit order prices are different facts.
    """
    client = client or kite_client()   # T-2391: the one shared Kite client (no CA load / TLS per read)
    try:
        response = _get(client, "/gtt/triggers", _headers())
        body = response.json()
        if not isinstance(body, dict) or body.get("status") != "success" or not isinstance(body.get("data"), list):
            raise KiteUnavailable("Invalid GTT snapshot")
        items = []
        for row in body["data"]:
            if not isinstance(row, dict):
                raise KiteUnavailable("Invalid GTT row")
            condition = row.get("condition") or {}
            if not isinstance(condition, dict):
                raise KiteUnavailable("Invalid GTT condition")
            orders = row.get("orders") or []
            triggers = condition.get("trigger_values") or []
            if not isinstance(condition, dict) or not isinstance(orders, list) or not isinstance(triggers, list) or len(orders) != len(triggers) or not all(isinstance(order, dict) for order in orders):
                continue
            items.append({"id": row.get("id"), "status": row.get("status"), "type": row.get("type"),
                          "exchange": condition.get("exchange"), "tradingsymbol": condition.get("tradingsymbol"),
                          "instrument_token": condition.get("instrument_token"),
                          "legs": [{"trigger": _known(trigger), "price": _known(order.get("price")),
                                    **{k: order.get(k) for k in ("exchange", "tradingsymbol", "transaction_type", "product", "quantity")}}
                                   for trigger, order in zip(triggers, orders)]})
        return {"status": "AVAILABLE", "as_of": datetime.now(timezone.utc).isoformat(), "items": items}
    except ValueError as exc:
        raise KiteUnavailable("Invalid GTT JSON") from exc


# ── T-977: the day's order book and one order's history, read-only ──────────────────────────────────────────────
# Contract: https://kite.trade/docs/connect/v3/orders/ (read 17 Oct 2026): GET /orders = every order of the day with its
# current state; GET /orders/:order_id = that order's history, one row per state change (OPEN PENDING, OPEN, MODIFY
# VALIDATION PENDING, ..., COMPLETE / CANCELLED / REJECTED), each with the full order fields. Only the fields below are
# kept: no placed_by, guid, account_id, terminal_id, tag or meta (account data), and nothing is logged. These are the
# read endpoints of the Kite MCP read-only allowlist (get_orders / get_order_history); nothing here places, modifies or
# cancels an order.
ORDER_FIELDS = ("order_id", "exchange_order_id", "parent_order_id", "status", "exchange", "tradingsymbol",
                "instrument_token", "transaction_type", "order_type", "product", "variety", "validity",
                "quantity", "filled_quantity", "pending_quantity", "cancelled_quantity", "price", "trigger_price",
                "average_price", "order_timestamp", "exchange_timestamp", "exchange_update_timestamp", "modified")
_NUMERIC = {"quantity", "filled_quantity", "pending_quantity", "cancelled_quantity", "price", "trigger_price",
            "average_price"}
_ORDER_ID = re.compile(r"^[0-9]{1,32}$")


def _ist_iso(value) -> str | None:
    """Kite order times are IST wall-clock strings ("2026-10-16 12:06:58"); returned as ISO with the IST offset."""
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace(" ", "T")).replace(tzinfo=IST).isoformat()
    except ValueError:
        return None


def normalise_order(row: dict) -> dict:
    out = {}
    for key in ORDER_FIELDS:
        value = row.get(key)
        if key in _NUMERIC:
            value = _known(value)
        elif key.endswith("timestamp"):
            value = _ist_iso(value)
        elif key == "modified":
            value = bool(value) if value is not None else None
        elif value is not None:
            value = str(value) if key != "instrument_token" else _int_or_none(value)
        out[key] = value
    return out


def _order_rows(body) -> list[dict]:
    if not isinstance(body, dict) or body.get("status") != "success" or not isinstance(body.get("data"), list) \
            or not all(isinstance(r, dict) for r in body["data"]):
        raise KiteUnavailable("Kite order body has an unexpected shape")
    return [normalise_order(r) for r in body["data"]]


def orders(client: httpx.Client | None = None) -> dict:
    """Normalised order book of the day (GET /orders only)."""
    headers = _headers()
    client = client or kite_client()   # T-2391: the one shared Kite client (no CA load / TLS per read)
    try:
        body = _get(client, "/orders", headers).json()
    except ValueError as exc:
        raise KiteUnavailable("Kite returned a non-JSON body") from exc
    return {"status": "AVAILABLE", "source": "KITE_ORDERS", "personal": True,
            "as_of": datetime.now(timezone.utc).isoformat(), "items": _order_rows(body)}


def order_history(order_id: str, client: httpx.Client | None = None) -> dict:
    """Normalised history of one order (GET /orders/:order_id only). A malformed id is refused before any call."""
    if not isinstance(order_id, str) or not _ORDER_ID.match(order_id):
        raise ValueError("invalid order id")
    headers = _headers()
    client = client or kite_client()   # T-2391: the one shared Kite client (no CA load / TLS per read)
    try:
        body = _get(client, f"/orders/{order_id}", headers).json()
    except ValueError as exc:
        raise KiteUnavailable("Kite returned a non-JSON body") from exc
    return {"status": "AVAILABLE", "source": "KITE_ORDER_HISTORY", "personal": True,
            "as_of": datetime.now(timezone.utc).isoformat(), "items": _order_rows(body)}


# T-2434 step 2: the last good positions answer and when it was read. While both markets are closed (shared.session's
# quiet spell: NSE / BSE, the only exchanges counted since step 1) a position cannot change, so an answer read after
# the close that began the spell is served again, labelled with its read time, and Kite is not called.
# T-3177 (owner 7 Nov 07:15: the page said "match" on an answer read at 01:32 while Kite's own book had reset): a position
# cannot change off-market but Kite's BOOK can: its morning reset drops the sales and moves the rows onto the open lots,
# at a time its docs do not give. So a new login always reads again (a token Kite no longer accepts cannot read at all,
# which the morning's expired session is), and a kept answer says whether it can still stand for Kite's book now:
# ``book_current`` only on the calendar day of its own session, or of a read made on a new login that day (that read is
# of the book after the reset); otherwise it is the last known book, never "now".
_kept: dict = {}
_kept_lock = threading.Lock()
_kept_by_account: dict[str, dict] = {}   # T-3313: another account's kept answer (the primary keeps ``_kept``)


def _kept_of(account: str | None) -> dict:
    if not account or account == kite_auth_service.PRIMARY_ACCOUNT:
        return _kept
    return _kept_by_account.setdefault(account, {})


def positions(client: httpx.Client | None = None, *, now: datetime | None = None, account: str | None = None) -> dict:
    """Normalised net and day positions. Raises KiteUnconfigured / KiteSessionInvalid / KiteUnavailable.
    Off-market (both markets closed, shared.session.quiet_since) the last answer read since that close and on the same
    login is returned with ``kept`` true and its own ``as_of``, without a Kite call; in session every call reads Kite
    (freshness rules). ``book_session`` / ``book_current``: see T-3177 above. T-3313: ``account`` reads that registered
    account's own book on its own key and budget; every row carries its ``account_id`` (the primary's rows do not)."""
    from src.services import market_state_service
    primary = not account or account == kite_auth_service.PRIMARY_ACCOUNT
    if not primary:
        account = kite_auth_service.known_account(account)
    store = _kept_of(account)
    wall = now or datetime.now(timezone.utc)
    quiet = market_state_service.quiet_since(wall)
    with _kept_lock:
        kept = dict(store)
    login = _login_mark(account)
    if quiet is not None and kept and kept["read_at"] >= quiet and kept["login"] == login:
        session = market_state_service.session_of(kept["read_at"])
        return {**kept["body"], "kept": True, "book_session": session.isoformat() if session else None,
                "book_current": wall.astimezone(IST).date() == session or (
                    kept["new_login"] and wall.astimezone(IST).date() == kept["read_at"].astimezone(IST).date()),
                "kept_reason": f"markets closed since {quiet.isoformat()}: the answer read at "
                               f"{kept['body']['as_of']} is served without a new Kite read (T-2434)"}
    body = _read_positions(client) if primary else _read_positions(client, account)
    with _kept_lock:
        new_login = bool(store) and store["login"] != login
        store.clear()
        store.update(body=body, read_at=wall, login=login, new_login=new_login)
    session = market_state_service.session_of(wall)
    return {**body, "kept": False, "book_session": session.isoformat() if session else None, "book_current": True}


def _login_mark(account: str | None = None) -> str | None:
    """A one-way mark of the login a kept answer was read on; only compared in memory, never logged or returned."""
    try:
        return hashlib.sha256(_headers(account)["Authorization"].encode()).hexdigest()
    except KiteUnconfigured:
        return None


# T-3313 (owner 12 Nov 2026: the app must work with ANY one Kite key): a one-way mark of the Zerodha user a positions
# read belongs to (the first 12 hex of sha256(user_id), the same hash broker_fills stores under), read once per login
# from GET /user/profile and kept per login in memory. The Trade Tracker compares it with each stored leg's own mark, so
# a leg of one login is never closed, updated or counted by another login's read (a primary key swapped to another
# Zerodha account is config only). A failed profile read gives None (the read is then treated as before) and is
# retried after USER_MARK_RETRY_SECONDS; it never fails the positions read.
USER_MARK_RETRY_SECONDS = 60.0
_user_marks: dict[str, tuple[str | None, float]] = {}


def _user_mark(client: httpx.Client, headers: dict, account: str | None = None) -> str | None:
    login = hashlib.sha256(str(headers.get("Authorization", "")).encode()).hexdigest()
    with _kept_lock:
        hit = _user_marks.get(login)
    if hit is not None and (hit[0] is not None or time.monotonic() - hit[1] < USER_MARK_RETRY_SECONDS):
        return hit[0]
    try:
        whole = (_account_from_profile(client, headers) if not account or account == kite_auth_service.PRIMARY_ACCOUNT
                 else _account_from_profile(client, headers, account))
        mark = whole[:12]
    except (KiteUnconfigured, KiteSessionInvalid, KiteUnavailable):
        mark = None
    with _kept_lock:
        if login not in _user_marks and len(_user_marks) >= 16:
            _user_marks.clear()   # old logins' marks never grow without bound
        _user_marks[login] = (mark, time.monotonic())
    return mark


def _read_positions(client: httpx.Client | None, account: str | None = None) -> dict:
    headers = _headers(account)
    client = client or kite_client()   # T-2391: the one shared Kite client (no CA load / TLS per read)
    data = _get_json(client, "/portfolio/positions", headers, account)
    net, day = data.get("net") or [], data.get("day") or []
    if not isinstance(net, list) or not isinstance(day, list):
        raise KiteUnavailable("Kite positions body has an unexpected shape")
    other = sorted({str(r.get("exchange")) for r in net + day} - SESSION_EXCHANGES)
    other_rows = [{"exchange": r.get("exchange"), "tradingsymbol": r.get("tradingsymbol"), "quantity": r.get("quantity")}
                  for r in net if str(r.get("exchange")) in other]
    net = [r for r in net if str(r.get("exchange")) in SESSION_EXCHANGES]
    day = [r for r in day if str(r.get("exchange")) in SESSION_EXCHANGES]
    if account and account != kite_auth_service.PRIMARY_ACCOUNT:
        _note_fills_change(net, account)
    else:
        _note_fills_change(net)
    # T-2984: the held lists are looked up in place. Before, every positions read (the Tracker polls every 3 s) copied
    # the whole NFO / BFO token dict (~90,000 entries) into a new one: megabytes of churn per read in session.
    catalogues = [instruments_for(client, exchange, headers)
                  for exchange in sorted({str(r.get("exchange")) for r in net + day} & DERIVATIVE_EXCHANGES)]

    def facts(token: int | None) -> dict | None:
        return next((held[token] for held in catalogues if token in held), None)
    to_row = lambda r: normalise_position(r, facts(_int_or_none(r.get("instrument_token"))))  # noqa: E731
    net_rows, day_rows = [to_row(r) for r in net], [to_row(r) for r in day]
    if account and account != kite_auth_service.PRIMARY_ACCOUNT:
        for row in net_rows + day_rows:   # T-3313: whose book the row is (trades.position_key prefixes it)
            row["account_id"] = account
    return {"status": "AVAILABLE", "source": "KITE", "personal": True,
            "user_mark": _user_mark(client, headers, account),   # T-3313: whose Zerodha login (one-way)
            "as_of": datetime.now(timezone.utc).isoformat(),
            "open": [r for r in net_rows if r["quantity"]], "net": net_rows, "day": day_rows,
            "other_exchanges": other_rows,
            "limitations": ["Kite positions carry no opening time; opened_at is unknown here.",
                            *([f"Positions on {', '.join(other)} are listed under other_exchanges, not counted: "
                               "MarketMind tracks NSE / BSE sessions only (T-2434)."] if other else []),
                            "average_price for carried positions is Kite's net average, not a verified entry.",
                            "Unknown numbers are null, never 0."]}


# ── history: broker_fills store (shared with trade_journal) ───────────────────────────────────────────────────

def _account_from_profile(client: httpx.Client, headers: dict, account: str | None = None) -> str:
    import hashlib
    profile = _get_json(client, "/user/profile", headers, account)
    user_id = profile.get("user_id")
    if not user_id:
        raise KiteUnavailable("Kite profile has no account identity")
    return hashlib.sha256(str(user_id).encode()).hexdigest()


def resolve_account(client: httpx.Client | None = None) -> str:
    """Hashed account id: from the Kite profile when the session is valid, else the single account already in
    broker_fills. Several stored accounts and no valid session -> KiteSessionInvalid (never a guess)."""
    client = client or kite_client()   # T-2391: the one shared Kite client (no CA load / TLS per read)
    try:
        return _account_from_profile(client, _headers())
    except (KiteUnconfigured, KiteSessionInvalid, KiteUnavailable) as exc:
        conn = trade_journal.connection()
        try:
            accounts = [r[0] for r in conn.execute("SELECT DISTINCT account FROM broker_fills").fetchall()]
        finally:
            conn.close()
        if len(accounts) == 1:
            return accounts[0]
        raise KiteSessionInvalid(SESSION_INVALID) if isinstance(exc, KiteSessionInvalid) else exc


def history(start: date, end: date, account: str) -> dict:
    """Stored fills between two IST session dates, with same-day FIFO closed pairs (trade_journal.closed_pairs)."""
    max_days = int(_env_float("PERSONAL_HISTORY_MAX_DAYS", 400))
    if end < start:
        raise ValueError("'to' is before 'from'")
    if (end - start).days > max_days:
        raise ValueError(f"range longer than {max_days} days (PERSONAL_HISTORY_MAX_DAYS)")
    conn = trade_journal.connection()
    try:
        rows = conn.execute("SELECT session_date, payload FROM broker_fills WHERE account=? AND session_date BETWEEN ? AND ?"
                            " ORDER BY session_date", (account, start.isoformat(), end.isoformat())).fetchall()
    finally:
        conn.close()
    by_day: dict[str, list[dict]] = {}
    for session, payload in rows:
        by_day.setdefault(session, []).append(json.loads(payload))
    pairs, unmatched = [], 0
    for session, fills in sorted(by_day.items()):
        day_pairs = trade_journal.closed_pairs(fills)
        for pair in day_pairs:
            pair["session_date"] = session
        pairs.extend(day_pairs)
        matched = sum(p["quantity"] for p in day_pairs) * 2
        unmatched += sum(f["quantity"] for f in fills) - matched
    fills = [f for day in sorted(by_day) for f in by_day[day]]
    return {"status": "AVAILABLE", "source": "PERSONAL", "from": start.isoformat(), "to": end.isoformat(),
            "methodology_version": "same-day-fifo-v1", "fills": fills, "pairs": pairs,
            "sessions": sorted(by_day), "unmatched_quantity": unmatched,
            "gross_pnl": round(sum(p["gross_pnl"] for p in pairs), 2),
            "limitations": ["Kite's API returns only today's trades; earlier days come from local capture or a "
                            "Console tradebook import.",
                            "Pairs are same-day FIFO matches; overnight positions are not reconstructed (unmatched).",
                            "Gross P&L before brokerage, taxes and fees."]}


def _parse_csv_time(raw: str) -> datetime:
    value = raw.strip().replace("Z", "+00:00").replace(" ", "T", 1)
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=IST) if dt.tzinfo is None else dt


def parse_tradebook(content: bytes) -> tuple[list[dict], list[str]]:
    """Zerodha Console tradebook CSV -> fills in the broker_fills shape. Bad rows are reported, never guessed."""
    max_rows = int(_env_float("TRADEBOOK_IMPORT_MAX_ROWS", 50000))
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("tradebook must be UTF-8 CSV") from exc
    reader = csv.DictReader(io.StringIO(text))
    headers = {(h or "").strip().lower() for h in reader.fieldnames or []}
    missing = [c for c in CSV_REQUIRED if c not in headers]
    if missing:
        raise ValueError(f"not a Console tradebook: missing columns {', '.join(missing)}")
    fills, errors = [], []
    now = datetime.now(timezone.utc)
    for number, raw in enumerate(reader, start=2):
        if number - 1 > max_rows:
            raise ValueError(f"more than {max_rows} rows (TRADEBOOK_IMPORT_MAX_ROWS)")
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        try:
            side = row["trade_type"].upper()
            quantity, price = _known(row["quantity"]), _known(row["price"])
            if side not in {"BUY", "SELL"}:
                raise ValueError("trade_type must be buy or sell")
            if quantity is None or quantity <= 0 or quantity != int(quantity):
                raise ValueError("quantity must be a positive whole number")
            if price is None or price <= 0:
                raise ValueError("price must be positive")
            if not row["trade_id"] or not row["symbol"] or not row["exchange"]:
                raise ValueError("trade_id, symbol and exchange are required")
            at = _parse_csv_time(row["order_execution_time"])
            if at > now + timedelta(minutes=5):
                raise ValueError("execution time is in the future")
            if at.astimezone(IST).date().isoformat() != date.fromisoformat(row["trade_date"]).isoformat():
                raise ValueError("trade_date differs from order_execution_time")
            fills.append({"trade_id": row["trade_id"], "order_id": row["order_id"], "symbol": row["symbol"],
                          "exchange": row["exchange"].upper(), "product": row.get("product", ""), "side": side,
                          "quantity": int(quantity), "price": price, "at": at.astimezone(timezone.utc).isoformat(),
                          "source": "CONSOLE_CSV"})
        except (ValueError, KeyError) as exc:
            errors.append(f"row {number}: {exc}")
    return fills, errors


def import_tradebook(content: bytes, account: str) -> dict:
    """Store Console tradebook fills in broker_fills, deduplicated by trade_id (across sessions)."""
    max_bytes = int(_env_float("TRADEBOOK_IMPORT_MAX_BYTES", 5 * 1024 * 1024))
    if not content:
        raise ValueError("empty file")
    if len(content) > max_bytes:
        raise ValueError(f"file larger than {max_bytes} bytes (TRADEBOOK_IMPORT_MAX_BYTES)")
    fills, errors = parse_tradebook(content)
    if errors and not fills:
        raise ValueError("no valid rows: " + "; ".join(errors[:5]))
    inserted = duplicates = 0
    with trade_journal._lock:
        conn = trade_journal.connection()
        try:
            with conn:
                known = {r[0] for r in conn.execute("SELECT trade_id FROM broker_fills WHERE account=?", (account,))}
                for fill in fills:
                    if fill["trade_id"] in known:
                        duplicates += 1
                        continue
                    session = datetime.fromisoformat(fill["at"]).astimezone(IST).date().isoformat()
                    conn.execute("INSERT OR IGNORE INTO broker_fills VALUES (?,?,?,?)",
                                 (account, fill["trade_id"], session, json.dumps(fill)))
                    known.add(fill["trade_id"])
                    inserted += 1
        finally:
            conn.close()
    trade_journal._snapshots.clear()
    sessions = sorted({datetime.fromisoformat(f["at"]).astimezone(IST).date().isoformat() for f in fills})
    return {"status": "IMPORTED", "rows": len(fills) + len(errors), "inserted": inserted, "duplicates": duplicates,
            "rejected": len(errors), "errors": errors[:50], "sessions": sessions,
            "from": sessions[0] if sessions else None, "to": sessions[-1] if sessions else None}
