"""Today's instrument list per exchange (lot size, expiry, strike): the server's one reader and cache of the shared
Insight instrument dump. Split out of broker_positions (17 Nov 2026, one role per module)."""
from __future__ import annotations

import csv
import io
import logging
import threading
import time
from datetime import date, datetime, timezone

import httpx
from shared.contracts import market_data_client
from shared.contracts.numeric import int_or_none, parse_number

from shared.session import IST   # T-2838: the one IST constant
log = logging.getLogger(__name__)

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
        token = int_or_none(row.get("instrument_token"))
        if token is None:
            continue
        out[token] = {"tradingsymbol": row.get("tradingsymbol") or None, "name": (row.get("name") or "").strip() or None,
                      "expiry": (row.get("expiry") or "").strip() or None, "strike": parse_number(row.get("strike")),
                      "lot_size": int_or_none(row.get("lot_size")),
                      "instrument_type": (row.get("instrument_type") or "").strip() or None,
                      "segment": (row.get("segment") or "").strip() or None}
    return out


def _fetch_catalogue(exchange: str, client: httpx.Client | None = None) -> list[dict]:
    """The single HTTP read of the Insight instrument dump. Raises InstrumentsUnavailable on any failure."""
    url = market_data_client.instruments_url(exchange)
    from src.services.broker_positions import _timeout   # the broker read timeout; broker_positions imports this module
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
                    "expiry": row.get("expiry") or None, "strike": parse_number(row.get("strike")),
                    "lot_size": int_or_none(row.get("lot_size")),
                    "instrument_type": row.get("instrument_type") or None, "segment": row.get("segment") or None}
            for row in rows
            if isinstance(row, dict) and (token := int_or_none(row.get("instrument_token"))) is not None}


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
