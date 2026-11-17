"""
Daily candle reader: Kite only (T-3745).

The one source is Kite's day bars, read through market-data's historical endpoint (``insight_data_client``). The
NSE and BSE website APIs, Yahoo Finance and Stooq were retired on 18 Nov 2026 (T-3745): a website read with browser
headers is not a primary source and gave a second, unlabelled price beside Kite's. When Kite cannot be read (not
logged in, market-data down, the instrument list unreadable) there is no other source: a recent stored series is
served (at most ``_MAX_STALE_FALLBACK_DAYS`` old, its bars carry their dates), otherwise nothing, and the caller says
so in words. A company name is matched against Kite's own instrument list (``offline_data_store``), never a search API.

Fetched candles are saved to disk automatically so subsequent calls return
immediately from cache. Day-bar finality is the market schedule's (``final_day``): the cache is fresh while it holds
the newest FINAL day bar (the last session whose day bar settled, ``shared.session.bars_final_at(day_bars=True)``),
so a Monday or post-holiday read is served from disk; a day bar is never saved before it is final (a mid-session read
of Kite's forming bar is not kept as that day's close), and a stored bar written before its day settled is dropped on
load and fetched again.

When Kite answers but has nothing (no such EQ instrument, or no bars), a no-data marker is written so the symbol is
skipped for _NODATA_TTL_DAYS days; a Kite that could not be read never writes it.

Usage:
    from src.services.data_fetcher import fetch_candles

    candles = fetch_candles("ADANIPOWER")     # auto-saves to disk
    candles = fetch_candles("SBIN", force_refresh=True)
"""

from __future__ import annotations

import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)

from src.services import market_state_service as _ms

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_CANDLE_DIR: Path = BROKER_DATA_DIR / "zerodha"
_MAX_STALE_FALLBACK_DAYS: int = 7   # sources down: serve a cache at most this many IST calendar days old
_FETCH_PERIOD_DAYS: int = int(os.environ.get("CANDLE_LOOKBACK_DAYS", "1825"))  # ~5y for analysis/backtesting
_NODATA_TTL_DAYS: int = 7      # skip re-fetching delisted/missing symbols for this many days
_INCREMENTAL_REFRESH_DAYS: int = int(os.environ.get("CANDLE_INCREMENTAL_REFRESH_DAYS", "5"))
# When existing cache history starts later than the desired floor (e.g. it was
# bootstrapped before _FETCH_PERIOD_DAYS was increased, or a symbol swap
# shortened it), allow one backfill fetch to reach further back — but only if
# the gap is worth a request (avoids re-requesting for a few missing days).
_BACKFILL_GAP_TOLERANCE_DAYS: int = 10
# T-933: EQ tradingsymbol -> instrument_token per exchange, built from one instrument-dump download and reused for
# this long (Kite publishes the dump once a day). A failed download is not cached.
# T-963: equity tokens come from instrument_catalogue.symbol_index (the one per-IST-day instrument list).


# ---------------------------------------------------------------------------
# Market day (the schedule's, IST) and day-bar finality
# ---------------------------------------------------------------------------


def _now() -> datetime:
    """The clock of every freshness decision here (tests replace it)."""
    return datetime.now(timezone.utc)


def _today() -> date:
    """The IST market day (containers run on UTC: a bare ``date.today()`` was the previous day before 05:30 IST)."""
    return _ms.ist_today(_now())


def final_day(now: datetime | None = None) -> date:
    """The newest day whose day bar is final at ``now``: the session that began the quiet spell once its day bar has
    settled (``bars_final_at(day_bars=True)``: the CM post-close session's end plus the settle); otherwise (in session,
    pre-open, the minutes before the bar settles, an unverified day) the session before today."""
    now = now or _now()
    if _ms.settled_since(now, day_bars=True) is not None:
        return _ms.ist_today(_ms.quiet_since(now))
    return _ms.previous_session(_ms.ist_today(now))


def final_bars_only(candles: list[dict], now: datetime | None = None) -> list[dict]:
    """``candles`` without any day bar later than ``final_day(now)`` (a forming bar is never kept as a close)."""
    last = final_day(now).isoformat()
    return [c for c in candles if str(c.get("date", ""))[:10] <= last]


def sessions_behind(last: date, now: datetime | None = None) -> int:
    """Sessions after ``last`` up to the newest final day bar (0 = the series holds every final bar)."""
    return _ms.count_sessions(last + timedelta(days=1), final_day(now))


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------


def _drop_unsettled_tail(candles: list[dict], written_at: datetime) -> list[dict]:
    """A stored series without its trailing bars written before their day's bar was final (a file saved mid-session
    held Kite's forming bar as that day's close): those days read as missing and are fetched again."""
    while candles:
        try:
            settled = _ms.day_bar_final_at(date.fromisoformat(str(candles[-1].get("date", ""))[:10]))
        except ValueError:
            return candles
        if settled is None or written_at >= settled:
            return candles
        candles = candles[:-1]
    return candles


def _candle_path(symbol: str) -> Path:
    return _CANDLE_DIR / f"candles_{symbol.upper()}_day.json"


def _load_cached(symbol: str) -> list[dict]:
    path = _candle_path(symbol)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        written_at = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        return _drop_unsettled_tail(sorted(data, key=lambda x: x.get("date", "")), written_at)
    except Exception:
        return []


def _needs_backfill(candles: list[dict]) -> bool:
    """Return True if the cached history starts later than the desired lookback
    floor by more than a small tolerance (i.e. it's missing older bars)."""
    if not candles:
        return False
    first_str = str(candles[0].get("date", ""))[:10]
    try:
        first = date.fromisoformat(first_str)
    except Exception:
        return False
    floor = _today() - timedelta(days=_FETCH_PERIOD_DAYS)
    return (first - floor) > timedelta(days=10)


_BACKFILL_TTL_DAYS = 1  # avoid re-attempting a failed backfill on every request


def _backfill_marker_path(symbol: str) -> Path:
    return _CANDLE_DIR / f"candles_{symbol.upper()}_backfill.json"


def _backfill_recently_attempted(symbol: str) -> bool:
    path = _backfill_marker_path(symbol)
    if not path.exists():
        return False
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        if int(info.get("lookbackDays") or 0) != _FETCH_PERIOD_DAYS:
            return False
        checked = date.fromisoformat(info.get("checked", ""))
        return (_today() - checked).days < _BACKFILL_TTL_DAYS
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        return False


def _mark_backfill_attempted(symbol: str) -> None:
    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    _backfill_marker_path(symbol).write_text(
        json.dumps({
            "symbol": symbol,
            "checked": _today().isoformat(),
            "lookbackDays": _FETCH_PERIOD_DAYS,
        }),
        encoding="utf-8",
    )


def _is_fresh(candles: list[dict]) -> bool:
    """True when the newest stored bar is the newest FINAL day bar (``final_day``): weekends, holidays and the session
    itself need no fetch; the first read after a day's bar settles fetches it."""
    if not candles:
        return False
    try:
        return date.fromisoformat(str(candles[-1].get("date", ""))[:10]) >= final_day()
    except ValueError:
        return False


def _cache_age_days(candles: list[dict]) -> int | None:
    if not candles:
        return None
    last_str = str(candles[-1].get("date", ""))[:10]
    try:
        return max(0, (_today() - date.fromisoformat(last_str)).days)
    except (TypeError, ValueError):
        return None


def _save_candles(symbol: str, candles: list[dict]) -> None:
    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    # Deduplicate by date, keep newest values
    merged: dict[str, dict] = {}
    for c in candles:
        d = c.get("date", "")[:10]
        if d:
            merged[d] = {**c, "date": d}
    sorted_data = sorted(merged.values(), key=lambda x: x["date"])
    _candle_path(symbol).write_text(
        json.dumps(sorted_data, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    log.info("data_fetcher: saved %d candles for %s", len(sorted_data), symbol)


def _merge(existing: list[dict], fresh: list[dict]) -> list[dict]:
    merged: dict[str, dict] = {c["date"][:10]: c for c in existing}
    for c in fresh:
        d = c.get("date", "")[:10]
        if d:
            merged[d] = {**c, "date": d}
    return sorted(merged.values(), key=lambda x: x["date"])


def _history_window(existing: list[dict]) -> tuple[date, date]:
    """Return the fetch window for the next refresh.

    New symbols bootstrap the full lookback window. Existing symbols refresh only
    a short overlap window so daily scans do not keep re-downloading months of
    candles for every symbol — UNLESS the earliest cached candle starts later
    than the desired lookback floor (e.g. cache was bootstrapped back when
    _FETCH_PERIOD_DAYS was smaller), in which case we backfill the whole window
    once so history isn't permanently stuck at a short range.
    """
    end = _today()
    floor = end - timedelta(days=_FETCH_PERIOD_DAYS)
    if not existing:
        return floor, end

    last_str = str(existing[-1].get("date", ""))[:10]
    first_str = str(existing[0].get("date", ""))[:10]
    try:
        last = date.fromisoformat(last_str)
        first = date.fromisoformat(first_str)
    except ValueError:
        return floor, end

    # Backfill: cached history doesn't reach back far enough — re-fetch the
    # full lookback window so older bars get merged in (existing rows are kept
    # via _merge, so this is a one-time top-up, not a full re-download forever).
    if first - floor > timedelta(days=_BACKFILL_GAP_TOLERANCE_DAYS):
        return floor, end

    start = last - timedelta(days=max(1, _INCREMENTAL_REFRESH_DAYS))
    return (start if start > floor else floor), end


def _sanitize_candles(candles: list[dict]) -> list[dict]:
    """Drop rows with malformed OHLCV values before they hit the cache."""
    cleaned: list[dict] = []
    for candle in candles:
        try:
            day = str(candle.get("date", ""))[:10]
            open_ = round(float(candle.get("open", 0) or 0), 2)
            high = round(float(candle.get("high", 0) or 0), 2)
            low = round(float(candle.get("low", 0) or 0), 2)
            close = round(float(candle.get("close", 0) or 0), 2)
            volume = float(candle.get("volume", 0) or 0)
        except (TypeError, ValueError):
            continue

        if not day or min(open_, high, low, close) <= 0 or volume < 0:
            continue
        if low > min(open_, close) or high < max(open_, close) or low > high:
            continue

        cleaned.append(
            {
                "date": day,
                "open": open_,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
            }
        )
    return sorted(cleaned, key=lambda x: x["date"])


def _minimum_rows_for_window(start: date | None, end: date | None) -> int:
    if not start or not end:
        return 10
    return 1 if (end - start).days <= 30 else 10


def _nodata_path(symbol: str) -> Path:
    return _CANDLE_DIR / f"candles_{symbol.upper()}_nodata.json"


def _is_nodata_cached(symbol: str) -> bool:
    """Return True if we recently confirmed no data exists for this symbol."""
    path = _nodata_path(symbol)
    if not path.exists():
        return False
    try:
        info = json.loads(path.read_text(encoding="utf-8"))
        checked = date.fromisoformat(info.get("checked", ""))
        return (_today() - checked).days < _NODATA_TTL_DAYS
    except Exception:
        return False


def _write_nodata_marker(symbol: str, reason: str) -> None:
    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    _nodata_path(symbol).write_text(
        json.dumps({"symbol": symbol, "checked": _today().isoformat(), "reason": reason}),
        encoding="utf-8",
    )


# ---------------------------------------------------------------------------
# The one source: Kite day bars through market-data (T-3745)
# ---------------------------------------------------------------------------


class KiteUnavailable(RuntimeError):
    """Kite could not be read (not logged in, market-data unreachable, the instrument list unreadable): unlike an
    answer with no bars, this says nothing about the symbol, so no no-data marker is written."""


def _kite_logged_in() -> bool:
    try:
        from src.services.kite_auth_service import any_account_logged_in
    except ImportError:
        return False
    return any_account_logged_in()   # T-3391: whichever key is logged in


def _equity_tokens(exchange: str) -> dict[str, int]:
    """EQ tradingsymbol -> token from today's instrument list (one fetch per exchange and IST day, T-963)."""
    from src.services import instrument_catalogue

    return instrument_catalogue.symbol_index(exchange, "EQ")


def _resolve_kite_instrument_token(symbol: str, exchange_hint: str = "") -> int | None:
    """NSE/BSE instrument_token for *symbol*: the holdings snapshot first, then today's Kite list of the hinted exchange,
    then the other (instrument_catalogue, T-963). ``None`` = Kite lists no such EQ instrument; ``KiteUnavailable`` when
    no list could be read at all."""
    snapshot_path = _CANDLE_DIR / "holdings_snapshot.json"
    if snapshot_path.exists():
        try:
            data = json.loads(snapshot_path.read_text(encoding="utf-8"))
            holdings = data if isinstance(data, list) else data.get("holdings", [])
            for h in holdings:
                if str(h.get("symbol", "")).upper() == symbol:
                    token = h.get("instrument_token") or h.get("instrumentToken")
                    if token:
                        return int(token)
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            log.info("data_fetcher: the holdings snapshot could not be read for a token (%s)", type(exc).__name__)

    exchanges = ("BSE", "NSE") if exchange_hint == "BSE" else ("NSE", "BSE")
    failed = 0
    for exchange in exchanges:
        try:
            token = _equity_tokens(exchange).get(symbol)
        except Exception as exc:   # the list reader names its own failure; here it is counted and said
            failed += 1
            log.info("data_fetcher: Kite's %s instrument list could not be read (%s)", exchange, type(exc).__name__)
            continue
        if token:
            return token
    if failed == len(exchanges):
        raise KiteUnavailable("Kite's instrument lists could not be read")
    return None


def _fetch_kite(
    symbol: str,
    start: date | None = None,
    end: date | None = None,
    instrument_token: int | None = None,
    exchange_hint: str = "",
) -> list[dict]:
    """Kite day bars of *symbol* from market-data's historical endpoint (it owns credentials and rate limits).

    ``[]`` = Kite answered and has nothing (no such EQ instrument, or too few bars for the window);
    ``KiteUnavailable`` = Kite could not be read."""
    from src.services import insight_data_client

    if not _kite_logged_in():
        raise KiteUnavailable("Kite is not logged in")
    token = int(instrument_token) if instrument_token else _resolve_kite_instrument_token(symbol, exchange_hint)
    if not token:
        log.info("data_fetcher: Kite lists no equity called %s", symbol)
        return []

    start_iso = (start or (_today() - timedelta(days=_FETCH_PERIOD_DAYS))).isoformat()
    end_iso = (end or _today()).isoformat()
    try:
        raw = insight_data_client.historical(token, "day", datetime.fromisoformat(f"{start_iso} 00:00:00"),
                                             datetime.fromisoformat(f"{end_iso} 23:59:59"))
    except Exception as exc:
        raise KiteUnavailable(f"Kite day bars could not be read ({type(exc).__name__})") from exc

    candles = []
    for item in raw:
        if isinstance(item, list) and len(item) >= 6:
            candles.append({"date": str(item[0])[:10], "open": item[1], "high": item[2], "low": item[3],
                            "close": item[4], "volume": item[5]})
    candles = _sanitize_candles(candles)
    if len(candles) >= _minimum_rows_for_window(start, end):
        log.info("data_fetcher: Kite gave %d day bars for %s", len(candles), symbol)
        return candles
    return []


def _resolve_company_name(name: str) -> str | None:
    """A broker's company name (e.g. 'PARK MEDI WORLD LIMITED') -> its tradingsymbol in Kite's own instrument list."""
    from src.services.offline_data_store import resolve_symbol_by_name

    hit = resolve_symbol_by_name(name)
    return hit[0].upper() if hit else None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def fetch_candles(
    symbol: str,
    force_refresh: bool = False,
    exchange_hint: str = "",
    instrument_token: int | None = None,
    company_name: str = "",
) -> list[dict]:
    """
    Return daily OHLCV candles for *symbol* (NSE ticker, e.g. 'ADANIPOWER'), from Kite only.

    Algorithm:
      1. If cached data is fresh enough and force_refresh is False → return cache.
      2. Compute a short incremental refresh window when cached history exists.
      3. Read Kite's day bars (a company name is first matched in Kite's instrument list).
      4. Merge fresh data with existing cache and save to disk.
      5. If Kite has nothing or cannot be read and a recent cache exists → return it (bars keep their dates);
         an older cache is withheld. A no-data marker only when Kite answered with nothing.

    Data is auto-saved to:
        <project>/data/zerodha/candles_{SYMBOL}_day.json
    """
    symbol = symbol.upper().strip()
    exchange_hint = str(exchange_hint or "").strip().upper()
    company_name = str(company_name or "").strip()

    resolved_company_symbol = ""
    if " " in symbol:
        resolved = _resolve_company_name(symbol)
        if not resolved:
            log.warning("data_fetcher: no equity in Kite's instrument list matches the company name %r", symbol)
            return []
        symbol = resolved
    elif company_name:
        resolved_company_symbol = _resolve_company_name(company_name) or ""

    if not force_refresh:
        # Skip known-missing symbols for _NODATA_TTL_DAYS so Kite is not asked again and again
        if _is_nodata_cached(symbol):
            log.debug("data_fetcher: %s marked as no-data (delisted/unavailable), skipping fetch", symbol)
            return []
        cached = _load_cached(symbol)
        if _is_fresh(cached) and not (_needs_backfill(cached) and not _backfill_recently_attempted(symbol)):
            log.debug("data_fetcher: returning fresh cache for %s (%d candles)", symbol, len(cached))
            return cached
    else:
        # On force-refresh, remove stale no-data marker so we try again
        _nodata_path(symbol).unlink(missing_ok=True)

    existing = _load_cached(symbol)
    start_day, end_day = _history_window(existing)

    kite_down = ""
    fresh: list[dict] = []
    try:
        fresh = _fetch_kite(symbol, start=start_day, end=end_day, instrument_token=instrument_token,
                            exchange_hint=exchange_hint)
        if not fresh and resolved_company_symbol and resolved_company_symbol != symbol:
            symbol = resolved_company_symbol
            existing = _load_cached(symbol)
            start_day, end_day = _history_window(existing)
            fresh = _fetch_kite(symbol, start=start_day, end=end_day, exchange_hint=exchange_hint)
    except KiteUnavailable as exc:
        kite_down = str(exc)

    if not fresh:
        why = kite_down or "Kite has no day bars"
        if existing:
            cache_age = _cache_age_days(existing)
            _mark_backfill_attempted(symbol)
            if cache_age is not None and cache_age <= _MAX_STALE_FALLBACK_DAYS:
                log.info(
                    "data_fetcher: %s for %s; using %d-day-old cache ending %s",
                    why,
                    symbol,
                    cache_age,
                    existing[-1].get("date", "unknown"),
                )
                return existing
            log.warning(
                "data_fetcher: %s for %s; withholding cache ending %s (age=%s days, maximum=%d)",
                why,
                symbol,
                existing[-1].get("date", "unknown"),
                cache_age if cache_age is not None else "unknown",
                _MAX_STALE_FALLBACK_DAYS,
            )
            return []
        if kite_down:
            log.warning("data_fetcher: no day bars for %s: %s (no other source; asked again next time)", symbol, why)
            return []
        log.warning("data_fetcher: Kite has no day bars for %s; not asking again for %d days", symbol, _NODATA_TTL_DAYS)
        _write_nodata_marker(symbol, "Kite has no day bars")
        return []

    # If we got fresh data, remove any stale no-data marker
    _nodata_path(symbol).unlink(missing_ok=True)
    merged = final_bars_only(_merge(existing, fresh))   # Kite's forming day bar is never kept as a close
    _save_candles(symbol, merged)
    if _needs_backfill(merged):
        # Backfill request still didn't reach the desired floor (source has no
        # older data available) — mark attempted so we don't retry every request.
        _mark_backfill_attempted(symbol)
    return merged
