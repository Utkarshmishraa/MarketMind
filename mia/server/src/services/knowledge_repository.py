from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from src.services.wealth_db import connect_db, db_path as _shared_db_path
from src.services.knowledge_client import index_market_snapshot


def _db_path() -> str:
    return _shared_db_path()


def _ensure_db() -> None:
    path = _db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with connect_db(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_objects (
                symbol TEXT PRIMARY KEY,
                name TEXT NOT NULL DEFAULT '',
                sector TEXT NOT NULL DEFAULT '',
                industry TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                event_count INTEGER NOT NULL DEFAULT 0,
                latest_signal TEXT NOT NULL DEFAULT '',
                latest_summary TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS market_events (
                event_key TEXT PRIMARY KEY,
                symbol TEXT NOT NULL,
                capture_date TEXT NOT NULL,
                captured_at TEXT NOT NULL,
                headline TEXT NOT NULL,
                ai_summary TEXT NOT NULL DEFAULT '',
                impact TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0,
                related_companies TEXT NOT NULL DEFAULT '[]',
                tags TEXT NOT NULL DEFAULT '[]',
                source TEXT NOT NULL DEFAULT '',
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_market_events_symbol_date ON market_events(symbol, capture_date DESC)"
        )
        # newest-N feeds (ORDER BY captured_at), the latest event per symbol (MAX(captured_at) GROUP BY symbol)
        # and the per-symbol evidence read (WHERE UPPER(symbol) = ? AND capture_date >= ...) each scanned the table.
        conn.execute("CREATE INDEX IF NOT EXISTS idx_market_events_captured ON market_events(captured_at)")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_market_events_symbol_captured ON market_events(symbol, captured_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_market_events_upper_symbol_date ON market_events(UPPER(symbol), capture_date)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_stock_objects_updated_at ON stock_objects(updated_at DESC)"
        )
        conn.commit()


def ensure_knowledge_schema() -> None:
    """Public bootstrap hook used at app startup to guarantee core knowledge tables exist."""
    try:
        _ensure_db()
    except sqlite3.OperationalError as exc:
        if "database is locked" in str(exc).lower():
            return
        raise


def _normalize_tickers(item: dict) -> list[str]:
    tickers = item.get("tickers") or []
    out = []
    for ticker in tickers:
        symbol = str(ticker or "").strip().upper()
        if symbol:
            out.append(symbol)
    if out:
        return list(dict.fromkeys(out))
    return ["UNMAPPED"]


def _join_summary_parts(item: dict) -> str:
    summary_parts = item.get("summaryParts") or []
    if summary_parts:
        return " | ".join(str(part).strip() for part in summary_parts if str(part).strip())
    return str(item.get("whyThisCall") or item.get("summary") or "").strip()


def _normalize_tags(item: dict) -> list[str]:
    tags = []
    signal = str(item.get("signal") or "WATCH").upper()
    if signal:
        tags.append(signal)
    for factor in item.get("macroFactors") or []:
        factor_text = str(factor or "").strip()
        if factor_text:
            tags.append(factor_text)
    region = str(item.get("region") or "").strip().upper()
    if region:
        tags.append(region)
    return list(dict.fromkeys(tags))[:8]


def _event_payload(item: dict, symbol: str, capture_date: str, captured_at: str) -> dict:
    related = [ticker for ticker in _normalize_tickers(item) if ticker != symbol]
    return {
        "company": symbol,
        "date": capture_date,
        "headline": str(item.get("title") or "").strip(),
        "aiSummary": _join_summary_parts(item),
        "impact": str(item.get("signal") or "WATCH").upper(),
        "confidence": float(item.get("confidence") or 0),
        "relatedCompanies": related,
        "tags": _normalize_tags(item),
        "source": str(item.get("source") or ", ".join((item.get("verification") or {}).get("sources", [])[:3]) or "").strip(),
        "capturedAt": captured_at,
    }


def project_market_knowledge_from_snapshot(snapshot: dict, index_knowledge: bool = True) -> dict:
    """Project a news snapshot into market_events / stock_objects. ``index_knowledge`` also publishes the items to
    AIAD's knowledge store (the rollback server writer's stories); AIAD's own stories (T-1259, news_events) are indexed
    by AIAD already, so that path passes False."""
    _ensure_db()
    items = snapshot.get("items") or []
    if not items:
        return {"eventsUpserted": 0, "stocksTouched": 0, "snapshotSize": 0}

    now_iso = datetime.now(timezone.utc).isoformat()
    events_upserted = 0
    stocks_touched: set[str] = set()

    with connect_db(_db_path()) as conn:
        for item in items:
            item_id = str(item.get("id") or "").strip()
            if not item_id:
                continue
            captured_at = str(item.get("publishedAt") or snapshot.get("fetched_at") or now_iso)
            capture_date = captured_at[:10] if len(captured_at) >= 10 else now_iso[:10]
            tickers = _normalize_tickers(item)
            primary_symbol = tickers[0]
            payload = _event_payload(item, primary_symbol, capture_date, captured_at)
            event_key = f"{item_id}:{capture_date}"

            conn.execute(
                """
                INSERT INTO market_events
                (event_key, symbol, capture_date, captured_at, headline, ai_summary, impact, confidence, related_companies, tags, source, payload_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(event_key) DO UPDATE SET
                    symbol = excluded.symbol,
                    capture_date = excluded.capture_date,
                    captured_at = excluded.captured_at,
                    headline = excluded.headline,
                    ai_summary = excluded.ai_summary,
                    impact = excluded.impact,
                    confidence = excluded.confidence,
                    related_companies = excluded.related_companies,
                    tags = excluded.tags,
                    source = excluded.source,
                    payload_json = excluded.payload_json
                """,
                (
                    event_key,
                    primary_symbol,
                    capture_date,
                    captured_at,
                    payload["headline"],
                    payload["aiSummary"],
                    payload["impact"],
                    payload["confidence"],
                    json.dumps(payload["relatedCompanies"], ensure_ascii=True),
                    json.dumps(payload["tags"], ensure_ascii=True),
                    payload["source"],
                    json.dumps(payload, ensure_ascii=True),
                ),
            )
            events_upserted += 1

            summary = payload["aiSummary"] or payload["headline"]
            signal = payload["impact"]
            for symbol in tickers:
                stocks_touched.add(symbol)
                existing = conn.execute(
                    "SELECT first_seen_at, event_count FROM stock_objects WHERE symbol = ?",
                    (symbol,),
                ).fetchone()
                first_seen_at = existing[0] if existing else captured_at
                event_count_row = conn.execute(
                    "SELECT COUNT(1) FROM market_events WHERE symbol = ?",
                    (symbol,),
                ).fetchone()
                event_count = int(event_count_row[0]) if event_count_row else 1
                conn.execute(
                    """
                    INSERT INTO stock_objects
                    (symbol, name, sector, industry, active, first_seen_at, last_seen_at, event_count, latest_signal, latest_summary, updated_at)
                    VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(symbol) DO UPDATE SET
                        name = excluded.name,
                        sector = excluded.sector,
                        industry = excluded.industry,
                        active = 1,
                        last_seen_at = excluded.last_seen_at,
                        event_count = excluded.event_count,
                        latest_signal = excluded.latest_signal,
                        latest_summary = excluded.latest_summary,
                        updated_at = excluded.updated_at
                    """,
                    (
                        symbol,
                        symbol,
                        "",
                        "",
                        first_seen_at,
                        captured_at,
                        event_count,
                        signal,
                        summary,
                        now_iso,
                    ),
                )

        conn.commit()

    if index_knowledge:
        index_market_snapshot(snapshot)

    return {
        "eventsUpserted": events_upserted,
        "stocksTouched": len(stocks_touched),
        "snapshotSize": len(items),
    }
