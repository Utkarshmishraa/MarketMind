"""AIAD knowledge store (moved from MIA's Server rag_repository on 4 Oct 2026, T-104).

Domain-neutral: host applications publish documents (source_type, source_key, title, body, symbol, url,
published_at, metadata) through the service-client API; AIAD chunks, indexes (FTS5 + hashed vectors),
keeps immutable revisions for point-in-time (as_of) retrieval and answers searches. AIAD never reads a
host's database; hosts decide what to publish.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import threading
from collections.abc import Iterable
from datetime import UTC, datetime

from aiad.knowledge.sanitize import clean_text, sanitize
from aiad.storage.db import default_data_dir

_DB_LOCK = threading.Lock()
_FTS_ENABLED = False
_READY_PATHS: set[str] = set()   # stores whose schema and revision index this process has already brought up to date

# T-2493 (T-2144): the retired NIFTY decision engine's records (its "CONTEXT" cycles and the daily reports built from
# them). Nothing writes them any more; the stored history is kept (revisions are immutable) but a search returns them
# only when it names the type explicitly (an audit), never in a plain or a news search.
RETIRED_SOURCE_TYPES = frozenset({"orchestrator_decision", "orchestrator_daily_report"})
# T-2493: news was filed under two names: the server's old copy ('market_news', 12-21 Oct) and AIAD's own news job
# ('news'); 680 headlines were in both. One name on write and on read; the stored rows are not rewritten.
SOURCE_TYPE_ALIASES = {"market_news": "news"}
# T-2493: two copies of one story (same canonical URL, or the same headline within this window) are one result.
DUPLICATE_WINDOW_HOURS = 48

_DB_TIMEOUT_SECONDS = float(os.environ.get("RAG_DB_TIMEOUT_SECONDS", "3"))
_DB_BUSY_TIMEOUT_MS = int(os.environ.get("RAG_DB_BUSY_TIMEOUT_MS", "3000"))
_DB_READ_TIMEOUT_SECONDS = float(os.environ.get("RAG_DB_READ_TIMEOUT_SECONDS", "3"))

_VECTOR_DIM = 64
MAX_TITLE = 300       # T-3220: characters of a stored title and body (the sanitiser caps them)
MAX_BODY = 50_000
_CHUNK_SIZE = max(250, int(os.environ.get("RAG_CHUNK_SIZE", "800")))
_CHUNK_OVERLAP = max(0, min(_CHUNK_SIZE // 2, int(os.environ.get("RAG_CHUNK_OVERLAP", "120"))))
_CACHE_TTL_SECONDS = max(60, int(os.environ.get("RAG_QUERY_CACHE_TTL_SECONDS", "900")))
_FRESHNESS_HALF_LIFE_DAYS = max(1, int(os.environ.get("RAG_FRESHNESS_HALF_LIFE_DAYS", "30")))


def ensure_rag_schema(timeout: float | None = None) -> bool:
    """Public bootstrap hook used at app startup to guarantee RAG tables exist."""
    return _ensure_db(timeout=timeout)


def _db_path() -> str:
    override = os.environ.get("AIAD_KNOWLEDGE_DB")
    return override or str(default_data_dir() / "knowledge.sqlite3")


def connect_db(path: str, timeout: float = 3.0) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=timeout)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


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
    return datetime.now(UTC).isoformat()


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _tokenize(text: str) -> list[str]:
    return [token for token in re.findall(r"[a-z0-9]+", _normalize_text(text)) if len(token) > 1]


def _document_key(source_type: str, source_key: str) -> str:
    return f"{source_type}:{source_key}"


def canonical_source_type(source_type: str | None) -> str:
    """The one name a source type is written and returned under (T-2493: 'market_news' is 'news')."""
    value = str(source_type or "").strip().lower()
    return SOURCE_TYPE_ALIASES.get(value, value)


def _stored_source_types(source_type: str) -> list[str]:
    """Every stored name that a (canonical or old) source type filter means."""
    canonical = canonical_source_type(source_type)
    return sorted({canonical, *(old for old, new in SOURCE_TYPE_ALIASES.items() if new == canonical)})


def _type_filter(column: str, source_type: str | None) -> tuple[str, list[str]]:
    """SQL for the source-type filter: the named type (with its old names), else everything but retired records."""
    if source_type:
        names = _stored_source_types(source_type)
        return f"LOWER({column}) IN ({','.join('?' * len(names))})", names
    retired = sorted(RETIRED_SOURCE_TYPES)
    return f"{column} NOT IN ({','.join('?' * len(retired))})", retired


def canonical_url(url: str | None) -> str:
    """A story's URL without scheme, 'www.', query string, fragment or trailing slash (feeds add tracking parts)."""
    value = re.sub(r"^[a-z]+://", "", str(url or "").strip().lower())
    value = re.sub(r"[?#].*$", "", value)
    return value.removeprefix("www.").rstrip("/")


def headline_key(title: str | None) -> str:
    """A headline without a trailing ' - Publisher' (Google News style), case, punctuation or extra spaces."""
    text = str(title or "").strip()
    head, sep, tail = text.rpartition(" - ")
    if sep and head and len(tail.split()) <= 4:
        text = head
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def same_story(left: dict, right: dict) -> bool:
    """T-2493: one story twice (another feed's copy, the old server copy, a raw id) -> True. Same canonical URL; for
    news, the same headline published within DUPLICATE_WINDOW_HOURS (a daily column with the same headline is not a
    copy); for other documents without a URL, the same title, source and time (committee 5 Oct F8-4)."""
    url = canonical_url(left.get("url"))
    if url and url == canonical_url(right.get("url")):
        return True
    news = {canonical_source_type(left.get("sourceType")), canonical_source_type(right.get("sourceType"))} == {"news"}
    if not news:
        return not url and not canonical_url(right.get("url")) and all(
            str(left.get(k) or "").strip().lower() == str(right.get(k) or "").strip().lower()
            for k in ("title", "sourceName", "publishedAt"))
    head = headline_key(left.get("title"))
    if not head or head != headline_key(right.get("title")):
        return False
    a, b = _parse_time(left.get("publishedAt")), _parse_time(right.get("publishedAt"))
    return a is None or b is None or abs((a - b).total_seconds()) <= DUPLICATE_WINDOW_HOURS * 3600


def _parse_time(value) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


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


# T-194: words that carry no content in a search query (the stop list measured in T-118's bm25 arm).
_QUERY_STOPWORDS = frozenset({
    "the", "a", "an", "and", "or", "is", "in", "on", "at", "of", "to", "for", "by", "with", "latest",
    "recent", "update", "updates", "what", "which", "who", "how", "why", "when", "where", "does", "do",
    "can", "may", "be", "it", "are", "this", "that", "from", "as", "its", "we", "our", "should", "there",
})
# bm25() column weights for rag_chunks_fts(chunk_text, title, symbol, source_type, source_name, url, published_at):
# rank on the text, title and symbol only; a hit in a URL or a date string is not relevance.
_BM25_WEIGHTS = "1.0, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0"


def _fts_match_query(query: str) -> str:
    """OR of quoted meaningful query words (tokens are [a-z0-9]+, so quoting is always valid FTS5)."""
    words = [t for t in _tokenize(query) if t not in _QUERY_STOPWORDS][:12]
    return " OR ".join(f'"{w}"' for w in dict.fromkeys(words))


def _normalize_bm25(raw: dict[int, float]) -> dict[int, float]:
    """FTS5 bm25() is negative (more negative = better). Map to [0, 1] relative to the best hit of this query."""
    relevance = {key: max(0.0, -value) for key, value in raw.items()}
    best = max(relevance.values(), default=0.0)
    return {key: (value / best if best > 0 else 0.0) for key, value in relevance.items()}


def _freshness_score(published_at: str | None, as_of: datetime | None = None) -> float:
    if not published_at:
        return 0.0
    try:
        published = datetime.fromisoformat(str(published_at).replace("Z", "+00:00"))
    except ValueError:
        return 0.0
    if published.tzinfo is None:
        published = published.replace(tzinfo=UTC)
    age_days = max(0.0, ((as_of or datetime.now(UTC)) - published).total_seconds() / 86400.0)
    decay = math.exp(-age_days / _FRESHNESS_HALF_LIFE_DAYS)
    return round(max(0.0, min(1.0, decay)), 4)


RETRIEVAL_VERSION = "revision-index-v5-bm25"


def _cache_key(query: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None = None,
               generations: dict | None = None) -> str:
    payload = {
        "retrieval_version": RETRIEVAL_VERSION,
        "as_of": as_of,
        "query": _normalize_text(query),
        "symbol": _normalize_text(symbol or ""),
        "source_type": _normalize_text(source_type or ""),
        "limit": int(limit),
        "generations": generations or {},
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


# ---- T-2493: the query cache is invalidated by what changed, not wiped by every new document ----
# Before, every ingest ran DELETE FROM rag_query_cache; the intake writes every 2 minutes in session, so 1 search in
# 33 hit the cache. Now each cached answer is keyed by the generation of the part of the store it read:
#   a search filtered on one symbol   -> 'symbol:<SYMBOL>' + 'base'
#   a search over everything           -> 'all'
#   a search as of a past moment       -> 'base' only (a new revision is available from now on, never in the past)
# An ingest bumps 'all' and the symbols of the old and new version; purge, import and an out-of-order write (a
# revision available before the newest one already stored) bump 'base' and 'all'.
def _generation_scopes(symbol: str | None, as_of: str | None) -> list[str]:
    if as_of is not None and as_of < _now_iso():
        return ["base"]
    if symbol:
        return ["base", f"symbol:{symbol.upper()}"]
    return ["all"]


def _generations(conn: sqlite3.Connection, scopes: list[str]) -> dict:
    rows = dict(conn.execute(f"SELECT scope, generation FROM rag_index_generation WHERE scope IN "
                             f"({','.join('?' * len(scopes))})", scopes).fetchall())
    return {scope: int(rows.get(scope, 0)) for scope in scopes}


def _bump(conn: sqlite3.Connection, *scopes: str) -> None:
    conn.executemany("INSERT INTO rag_index_generation(scope, generation) VALUES (?, 1) "
                     "ON CONFLICT(scope) DO UPDATE SET generation = generation + 1",
                     [(scope,) for scope in dict.fromkeys(s for s in scopes if s)])


# ---- T-2493: the point-in-time ('as of') index ----
# Old revisions were not in any search index, so every as-of search loaded every revision available then, re-chunked
# and re-hashed it in Python and ranked it in a throwaway in-memory FTS table (1.9 s at 12k and 3.4 s at 27k
# revisions, linear in the corpus). Now every revision is chunked ONCE into rag_revision_chunks with the interval it
# was the document's current version, [available_at, valid_to) (valid_to '' = still current), and indexed in
# rag_revision_fts (FTS5 over those rows, external content: the text is stored once). An as-of search is one FTS query
# with a time filter that reads at most a page of matching rows. rag_revisions stays the immutable record; this index
# is derived from it and rebuilt for any revision it lacks (start-up, ingest, import).
_REVISION_FTS = False


def _ensure_revision_index_schema(conn: sqlite3.Connection) -> None:
    global _REVISION_FTS
    conn.execute("""CREATE TABLE IF NOT EXISTS rag_revision_chunks (
        rev_chunk_id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, content_hash TEXT NOT NULL,
        available_at TEXT NOT NULL, valid_to TEXT NOT NULL DEFAULT '', chunk_index INTEGER NOT NULL,
        chunk_text TEXT NOT NULL, title TEXT NOT NULL, symbol TEXT NOT NULL, source_type TEXT NOT NULL,
        source_name TEXT NOT NULL, url TEXT NOT NULL, published_at TEXT NOT NULL, metadata_json TEXT NOT NULL,
        UNIQUE(document_id, available_at, content_hash, chunk_index))""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_revision_chunks_available ON rag_revision_chunks(available_at)")
    try:
        conn.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS rag_revision_fts USING fts5(chunk_text, title, symbol,
            content='rag_revision_chunks', content_rowid='rev_chunk_id')""")
        _REVISION_FTS = True
    except sqlite3.OperationalError:
        _REVISION_FTS = False


def _sync_revision_index(conn: sqlite3.Connection, document_id: str | None = None) -> int:
    """Index every revision (of one document, or all) that rag_revision_chunks lacks, then set the validity interval
    of the touched documents' revisions. Returns the number of revisions indexed. Idempotent."""
    where = "WHERE r.document_id = ? AND" if document_id else "WHERE"
    missing = conn.execute(f"""SELECT r.document_id, r.content_hash, r.available_at, r.title, r.body, r.symbol,
            r.source_type, r.source_name, r.url, r.published_at, r.metadata_json FROM rag_revisions r
        {where} NOT EXISTS (SELECT 1 FROM rag_revision_chunks c WHERE c.document_id = r.document_id
            AND c.available_at = r.available_at AND c.content_hash = r.content_hash)""",
                           (document_id,) if document_id else ()).fetchall()
    touched: set[str] = set()
    for doc, digest, available, title, body, symbol, stype, sname, url, published, meta in missing:
        for index, text in enumerate(_chunk_text(f"{title}\n{body}") or [_normalize_text(title or doc)]):
            cursor = conn.execute(
                """INSERT OR IGNORE INTO rag_revision_chunks (document_id, content_hash, available_at, chunk_index,
                   chunk_text, title, symbol, source_type, source_name, url, published_at, metadata_json)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (doc, digest, available, index, text, title, symbol, stype, sname, url, published, meta))
            if cursor.rowcount and _REVISION_FTS:
                conn.execute("INSERT INTO rag_revision_fts(rowid, chunk_text, title, symbol) VALUES (?,?,?,?)",
                             (cursor.lastrowid, text, title, symbol))
        touched.add(doc)
    for doc in touched:
        # the same order the old per-query window used: availability time, then content hash
        versions = conn.execute("""SELECT DISTINCT available_at, content_hash FROM rag_revision_chunks
            WHERE document_id = ? ORDER BY julianday(available_at), content_hash""", (doc,)).fetchall()
        conn.executemany("UPDATE rag_revision_chunks SET valid_to = ? WHERE document_id = ? AND available_at = ? "
                         "AND content_hash = ?",
                         [(versions[i + 1][0] if i + 1 < len(versions) else "", doc, at, digest)
                          for i, (at, digest) in enumerate(versions)])
    return len(missing)


def _ensure_db(timeout: float | None = None) -> bool:
    """Create or migrate the schema and index the revisions the point-in-time index lacks. Once per store per process
    (T-2493: every search used to run the schema statements again)."""
    global _FTS_ENABLED
    path = _db_path()
    if path in _READY_PATHS and os.path.exists(path):
        return True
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
            # T-2143: one row per index refresh (the after-close chain's knowledge_refresh), read by the AI page
            conn.execute("""CREATE TABLE IF NOT EXISTS rag_index_runs (run_at TEXT PRIMARY KEY, status TEXT NOT NULL,
                result_json TEXT NOT NULL)""")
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
            # T-1415: get_metrics' newest-activity MAX and the operations summary's "indexed since" count scanned every
            # document (4-7 ms each on the 22 Oct copy, 17.6 k documents); these make both an index seek.
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_indexed_at ON rag_documents(indexed_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_rag_documents_seen ON rag_documents("
                         "COALESCE(NULLIF(last_seen_at,''), updated_at))")
            _ensure_revision_index_schema(conn)
            conn.execute("""CREATE TABLE IF NOT EXISTS rag_index_generation (scope TEXT PRIMARY KEY,
                generation INTEGER NOT NULL)""")
            conn.commit()
            with _DB_LOCK:
                _sync_revision_index(conn)
                conn.commit()
        _READY_PATHS.add(path)
        return True
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc):
            return False
        raise



def _empty_metrics(*, locked: bool) -> dict:
    return {
        "service": "aiad-knowledge",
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
    source_type = canonical_source_type(source_type or "generic")   # T-2493: never written under an old name
    source_key = str(source_key or "").strip()
    if not source_key:
        raise ValueError("source_key is required")

    document_id = _document_key(source_type, source_key)
    now_iso = _now_iso()
    # T-3220: every document into the store goes through the one sanitiser (markup, unicode, tracking links, instructions
    # to an AI, personal data, length). A dropped one is not stored, and the caller is told why.
    item = sanitize(title, body, url, max_title=MAX_TITLE, max_body=MAX_BODY, single_line_body=False)
    if item.dropped:
        return {"documentId": document_id, "chunkCount": 0, "updated": False, "indexedAt": now_iso,
                "dropped": item.dropped}
    title, body, url = item.title, item.body, item.url
    metadata = dict(metadata or {})
    if item.flags:
        metadata["sanitised"] = list(item.flags)
    symbol = str(symbol or "").strip().upper()
    source_name = clean_text(source_name, 200)
    published_at = str(published_at or "").strip()
    doc_hash = _content_hash(source_type, source_key, title, body, symbol, source_name, published_at, url, json.dumps(metadata, sort_keys=True))
    chunk_texts = _chunk_text(f"{title}\n\n{body}")
    if not chunk_texts:
        chunk_texts = [title or body or source_key]

    with _DB_LOCK, _connect_db() as conn:
        existing = conn.execute(
            "SELECT content_hash, symbol FROM rag_documents WHERE document_id = ?",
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
        newest = conn.execute("SELECT MAX(available_at) FROM rag_revision_chunks").fetchone()[0]
        _sync_revision_index(conn, document_id)   # T-2493: the point-in-time index gets this version once, now
        # T-2493: only the cached answers that could have read this document are invalidated (no cache wipe)
        old_symbol = str(existing[1] or "").upper() if existing else ""
        out_of_order = bool(newest) and now_iso < newest
        _bump(conn, "all", f"symbol:{symbol}" if symbol else "", f"symbol:{old_symbol}" if old_symbol else "",
              "base" if out_of_order else "")
        conn.commit()

    return {
        "documentId": document_id,
        "chunkCount": len(chunk_texts),
        "updated": True,
        "indexedAt": now_iso,
    }



def _cache_lookup(query: str, symbol: str | None, source_type: str | None, limit: int,
                  as_of: str | None) -> tuple[str, dict | None]:
    """(cache key for the current generation of what this search reads, the cached answer or None)."""
    now_iso = _now_iso()
    scopes = _generation_scopes(symbol, as_of)
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            cache_key = _cache_key(query, symbol, source_type, limit, as_of, _generations(conn, scopes))
            row = conn.execute("SELECT result_json, expires_at FROM rag_query_cache WHERE cache_key = ?",
                               (cache_key,)).fetchone()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return _cache_key(query, symbol, source_type, limit, as_of, {"unread": True}), None
        raise
    if not row or str(row[1] or "") <= now_iso:
        return cache_key, None
    return cache_key, json.loads(row[0] or "{}")


def _store_cached_result(cache_key: str, query_text: str, filters: dict, result: dict) -> None:
    now_iso = _now_iso()
    expires_at = datetime.fromtimestamp(datetime.now(UTC).timestamp() + _CACHE_TTL_SECONDS, tz=UTC).isoformat()
    try:
        with _DB_LOCK, _connect_db() as conn:
            conn.execute("DELETE FROM rag_query_cache WHERE expires_at <= ?", (now_iso,))   # answers past their TTL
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
        "sourceType": canonical_source_type(row[5]),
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


def _candidate_page(limit: int) -> int:
    """How many chunk rows one search reads: a page of the best matches, never the corpus."""
    return max(20, limit * 10)


def _historical_candidates(query_text: str, symbol: str, source_type: str, limit: int, as_of: str) -> list[dict]:
    """T-2493: the chunks of the revisions that were current at `as_of` (available by then, not yet replaced, published
    by then), from the point-in-time index: one query that reads at most _candidate_page(limit) rows."""
    where = ["julianday(r.available_at) <= julianday(?)",
             "(r.valid_to = '' OR julianday(r.valid_to) > julianday(?))",
             "julianday(NULLIF(r.published_at, '')) <= julianday(?)"]
    params: list = [as_of, as_of, as_of]
    if symbol:
        where.append("LOWER(r.symbol) = ?")
        params.append(symbol)
    type_sql, type_params = _type_filter("r.source_type", source_type)
    where.append(type_sql)
    params.extend(type_params)
    columns = ("r.rev_chunk_id, r.document_id, r.chunk_index, r.chunk_text, r.symbol, r.source_type, r.source_name, "
               "r.url, r.published_at, r.metadata_json, r.available_at, r.title, r.content_hash")
    match = _fts_match_query(query_text)
    try:
        with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
            if _FTS_ENABLED and _REVISION_FTS and match:
                rows = conn.execute(f"""SELECT {columns}, bm25(rag_revision_fts) AS rank FROM rag_revision_fts
                    JOIN rag_revision_chunks r ON r.rev_chunk_id = rag_revision_fts.rowid
                    WHERE rag_revision_fts MATCH ? AND {' AND '.join(where)}
                    ORDER BY rank ASC, r.available_at DESC LIMIT ?""",
                                    (match, *params, _candidate_page(limit))).fetchall()
            else:
                rows = conn.execute(f"""SELECT {columns}, NULL FROM rag_revision_chunks r
                    WHERE {' AND '.join(where)} ORDER BY r.available_at DESC LIMIT ?""",
                                    (*params, _candidate_page(limit))).fetchall()
    except sqlite3.OperationalError as exc:
        if _is_locked_error(exc) or _is_missing_table_error(exc):
            return []
        raise
    relevance = _normalize_bm25({int(row[0]): float(row[13]) for row in rows if row[13] is not None})
    return [{"chunkId": int(row[0]), "documentId": row[1], "chunkIndex": int(row[2]), "chunkText": row[3],
             "symbol": row[4], "sourceType": canonical_source_type(row[5]), "sourceName": row[6], "url": row[7],
             "publishedAt": row[8], "metadata": json.loads(row[9] or "{}"), "embedding": _vectorize(row[3]),
             "tokenCount": len(_tokenize(row[3])), "updatedAt": row[10], "title": row[11], "contentHash": row[12],
             "bm25": relevance.get(int(row[0])) if row[13] is not None else None} for row in rows]


def _fetch_candidates(query: str, symbol: str | None, source_type: str | None, limit: int, as_of: str | None = None) -> list[dict]:
    query_text = _normalize_text(query)
    symbol = _normalize_text(symbol or "")
    source_type = _normalize_text(source_type or "")
    if as_of:
        return _historical_candidates(query_text, symbol, source_type, limit, as_of)

    params: list[str] = []
    where = ["1=1"]
    if symbol:
        where.append("LOWER(c.symbol) = ?")
        params.append(symbol)
    type_sql, type_params = _type_filter("c.source_type", source_type)
    where.append(type_sql)
    params.extend(type_params)

    if _FTS_ENABLED and query_text:
        # T-194: rank by FTS5 bm25() (OR of meaningful words), not by updated_at.
        fts_query = _fts_match_query(query_text)
        if fts_query:
            try:
                with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
                    rows = conn.execute(
                        f"""
                        SELECT c.chunk_id, c.document_id, c.chunk_index, c.chunk_text, c.symbol, c.source_type,
                               c.source_name, c.url, c.published_at, c.metadata_json, c.embedding_json,
                               c.token_count, c.updated_at, d.title, d.content_hash,
                               bm25(rag_chunks_fts, {_BM25_WEIGHTS}) AS rank
                        FROM rag_chunks_fts
                        JOIN rag_chunks c ON c.chunk_id = rag_chunks_fts.rowid
                        JOIN rag_documents d ON d.document_id = c.document_id
                        WHERE rag_chunks_fts MATCH ? AND {' AND '.join(where)}
                        ORDER BY rank ASC, c.updated_at DESC
                        LIMIT ?
                        """,
                        (fts_query, *params, _candidate_page(limit)),
                    ).fetchall()
            except sqlite3.OperationalError as exc:
                if _is_locked_error(exc) or _is_missing_table_error(exc):
                    return []
                raise
            relevance = _normalize_bm25({int(row[0]): float(row[15]) for row in rows})
            return [_row_to_candidate(row, bm25_score=relevance[int(row[0])]) for row in rows]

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
                (*params, _candidate_page(limit)),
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
        cutoff = cutoff.astimezone(UTC)
    as_of_iso = cutoff.isoformat() if cutoff else None
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    query = str(query or "").strip()
    limit = max(1, min(25, int(limit or 5)))
    symbol = str(symbol or "").strip().upper() or None
    source_type = canonical_source_type(source_type) or None
    cache_key, cached = _cache_lookup(query, symbol, source_type, limit, as_of_iso)
    if cached is not None:
        cached["cache"] = {"hit": True, "key": cache_key}
        return cached

    metrics = get_metrics()
    retrieval = {"version": RETRIEVAL_VERSION, "asOf": as_of_iso, "ftsEnabled": _FTS_ENABLED,
                 "corpusDocuments": metrics["documents"]["count"], "corpusChunks": metrics["documents"]["chunks"]}
    query_vec = _vectorize(query)
    query_tokens = set(_tokenize(query))
    candidates = _fetch_candidates(query, symbol, source_type, limit, as_of_iso)
    if not candidates:
        result = {"query": query, "limit": limit, "count": 0, "results": [],
                  "cache": {"hit": False, "key": cache_key}, "retrieval": retrieval}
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
        source_boost = 0.06 if candidate.get("sourceType") in {"news", "market_event"} else 0.03
        bm25 = candidate.get("bm25")
        if bm25 is not None:
            # T-194: BM25 relevance (normalized to this query's best hit) leads; the hashed vector is only a
            # tie-breaker (T-118: on its own it is close to random).
            score = (
                bm25 * 0.55
                + lexical_overlap * 0.12
                + freshness * 0.12
                + vector_score * 0.03
                + symbol_boost
                + source_boost
            )
        else:
            # No FTS query (stopwords only) or FTS5 unavailable: the earlier blend.
            score = (
                vector_score * 0.38
                + lexical_overlap * 0.28
                + freshness * 0.16
                + symbol_boost
                + source_boost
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

    # Committee 5 Oct F8-4 + T-2493: one story published under several ids, feeds or source-type names takes one top-k
    # slot: the same canonical URL, or the same headline within DUPLICATE_WINDOW_HOURS (store.same_story).
    ranked: list[dict] = []
    seen: list[dict] = []   # dropped copies count too: A~B by headline and B~C by URL make C a copy of A
    for item in sorted(grouped.values(), key=lambda item: item["score"], reverse=True):
        copy = any(same_story(item, other) for other in seen)
        seen.append(item)
        if not copy:
            ranked.append(item)
    results = ranked[:limit]
    payload = {"query": query, "limit": limit, "count": len(results), "results": results,
               "cache": {"hit": False, "key": cache_key}, "retrieval": retrieval}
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
    if source_type:   # T-2493: a type means its old names too
        type_sql, type_params = _type_filter("source_type", source_type)
        where.append(type_sql)
        params.extend(type_params)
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
                "sourceType": canonical_source_type(row[1]),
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


# T-1415: both are index seeks (idx_rag_documents_seen / idx_rag_documents_indexed_at); keep the expressions as the
# indexes spell them.
LATEST_ACTIVITY_SQL = "SELECT MAX(COALESCE(NULLIF(last_seen_at,''), updated_at)) FROM rag_documents"
INDEXED_SINCE_SQL = "SELECT COUNT(1) FROM rag_documents WHERE indexed_at >= ?"


def get_metrics() -> dict:
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    _LATEST_SQL = LATEST_ACTIVITY_SQL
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
        "service": "aiad-knowledge",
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
        indexed_at = indexed_at.replace(tzinfo=UTC)
    return max(0, int((datetime.now(UTC) - indexed_at).total_seconds()))


# ---- T-2143: the index refresh (after-close chain job knowledge_refresh) and the index state on the AI page ----
# Retrieval is FTS5 BM25 plus 64-slot hashed token vectors, both computed on the CPU at ingest; there is no learned
# embedding model, so the refresh needs no GPU. It repairs what ingest can leave behind (chunks missing from the FTS
# index after a locked write, FTS rows whose chunk is gone), merges the FTS segments ('optimize'), drops expired
# query-cache rows and records one run.
INDEX_ENGINE = "FTS5 BM25 + hashed token vectors (CPU; no learned embedding model)"
INDEX_RUNS_KEPT = 200


def _newest_published(conn: sqlite3.Connection, now_iso: str) -> str | None:
    # a story dated after now is a feed error, never "the newest document"
    row = conn.execute("SELECT MAX(published_at) FROM rag_documents WHERE published_at != '' AND published_at <= ?",
                       (now_iso,)).fetchone()
    return row[0] if row and row[0] else None


def refresh_index(now: datetime | None = None) -> dict:
    """Bring the search index in line with the stored chunks and record the run. Never deletes a document."""
    started = datetime.now(UTC)
    at = (now or started).astimezone(UTC)
    if not _ensure_db():
        return {"status": "LOCKED", "at": at.isoformat(), "reason": "the knowledge store is locked"}
    with _DB_LOCK, _connect_db(timeout=30.0) as conn:
        added = removed = 0
        if _FTS_ENABLED:
            added = conn.execute("""INSERT INTO rag_chunks_fts(rowid, chunk_text, title, symbol, source_type, source_name,
                url, published_at) SELECT c.chunk_id, c.chunk_text, d.title, c.symbol, c.source_type, c.source_name,
                c.url, c.published_at FROM rag_chunks c JOIN rag_documents d ON d.document_id = c.document_id
                WHERE c.chunk_id NOT IN (SELECT rowid FROM rag_chunks_fts)""").rowcount
            removed = conn.execute("DELETE FROM rag_chunks_fts WHERE rowid NOT IN (SELECT chunk_id FROM rag_chunks)").rowcount
            conn.execute("INSERT INTO rag_chunks_fts(rag_chunks_fts) VALUES('optimize')")
        revisions = _sync_revision_index(conn)   # T-2493: any revision the point-in-time index lacks (repair)
        expired = conn.execute("DELETE FROM rag_query_cache WHERE expires_at < ?", (at.isoformat(),)).rowcount
        docs = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(1) FROM rag_chunks").fetchone()[0]
        result = {"status": "OK", "documents": int(docs), "chunks": int(chunks), "fts_added": int(max(0, added)),
                  "fts_removed": int(max(0, removed)), "cache_expired": int(max(0, expired)),
                  "revisions_indexed": int(revisions),
                  "newest_document_at": _newest_published(conn, at.isoformat()), "fts_enabled": _FTS_ENABLED,
                  "engine": INDEX_ENGINE, "device": "cpu",
                  "seconds": round((datetime.now(UTC) - started).total_seconds(), 2)}
        conn.execute("INSERT OR REPLACE INTO rag_index_runs VALUES (?, ?, ?)",
                     (at.isoformat(), result["status"], json.dumps(result, sort_keys=True)))
        conn.execute("DELETE FROM rag_index_runs WHERE run_at NOT IN "
                     "(SELECT run_at FROM rag_index_runs ORDER BY run_at DESC LIMIT ?)", (INDEX_RUNS_KEPT,))
        conn.commit()
    return {"at": at.isoformat(), **result}


def index_runs(limit: int = 20) -> list[dict]:
    """The newest index refresh runs, newest first: [{at, status, ...result}]."""
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
        rows = conn.execute("SELECT run_at, result_json FROM rag_index_runs ORDER BY run_at DESC LIMIT ?",
                            (max(1, int(limit)),)).fetchall()
    return [{"at": at, **json.loads(raw)} for at, raw in rows]


def index_state(now: datetime | None = None) -> dict:
    """What the AI page shows about the index: the newest document's own date and the last refresh."""
    at = (now or datetime.now(UTC)).astimezone(UTC)
    _ensure_db(timeout=_DB_READ_TIMEOUT_SECONDS)
    with _connect_db(timeout=_DB_READ_TIMEOUT_SECONDS) as conn:
        newest = _newest_published(conn, at.isoformat())
        last = conn.execute("SELECT run_at, status, result_json FROM rag_index_runs ORDER BY run_at DESC LIMIT 1").fetchone()
    refresh = json.loads(last[2]) if last else {}
    return {"engine": INDEX_ENGINE, "device": "cpu", "fts_enabled": _FTS_ENABLED, "newest_document_at": newest,
            "last_refresh_at": last[0] if last else None, "last_refresh_status": last[1] if last else "NO_RUNS",
            "last_refresh_seconds": refresh.get("seconds"),
            "last_refresh_fixed": (refresh.get("fts_added", 0) + refresh.get("fts_removed", 0)) if last else None}


def purge_source_type(source_type: str) -> dict:
    """Remove current documents of one source type (e.g. a host's rebuilt snapshots).

    Immutable revisions are kept, so point-in-time answers for earlier dates stay reproducible.
    """
    source_type = str(source_type or "").strip().lower()
    if not source_type or not _ensure_db():
        return {"sourceType": source_type, "documents": 0, "locked": not source_type}
    with _DB_LOCK, _connect_db() as conn:
        ids = [row[0] for row in conn.execute("SELECT chunk_id FROM rag_chunks WHERE source_type = ?", (source_type,))]
        if _FTS_ENABLED:
            conn.executemany("DELETE FROM rag_chunks_fts WHERE rowid = ?", [(int(i),) for i in ids])
        conn.execute("DELETE FROM rag_chunks WHERE source_type = ?", (source_type,))
        deleted = conn.execute("DELETE FROM rag_documents WHERE source_type = ?", (source_type,)).rowcount
        _bump(conn, "base", "all")   # T-2493: every live search may have read these documents
        conn.commit()
    return {"sourceType": source_type, "documents": int(deleted or 0), "chunks": len(ids)}


def import_from_sqlite(source_path: str, *, merge: bool = False) -> dict:
    """Copy a host's existing knowledge tables (same schema, e.g. MIA's news.db) into the AIAD store.
    The source is opened read-only and never modified. Without ``merge`` the store must be empty and
    revisions, documents and chunks keep their identities. With ``merge`` only documents AIAD does not
    already have (by document id or source key) are added — AIAD's own copy wins, being the newer one —
    with their revision history; their chunks get new chunk ids so nothing collides. Point-in-time
    answers for existing documents are unchanged."""
    if not _ensure_db():
        raise RuntimeError("knowledge store is locked")
    with _DB_LOCK, _connect_db() as conn:
        existing = conn.execute("SELECT COUNT(1) FROM rag_documents").fetchone()[0]
        if existing and not merge:
            raise RuntimeError("AI knowledge store is not empty; use --merge to add only missing documents")
        conn.execute("ATTACH DATABASE ? AS src", (f"file:{source_path}?mode=ro",))

        def shared(table, drop=()):
            cols = [r[1] for r in conn.execute(f"PRAGMA src.table_info({table})")]
            mine = {r[1] for r in conn.execute(f"PRAGMA main.table_info({table})")}
            return ", ".join(c for c in cols if c in mine and c not in drop)

        counts = {"documents_before": existing}
        conn.execute("CREATE TEMP TABLE import_ids (document_id TEXT PRIMARY KEY)")
        conn.execute("""INSERT INTO import_ids SELECT s.document_id FROM src.rag_documents s
            WHERE NOT EXISTS (SELECT 1 FROM main.rag_documents m
                              WHERE m.document_id = s.document_id OR m.source_key = s.source_key)""")
        cols = shared("rag_documents")
        if cols:
            conn.execute(f"""INSERT OR IGNORE INTO main.rag_documents ({cols})
                SELECT {cols} FROM src.rag_documents WHERE document_id IN (SELECT document_id FROM import_ids)""")
        cols = shared("rag_revisions")
        if cols:
            conn.execute(f"""INSERT OR IGNORE INTO main.rag_revisions ({cols})
                SELECT {cols} FROM src.rag_revisions WHERE document_id IN (SELECT document_id FROM import_ids)""")
        cols = shared("rag_chunks", drop=() if not existing else ("chunk_id",))
        if cols:
            conn.execute(f"""INSERT OR IGNORE INTO main.rag_chunks ({cols})
                SELECT {cols} FROM src.rag_chunks WHERE document_id IN (SELECT document_id FROM import_ids)
                ORDER BY {"chunk_id" if "chunk_id" in shared("rag_chunks") else "document_id"}""")
        counts["documents_added"] = conn.execute("SELECT COUNT(1) FROM import_ids").fetchone()[0]
        counts["documents_skipped"] = conn.execute("SELECT COUNT(1) FROM src.rag_documents").fetchone()[0] - counts["documents_added"]
        for table in ("rag_documents", "rag_revisions", "rag_chunks"):
            counts[table] = conn.execute(f"SELECT COUNT(1) FROM main.{table}").fetchone()[0]
        conn.execute("DROP TABLE import_ids")
        conn.commit()
        conn.execute("DETACH DATABASE src")
        if _FTS_ENABLED:
            conn.execute("DELETE FROM rag_chunks_fts")
            conn.execute("""INSERT INTO rag_chunks_fts(rowid, chunk_text, title, symbol, source_type, source_name, url, published_at)
                SELECT c.chunk_id, c.chunk_text, d.title, c.symbol, c.source_type, c.source_name, c.url, c.published_at
                FROM rag_chunks c JOIN rag_documents d ON d.document_id = c.document_id""")
        _sync_revision_index(conn)   # T-2493: imported revisions join the point-in-time index
        _bump(conn, "base", "all")   # imported revisions can be available in the past: every cached answer is old
        conn.commit()
    return counts
