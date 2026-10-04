from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from src.services.wealth_db import connect_db, db_path as _shared_db_path

_DB_LOCK = threading.Lock()
_BOOTSTRAPPED = False
_FTS_ENABLED = False
_BOOTSTRAP_RETRY_AFTER = 0.0

_DB_TIMEOUT_SECONDS = float(os.environ.get("RAG_DB_TIMEOUT_SECONDS", "3"))
_DB_BUSY_TIMEOUT_MS = int(os.environ.get("RAG_DB_BUSY_TIMEOUT_MS", "3000"))
_BOOTSTRAP_RETRY_BACKOFF_S = float(os.environ.get("RAG_BOOTSTRAP_RETRY_BACKOFF_S", "5"))
_DB_READ_TIMEOUT_SECONDS = float(os.environ.get("RAG_DB_READ_TIMEOUT_SECONDS", "3"))

_VECTOR_DIM = 64
_CHUNK_SIZE = max(250, int(os.environ.get("RAG_CHUNK_SIZE", "800")))
_CHUNK_OVERLAP = max(0, min(_CHUNK_SIZE // 2, int(os.environ.get("RAG_CHUNK_OVERLAP", "120"))))
_CACHE_TTL_SECONDS = max(60, int(os.environ.get("RAG_QUERY_CACHE_TTL_SECONDS", "900")))
_FRESHNESS_HALF_LIFE_DAYS = max(1, int(os.environ.get("RAG_FRESHNESS_HALF_LIFE_DAYS", "30")))


def ensure_rag_schema(timeout: float | None = None) -> bool:
    """Public bootstrap hook used at app startup to guarantee RAG tables exist."""
    return _ensure_db(timeout=timeout)


def _db_path() -> str:
    return _shared_db_path()


def _connect_db(timeout: float | None = None) -> sqlite3.Connection:
    effective_timeout = _DB_TIMEOUT_SECONDS if timeout is None else timeout
    conn = connect_db(_db_path(), timeout=effective_timeout)
    try:
        busy_ms = int(max(50, min(_DB_BUSY_TIMEOUT_MS, effective_timeout * 1000)))
        conn.execute(f"PRAGMA busy_timeout={busy_ms}")
    except sqlite3.OperationalError:
        pass
    return conn


def _is_locked_error(exc: Exception) -> bool:
    return "database is locked" in str(exc).lower()


def _is_missing_table_error(exc: Exception) -> bool:
    return "no such table" in str(exc).lower()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", _normalize_text(text)) if len(token) > 1]


def _document_key(source_type: str, source_key: str) -> str:
    return f"{source_type}:{source_key}"


def _content_hash(*parts: str) -> str:
    payload = "\u241f".join(_normalize_text(part) for part in parts)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _chunk_text(text: str) -> list[str]:
    clean = _normalize_text(text)
    if not clean:
        return []
    if len(clean) <= _CHUNK_SIZE:
        return [clean]

    chunks: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + _CHUNK_SIZE)
        chunk = clean[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(clean):
            break
        start = max(0, end - _CHUNK_OVERLAP)
    return chunks


def _vectorize(text: str) -> list[float]:
    vec = [0.0] * _VECTOR_DIM
    tokens = _tokenize(text)
    if not tokens:
        return vec
    for token in tokens:
        slot = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % _VECTOR_DIM
        vec[slot] += 1.0
    norm = math.sqrt(sum(value * value for value in vec))
    if not norm:
        return vec
    return [round(value / norm, 8) for value in vec]


def _cosine_similarity(left: Iterable[float], right: Iterable[float]) -> float:
    l = list(left)
    r = list(right)
    if len(l) != len(r) or not l:
        return 0.0
    numerator = sum(a * b for a, b in zip(l, r))
    left_norm = math.sqrt(sum(a * a for a in l))
    right_norm = math.sqrt(sum(b * b for b in r))
    if not left_norm or not right_norm:
        return 0.0
    return max(0.0, min(1.0, numerator / (left_norm * right_norm)))


def _freshness_score(published_at: str | None, as_of: datetime | None = None) -> float:
    if not published_at:
        return 0.0
    try:
        published = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if published.tzinfo is None:
        published = published.replace(tzinfo=timezone.utc)
    age_days = max(0.0, ((as_of or datetime.now(timezone.utc)) - published).total_seconds() / 86400.0)
    decay = math.exp(-age_days / _FRESHNESS_HALF_LIFE_DAYS)
    return round(max(0.0, min(1.0, decay)), 4)


def _cache_key(query: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None = None) -> str:
    payload = {
        "retrieval_version": "revision-aware-v3",
        "as_of": as_of,
        "query": _normalize_text(query),
        "symbol": _normalize_text(symbol or ""),
        "source_type": _normalize_text(source_type or ""),
        "limit": int(limit),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _ensure_db(timeout: float | None = None) -> bool:
    global _FTS_ENABLED
    path = _db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with _connect_db(timeout=_DB_TIMEOUT_SECONDS if timeout is None else timeout) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_documents (
                    document_id TEXT PRIMARY KEY,
                    source_type TEXT NOT NULL,
                    source_key TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    body TEXT NOT NULL,
                    url TEXT NOT NULL DEFAULT '',
                    symbol TEXT NOT NULL DEFAULT '',
                    source_name TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL DEFAULT '',
                    content_hash TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    chunk_count INTEGER NOT NULL DEFAULT 0,
                    indexed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL DEFAULT ''
                )
                """
            )
            conn.execute("""CREATE TABLE IF NOT EXISTS rag_revisions (
                document_id TEXT NOT NULL, content_hash TEXT NOT NULL, title TEXT NOT NULL,
                body TEXT NOT NULL, symbol TEXT NOT NULL, source_type TEXT NOT NULL,
                source_name TEXT NOT NULL, url TEXT NOT NULL, published_at TEXT NOT NULL,
                metadata_json TEXT NOT NULL, available_at TEXT NOT NULL,
                PRIMARY KEY(document_id, content_hash, available_at))""")
            conn.execute("CREATE INDEX IF NOT EXISTS rag_revision_time ON rag_revisions(document_id, available_at)")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS rag_revision_no_update BEFORE UPDATE ON rag_revisions
                BEGIN SELECT RAISE(ABORT, 'Knowledge revisions are immutable'); END""")
            conn.execute("""CREATE TRIGGER IF NOT EXISTS rag_revision_no_delete BEFORE DELETE ON rag_revisions
                BEGIN SELECT RAISE(ABORT, 'Knowledge revisions are immutable'); END""")
            # Migration captures only the revision that exists now; deleted older content cannot be invented.
            conn.execute("""INSERT OR IGNORE INTO rag_revisions
                SELECT document_id,content_hash,title,body,symbol,source_type,source_name,url,published_at,metadata_json,updated_at
                FROM rag_documents""")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_chunks (
                    chunk_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    document_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    chunk_text TEXT NOT NULL,
                    chunk_hash TEXT NOT NULL,
                    symbol TEXT NOT NULL DEFAULT '',
                    source_type TEXT NOT NULL,
                    source_name TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    published_at TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    embedding_json TEXT NOT NULL,
                    token_count INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    UNIQUE(document_id, chunk_index)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS rag_query_cache (
                    cache_key TEXT PRIMARY KEY,
                    query_text TEXT NOT NULL,
                    filters_json TEXT NOT NULL,
                    result_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL
                )
                """
            )
            try:
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE IF NOT EXISTS rag_chunks_fts USING fts5(
                        chunk_text,
                        title,
                        symbol,
                        source_type,
                        source_name,
                        url,
                        published_at
                    )
                    """
                )
                _FTS_ENABLED = True
            except sqlite3.OperationalError:
                _FTS_ENABLED = False
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_symbol ON rag_documents(symbol)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_type ON rag_documents(source_type)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_updated_at ON rag_documents(updated_at DESC)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_chunks_document ON rag_chunks(document_id)")
            # Migration: add last_seen_at column to existing databases that predate this column.
            # Must run BEFORE the index on last_seen_at is created.
            try:
                conn.execute("ALTER TABLE rag_documents ADD COLUMN last_seen_at TEXT NOT NULL DEFAULT ''")
            except sqlite3.OperationalError:
                pass  # column already exists
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_last_seen_at ON rag_documents(last_seen_at DESC)")
            conn.commit()
        return True
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc):
            return False
        raise


def _bootstrap_from_existing_data() -> bool:
    global _BOOTSTRAPPED, _BOOTSTRAP_RETRY_AFTER
    if _BOOTSTRAPPED:
        return True
    now_ts = datetime.now(timezone.utc).timestamp()
    if now_ts < _BOOTSTRAP_RETRY_AFTER:
        return False
    if not _ensure_db():
        _BOOTSTRAP_RETRY_AFTER = now_ts + _BOOTSTRAP_RETRY_BACKOFF_S
        return False
    if _BOOTSTRAPPED:
        return True
    rows: list[tuple] = []
    with _DB_LOCK:
        if _BOOTSTRAPPED:
            return True
        try:
            with _connect_db() as conn:
                doc_row = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()
                if doc_row and int(doc_row[0]) > 0:
                    _BOOTSTRAPPED = True
                    return True
                rows = conn.execute(
                    """
                    SELECT event_key, symbol, capture_date, captured_at, headline, ai_summary, impact,
                           confidence, related_companies, tags, source, payload_json
                    FROM market_events
                    ORDER BY captured_at DESC
                    LIMIT 500
                    """
                ).fetchall()
        except sqlite3.OperationalError as exc:
            if _is_locked_error(exc):
                _BOOTSTRAP_RETRY_AFTER = datetime.now(timezone.utc).timestamp() + _BOOTSTRAP_RETRY_BACKOFF_S
                return False
            raise
        _BOOTSTRAPPED = True
    for row in rows:
        payload = json.loads(row[11] or "{}")
        ingest_document(
            source_type="market_event",
            source_key=str(row[0]),
            title=str(row[4] or ""),
            body=" ".join(
                [
                    str(row[4] or ""),
                    str(row[5] or ""),
                    f"impact: {row[6]}",
                    f"confidence: {row[7]}",
                    f"tickers: {row[1]}",
                    f"tags: {row[9]}",
                    f"source: {row[10]}",
                ]
            ),
            symbol=str(row[1] or ""),
            source_name=str(row[10] or "market"),
            published_at=str(row[3] or row[2] or _now_iso()),
            url=str(payload.get("url") or ""),
            metadata={
                "eventKey": row[0],
                "captureDate": row[2],
                "impact": row[6],
                "confidence": row[7],
                "relatedCompanies": json.loads(row[8] or "[]"),
                "tags": json.loads(row[9] or "[]"),
            },
        )
    _BOOTSTRAP_RETRY_AFTER = 0.0
    return True


def _empty_metrics(*, locked: bool) -> dict:
    return {
        "service": "athena-rag",
        "status": "locked" if locked else "ok",
        "documents": {
            "count": 0,
            "chunks": 0,
            "queryCacheEntries": 0,
            "latestIndexedAt": None,
            "latestIndexedAgeSeconds": None,
            "sourceTypes": [],
        },
        "retrieval": {
            "ftsEnabled": _FTS_ENABLED,
            "chunkSize": _CHUNK_SIZE,
            "chunkOverlap": _CHUNK_OVERLAP,
            "cacheTtlSeconds": _CACHE_TTL_SECONDS,
            "freshnessHalfLifeDays": _FRESHNESS_HALF_LIFE_DAYS,
        },
        "offline": True,
        "locked": bool(locked),
    }


def _extract_symbol_candidate(query: str) -> str | None:
    token = str(query or "").strip().upper()
    if not token:
        return None
    if ":" in token:
        token = token.split(":", 1)[-1].strip().upper()
    if not token:
        return None
    if not re.fullmatch(r"[A-Z0-9\-]{2,20}", token):
        return None
    return token


def _bootstrap_symbol_snapshot_document(symbol: str) -> bool:
    symbol_up = str(symbol or "").strip().upper()
    if not symbol_up:
        return False
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            row = conn.execute(
                """
                SELECT symbol, company_name, exchange, last_signal, last_confidence, last_event_at,
                       current_price, day_change_pct, support, resistance, last_snapshot, updated_at
                FROM ticker_universe
                WHERE UPPER(symbol) = ?
                ORDER BY active DESC, updated_at DESC
                LIMIT 1
                """,
                (symbol_up,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return False
        raise

    if not row:
        return False

    snapshot_payload: dict = {}
    try:
        snapshot_payload = json.loads(row[10] or "{}") if row[10] else {}
    except Exception:
        snapshot_payload = {}

    company = str(row[1] or symbol_up)
    exchange = str(row[2] or "NSE")
    signal = str(row[3] or "WATCH")
    confidence = float(row[4] or 0.0)
    event_at = str(row[5] or "")
    current_price = row[6]
    day_change_pct = row[7]
    support = row[8]
    resistance = row[9]
    updated_at = str(row[11] or _now_iso())
    published_at = event_at or updated_at
    source_key = f"{symbol_up}:snapshot:{published_at[:10] if published_at else _now_iso()[:10]}"

    body_parts = [
        f"symbol: {symbol_up}",
        f"company: {company}",
        f"exchange: {exchange}",
        f"signal: {signal}",
        f"confidence: {round(confidence, 4)}",
    ]
    if current_price is not None:
        body_parts.append(f"price: {current_price}")
    if day_change_pct is not None:
        body_parts.append(f"day_change_pct: {day_change_pct}")
    if support is not None:
        body_parts.append(f"support: {support}")
    if resistance is not None:
        body_parts.append(f"resistance: {resistance}")
    if snapshot_payload:
        summary = str(snapshot_payload.get("summary") or snapshot_payload.get("note") or "").strip()
        trend = str(snapshot_payload.get("trend") or "").strip()
        if summary:
            body_parts.append(f"summary: {summary}")
        if trend:
            body_parts.append(f"trend: {trend}")

    result = ingest_document(
        source_type="ticker_snapshot",
        source_key=source_key,
        title=f"{symbol_up} ticker snapshot",
        body=" | ".join(body_parts),
        symbol=symbol_up,
        source_name="ticker_intelligence",
        published_at=published_at,
        metadata={
            "companyName": company,
            "exchange": exchange,
            "signal": signal,
            "confidence": confidence,
            "currentPrice": current_price,
            "dayChangePct": day_change_pct,
            "support": support,
            "resistance": resistance,
            "snapshotPresent": bool(snapshot_payload),
        },
    )
    if result.get("locked"):
        return False
    return bool(result.get("documentId"))


def sync_knowledge(snapshot_limit: int = 300) -> dict:
    """Force a knowledge sync from persisted market events and ticker snapshots."""
    bootstrapped = _bootstrap_from_existing_data()
    if not bootstrapped:
        return {
            "status": "locked",
            "bootstrapped": False,
            "snapshotDocumentsIndexed": 0,
            "metrics": _empty_metrics(locked=True),
        }

    symbols: list[str] = []
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            rows = conn.execute(
                """
                SELECT symbol
                FROM ticker_universe
                WHERE active = 1
                ORDER BY COALESCE(last_analyzed_at, updated_at) DESC
                LIMIT ?
                """,
                (max(1, min(1000, int(snapshot_limit))),),
            ).fetchall()
        symbols = [str(row[0] or "").strip().upper() for row in rows if str(row[0] or "").strip()]
    except sqlite3.OperationalError as exc:
        if not (_is_locked_error(exc) or _is_missing_table_error(exc)):
            raise

    indexed = 0
    for symbol in symbols:
        if _bootstrap_symbol_snapshot_document(symbol):
            indexed += 1

    metrics = get_metrics()
    return {
        "status": "ok",
        "bootstrapped": True,
        "snapshotDocumentsIndexed": indexed,
        "metrics": metrics,
    }


def ingest_document(
    *,
    source_type: str,
    source_key: str,
    title: str,
    body: str,
    metadata: dict | None = None,
    symbol: str = "",
    source_name: str = "",
    published_at: str = "",
    url: str = "",
) -> dict:
    if not _ensure_db():
        return {
            "documentId": _document_key(str(source_type or "generic"), str(source_key or "")),
            "chunkCount": 0,
            "updated": False,
            "indexedAt": _now_iso(),
            "locked": True,
        }
    source_type = str(source_type or "generic").strip().lower()
    source_key = str(source_key or "").strip()
    if not source_key:
        raise ValueError("source_key is required")

    title = str(title or "").strip()
    body = str(body or "").strip()
    metadata = dict(metadata or {})
    symbol = str(symbol or "").strip().upper()
    source_name = str(source_name or "").strip()
    published_at = str(published_at or "").strip()
    url = str(url or "").strip()
    document_id = _document_key(source_type, source_key)
    now_iso = _now_iso()
    doc_hash = _content_hash(source_type, source_key, title, body, symbol, source_name, published_at, url, json.dumps(metadata, sort_keys=True))
    chunk_texts = _chunk_text(f"{title}\n\n{body}")
    if not chunk_texts:
        chunk_texts = [title or body or source_key]

    with _DB_LOCK, _connect_db() as conn:
        existing = conn.execute(
            "SELECT content_hash FROM rag_documents WHERE document_id = ?",
            (document_id,),
        ).fetchone()
        if existing and str(existing[0] or "") == doc_hash:
            # Content unchanged — update last_seen_at so the metrics clock advances.
            conn.execute(
                "UPDATE rag_documents SET last_seen_at = ? WHERE document_id = ?",
                (now_iso, document_id),
            )
            conn.commit()
            return {
                "documentId": document_id,
                "chunkCount": int(
                    conn.execute("SELECT COUNT(1) FROM rag_chunks WHERE document_id = ?", (document_id,)).fetchone()[0]
                ),
                "updated": False,
                "indexedAt": now_iso,
            }

        old_chunks = conn.execute(
            "SELECT chunk_id FROM rag_chunks WHERE document_id = ?",
            (document_id,),
        ).fetchall()
        if old_chunks and _FTS_ENABLED:
            for (chunk_id,) in old_chunks:
                conn.execute("DELETE FROM rag_chunks_fts WHERE rowid = ?", (int(chunk_id),))
        conn.execute("DELETE FROM rag_chunks WHERE document_id = ?", (document_id,))
        conn.execute("DELETE FROM rag_documents WHERE document_id = ?", (document_id,))

        conn.execute(
            """
            INSERT INTO rag_documents
            (document_id, source_type, source_key, title, body, url, symbol, source_name, published_at, content_hash, metadata_json, chunk_count, indexed_at, updated_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                document_id,
                source_type,
                source_key,
                title,
                body,
                url,
                symbol,
                source_name,
                published_at,
                doc_hash,
                json.dumps(metadata, ensure_ascii=True, sort_keys=True),
                len(chunk_texts),
                now_iso,
                now_iso,
                now_iso,
            ),
        )

        for index, chunk_text in enumerate(chunk_texts):
            chunk_hash = _content_hash(document_id, str(index), chunk_text)
            embedding = _vectorize(chunk_text)
            cursor = conn.execute(
                """
                INSERT INTO rag_chunks
                (document_id, chunk_index, chunk_text, chunk_hash, symbol, source_type, source_name, url, published_at, metadata_json, embedding_json, token_count, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    document_id,
                    index,
                    chunk_text,
                    chunk_hash,
                    symbol,
                    source_type,
                    source_name,
                    url,
                    published_at,
                    json.dumps(metadata, ensure_ascii=True, sort_keys=True),
                    json.dumps(embedding),
                    len(_tokenize(chunk_text)),
                    now_iso,
                ),
            )
            chunk_id = int(cursor.lastrowid)
            if _FTS_ENABLED:
                conn.execute(
                    """
                    INSERT INTO rag_chunks_fts(rowid, chunk_text, title, symbol, source_type, source_name, url, published_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk_id,
                        chunk_text,
                        title,
                        symbol,
                        source_type,
                        source_name,
                        url,
                        published_at,
                    ),
                )

        conn.execute("""INSERT OR IGNORE INTO rag_revisions
            SELECT document_id,content_hash,title,body,symbol,source_type,source_name,url,published_at,metadata_json,updated_at
            FROM rag_documents WHERE document_id = ?""", (document_id,))
        conn.execute("DELETE FROM rag_query_cache")
        conn.commit()

    return {
        "documentId": document_id,
        "chunkCount": len(chunk_texts),
        "updated": True,
        "indexedAt": now_iso,
    }


def index_market_snapshot(snapshot: dict) -> dict:
    if not _bootstrap_from_existing_data():
        return {"itemsIndexed": 0, "documentsUpdated": 0, "locked": True}
    items = snapshot.get("items") or []
    indexed = 0
    updated = 0
    for item in items:
        item_id = str(item.get("id") or "").strip()
        if not item_id:
            continue
        published_at = str(item.get("publishedAt") or snapshot.get("fetched_at") or _now_iso())
        symbols = [str(t or "").strip().upper() for t in (item.get("tickers") or []) if str(t or "").strip()]
        symbol = symbols[0] if symbols else ""
        result = ingest_document(
            source_type="market_news",
            source_key=item_id,
            title=str(item.get("title") or ""),
            body=" ".join(
                [
                    str(item.get("description") or ""),
                    str(item.get("whyThisCall") or ""),
                    " ".join(str(v) for v in (item.get("macroFactors") or [])[:6]),
                    " ".join(str(v) for v in (item.get("verification", {}) or {}).get("sources", [])[:6]),
                    " ".join(str(v) for v in (item.get("aiPreview", {}) or {}).get("keyTakeaways", [])[:6]),
                ]
            ),
            metadata={
                "signal": item.get("signal"),
                "confidence": item.get("confidence"),
                "rankScore": item.get("rankScore"),
                "sourceCount": (item.get("verification") or {}).get("sourceCount"),
                "clusterSize": (item.get("verification") or {}).get("clusterSize"),
                "tags": item.get("macroFactors") or [],
                "region": item.get("region"),
                "marketCapBucket": item.get("marketCapBucket"),
                "relatedCompanies": (item.get("verification") or {}).get("sources", []),
            },
            symbol=symbol,
            source_name=str(item.get("source") or ""),
            url=str(item.get("link") or ""),
            published_at=published_at,
        )
        indexed += 1
        updated += 1 if result.get("updated") else 0
    return {"itemsIndexed": indexed, "documentsUpdated": updated}


def _fetch_cached_result(cache_key: str) -> dict | None:
    now_iso = _now_iso()
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            row = conn.execute(
                """
                SELECT result_json, expires_at
                FROM rag_query_cache
                WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return None
        raise
    if not row:
        return None
    if str(row[1] or "") <= now_iso:
        return None
    return json.loads(row[0] or "{}")


def _store_cached_result(cache_key: str, query_text: str, filters: dict, result: dict) -> None:
    now_iso = _now_iso()
    expires_at = datetime.fromtimestamp(datetime.now(timezone.utc).timestamp() + _CACHE_TTL_SECONDS, tz=timezone.utc).isoformat()
    try:
        with _DB_LOCK, _connect_db() as conn:
            conn.execute(
                """
                INSERT INTO rag_query_cache (cache_key, query_text, filters_json, result_json, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    query_text = excluded.query_text,
                    filters_json = excluded.filters_json,
                    result_json = excluded.result_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    cache_key,
                    query_text,
                    json.dumps(filters, ensure_ascii=True, sort_keys=True),
                    json.dumps(result, ensure_ascii=True),
                    now_iso,
                    expires_at,
                ),
            )
            conn.commit()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return
        raise


def _row_to_candidate(row: sqlite3.Row | tuple, bm25_score: float | None = None) -> dict:
    chunk_id = int(row[0])
    embedding = json.loads(row[10] or "[]")
    return {
        "chunkId": chunk_id,
        "documentId": row[1],
        "chunkIndex": int(row[2]),
        "chunkText": row[3],
        "symbol": row[4],
        "sourceType": row[5],
        "sourceName": row[6],
        "url": row[7],
        "publishedAt": row[8],
        "metadata": json.loads(row[9] or "{}"),
        "embedding": embedding,
        "tokenCount": int(row[11] or 0),
        "updatedAt": row[12],
        "title": row[13],
        "contentHash": row[14],
        "bm25": bm25_score,
    }


def _historical_candidates(query, symbol, source_type, limit, as_of):
    # Rank revisions by availability first, then search only the known revision.
    params = [as_of, as_of]
    where = ["position = 1", "julianday(NULLIF(published_at, '')) <= julianday(?)"]
    if symbol:
        where.append("LOWER(symbol) = ?")
        params.append(symbol)
    if source_type:
        where.append("LOWER(source_type) = ?")
        params.append(source_type)
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as connection:
            rows = connection.execute(f"""WITH known AS (
                SELECT *, ROW_NUMBER() OVER (PARTITION BY document_id ORDER BY julianday(available_at) DESC, content_hash DESC) position
                FROM rag_revisions WHERE julianday(available_at) <= julianday(?))
                SELECT document_id,content_hash,title,body,symbol,source_type,source_name,url,published_at,metadata_json,available_at
                FROM known WHERE {' AND '.join(where)} ORDER BY available_at DESC""", params).fetchall()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return []
        raise
    candidates = []
    for row in rows:
        for index, text in enumerate(_chunk_text(f"{row[2]}\n{row[3]}")):
            candidates.append({'chunkId':int(_content_hash(row[0],row[1],row[10],str(index))[:13],16),
                'documentId':row[0], 'chunkIndex':index, 'chunkText':text, 'symbol':row[4],
                'sourceType':row[5], 'sourceName':row[6], 'url':row[7], 'publishedAt':row[8],
                'metadata':json.loads(row[9]), 'embedding':_vectorize(text), 'tokenCount':len(_tokenize(text)),
                'updatedAt':row[10], 'title':row[2], 'contentHash':row[1], 'bm25':None})
    return candidates


def _fetch_candidates(query: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None = None) -> list[dict]:
    query_text = _normalize_text(query)
    symbol = _normalize_text(symbol or "")
    source_type = _normalize_text(source_type or "")
    params: list[str] = []
    where = ["1=1"]
    if symbol:
        where.append("LOWER(c.symbol) = ?")
        params.append(symbol)
    if source_type:
        where.append("LOWER(c.source_type) = ?")
        params.append(source_type)

    if as_of:
        return _historical_candidates(query, symbol, source_type, limit, as_of)

    if _FTS_ENABLED and query_text:
        # Strip common stopwords; use FTS5 OR so any token can match.
        _STOPWORDS = {"the", "a", "an", "and", "or", "is", "in", "on", "at", "of",
                      "to", "for", "by", "with", "latest", "recent", "update", "updates"}
        meaningful = [t for t in _tokenize(query_text)[:12] if t not in _STOPWORDS]
        fts_query = " OR ".join(meaningful) if meaningful else ""
        if fts_query:
            fts_params: list[str] = []
            fts_where = [f"c.chunk_id IN (SELECT rowid FROM rag_chunks_fts WHERE rag_chunks_fts MATCH ?)"]
            fts_params.append(fts_query)
            if symbol:
                fts_where.append("LOWER(c.symbol) = ?")
                fts_params.append(symbol)
            if source_type:
                fts_where.append("LOWER(c.source_type) = ?")
                fts_params.append(source_type)
            try:
                with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
                    rows = conn.execute(
                        f"""
                        SELECT c.chunk_id, c.document_id, c.chunk_index, c.chunk_text, c.symbol, c.source_type,
                               c.source_name, c.url, c.published_at, c.metadata_json, c.embedding_json,
                               c.token_count, c.updated_at, d.title, d.content_hash
                        FROM rag_chunks c
                        JOIN rag_documents d ON d.document_id = c.document_id
                        WHERE {' AND '.join(fts_where)}
                        ORDER BY c.updated_at DESC
                        LIMIT ?
                        """,
                        (*fts_params, max(20, limit * 10)),
                    ).fetchall()
            except sqlite3.OperationalError as exc:
                if _is_locked_error(exc) or _is_missing_table_error(exc):
                    return []
                raise
            scored = []
            for row in rows:
                scored.append(_row_to_candidate(row, bm25_score=1.0))
            return scored

    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            rows = conn.execute(
                f"""
                SELECT c.chunk_id, c.document_id, c.chunk_index, c.chunk_text, c.symbol, c.source_type,
                       c.source_name, c.url, c.published_at, c.metadata_json, c.embedding_json,
                       c.token_count, c.updated_at, d.title, d.content_hash
                FROM rag_chunks c
                JOIN rag_documents d ON d.document_id = c.document_id
                WHERE {' AND '.join(where)}
                ORDER BY c.updated_at DESC
                LIMIT ?
                """,
                (*params, max(20, limit * 10)),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return []
        raise
    return [_row_to_candidate(row) for row in rows]


def search_knowledge(
    query: str,
    *,
    limit: int = 5,
    symbol: str | None = None,
    source_type: str | None = None,
    as_of: str | datetime | None = None,
) -> dict:
    cutoff = None
    if as_of is not None:
        cutoff = as_of if isinstance(as_of, datetime) else datetime.fromisoformat(str(as_of).replace("Z", "+00:00"))
        if cutoff.tzinfo is None or cutoff.utcoffset() is None:
            raise ValueError("as_of requires an explicit timezone")
        cutoff = cutoff.astimezone(timezone.utc)
    as_of_iso = cutoff.isoformat() if cutoff else None
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    query = str(query or "").strip()
    limit = max(1, min(25, int(limit or 5)))
    symbol = str(symbol or "").strip().upper() or None
    source_type = str(source_type or "").strip().lower() or None
    cache_key = _cache_key(query, symbol, source_type, limit, as_of_iso)
    cached = _fetch_cached_result(cache_key)
    if cached is not None:
        cached["cache"] = {"hit": True, "key": cache_key}
        return cached

    metrics = get_metrics()
    query_vec = _vectorize(query)
    query_tokens = set(_tokenize(query))
    candidates = _fetch_candidates(query, symbol, source_type, limit, as_of_iso)
    if not candidates and cutoff is None:
        query_symbol = _extract_symbol_candidate(symbol or query)
        if query_symbol and (not source_type or source_type == "ticker_snapshot"):
            bootstrapped = False
            try:
                bootstrapped = _bootstrap_symbol_snapshot_document(query_symbol)
            except Exception:
                bootstrapped = False
            if bootstrapped:
                candidates = _fetch_candidates(query, symbol, source_type, limit, as_of_iso)
    if not candidates:
        result = {
            "query": query,
            "limit": limit,
            "count": 0,
            "results": [],
            "cache": {"hit": False, "key": cache_key},
            "retrieval": {"version": "revision-aware-v3", "asOf": as_of_iso, "ftsEnabled": _FTS_ENABLED, "corpusDocuments": metrics["documents"]["count"], "corpusChunks": metrics["documents"]["chunks"]},
        }
        _store_cached_result(cache_key, query, {"symbol": symbol, "source_type": source_type, "limit": limit}, result)
        return result

    scored: list[dict] = []
    meaningful_tokens = query_tokens - {"the", "an", "and", "or", "is", "in", "on", "at", "of", "to", "for", "by", "with", "latest", "recent", "update", "updates"}
    for candidate in candidates:
        candidate_vec = candidate["embedding"] if isinstance(candidate.get("embedding"), list) else []
        vector_score = _cosine_similarity(query_vec, candidate_vec)
        chunk_tokens = set(_tokenize(candidate["chunkText"]))
        # Hash collisions alone are not evidence of relevance. This conservative
        # lexical gate also makes missing learned semantic retrieval explicit.
        evidence_tokens = chunk_tokens | set(_tokenize(candidate.get("title", ""))) | set(_tokenize(candidate.get("symbol", "")))
        if meaningful_tokens and not meaningful_tokens.intersection(evidence_tokens):
            continue
        lexical_overlap = len(query_tokens.intersection(chunk_tokens)) / max(1, len(query_tokens))
        freshness = _freshness_score(candidate.get("publishedAt") or candidate.get("updatedAt"), cutoff)
        symbol_boost = 0.12 if symbol and candidate.get("symbol") == symbol else 0.0
        source_boost = 0.06 if candidate.get("sourceType") in {"market_news", "market_event"} else 0.03
        bm25_boost = 0.18 if candidate.get("bm25") is not None else 0.0
        score = (
            vector_score * 0.38
            + lexical_overlap * 0.28
            + freshness * 0.16
            + symbol_boost
            + source_boost
            + bm25_boost
        )
        candidate["score"] = round(min(1.0, score), 4)
        candidate["confidence"] = round(min(100.0, max(0.0, candidate["score"] * 100)), 1)
        scored.append(candidate)

    scored.sort(key=lambda item: (item["score"], item.get("publishedAt", ""), item["chunkIndex"]), reverse=True)

    grouped: dict[str, dict] = {}
    for candidate in scored:
        doc_id = candidate["documentId"]
        doc = grouped.setdefault(
            doc_id,
            {
                "documentId": doc_id,
                "title": candidate["title"],
                "symbol": candidate["symbol"],
                "sourceType": candidate["sourceType"],
                "sourceName": candidate["sourceName"],
                "url": candidate["url"],
                "publishedAt": candidate["publishedAt"],
                "score": candidate["score"],
                "confidence": candidate["confidence"],
                "metadata": candidate["metadata"],
                "citations": [],
            },
        )
        if candidate["score"] > doc["score"]:
            doc["score"] = candidate["score"]
            doc["confidence"] = candidate["confidence"]
        if len(doc["citations"]) < 3:
            excerpt = candidate["chunkText"][:260]
            doc["citations"].append(
                {
                    "chunkId": candidate["chunkId"],
                    "chunkIndex": candidate["chunkIndex"],
                    "excerpt": excerpt,
                    "score": candidate["score"],
                    "sourceName": candidate["sourceName"],
                    "publishedAt": candidate["publishedAt"],
                    "indexedAt": candidate["updatedAt"],
                    "contentHash": candidate["contentHash"],
                    "url": candidate["url"],
                }
            )

    results = sorted(grouped.values(), key=lambda item: item["score"], reverse=True)[:limit]
    payload = {
        "query": query,
        "limit": limit,
        "count": len(results),
        "results": results,
        "cache": {"hit": False, "key": cache_key},
        "retrieval": {
            "version": "revision-aware-v3",
            "asOf": as_of_iso,
            "ftsEnabled": _FTS_ENABLED,
            "corpusDocuments": metrics["documents"]["count"],
            "corpusChunks": metrics["documents"]["chunks"],
        },
    }
    _store_cached_result(cache_key, query, {"symbol": symbol, "source_type": source_type, "limit": limit}, payload)
    return payload


def list_documents(limit: int = 20, symbol: str | None = None, source_type: str | None = None) -> dict:
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    limit = max(1, min(100, int(limit or 20)))
    symbol = str(symbol or "").strip().upper() or None
    source_type = str(source_type or "").strip().lower() or None
    params: list[str] = []
    where = ["1=1"]
    if symbol:
        where.append("LOWER(symbol) = ?")
        params.append(symbol.lower())
    if source_type:
        where.append("LOWER(source_type) = ?")
        params.append(source_type)
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            rows = conn.execute(
                f"""
                SELECT document_id, source_type, source_key, title, url, symbol, source_name, published_at, metadata_json,
                       chunk_count, indexed_at, updated_at
                FROM rag_documents
                WHERE {' AND '.join(where)}
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return {"count": 0, "items": [], "offline": True, "locked": True}
        raise
    return {
        "count": len(rows),
        "items": [
            {
                "documentId": row[0],
                "sourceType": row[1],
                "sourceKey": row[2],
                "title": row[3],
                "url": row[4],
                "symbol": row[5],
                "sourceName": row[6],
                "publishedAt": row[7],
                "metadata": json.loads(row[8] or "{}"),
                "chunkCount": int(row[9] or 0),
                "indexedAt": row[10],
                "updatedAt": row[11],
            }
            for row in rows
        ],
    }


def get_metrics() -> dict:
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    _LATEST_SQL = "SELECT MAX(COALESCE(NULLIF(last_seen_at,''), updated_at)) FROM rag_documents"
    _SOURCE_SQL = """
        SELECT source_type, COUNT(1)
        FROM rag_documents
        GROUP BY source_type
        ORDER BY COUNT(1) DESC, source_type ASC
    """
    docs = chunks = cache_rows = 0
    latest: str | None = None
    source_rows: list = []
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            docs = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()[0]
            chunks = conn.execute("SELECT COUNT(1) FROM rag_chunks").fetchone()[0]
            cache_rows = conn.execute("SELECT COUNT(1) FROM rag_query_cache").fetchone()[0]
            latest = conn.execute(_LATEST_SQL).fetchone()[0]
            source_rows = conn.execute(_SOURCE_SQL).fetchall()
    except sqlite3.OperationalError as exc:
        if _is_missing_table_error(exc):
            if _ensure_db(timeout=_DB_TIMEOUT_SECONDS):
                try:
                    with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
                        docs = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()[0]
                        chunks = conn.execute("SELECT COUNT(1) FROM rag_chunks").fetchone()[0]
                        cache_rows = conn.execute("SELECT COUNT(1) FROM rag_query_cache").fetchone()[0]
                        latest = conn.execute(_LATEST_SQL).fetchone()[0]
                        source_rows = conn.execute(_SOURCE_SQL).fetchall()
                except sqlite3.OperationalError:
                    pass
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return _empty_metrics(locked=True)
        raise
    return {
        "service": "athena-rag",
        "status": "ok",
        "documents": {
            "count": int(docs or 0),
            "chunks": int(chunks or 0),
            "queryCacheEntries": int(cache_rows or 0),
            "latestIndexedAt": latest,
            "latestIndexedAgeSeconds": _indexed_age_seconds(latest),
            "sourceTypes": [
                {"sourceType": str(row[0] or ""), "count": int(row[1] or 0)}
                for row in source_rows
            ],
        },
        "retrieval": {
            "ftsEnabled": _FTS_ENABLED,
            "chunkSize": _CHUNK_SIZE,
            "chunkOverlap": _CHUNK_OVERLAP,
            "cacheTtlSeconds": _CACHE_TTL_SECONDS,
            "freshnessHalfLifeDays": _FRESHNESS_HALF_LIFE_DAYS,
        },
    }


def _indexed_age_seconds(value: str | None) -> int | None:
    if not value:
        return None
    try:
        indexed_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if indexed_at.tzinfo is None:
        indexed_at = indexed_at.replace(tzinfo=timezone.utc)
    return max(0, int((datetime.now(timezone.utc) - indexed_at).total_seconds()))
