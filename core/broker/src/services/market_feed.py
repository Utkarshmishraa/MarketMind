"""The server's stored headlines, read-only (T-1257, lead decision 1 Nov 2026).

The AI app (ai/src/aiad/news) is the one news writer. The server's old collector (RSS fetch, clustering, tagging, the
news clock, the MarketIngested publisher) and the writer switch MARKETMIND_NEWS_WRITER are deleted: the owner verified
the copy of this store into the AI app on 1 Nov (153,815 rows, 0 mismatches). What stays is this reader of the
``news_history`` table of news.db (the file is kept as evidence and never written here), used by:
  * news_reader._stored: the last stored headlines when the AI app gives no page, labelled STALE with their age;
  * news_reader.get_news_item: a story by its old raw-* id;
  * the legacy domain views and /sources (empty source list: nothing fetches here).
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime, timezone

from src.core.numbers import finite_or
from src.services.wealth_db import connect_db as _shared_connect_db
from src.services.wealth_db import db_path as _shared_db_path

_state = {
    "items": [],
    "items_by_id": {},
    "source_stats": [],      # nothing is fetched here: no source answers, no fetch errors
    "fetch_errors": [],
    "fetched_at": None,      # when the stored headlines were read into memory
    "last_raw_count": 0,
    "dedupe_mode": "stored",
    "refresh_count": 0,
    "persisted_rows": 0,
    "last_refresh_ms": 0,
}


def _db_path() -> str:
    return _shared_db_path()


def _connect_db(timeout: float = 30) -> sqlite3.Connection:
    """CLAUDE.md rule: SQLite only through the shared connect_db() (WAL + busy_timeout)."""
    return _shared_connect_db(_db_path(), timeout=timeout)


def _published_ts(item: dict) -> float | None:
    pub = str(item.get("publishedAt") or "").strip()
    if not pub:
        return None
    try:
        dt = datetime.fromisoformat(pub.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _newest_first_key(item: dict) -> tuple:
    """Sort key (use with reverse=True): publishedAt newest first, undated items last; rankScore only breaks ties."""
    ts = _published_ts(item)
    return (ts is not None, ts if ts is not None else 0.0, finite_or(item.get("rankScore"), 0))


def _db_size_bytes() -> int:
    path = _db_path()
    return int(os.path.getsize(path)) if os.path.exists(path) else 0


def _db_total_records() -> int:
    try:
        with _connect_db(timeout=3) as conn:
            row = conn.execute("SELECT COUNT(1) FROM news_history").fetchone()
        return int(row[0]) if row else 0
    except Exception:   # no store (a fresh machine) or no table: nothing stored
        return 0


def stored_as_of() -> str | None:
    """When the newest stored headline was captured (the age of the read-only fallback). None = no store."""
    try:
        conn = _connect_db(timeout=3)
        try:
            row = conn.execute("SELECT MAX(captured_at) FROM news_history").fetchone()
        finally:
            conn.close()
        return str(row[0]) if row and row[0] else None
    except Exception:
        return None


def _db_scanner_stats() -> dict:
    """Return counts from the ticker scanner tables (ticker_universe / ticker_alerts)."""
    try:
        conn = _connect_db(timeout=3)   # short: scanner stats are non-critical
        try:
            universe = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active=1").fetchone()
            alerts = conn.execute("SELECT COUNT(1) FROM ticker_alerts").fetchone()
            last_scan = conn.execute("SELECT MAX(last_analyzed_at) FROM ticker_universe").fetchone()
        finally:
            conn.close()
        return {"universeSymbols": int(universe[0]) if universe else 0,
                "totalAlerts": int(alerts[0]) if alerts else 0,
                "lastScanAt": last_scan[0] if last_scan else None}
    except Exception:
        return {"universeSymbols": 0, "totalAlerts": 0, "lastScanAt": None}


def _hydrate_state_from_db(limit: int = 500) -> bool:
    """Read the newest stored headlines into memory: the last 72 h of captures, else the newest 100 of any age."""
    try:
        conn = _connect_db(timeout=3)
        try:
            rows = conn.execute(
                "SELECT payload_json FROM news_history "
                "WHERE captured_at >= strftime('%Y-%m-%dT%H:%M:%fZ', datetime('now', '-72 hours')) "
                "ORDER BY captured_at DESC, id DESC LIMIT ?", (limit,)).fetchall()
            if not rows:
                rows = conn.execute("SELECT payload_json FROM news_history ORDER BY captured_at DESC, id DESC LIMIT ?",
                                    (min(limit, 100),)).fetchall()
        finally:
            conn.close()
    except Exception:
        return False
    items, seen = [], set()
    for row in rows:
        try:
            item = json.loads(row[0])
        except (TypeError, ValueError):
            continue
        item_id = str(item.get("id", "")).strip()
        if item_id and item_id not in seen:
            seen.add(item_id)
            items.append(item)
    if not items:
        return False
    items.sort(key=_newest_first_key, reverse=True)
    _state["items"] = items
    _state["items_by_id"] = {item.get("id"): item for item in items if item.get("id")}
    _state["persisted_rows"] = _db_total_records()
    _state["fetched_at"] = time.time()
    return True


def _build_market_mood(items: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for item in items:
        for factor in item.get("macroFactors", []):
            counts[factor] = counts.get(factor, 0) + 1
    top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:6]
    risk_on = sum(v for k, v in top if "relaxation" in k)
    risk_off = sum(v for k, v in top if k in {"risk-aversion", "market-swing", "fed-path"})
    bias = "risk-on" if risk_on > risk_off else "risk-off" if risk_off > risk_on else "balanced"
    return {"bias": bias, "topFactors": [{"factor": k, "count": v} for k, v in top]}


def refresh_cache(force: bool = False) -> dict:
    """The stored headlines in memory (read once; the store no longer changes). ``force`` is accepted for the old
    callers and changes nothing: nothing is fetched here."""
    if not _state["items"]:
        _hydrate_state_from_db()
    return _state


def list_news(region: str, large_only: bool, include_us_macro: bool, min_sources: int, offset: int, limit: int,
              force: bool = False, window_hours: int = 72) -> dict:
    """A page of the stored headlines in the legacy /news shape (the news reader labels it STALE with its age)."""
    state = refresh_cache(False)
    region = (region or "IN").upper()
    cutoff_ts = time.time() - max(24, min(720, window_hours)) * 3600   # older context never reads as a current update

    def _in_window(item: dict) -> bool:
        ts = _published_ts(item)
        return True if ts is None else ts >= cutoff_ts   # an undated story is kept rather than hidden

    candidates = [item for item in state["items"]
                  if item.get("verification", {}).get("sourceCount", 0) >= min_sources and _in_window(item)]
    if region == "IN":
        candidates = [item for item in candidates if item.get("region") == "IN" or (
            include_us_macro and item.get("region") == "US" and item.get("marketCapBucket") == "MACRO")]
    elif region == "US":
        candidates = [item for item in candidates if item.get("region") == "US"]
    if large_only:
        candidates = [item for item in candidates if item.get("marketCapBucket") == "LARGE"]
    if not candidates and min_sources > 1:   # a strict source threshold never blanks the board
        candidates = [item for item in state["items"]
                      if item.get("verification", {}).get("sourceCount", 0) >= 1 and _in_window(item)]

    from src.services.news_context import india_channels
    candidates = [{**item, 'signal': 'INFORMATION', 'confidence': None,
                   'indiaImpact': india_channels(item.get('title', ''), item.get('description', '')),
                   'verification': {**item.get('verification', {}), 'verified': False},
                   'whyThisCall': 'Reported information; no trade recommendation.'} for item in candidates]
    paged = candidates[offset: offset + limit]
    has_more = (offset + limit) < len(candidates)
    return {
        "items": paged,
        "total": len(candidates),
        "page": {"offset": offset, "limit": limit, "returned": len(paged), "hasMore": has_more,
                 "nextOffset": offset + limit if has_more else None},
        "marketMood": _build_market_mood(candidates),
        "ingestion": {"sourceCount": 0, "activeSources": 0, "sourcesCompleted": 0, "refreshElapsedSeconds": 0,
                      "totalRawFetched": 0, "dedupeMode": state["dedupe_mode"], "errors": [], "refreshing": False},
        "fetchedAt": datetime.fromtimestamp(state["fetched_at"], tz=timezone.utc).isoformat() if state["fetched_at"] else None,
    }


def get_news_item(item_id: str, force: bool = False) -> dict | None:
    """One stored story with its deterministic explanation blocks, or None."""
    item = refresh_cache(False)["items_by_id"].get(item_id)
    if not item:
        return None
    details = dict(item)
    details["aiAnalysis"] = {
        "model": None,  # deterministic text built from the item; AI lives in the AI app
        "runId": f"run-{item_id}-{int(time.time())}",
        "thesis": item.get("whyThisCall"),
        "confidenceRationale": "Source coverage is not a calibrated confidence or trading probability.",
        "keyTakeaways": item.get("aiPreview", {}).get("keyTakeaways", []),
        "riskFlags": ["Market conditions can change quickly. Re-check before taking action."],
        "explain": {"inSimpleWords": item.get("whyThisCall"), "whyThisSuggestion": item.get("whyThisCall")},
    }
    details["fullSpec"] = {
        "objective": "A stored headline from the server's old news store (read-only).",
        "pipeline": ["stored", "serve"],
        "sourceConsensus": item.get("verification", {}),
    }
    details['signal'] = 'INFORMATION'
    details['confidence'] = None
    details["recommendation"] = {"priority": "INFORMATION", "reason": "News does not generate trade recommendations.",
                                 "confidence": 0, "risk": "Effects require confirmation", "financial_impact": "Not quantified",
                                 "suggested_action": "Read original sources and verify market context",
                                 "deadline": "Not applicable"}
    return details


def get_metrics() -> dict:
    """The legacy metrics view of the stored headlines: no news writer runs on this server (the AI app writes news)."""
    state = refresh_cache(False)
    items = state["items"]
    avg_sources = (sum(i.get("verification", {}).get("sourceCount", 0) for i in items) / len(items)) if items else 0.0
    fetched = datetime.fromtimestamp(state["fetched_at"], tz=timezone.utc).isoformat() if state["fetched_at"] else None
    db_records = _db_total_records()
    return {
        "scheduler": {"enabled": False, "running": False, "intervalMinutes": 0, "nextRunInSeconds": None,
                      "lastRunAt": None, "lastDurationMs": 0, "lastStatus": "no news writer on this server",
                      "lastError": None, "runs": 0, "publishedEvents": 0},
        "quality": {"refreshCount": 0, "dedupeFallbackCount": 0, "lastRefreshDurationMs": 0, "avgRefreshDurationMs": 0,
                    "avgVerificationSources": round(avg_sources, 2), "duplicateCompressionRatio": 0.0,
                    "lastRefreshAt": fetched},
        "cache": {"fetchedAt": fetched, "dedupeMode": state["dedupe_mode"], "sourceCount": 0, "totalItems": len(items),
                  "historicalItems": db_records},
        "db": {"path": _db_path(), "sizeBytes": _db_size_bytes(), "records": db_records,
               "storageMaxGb": int(os.environ.get("STORAGE_MAX_GB", "200")),
               "retentionDays": int(os.environ.get("NEWS_RETENTION_DAYS", "90"))},
        "scanner": _db_scanner_stats(),
        "ai": {"provider": "local AI", "note": "Models, GPU and knowledge store are managed by the AI service"},
        "service": {"name": "server", "port": int(os.environ.get("AI_PORT", "8000"))},
    }
