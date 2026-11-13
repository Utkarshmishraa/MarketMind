"""
Candle Sync Service.

Maintains daily OHLCV snapshots for each held symbol in
  data/zerodha/candles_{SYMBOL}_day.json

Sync strategy (idempotent, append-only; the file is data_fetcher's, read and written through it):
  1. Load existing JSON file — determine the last stored date (a bar saved before its day settled is dropped).
  2. Nothing to do while the file holds the newest FINAL day bar (``data_fetcher.final_day``, the market schedule's
     bar finality): a weekend, a holiday or the session itself never asks Kite.
  3. Ask Kite REST API (primary) or MCP server (fallback) for daily candles; Kite's forming bar of today is never
     written (only bars up to ``final_day``).
  4. Deduplicate by date, sort ascending, write back to JSON.
  5. If the file does not exist yet, fetch the maximum lookback
     (INITIAL_LOOKBACK_DAYS calendar days).

Fetch order:
  1. Kite REST API directly (requires ZERODHA_API_KEY + ZERODHA_ACCESS_TOKEN)
  2. Remote SSE MCP  (https://mcp.kite.trade/sse)

If all sources are unavailable the sync is skipped silently so the app keeps
running with stale-but-valid data.

Callers: the holdings routes (POST /zerodha/candles/sync, the per-symbol sync) and news_controller; there is no
scheduler of its own.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from shared.data_dirs import BROKER_DATA_DIR   # T-2508: the data keeps its folder (core/server/data)
from typing import Any
from src.core.numbers import finite_or

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

_CANDLE_DIR = BROKER_DATA_DIR / "zerodha"
_HOLDINGS_SNAPSHOT = _CANDLE_DIR / "holdings_snapshot.json"

# How many days to fetch on first initialisation (approximately 5 calendar years,
# for meaningful backtesting) — shared with data_fetcher.py via the same env var.
INITIAL_LOOKBACK_DAYS: int = int(os.environ.get("CANDLE_LOOKBACK_DAYS", "1825"))

# Kite MCP server name registered in mcp config

_REPORT_CACHE_TTL_S = int(os.environ.get("CANDLE_REPORT_CACHE_TTL_S", "20"))
_report_cache_lock = threading.Lock()
_report_cache: dict[str, Any] = {"at": 0.0, "sampleLimit": None, "payload": None}

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _last_date(candles: list[dict]) -> date | None:
    """Return the most recent date stored, or None."""
    if not candles:
        return None
    dates = sorted(c["date"] for c in candles if "date" in c)
    if not dates:
        return None
    return date.fromisoformat(dates[-1])


def _first_date(candles: list[dict]) -> date | None:
    """Return the earliest date stored, or None."""
    if not candles:
        return None
    dates = sorted(c["date"] for c in candles if "date" in c)
    if not dates:
        return None
    return date.fromisoformat(dates[0])


def _fetch_via_kite_api(
    instrument_token: int,
    from_date: str,
    to_date: str,
) -> list[dict]:
    """
    Fetch daily candles from the shared Insight market-data service.
    Returns normalised list of {"date", "open", "high", "low", "close", "volume"}.
    """
    try:
        from datetime import datetime
        from src.services import insight_data_client
    except ImportError:
        return []

    # Kite requires YYYY-MM-DD HH:MM:SS format — add time suffix if only date provided
    def _add_time(d: str, suffix: str) -> str:
        return d if len(d) > 10 else f"{d} {suffix}"

    try:
        raw = insight_data_client.historical(
            instrument_token, "day",
            datetime.fromisoformat(_add_time(from_date, "00:00:00")),
            datetime.fromisoformat(_add_time(to_date, "23:59:59")), oi=False)
        candles: list[dict] = []
        for item in raw:
            # [timestamp, open, high, low, close, volume, oi]
            if isinstance(item, list) and len(item) >= 6:
                ts = str(item[0])[:10]
                candles.append({
                    "date": ts,
                    "open": float(item[1]),
                    "high": float(item[2]),
                    "low": float(item[3]),
                    "close": float(item[4]),
                    "volume": int(item[5]),
                })
        return [c for c in candles if c["date"] >= "2000-01-01"]
    except Exception as exc:
        _log.debug("Insight historical API error for token %d: %s", instrument_token, exc)
        return []


def _fetch_via_mcp(
    symbol: str,
    instrument_token: int,
    from_date: str,
    to_date: str,
) -> list[dict]:
    """
    Call the Kite MCP server to fetch historical daily candles.
    Tries the remote SSE MCP server (read-only tools only).
    Falls back to empty list on any error.
    """
    mcp_args = {
        "instrument_token": instrument_token,
        "from_date": from_date,
        "to_date": to_date,
        "interval": "day",
        "continuous": False,
        "oi": False,
    }

    # --- Try SSE MCP first (https://mcp.kite.trade/sse) ----------------------
    try:
        from src.services import mcp_sse_client
        from src.services import broker_config_service
        mcp_server = broker_config_service.get_active_mcp_server("zerodha")
        if mcp_sse_client.is_sse_url(mcp_server):
            data = mcp_sse_client.call_tool(mcp_server, "get_historical_data", mcp_args)
            # T-3561: a text answer (Kite MCP's 'please log in'), an error or a malformed body gives no candles
            candles = _normalize_candle_response(data) if isinstance(data, (list, dict)) else []
            if candles:
                # T-1554: evidence for retiring the MCP fallback (kept while its use is unproven): one line per use
                _log.warning("kite_mcp_fallback_used read=day_candles")
                return candles
            if data is not None:
                _log.warning("kite_mcp_fallback_refused read=day_candles reason=not a candle list")
    except Exception as exc:  # noqa: BLE001 - the fallback gives nothing; the stored candles stay as they are
        _log.warning("kite_mcp_fallback_failed read=day_candles error=%s", type(exc).__name__)

    return []


def _adds_only(existing: list[dict], fresh: list[dict]) -> list[dict]:
    """T-3561: the MCP fallback can only ADD day bars: a date already stored is never replaced from it, and a bar with
    a missing or impossible price (0, high below low) is dropped."""
    stored = {str(c.get("date", ""))[:10] for c in existing}
    return [c for c in fresh if c["date"] not in stored and min(c["open"], c["high"], c["low"], c["close"]) > 0
            and c["high"] >= max(c["open"], c["close"], c["low"]) and c["low"] <= min(c["open"], c["close"])]


def _normalize_candle_response(data: Any) -> list[dict]:
    """Normalise any MCP/API candle response into the standard dict format."""
    raw = data if isinstance(data, list) else data.get("data", data.get("candles", []))
    if isinstance(raw, dict):   # Kite's historical body: {"data": {"candles": [...]}}
        raw = raw.get("candles", [])
    if not isinstance(raw, list):
        return []
    candles: list[dict] = []
    for item in raw:
        if isinstance(item, list) and len(item) >= 6:
            ts = item[0]
            d = ts[:10] if isinstance(ts, str) else str(ts)[:10]
            candles.append({
                "date": d,
                "open": float(item[1]),
                "high": float(item[2]),
                "low": float(item[3]),
                "close": float(item[4]),
                "volume": int(item[5]),
            })
        elif isinstance(item, dict):
            ts = item.get("date") or item.get("timestamp") or item.get("time", "")
            d = str(ts)[:10]
            candles.append({
                "date": d,
                "open": finite_or(item.get("open"), 0),
                "high": finite_or(item.get("high"), 0),
                "low": finite_or(item.get("low"), 0),
                "close": finite_or(item.get("close"), 0),
                "volume": int(item.get("volume", 0)),
            })
    return [c for c in candles if c["date"] >= "2000-01-01"]


def _instrument_token_for(symbol: str, exchange_hint: str = "") -> int | None:
    """
    Resolve an instrument token for *symbol*.

    Tries (in order):
      1. Utkarsh's primary holdings snapshot (cheap, no disk scan) — only
         covers symbols in his live-synced Kite portfolio.
      2. Today's Kite NSE/BSE list (broker_positions.symbol_index: one fetch per
         exchange and IST day, T-963) — covers every listed equity, regardless of
         which portfolio/account the symbol belongs to (CSV/XLSX imports too).
      3. Only when today's list cannot be read: the local offline copy, which is
         dated (offline_data_store.instrument_cache_label) and logged as such.
    """
    if _HOLDINGS_SNAPSHOT.exists():
        try:
            data = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
            holdings = data if isinstance(data, list) else data.get("holdings", [])
            for h in holdings:
                if h.get("symbol", "").upper() == symbol.upper():
                    token = h.get("instrumentToken") or h.get("instrument_token")
                    if token:
                        return token
        except Exception:
            pass

    from src.services import broker_positions
    from src.services.offline_data_store import get_instrument_token, instrument_cache_label
    exchanges = [exchange_hint.upper()] if exchange_hint else []
    exchanges += [e for e in ("NSE", "BSE") if e not in exchanges]
    unreadable: list[str] = []
    for exch in exchanges:
        try:
            token = broker_positions.symbol_index(exch, "EQ").get(symbol.upper())
        except broker_positions.InstrumentsUnavailable:
            unreadable.append(exch)
            continue
        if token:
            return token
    for exch in unreadable:
        token = get_instrument_token(symbol, exch)
        if token:
            _log.info("candle_sync: %s token from the %s (today's list unreadable)", symbol,
                      instrument_cache_label(exch)["label"])
            return token
    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def sync_symbol(symbol: str, instrument_token: int | None = None, exchange_hint: str = "") -> dict[str, Any]:
    """
    Sync daily candles for one symbol.

    Fetch priority:
      1. Kite REST API directly (fastest, no MCP process needed)
      2. Kite MCP SSE server (https://mcp.kite.trade/sse)

    Returns a result dict:
      {"symbol": str, "added": int, "total": int, "status": "ok"|"skipped"|"error",
       "source": "kite_api"|"mcp"|"skipped"}
    """
    symbol = symbol.upper()

    token = instrument_token or _instrument_token_for(symbol, exchange_hint=exchange_hint)
    if token is None:
        return {"symbol": symbol, "added": 0, "total": 0, "status": "skipped",
                "source": "none", "reason": "no_instrument_token"}

    from src.services import data_fetcher

    existing = data_fetcher._load_cached(symbol)
    last = _last_date(existing)
    first = _first_date(existing)

    today = data_fetcher._today()
    if last and last >= data_fetcher.final_day():
        return {"symbol": symbol, "added": 0, "total": len(existing), "status": "skipped",
                "source": "none", "reason": "already_up_to_date"}

    lookback_floor = today - timedelta(days=INITIAL_LOOKBACK_DAYS)
    if last and first and first <= lookback_floor + timedelta(days=10):
        # Cache already reaches the desired lookback floor — only fetch forward.
        from_date = (last + timedelta(days=1)).isoformat()
    else:
        # No cache, or cache starts later than the lookback floor (e.g. it was
        # bootstrapped before INITIAL_LOOKBACK_DAYS was increased) — backfill
        # the full window. Existing rows are preserved by the merge below.
        from_date = lookback_floor.isoformat()

    to_date = today.isoformat()

    # --- Try Kite REST API first (most reliable, no subprocess) ---------------
    new_candles = _fetch_via_kite_api(token, from_date, to_date)
    source = "kite_api"

    # --- Fall back to MCP (SSE or CLI) ----------------------------------------
    if not new_candles:
        new_candles = _adds_only(existing, _fetch_via_mcp(symbol, token, from_date, to_date))
        source = "mcp"

    if not new_candles:
        return {"symbol": symbol, "added": 0, "total": len(existing), "status": "skipped",
                "source": "none", "reason": "all_sources_returned_empty"}

    final = data_fetcher.final_bars_only(data_fetcher._merge(existing, new_candles))
    data_fetcher._save_candles(symbol, final)
    added = len(final) - len(existing)

    return {"symbol": symbol, "added": added, "total": len(final), "status": "ok",
            "source": source}


def sync_all_holdings() -> list[dict[str, Any]]:
    """
    Sync candles for every symbol currently in the holdings snapshot.
    Returns a list of per-symbol result dicts.
    """
    if not _HOLDINGS_SNAPSHOT.exists():
        return []

    try:
        data = json.loads(_HOLDINGS_SNAPSHOT.read_text(encoding="utf-8"))
        holdings = data if isinstance(data, list) else data.get("holdings", [])
    except Exception:
        return []

    results = []
    for h in holdings:
        sym = h.get("symbol", "").upper()
        token = h.get("instrumentToken") or h.get("instrument_token")
        if sym:
            results.append(sync_symbol(sym, instrument_token=token))

    return results


_DATE_PATTERN = re.compile(r'"date"\s*:\s*"(\d{4}-\d{2}-\d{2})')


def _summarize_candle_file(path: Path) -> dict[str, Any]:
    """Return bars/first/last date without JSON decoding the full candle array."""
    try:
        raw = path.read_bytes()
    except Exception:
        return {"bars": 0, "firstDate": None, "lastDate": None, "sessionsBehind": None}

    bars = raw.count(b'"date"')
    if bars <= 0:
        return {"bars": 0, "firstDate": None, "lastDate": None, "sessionsBehind": None}

    head = raw[: min(len(raw), 32768)].decode("utf-8", errors="ignore")
    tail = raw[max(0, len(raw) - 32768):].decode("utf-8", errors="ignore")

    first_match = _DATE_PATTERN.search(head)
    first_date = first_match.group(1) if first_match else None

    tail_matches = list(_DATE_PATTERN.finditer(tail))
    last_date = tail_matches[-1].group(1) if tail_matches else first_date

    stale_days = None
    if last_date:
        from src.services import data_fetcher
        try:   # sessions behind the newest final day bar: 0 on a weekend for a file ending Friday
            stale_days = data_fetcher.sessions_behind(date.fromisoformat(last_date))
        except ValueError:
            stale_days = None

    return {
        "bars": int(bars),
        "firstDate": first_date,
        "lastDate": last_date,
        "sessionsBehind": stale_days,
    }


def storage_report(sample_limit: int = 40) -> dict[str, Any]:
    """Return a summary of what candle data is currently on disk.

    For large universes (thousands of symbols) reading every file is too slow.
    We do a fast metadata-only pass for totals and read only the most-recently
    modified ``sample_limit`` files for the per-symbol detail table.
    """
    now_ts = datetime.now(timezone.utc).timestamp()
    with _report_cache_lock:
        cached = _report_cache.get("payload")
        cached_at = float(_report_cache.get("at") or 0.0)
        cached_limit = _report_cache.get("sampleLimit")
        if cached and cached_limit == sample_limit and (now_ts - cached_at) < _REPORT_CACHE_TTL_S:
            return dict(cached)

    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    all_day_files = list(_CANDLE_DIR.glob("candles_*_day.json"))
    nodata_files = list(_CANDLE_DIR.glob("candles_*_nodata.json"))

    total_symbols = len(all_day_files)
    total_size_bytes = sum(f.stat().st_size for f in all_day_files)

    # Sort by modification time descending; read only the sample for detail.
    recent_files = sorted(all_day_files, key=lambda f: f.stat().st_mtime, reverse=True)[:sample_limit]

    symbols = []
    for f in recent_files:
        sym = f.stem.replace("candles_", "").replace("_day", "")
        summary = _summarize_candle_file(f)
        symbols.append({
            "symbol": sym,
            "bars": summary["bars"],
            "firstDate": summary["firstDate"],
            "lastDate": summary["lastDate"],
            "sessionsBehind": summary["sessionsBehind"],
        })

    payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "totalSymbols": total_symbols,
        "totalSizeBytes": total_size_bytes,
        "noDataSymbols": len(nodata_files),
        "sampleSize": len(symbols),
        "symbols": symbols,
    }
    with _report_cache_lock:
        _report_cache["at"] = now_ts
        _report_cache["sampleLimit"] = sample_limit
        _report_cache["payload"] = dict(payload)
    return payload


def integrity_report(sample_limit: int = 20) -> dict[str, Any]:
    """Run full candle integrity checks on the most-recently modified symbol files.

    More expensive than storage_report because it deserialises the full candle array
    for each file. Limited to *sample_limit* files to stay within a safe latency budget.
    Returns per-symbol quality scores and aggregated fleet metrics.
    """
    from src.services.data_fetcher import check_candle_integrity

    _CANDLE_DIR.mkdir(parents=True, exist_ok=True)
    all_day_files = list(_CANDLE_DIR.glob("candles_*_day.json"))
    recent_files = sorted(all_day_files, key=lambda f: f.stat().st_mtime, reverse=True)[:sample_limit]

    results: list[dict[str, Any]] = []
    for f in recent_files:
        sym = f.stem.replace("candles_", "").replace("_day", "")
        try:
            candles: list[dict] = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            candles = []
        report = check_candle_integrity(candles)
        report["symbol"] = sym
        results.append(report)

    results.sort(key=lambda r: r["quality"])  # lowest quality first

    quality_scores = [r["quality"] for r in results]
    avg_quality = round(sum(quality_scores) / len(quality_scores), 1) if quality_scores else 0.0
    low_quality = sum(1 for q in quality_scores if q < 70)
    stale_count = sum(1 for r in results if (r.get("sessionsBehind") or 0) > 0)

    return {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "totalSymbolsOnDisk": len(all_day_files),
        "sampleSize": len(results),
        "averageQuality": avg_quality,
        "lowQualityCount": low_quality,
        "staleCount": stale_count,
        "symbols": results,
    }
