"""
Multi-source historical candle data fetcher.

Sources are tried in reliability order, with Kite preferred whenever credentials
are configured:
  1. Kite REST API  — Zerodha /instruments/historical (requires OAuth credentials;
                      archives data for delisted/suspended instruments)
  2. NSE India API  — official NSE historical endpoint (cookie session required)
  3. Yahoo Finance  — yfinance lib (.NS → .BO → bare)
  4. Stooq          — free HTTP CSV (symbol.in suffix for NSE)
  5. BSE India API  — public BSE chart API (scrip code resolved via symbol search)

Fetched candles are saved to disk automatically so subsequent calls return
immediately from cache. Day-bar finality is the market schedule's (``final_day``): the cache is fresh while it holds
the newest FINAL day bar (the last session whose day bar settled, ``shared.session.bars_final_at(day_bars=True)``),
so a Monday or post-holiday read is served from disk; a day bar is never saved before it is final (a mid-session read
of Kite's forming bar is not kept as that day's close), and a stored bar written before its day settled is dropped on
load and fetched again.

When all sources return empty (e.g. delisted stock with no archive), a no-data
marker is written so the symbol is skipped for _NODATA_TTL_DAYS days.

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

from src.services.market_data import (
    extract_corporate_actions,
    quiet_history,
    resolve_name_to_bare,
    suppress_yf_output,
    yahoo_symbol_candidates,
)
from src.core.numbers import finite_or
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
# T-963: equity tokens come from broker_positions.symbol_index (the one per-IST-day instrument list).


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
# Candle integrity check
# ---------------------------------------------------------------------------

def _count_expected_bars(start: date, end: date) -> int:
    """Sessions from ``start`` to ``end`` inclusive by the market schedule's session count (``may_be_session``:
    verified holidays and weekends skipped, Muhurat counted). A year without a verified NSE holiday list counts its
    weekdays, so its holidays read as gaps; the report names those years."""
    return _ms.count_sessions(start, end)


def _unverified_years(start: date, end: date) -> list[int]:
    """Years of the span the schedule has no verified holiday list for (a weekday there is UNKNOWN)."""
    # an unverified year is UNKNOWN on every day (weekends included), a verified one never is
    return [year for year in range(start.year, end.year + 1) if _ms.is_trading_day(date(year, 1, 1)) is None]


def check_candle_integrity(candles: list[dict]) -> dict:
    """Return a quality report for a candle series.

    Checks: bar count vs expected, ordering, deduplication, OHLCV sanity, staleness.
    Returns a dict with quality score (0–100) and itemised findings.
    """
    if not candles:
        return {
            "quality": 0,
            "bars": 0,
            "expectedBars": 0,
            "coveragePct": 0.0,
            "gapDays": 0,
            "stalenessDays": None,
            "orderingOk": True,
            "duplicates": 0,
            "ohlcViolations": 0,
            "findings": ["No candle data available"],
        }

    findings: list[str] = []

    # Ordering and duplicates
    dates = [str(c.get("date", ""))[:10] for c in candles]
    ordering_ok = dates == sorted(dates)
    if not ordering_ok:
        findings.append("Candles are not in ascending date order")
    unique_dates = set(dates)
    duplicates = len(dates) - len(unique_dates)
    if duplicates:
        findings.append(f"{duplicates} duplicate date(s) detected")

    # Date range and gap estimate
    try:
        first = date.fromisoformat(dates[0])
        last = date.fromisoformat(dates[-1])
    except (ValueError, IndexError):
        findings.append("Could not parse candle dates")
        return {
            "quality": 0,
            "bars": len(candles),
            "expectedBars": 0,
            "coveragePct": 0.0,
            "gapDays": 0,
            "stalenessDays": None,
            "orderingOk": ordering_ok,
            "duplicates": duplicates,
            "ohlcViolations": 0,
            "findings": findings,
        }

    expected = _count_expected_bars(first, last)
    actual = len(unique_dates)
    gap_days = max(0, expected - actual)
    coverage_pct = round(actual / expected * 100, 1) if expected > 0 else 100.0
    if gap_days > 5:
        unverified = _unverified_years(first, last)
        findings.append(f"~{gap_days} trading day(s) missing within the series"
                        + (f" (no verified NSE holiday list for {', '.join(map(str, unverified))}: its holidays count "
                           "as sessions)" if unverified else ""))

    # Staleness: IST calendar days for the fallback limit; sessions behind the newest final day bar for freshness
    staleness_days = max(0, (_today() - last).days)
    behind = sessions_behind(last)
    if staleness_days > _MAX_STALE_FALLBACK_DAYS:
        findings.append(f"Last candle is {staleness_days} day(s) old (exceeds {_MAX_STALE_FALLBACK_DAYS}-day limit)")
    elif behind > 0:
        findings.append(f"Cache misses {behind} final session bar(s) (newest final day {final_day().isoformat()})")

    # OHLCV sanity
    ohlc_violations = 0
    for c in candles:
        try:
            o = float(c.get("open") or 0)
            h = float(c.get("high") or 0)
            lo = float(c.get("low") or 0)
            cl = float(c.get("close") or 0)
            vol = float(c.get("volume") or 0)
        except (TypeError, ValueError):
            ohlc_violations += 1
            continue
        if min(o, h, lo, cl) <= 0 or vol < 0 or lo > h or h < max(o, cl) or lo > min(o, cl):
            ohlc_violations += 1
    if ohlc_violations:
        findings.append(f"{ohlc_violations} OHLCV constraint violation(s)")

    # Quality score: weighted deduction from 100
    score = 100
    if not ordering_ok:
        score -= 20
    score -= min(20, duplicates * 5)
    score -= min(30, round((1 - min(1.0, actual / expected if expected else 1)) * 30))
    score -= min(15, ohlc_violations * 3)
    if staleness_days > _MAX_STALE_FALLBACK_DAYS:
        score -= 15
    elif behind > 0:
        score -= 5
    score = max(0, score)

    return {
        "quality": score,
        "bars": actual,
        "expectedBars": expected,
        "coveragePct": coverage_pct,
        "gapDays": gap_days,
        "stalenessDays": staleness_days,
        "sessionsBehind": behind,
        "firstDate": dates[0],
        "lastDate": dates[-1],
        "orderingOk": ordering_ok,
        "duplicates": duplicates,
        "ohlcViolations": ohlc_violations,
        "findings": findings if findings else ["OK"],
    }




def _fetch_yahoo(
    symbol: str,
    start: date | None = None,
    end: date | None = None,
    exchange_hint: str = "",
) -> list[dict]:
    """Try exchange-safe Yahoo Finance candidates in canonical order."""
    try:
        import yfinance as yf
    except ImportError:
        log.warning("data_fetcher: yfinance not installed — skipping Yahoo Finance source")
        return []

    start_iso = (start or (_today() - timedelta(days=_FETCH_PERIOD_DAYS))).isoformat()
    end_iso = (end or _today()).isoformat()

    # yfinance emits "possibly delisted" / "no timezone" noise (logger + stdout/
    # stderr) for every suffix tried; the market_data layer suppresses all of it.
    suffixes = yahoo_symbol_candidates(symbol, exchange_hint)

    with suppress_yf_output():
        for suffix in suffixes:
            try:
                df = quiet_history(yf.Ticker(suffix), start=start_iso, end=end_iso)
                if df.empty:
                    continue
                actions = extract_corporate_actions(df)
                full_start = _today() - timedelta(days=_FETCH_PERIOD_DAYS)
                if actions and start and start > full_start:
                    log.info(
                        "data_fetcher: %s corporate action detected; rebasing full candle history",
                        suffix,
                    )
                    df = quiet_history(
                        yf.Ticker(suffix),
                        start=full_start.isoformat(),
                        end=end_iso,
                    )
                    if df.empty:
                        continue
                    extract_corporate_actions(df)
                df = df.dropna(subset=["Close"])
                candles = []
                for idx, row in df.iterrows():
                    candles.append({
                        "date":   str(idx)[:10],
                        "open":   round(float(row["Open"]),   2),
                        "high":   round(float(row["High"]),   2),
                        "low":    round(float(row["Low"]),    2),
                        "close":  round(float(row["Close"]),  2),
                        "volume": finite_or(row.get("Volume"), 0),
                    })
                candles = _sanitize_candles(candles)
                if len(candles) >= _minimum_rows_for_window(start, end):
                    log.info("data_fetcher: Yahoo Finance (%s) -> %d candles", suffix, len(candles))
                    return candles
            except Exception as exc:
                log.debug("data_fetcher: Yahoo %s error: %s", suffix, exc)

    return []


# ---------------------------------------------------------------------------
# Source 2: Stooq (free HTTP CSV, no API key)
# ---------------------------------------------------------------------------

def _fetch_stooq(symbol: str, start: date | None = None, end: date | None = None) -> list[dict]:
    """
    Stooq provides free EOD data for NSE stocks via HTTP CSV.
    NSE symbol format: <symbol>.in  (e.g., ADANIPOWER.IN → adanipower.in on Stooq)
    URL: https://stooq.com/q/d/l/?s=adanipower.in&i=d
    """
    try:
        import csv
        import io
        import urllib.request

        stooq_sym = f"{symbol.lower()}.in"
        url = f"https://stooq.com/q/d/l/?s={stooq_sym}&i=d"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; MarketMindFeed/1.0)",
                "Accept": "text/csv,text/plain,*/*",
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            content = resp.read().decode("utf-8")

        if "No data" in content or "<html" in content.lower():
            return []

        reader = csv.DictReader(io.StringIO(content))
        candles = []
        for row in reader:
            try:
                c = {
                    "date":   row.get("Date", "")[:10],
                    "open":   round(float(row.get("Open",   0) or 0), 2),
                    "high":   round(float(row.get("High",   0) or 0), 2),
                    "low":    round(float(row.get("Low",    0) or 0), 2),
                    "close":  round(float(row.get("Close",  0) or 0), 2),
                    "volume": float(row.get("Volume", 0) or 0),
                }
                if c["date"] and c["close"] > 0:
                    candles.append(c)
            except (ValueError, KeyError):
                continue

        candles = _sanitize_candles(candles)
        if start or end:
            start_day = start or date.min
            end_day = end or date.max
            candles = [c for c in candles if start_day <= date.fromisoformat(c["date"]) <= end_day]

        if len(candles) >= _minimum_rows_for_window(start, end):
            log.info("data_fetcher: Stooq (%s) -> %d candles", stooq_sym, len(candles))
            return candles
    except Exception as exc:
        log.debug("data_fetcher: Stooq error for %s: %s", symbol, exc)

    return []


# ---------------------------------------------------------------------------
# Source 3: NSE India official historical API (requires cookie session)
# ---------------------------------------------------------------------------

def _fetch_nse(
    symbol: str,
    days: int = 365,
    start: date | None = None,
    end: date | None = None,
) -> list[dict]:
    """
    NSE India historical equity data API.
    Requires a browser-like session cookie obtained by loading the NSE page first.
    """
    try:
        import json as _json
        import urllib.parse
        import urllib.request

        common_headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-US,en;q=0.9",
            "Referer": "https://www.nseindia.com/",
            "X-Requested-With": "XMLHttpRequest",
        }

        # Step 1: load page to obtain session cookies
        session_url = f"https://www.nseindia.com/get-quotes/equity?symbol={urllib.parse.quote(symbol)}"
        req = urllib.request.Request(session_url, headers=common_headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw_cookies = resp.headers.get_all("Set-Cookie") or []

        if not raw_cookies:
            return []

        cookie_str = "; ".join(c.split(";")[0] for c in raw_cookies if c)

        # Step 2: fetch historical data
        end_day = end or _today()
        start_day = start or (end_day - timedelta(days=days))
        api_url = (
            "https://www.nseindia.com/api/historical/cm/equity"
            f"?symbol={urllib.parse.quote(symbol)}"
            "&series=%5B%22EQ%22%5D"
            f"&from={start_day.strftime('%d-%m-%Y')}"
            f"&to={end_day.strftime('%d-%m-%Y')}"
        )
        api_req = urllib.request.Request(
            api_url,
            headers={**common_headers, "Cookie": cookie_str},
        )
        with urllib.request.urlopen(api_req, timeout=8) as resp:
            payload = _json.loads(resp.read().decode("utf-8"))

        candles = []
        for row in payload.get("data", []):
            try:
                c = {
                    "date":   row.get("CH_TIMESTAMP", "")[:10],
                    "open":   round(float(row.get("CH_OPENING_PRICE",  0) or 0), 2),
                    "high":   round(float(row.get("CH_TRADE_HIGH_PRICE", 0) or 0), 2),
                    "low":    round(float(row.get("CH_TRADE_LOW_PRICE",  0) or 0), 2),
                    "close":  round(float(row.get("CH_CLOSING_PRICE",   0) or 0), 2),
                    "volume": float(row.get("CH_TOT_TRADED_QTY", 0) or 0),
                }
                if c["date"] and c["close"] > 0:
                    candles.append(c)
            except (ValueError, KeyError):
                continue

        candles = _sanitize_candles(candles)
        if len(candles) >= _minimum_rows_for_window(start, end):
            log.info("data_fetcher: NSE direct -> %d candles for %s", len(candles), symbol)
            return candles
    except Exception as exc:
        log.debug("data_fetcher: NSE direct error for %s: %s", symbol, exc)

    return []


# ---------------------------------------------------------------------------
# Source 4: Kite/Zerodha REST API (requires stored OAuth credentials)
# ---------------------------------------------------------------------------

def _resolve_kite_instrument_token(symbol: str, api_key: str, access_token: str) -> int | None:
    """
    Resolve NSE/BSE instrument_token for *symbol*.
    Priority: holdings snapshot → today's Kite NSE list → today's Kite BSE list (broker_positions, T-963).
    """
    # 1. Holdings snapshot (fastest — no network call)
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
        except Exception:
            pass

    # 2. Kite instruments dump (NSE then BSE), downloaded once per TTL instead of per symbol (T-933)
    for exchange in ("NSE", "BSE"):
        try:
            token = _equity_tokens(exchange).get(symbol)
            if token:
                return token
        except Exception as exc:
            log.debug("data_fetcher: Insight instruments/%s lookup error: %s", exchange, exc)

    return None


def _equity_tokens(exchange: str) -> dict[str, int]:
    """EQ tradingsymbol -> token from today's instrument list (one fetch per exchange and IST day, T-963)."""
    from src.services import broker_positions

    return broker_positions.symbol_index(exchange, "EQ")


def is_known_missing(symbol: str) -> bool:
    """True while the no-data marker says every candle source recently had nothing for *symbol* (T-933)."""
    return _is_nodata_cached(str(symbol or "").upper().strip())


def _fetch_kite(
    symbol: str,
    start: date | None = None,
    end: date | None = None,
    instrument_token: int | None = None,
) -> list[dict]:
    """
    Shared Insight historical endpoint (day interval); the service owns credentials and rate limiting.
    Zerodha archives data for delisted instruments — useful when all public
    sources have no data for a stock that was previously held.
    """
    try:
        import httpx
        from src.services import insight_data_client

        token = int(instrument_token) if instrument_token else _resolve_kite_instrument_token(symbol, "", "")
        if not token:
            log.debug("data_fetcher: Kite — no instrument token found for %s", symbol)
            return []

        start_iso = (start or (_today() - timedelta(days=_FETCH_PERIOD_DAYS))).isoformat()
        end_iso = (end or _today()).isoformat()

        raw = insight_data_client.historical(token, "day", datetime.fromisoformat(f"{start_iso} 00:00:00"),
                                             datetime.fromisoformat(f"{end_iso} 23:59:59"))
        candles = []
        for item in raw:
            if isinstance(item, list) and len(item) >= 6:
                candles.append({
                    "date":   str(item[0])[:10],
                    "open":   round(float(item[1]), 2),
                    "high":   round(float(item[2]), 2),
                    "low":    round(float(item[3]), 2),
                    "close":  round(float(item[4]), 2),
                    "volume": float(item[5]),
                })

        candles = _sanitize_candles(candles)
        if len(candles) >= _minimum_rows_for_window(start, end):
            log.info("data_fetcher: Kite API -> %d candles for %s (token %d)", len(candles), symbol, token)
            return candles
    except Exception as exc:
        log.debug("data_fetcher: Kite API error for %s: %s", symbol, exc)

    return []


# ---------------------------------------------------------------------------
# Source 5: BSE India public API (no auth, uses BSE scrip code via ISIN)
# ---------------------------------------------------------------------------

def _fetch_bse(symbol: str, start: date | None = None, end: date | None = None) -> list[dict]:
    """
    BSE India public chart API.
    Resolves BSE scrip code by:
      1. Checking the holdings snapshot for an ISIN → BSE scrip code mapping.
      2. Calling the NSE-to-BSE symbol search endpoint as fallback.
    BSE keeps data for suspended/delisted securities.
    """
    try:
        import urllib.request

        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Referer": "https://www.bseindia.com/",
            "Accept": "application/json, text/plain, */*",
        }

        # Resolve BSE scrip code
        scrip_code = _resolve_bse_scrip_code(symbol, headers)
        if not scrip_code:
            return []

        end_day = end or _today()
        start_day = start or (end_day - timedelta(days=_FETCH_PERIOD_DAYS))

        url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/StockReachGraph/w"
            f"?scripcode={scrip_code}&flag=0"
            f"&fdate={start_day.strftime('%Y%m%d')}&Todate={end_day.strftime('%Y%m%d')}"
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        # BSE response: {"Tabledata": [{"Date": "20250101", "Open": ..., ...}, ...]}
        rows = payload.get("Tabledata", [])
        candles = []
        for row in rows:
            try:
                raw_date = str(row.get("Date", "") or row.get("date", ""))
                if len(raw_date) == 8:  # YYYYMMDD
                    d = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
                else:
                    d = raw_date[:10]
                c = {
                    "date":   d,
                    "open":   round(float(row.get("Open",   0) or 0), 2),
                    "high":   round(float(row.get("High",   0) or 0), 2),
                    "low":    round(float(row.get("Low",    0) or 0), 2),
                    "close":  round(float(row.get("Close",  0) or 0), 2),
                    "volume": float(row.get("Volume", 0) or 0),
                }
                if d and c["close"] > 0:
                    candles.append(c)
            except (ValueError, KeyError):
                continue

        candles = _sanitize_candles(candles)
        if len(candles) >= _minimum_rows_for_window(start, end):
            log.info("data_fetcher: BSE API (scrip %s) -> %d candles for %s", scrip_code, len(candles), symbol)
            return candles
    except Exception as exc:
        log.debug("data_fetcher: BSE API error for %s: %s", symbol, exc)

    return []


def _resolve_bse_scrip_code(symbol: str, headers: dict) -> str | None:
    """
    Resolve BSE scrip code for an NSE symbol.
    1. Holdings snapshot ISIN → BSE search.
    2. BSE symbol search API.
    """
    import urllib.request
    import urllib.parse

    if symbol.isdigit():
        return symbol

    # Try BSE symbol search
    try:
        url = (
            f"https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
            f"?Group=&Scripcode=&Segmentlink=1&seriesid=&strSearch={urllib.parse.quote(symbol)}"
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for item in data.get("Table", []):
            ts = str(item.get("SCRIP_CD", "") or "")
            name = str(item.get("Issuer_Name", "") or item.get("short_name", "") or "")
            # Match by symbol name or short name
            if symbol.upper() in name.upper() or symbol.upper() == str(item.get("NSE_Symbol", "")).upper():
                if ts:
                    return ts
    except Exception as exc:
        log.debug("data_fetcher: BSE scrip code lookup error for %s: %s", symbol, exc)

    return None


# ---------------------------------------------------------------------------
# Symbol resolution: company name → NSE ticker via the unified market_data layer
# ---------------------------------------------------------------------------

def _search_yahoo_symbol(query: str) -> str | None:
    """Resolve a company name to a bare NSE/BSE ticker (delegates to market_data)."""
    try:
        import yfinance as yf
    except ImportError:
        return None
    with suppress_yf_output():
        return resolve_name_to_bare(query, yf)


def _has_kite_credentials() -> bool:
    try:
        from src.services.kite_auth_service import any_account_logged_in
    except Exception:
        return False
    return any_account_logged_in()   # T-3391: whichever key is logged in


def _source_chain() -> tuple:
    if _has_kite_credentials():
        # Zerodha is the source of truth when configured — skip the slow/flaky
        # NSE-archive and BSE cookie-scraping fallbacks entirely on this path
        # (they were adding tens of seconds of dead time per no-data symbol
        # during full-universe scans). Yahoo/Stooq remain as a lightweight
        # safety net for symbols Kite doesn't have historical data for.
        return (_fetch_kite, _fetch_yahoo, _fetch_stooq)
    return (_fetch_nse, _fetch_yahoo, _fetch_stooq, _fetch_bse, _fetch_kite)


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
    Return daily OHLCV candles for *symbol* (NSE ticker, e.g. 'ADANIPOWER').

    Algorithm:
      1. If cached data is fresh enough and force_refresh is False → return cache.
      2. Compute a short incremental refresh window when cached history exists.
      3. Try providers in reliability order (Kite first when configured).
      4. Merge fresh data with existing cache and save to disk.
      5. If all sources fail and stale cache exists → return stale cache.

    Data is auto-saved to:
        <project>/data/zerodha/candles_{SYMBOL}_day.json
    """
    symbol = symbol.upper().strip()
    exchange_hint = str(exchange_hint or "").strip().upper()
    company_name = str(company_name or "").strip()

    # ── Resolve company names to NSE symbols ─────────────────────────────
    # If the symbol contains spaces (e.g. "PARK MEDI WORLD LIMITED"), it's a
    # broker company name, not a ticker.  Resolution (and caching) is owned by
    # the market_data layer.
    resolved_company_symbol = ""
    if " " in symbol:
        resolved = _search_yahoo_symbol(symbol)
        if not resolved:
            log.warning("data_fetcher: could not resolve company name %r to an NSE symbol", symbol)
            return []
        symbol = resolved
    elif company_name:
        resolved_company_symbol = _search_yahoo_symbol(company_name) or ""

    if not force_refresh:
        # Skip known-missing symbols for _NODATA_TTL_DAYS to avoid hammering sources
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

    # Try sources in priority order
    fresh: list[dict] = []
    for source_fn in _source_chain():
        if source_fn is _fetch_kite:
            fresh = source_fn(symbol, start=start_day, end=end_day, instrument_token=instrument_token)
        elif source_fn is _fetch_yahoo:
            fresh = source_fn(symbol, start=start_day, end=end_day, exchange_hint=exchange_hint)
        else:
            fresh = source_fn(symbol, start=start_day, end=end_day)
        if fresh:
            break

    if not fresh and resolved_company_symbol and resolved_company_symbol != symbol:
        symbol = resolved_company_symbol
        existing = _load_cached(symbol)
        start_day, end_day = _history_window(existing)
        for source_fn in _source_chain():
            if source_fn is _fetch_kite:
                fresh = source_fn(symbol, start=start_day, end=end_day, instrument_token=instrument_token)
            elif source_fn is _fetch_yahoo:
                fresh = source_fn(symbol, start=start_day, end=end_day, exchange_hint=exchange_hint)
            else:
                fresh = source_fn(symbol, start=start_day, end=end_day)
            if fresh:
                break

    if not fresh:
        if existing:
            cache_age = _cache_age_days(existing)
            _mark_backfill_attempted(symbol)
            if cache_age is not None and cache_age <= _MAX_STALE_FALLBACK_DAYS:
                log.info(
                    "data_fetcher: live sources unavailable for %s; using %d-day-old cache ending %s",
                    symbol,
                    cache_age,
                    existing[-1].get("date", "unknown"),
                )
                return existing
            log.warning(
                "data_fetcher: live sources unavailable for %s; withholding cache ending %s "
                "(age=%s days, maximum=%d)",
                symbol,
                existing[-1].get("date", "unknown"),
                cache_age if cache_age is not None else "unknown",
                _MAX_STALE_FALLBACK_DAYS,
            )
            return []
        log.warning("data_fetcher: no data found for %s from any source — caching no-data marker for %d days", symbol, _NODATA_TTL_DAYS)
        _write_nodata_marker(symbol, "all sources returned empty")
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
