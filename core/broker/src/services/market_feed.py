import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Callable

from src.services.wealth_db import db_path as _shared_db_path
from src.services.wealth_db import connect_db as _shared_connect_db
from src.services.wealth_db import DB_WRITE_LOCK as _DB_WRITE_LOCK
from src.services.market_config import (
    get_india_feed_queries,
    get_keyword_ticker_map,
    FACTOR_RULES,
    GLOBAL_IMPACT_QUERIES,
)
from src.core.numbers import finite_or
from src.services.news_writer import server_writes as _server_writes


def _google_rss_url(query: str, hl: str, gl: str, ceid: str) -> str:
    encoded = urllib.parse.quote_plus(query)
    return f"https://news.google.com/rss/search?q={encoded}&hl={hl}&gl={gl}&ceid={ceid}"


# Direct RSS feeds from major Indian financial news publishers (India-first coverage)
_INDIAN_DIRECT_RSS: list[dict] = [
    {"id": "et-markets",     "name": "Economic Times Markets",     "url": "https://economictimes.indiatimes.com/markets/rss.cms",                       "region": "IN"},
    {"id": "et-stocks",      "name": "Economic Times Stocks",      "url": "https://economictimes.indiatimes.com/markets/stocks/rss.cms",                 "region": "IN"},
    {"id": "et-biz",         "name": "Economic Times Business",    "url": "https://economictimes.indiatimes.com/news/economy/rss.cms",                   "region": "IN"},
    {"id": "mc-markets",     "name": "Moneycontrol Markets",       "url": "https://www.moneycontrol.com/rss/marketsnews.xml",                           "region": "IN"},
    {"id": "mc-biz",         "name": "Moneycontrol Business",      "url": "https://www.moneycontrol.com/rss/business.xml",                              "region": "IN"},
    {"id": "bs-markets",     "name": "Business Standard Markets",  "url": "https://www.business-standard.com/rss/markets-106.rss",                      "region": "IN"},
    {"id": "bs-companies",   "name": "Business Standard Companies","url": "https://www.business-standard.com/rss/companies-101.rss",                    "region": "IN"},
    {"id": "mint-markets",   "name": "Mint Markets",               "url": "https://www.livemint.com/rss/markets",                                       "region": "IN"},
    {"id": "mint-companies", "name": "Mint Companies",             "url": "https://www.livemint.com/rss/companies",                                     "region": "IN"},
    {"id": "fe-markets",     "name": "Financial Express Markets",  "url": "https://www.financialexpress.com/market/feed/",                              "region": "IN"},
    {"id": "bl-markets",     "name": "Business Line Markets",      "url": "https://www.thehindubusinessline.com/markets/feeder/default.rss",             "region": "IN"},
    {"id": "bl-stocks",      "name": "Business Line Stocks",       "url": "https://www.thehindubusinessline.com/markets/stock-markets/feeder/default.rss","region": "IN"},
    {"id": "zeebiz-market",  "name": "Zee Business Markets",       "url": "https://zeebiz.com/markets/rss",                                            "region": "IN"},
    {"id": "ndtv-profit",    "name": "NDTV Profit",                "url": "https://feeds.feedburner.com/ndtvprofit-latest",                             "region": "IN"},
]


def _build_free_news_sources() -> list[dict]:
    """Build the RSS source list: Indian direct feeds first, then Google India, then minimal global."""
    # Direct Indian publishers always included
    sources: list[dict] = list(_INDIAN_DIRECT_RSS)
    for i, q in enumerate(get_india_feed_queries(), start=1):
        sources.append({
            "id":     f"google-in-{i:03d}",
            "name":   f"Google India Feed {i:03d}",
            "url":    _google_rss_url(q, hl="en-IN", gl="IN", ceid="IN:en"),
            "region": "IN",
        })
    # Keep a small set of global macro sources for context (RBI policy, US Fed affect Indian markets)
    for i, q in enumerate(GLOBAL_IMPACT_QUERIES, start=1):
        sources.append({
            "id":     f"google-global-{i:03d}",
            "name":   f"Google Global Feed {i:03d}",
            "url":    _google_rss_url(q, hl="en-US", gl="US", ceid="US:en"),
            "region": "GLOBAL",
        })
    return sources


# Built once at module load from the dynamic config (backed by NSE public data).
# Automatically reflects the Nifty 500 stock list after the first cache refresh.
FREE_NEWS_SOURCES: list[dict] = _build_free_news_sources()
KEYWORD_TICKER_MAP: list[tuple[str, str]] = get_keyword_ticker_map()

CACHE_TTL_SECONDS = 120


_state = {
    "items": [],
    "items_by_id": {},
    "source_stats": [],
    "fetch_errors": [],
    "fetched_at": None,
    "last_refresh_ms": 0,
    "last_raw_count": 0,
    "dedupe_mode": "python-heuristic",
    "refresh_count": 0,
    "persisted_rows": 0,
    "source_cursor": 0,
    "last_active_sources": 0,
    "is_refreshing": False,
}

_refresh_lock = threading.Lock()

_ingestion_scheduler_lock = threading.Lock()
_ingestion_scheduler_started = False
_ingestion_event_publisher: Callable[[dict], None] | None = None
_ingestion_scheduler_state = {
    "enabled": os.environ.get("ENABLE_NEWS_INGESTION_SCHEDULER", "1") == "1",
    "running": False,
    "intervalSeconds": max(30, int(os.environ.get("NEWS_INGEST_INTERVAL_SECONDS", str(int(os.environ.get("FETCH_INTERVAL_MINUTES", "15")) * 60)))),
    "lastRunAt": None,
    "nextRunAt": None,
    "lastDurationMs": 0,
    "lastStatus": "idle",
    "lastError": None,
    "runs": 0,
    "publishedEvents": 0,
}


def _active_source_count() -> int:
    configured = int(os.environ.get("ACTIVE_FEED_SOURCES", "0"))
    # Bounded rotating batches: hundreds of company queries must not delay
    # the first global/India snapshot or monopolize the network worker pool.
    if configured == 0:
        return min(24, len(FREE_NEWS_SOURCES))
    return max(1, min(48, len(FREE_NEWS_SOURCES), configured))


def _fetch_workers() -> int:
    configured = int(os.environ.get("FEED_FETCH_WORKERS", "6"))
    return max(2, min(32, configured))


def _source_timeout_seconds() -> int:
    configured = int(os.environ.get("FEED_SOURCE_TIMEOUT_SECONDS", "4"))
    return max(2, min(20, configured))


def configure_ingestion_event_publisher(publisher: Callable[[dict], None] | None) -> None:
    """Register a callback that publishes a MarketIngested payload to EventBus."""
    global _ingestion_event_publisher
    _ingestion_event_publisher = publisher


def news_ingestion_scheduler_state() -> dict:
    return dict(_ingestion_scheduler_state)


def _scheduler_next_run_iso(interval_seconds: int) -> str:
    return datetime.fromtimestamp(time.time() + max(1, interval_seconds), tz=timezone.utc).isoformat()


def _news_ingestion_scheduler_loop() -> None:
    interval_seconds = int(_ingestion_scheduler_state.get("intervalSeconds") or 900)
    _ingestion_scheduler_state["running"] = True
    _ingestion_scheduler_state["lastStatus"] = "running"
    _ingestion_scheduler_state["nextRunAt"] = _scheduler_next_run_iso(interval_seconds)
    while True:
        started = time.time()
        _ingestion_scheduler_state["lastError"] = None
        try:
            started_refresh = start_news_refresh()
            if started_refresh:
                while _state.get("is_refreshing", False):
                    time.sleep(0.25)
            ingestion = list_news(
                region="IN",
                large_only=False,
                include_us_macro=True,
                min_sources=1,
                offset=0,
                limit=200,
                force=False,
            ).get("ingestion", {})
            if ingestion.get("sourceCount", 0) > 0:
                _ingestion_scheduler_state["lastStatus"] = "ok"
            else:
                _ingestion_scheduler_state["lastStatus"] = "error"
                errors = ingestion.get("errors") or []
                _ingestion_scheduler_state["lastError"] = (
                    str(errors[0].get("error") or errors[0].get("source") or "No news sources responded")[:220]
                    if errors
                    else "No news sources responded"
                )
        except Exception as exc:
            _ingestion_scheduler_state["lastStatus"] = "error"
            _ingestion_scheduler_state["lastError"] = str(exc)[:220]
        finally:
            elapsed = int((time.time() - started) * 1000)
            _ingestion_scheduler_state["lastRunAt"] = datetime.now(timezone.utc).isoformat()
            _ingestion_scheduler_state["lastDurationMs"] = elapsed
            _ingestion_scheduler_state["runs"] = int(_ingestion_scheduler_state.get("runs") or 0) + 1
            _ingestion_scheduler_state["nextRunAt"] = _scheduler_next_run_iso(interval_seconds)
            sleep_for = max(5, interval_seconds - max(1, int((time.time() - started))))
            time.sleep(sleep_for)


def start_news_ingestion_scheduler() -> bool:
    """The ROLLBACK writer only (T-1159): AIAD owns news unless MARKETMIND_NEWS_WRITER=server."""
    global _ingestion_scheduler_started
    if not _server_writes():
        _ingestion_scheduler_state["enabled"] = False
        _ingestion_scheduler_state["running"] = False
        _ingestion_scheduler_state["lastStatus"] = "aiad-writer"
        return False
    if not bool(_ingestion_scheduler_state.get("enabled", True)):
        _ingestion_scheduler_state["running"] = False
        _ingestion_scheduler_state["lastStatus"] = "disabled"
        return False
    with _ingestion_scheduler_lock:
        if _ingestion_scheduler_started:
            return False
        _ingestion_scheduler_started = True
        thread = threading.Thread(
            target=_news_ingestion_scheduler_loop,
            daemon=True,
            name="market-news-ingestion-scheduler",
        )
        thread.start()
        return True


def _select_active_sources() -> list[dict]:
    total = len(FREE_NEWS_SOURCES)
    if total == 0:
        return []

    active = _active_source_count()
    cursor = _state.get("source_cursor", 0) % total

    global_sources = [source for source in FREE_NEWS_SOURCES if source['region'] == 'GLOBAL']
    india_sources = [source for source in FREE_NEWS_SOURCES if source['region'] != 'GLOBAL']
    global_count = min(len(global_sources), max(1, active // 3)) if global_sources else 0
    selected = [global_sources[(cursor + idx) % len(global_sources)] for idx in range(global_count)]
    selected += [india_sources[(cursor + idx) % len(india_sources)]
                 for idx in range(min(len(india_sources), active - global_count))]

    _state["source_cursor"] = (cursor + active) % total
    return selected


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


_ensure_db_done = False
_ensure_db_lock = threading.Lock()


def _news_history_retention_days() -> int:
    """Positive NEWS_HISTORY_DAYS prunes old snapshots; unset, invalid or non-positive keeps them all."""
    try:
        days = int(os.environ.get("NEWS_HISTORY_DAYS", "0"))
    except (TypeError, ValueError):
        return 0
    return days if days > 0 else 0

def _ensure_db() -> None:
    global _ensure_db_done
    if _ensure_db_done:
        return
    with _ensure_db_lock:
        if _ensure_db_done:
            return
        path = _db_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _DB_WRITE_LOCK:
            with _connect_db() as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS news_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        item_id TEXT NOT NULL,
                        captured_at TEXT NOT NULL,
                        capture_date TEXT NOT NULL,
                        title TEXT NOT NULL,
                        region TEXT NOT NULL,
                        signal TEXT NOT NULL,
                        confidence REAL NOT NULL,
                        rank_score REAL NOT NULL,
                        source_count INTEGER NOT NULL,
                        ticker_tags TEXT NOT NULL DEFAULT '',
                        ai_summary TEXT NOT NULL DEFAULT '',
                        payload_json TEXT NOT NULL,
                        UNIQUE(item_id, capture_date)
                    )
                    """
                )
                # Add columns to existing DBs that were created before this migration
                for col, typedef in [
                    ("ticker_tags", "TEXT NOT NULL DEFAULT ''"),
                    ("ai_summary",  "TEXT NOT NULL DEFAULT ''"),
                ]:
                    try:
                        conn.execute(f"ALTER TABLE news_history ADD COLUMN {col} {typedef}")
                    except Exception:
                        pass  # column already exists
                # the 72 h hydrate / newest-N reads and the retention DELETE all filter and sort on
                # (captured_at, id); without this index they scanned and sorted every row of the 88k-row table.
                conn.execute(
                    "CREATE INDEX IF NOT EXISTS idx_news_history_captured ON news_history(captured_at, id)"
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS ingestion_runs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        run_at TEXT NOT NULL,
                        source_ok_count INTEGER NOT NULL,
                        source_total_count INTEGER NOT NULL,
                        total_raw_fetched INTEGER NOT NULL,
                        total_processed INTEGER NOT NULL,
                        error_count INTEGER NOT NULL
                    )
                    """
                )
                conn.commit()
        _ensure_db_done = True


def _persist_snapshot(items: list[dict], stats: list[dict], errors: list[dict]) -> None:
    _ensure_db()
    now_iso = datetime.now(timezone.utc).isoformat()
    capture_date = now_iso[:10]

    for attempt in range(5):
        try:
            with _DB_WRITE_LOCK:
                with _connect_db() as conn:
                    for item in items:
                        ticker_tags = _stored_ticker_tags(item)

                        conn.execute(
                            """
                            INSERT OR IGNORE INTO news_history
                            (item_id, captured_at, capture_date, title, region, signal, confidence, rank_score, source_count, ticker_tags, payload_json)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item.get("id", ""),
                                now_iso,
                                capture_date,
                                item.get("title", ""),
                                item.get("region", "GLOBAL"),
                                item.get("signal", "HOLD"),
                                float(item.get("confidence") or 0),
                                finite_or(item.get("rankScore"), 0),
                                int(item.get("verification", {}).get("sourceCount", 0)),
                                ticker_tags,
                                json.dumps(item, ensure_ascii=True),
                            ),
                        )

                    retention_days = _news_history_retention_days()
                    if retention_days > 0:
                        cutoff = (datetime.now(timezone.utc) - timedelta(days=retention_days)).isoformat()
                        conn.execute("DELETE FROM news_history WHERE captured_at < ?", (cutoff,))

                    conn.execute(
                        """
                        INSERT INTO ingestion_runs
                        (run_at, source_ok_count, source_total_count, total_raw_fetched, total_processed, error_count)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            now_iso,
                            len([s for s in stats if s.get("ok")]),
                            len(stats),
                            _state.get("last_raw_count", 0),
                            len(items),
                            len(errors),
                        ),
                    )
                    conn.commit()
            return
        except sqlite3.OperationalError as exc:
            locked = "database is locked" in str(exc).lower()
            if not locked or attempt == 4:
                raise
            time.sleep(0.5 * (attempt + 1))


def _db_size_bytes() -> int:
    path = _db_path()
    if not os.path.exists(path):
        return 0
    return int(os.path.getsize(path))


def _db_total_records() -> int:
    try:
        _ensure_db()
        with _connect_db() as conn:
            row = conn.execute("SELECT COUNT(1) FROM news_history").fetchone()
        return int(row[0]) if row else 0
    except Exception:
        return 0


def stored_as_of() -> str | None:
    """When the newest stored headline was captured (T-1159: the age of the read-only fallback). None = no store."""
    try:
        _ensure_db()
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
        # Short timeout: scanner stats are non-critical; don't block /ai/metrics.
        conn = _connect_db(timeout=3)
        try:
            conn.execute("PRAGMA busy_timeout=3000")
            universe = conn.execute("SELECT COUNT(1) FROM ticker_universe WHERE active=1").fetchone()
            alerts = conn.execute("SELECT COUNT(1) FROM ticker_alerts").fetchone()
            last_scan = conn.execute(
                "SELECT MAX(last_analyzed_at) FROM ticker_universe"
            ).fetchone()
        finally:
            conn.close()
        return {
            "universeSymbols": int(universe[0]) if universe else 0,
            "totalAlerts": int(alerts[0]) if alerts else 0,
            "lastScanAt": last_scan[0] if last_scan else None,
        }
    except Exception:
        return {"universeSymbols": 0, "totalAlerts": 0, "lastScanAt": None}


def _hydrate_state_from_db(limit: int = 500) -> bool:
    try:
        _ensure_db()
        # This is a "serve something fast" read path used on cold start / from
        # request threads. It must never block the caller behind the default
        # 30s busy_timeout while a background refresh cycle is mid-write —
        # fail fast instead and let the caller fall back to the in-memory
        # (possibly empty) state while the background refresh completes.
        conn = _connect_db(timeout=3)
        try:
            try:
                conn.execute("PRAGMA busy_timeout=3000")
            except sqlite3.OperationalError:
                pass
            # Only hydrate items captured within the last 72 hours so we never
            # serve month-old archived articles on cold start.
            rows = conn.execute(
                """
                SELECT payload_json
                FROM news_history
                WHERE captured_at >= strftime('%Y-%m-%dT%H:%M:%fZ', datetime('now', '-72 hours'))
                ORDER BY captured_at DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
            # If nothing recent in DB, also try without the age filter so we
            # at least show something while the background refresh runs.
            if not rows:
                rows = conn.execute(
                    """
                    SELECT payload_json
                    FROM news_history
                    ORDER BY captured_at DESC, id DESC
                    LIMIT ?
                    """,
                    (min(limit, 100),),
                ).fetchall()
        finally:
            conn.close()

        if not rows:
            return False

        items = []
        seen_ids = set()
        for row in rows:
            try:
                item = json.loads(row[0])
                item_id = str(item.get("id", "")).strip()
                if not item_id or item_id in seen_ids:
                    continue
                seen_ids.add(item_id)
                items.append(item)
            except Exception:
                continue

        if not items:
            return False

        items.sort(key=_newest_first_key, reverse=True)
        _state["items"] = items
        _state["items_by_id"] = {item.get("id"): item for item in items if item.get("id")}
        _state["persisted_rows"] = _db_total_records()
        _state["fetched_at"] = time.time()
        return True
    except Exception:
        return False


def _sanitize_text(value: str, max_len: int = 500) -> str:
    text = html.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if max_len and len(text) > max_len:
        return text[: max_len - 3] + "..."
    return text


def _sanitize_link(value: str, max_len: int = 800) -> str:
    """An article link: the one absolute http(s) URL, or "" (T-2502: _sanitize_text strips URLs from prose, so every
    link run through it came out empty). Any other scheme (javascript:, data:, a relative path), a URL with spaces or
    one longer than max_len is dropped, never shortened into a different address."""
    link = html.unescape(str(value or "")).strip()
    try:
        parts = urllib.parse.urlsplit(link)
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc or re.search(r"[\s<>\"]", link) \
            or len(link) > max_len:
        return ""
    return link


def _normalize(value: str) -> str:
    return re.sub(r"\s+", " ", str(value or "").strip().lower())


def _split_google_headline(title: str) -> tuple[str, str]:
    parts = str(title or "").split(" - ")
    if len(parts) < 2:
        return str(title or ""), ""
    return " - ".join(parts[:-1]).strip(), parts[-1].strip()


def _infer_region(source_region: str, body: str) -> str:
    n = _normalize(body)
    if re.search(r"nifty|sensex|bank nifty|nse|bse|rbi|india|rupee|fii|dii", n):
        return "IN"
    if re.search(r"nasdaq|s&p|federal reserve|fed|wall street|dow", n):
        return "US"
    return source_region or "GLOBAL"


def _infer_market_cap_bucket(region: str, tickers: list[str], body: str) -> str:
    n = _normalize(body)
    if region == "US" and re.search(r"fed|inflation|treasury|yield|tariff|macro", n):
        return "MACRO"
    if any(t in {"RELIANCE", "HDFCBANK", "ICICIBANK", "INFY", "TCS", "SBIN"} for t in tickers):
        return "LARGE"
    if region == "US":
        return "MACRO"
    return "LARGE"


# T-1882: a short company name followed by one of these words names a different company ("SBI Securities" is a broker,
# not SBIN). The same words as AIAD's collector._OTHER_ENTITY (pinned by tagger_cases_v1.json).
_OTHER_ENTITY = re.compile(r"\s+(securities|life|cards?|mutual funds?|mf|amc|general insurance|capital|power|"
                           r"infrastructure|infra|home finance|asset management|caps|foundation|funds?)(?![a-z0-9])")


def _infer_tickers(body: str) -> list[str]:
    """NSE symbols named in a story, in the order they appear: the same rule as AIAD's collector._infer_tickers (both
    pinned by ai/tests/fixtures/news/tagger_cases_v1.json). Aliases such as "LT" and asset names such as "gold" must
    be whole tokens or phrases (substring matching tagged "LT" in "results" and gold in "golden"); the longest name
    wins its words, so "mahindra" inside an already matched "tech mahindra" tags nothing more (T-1485 / T-1889)."""
    n = _normalize(body)
    taken: list[tuple[int, int]] = []
    found: list[tuple[int, str]] = []
    for needle, ticker in sorted(KEYWORD_TICKER_MAP, key=lambda kv: len(kv[0]), reverse=True):
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(needle)}(?![a-z0-9])", n):
            if any(m.start() < end and start < m.end() for start, end in taken):
                continue
            taken.append((m.start(), m.end()))
            if _OTHER_ENTITY.match(n, m.end()):
                continue
            found.append((m.start(), ticker))
    return list(dict.fromkeys(t for _, t in sorted(found)))[:8]


def _stored_ticker_tags(item: dict) -> str:
    """The news_history ticker_tags column: the item's own tickers, else the one tagger on its title (T-1889: this was
    a second, raw-substring tagger that tagged LT in "results" and M&M in "Tech Mahindra")."""
    tickers = item.get("tickers") or _infer_tickers(item.get("title", ""))
    return ",".join(sorted(set(tickers)))


def _infer_factors(body: str) -> list[str]:
    n = _normalize(body)
    out = []
    for factor, words in FACTOR_RULES:
        if any(word in n for word in words):
            out.append(factor)
    return list(dict.fromkeys(out))


def _similarity(a: str, b: str) -> float:
    ta = set(_normalize(a).split())
    tb = set(_normalize(b).split())
    if not ta or not tb:
        return 0.0
    inter = len(ta.intersection(tb))
    return inter / max(len(ta), len(tb))


def _canonical_tokens(title: str) -> set[str]:
    stop = {
        "the",
        "and",
        "for",
        "with",
        "from",
        "today",
        "plan",
        "fund",
        "funds",
        "index",
        "launches",
        "launch",
        "opens",
        "open",
        "details",
        "explained",
        "overview",
        "performance",
        "portfolio",
    }
    words = re.findall(r"[a-z0-9]+", _normalize(title))
    return {w for w in words if len(w) >= 4 and w not in stop}


def _title_match(a: dict, b: dict) -> bool:
    sim = _similarity(a.get("title", ""), b.get("title", ""))
    if sim >= 0.66:
        return True

    ta = _canonical_tokens(a.get("title", ""))
    tb = _canonical_tokens(b.get("title", ""))
    if not ta or not tb:
        return False

    inter = len(ta.intersection(tb))
    min_len = min(len(ta), len(tb))
    if min_len == 0:
        return False
    overlap = inter / min_len
    return inter >= 3 and overlap >= 0.6


def _compute_rank(source_count: int, published_at_iso: str) -> float:
    source_score = min(24, source_count * 6)

    try:
        published_ts = datetime.fromisoformat(published_at_iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        published_ts = time.time()

    age_hours = max(0.0, (time.time() - published_ts) / 3600.0)
    freshness = max(0.0, 16 - min(16, age_hours * 1.2))
    return round(source_score + freshness, 2)


def _fetch_source(source: dict) -> tuple[list[dict], dict, list[dict]]:
    errors = []
    request = urllib.request.Request(
        source["url"],
        headers={"User-Agent": "MarketMindFeed/1.0", "Accept": "application/rss+xml, application/xml, text/xml, */*"},
    )
    with urllib.request.urlopen(request, timeout=_source_timeout_seconds()) as response:
        content = response.read()

    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError('Publisher returned invalid RSS/Atom XML (possibly HTML)') from exc
    # Atom publishers often namespace all their tags.
    for element in root.iter():
        element.tag = element.tag.rsplit('}', 1)[-1]
    entries = root.findall(".//item") + root.findall(".//entry")
    if not entries:
        raise ValueError('Publisher returned XML with no RSS/Atom articles')

    raw_items = []
    for idx, entry in enumerate(entries[:40]):
        title = _sanitize_text("".join(entry.findtext("title", default="")), 260)
        description = _sanitize_text(entry.findtext("description", default="") or entry.findtext("summary", default=""), 500)
        link_node = entry.find('link')
        link = _sanitize_link(entry.findtext("link", default="") or
            (link_node.get('href', '') if link_node is not None else '') or entry.findtext("id", default=""))
        pub = (
            entry.findtext("pubDate", default="")
            or entry.findtext("published", default="")
            or entry.findtext("updated", default="")
            or ""
        )
        try:
            if pub and "," in pub:
                pub_iso = parsedate_to_datetime(pub).astimezone(timezone.utc).isoformat()
            else:
                pub_iso = datetime.fromisoformat(pub.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
        except Exception:
            pub_iso = ""  # Unknown publication time must not look fresh.

        headline, publisher = (title, "")
        if "google" in source["id"] or "news.google.com" in source["url"]:
            headline, publisher = _split_google_headline(title)

        body_text = f"{headline} {description}"
        tickers = _infer_tickers(body_text)
        factors = _infer_factors(body_text)
        region = _infer_region(source["region"], body_text)

        stable_key = f"{source['id']}|{headline}|{link}|{idx}"
        item_id = "raw-" + hashlib.sha1(stable_key.encode("utf-8")).hexdigest()[:16]

        source_list = [source["name"]]
        if publisher:
            source_list.append(publisher)

        # Use independent publisher/source evidence for verification counts.
        source_evidence = [publisher.strip()] if publisher else [source["name"]]

        raw_items.append(
            {
                "id": item_id,
                "title": headline or title,
                "description": description or "No summary provided by source.",
                "link": link,
                "source": source["name"],
                "supportingSources": source_list,
                "sourceEvidence": source_evidence,
                "sourceId": source["id"],
                "publishedAt": pub_iso,
                "region": region,
                "tickers": tickers,
                "macroFactors": factors,
                "marketCapBucket": _infer_market_cap_bucket(region, tickers, body_text),
            }
        )

    stats = {
        "sourceId": source["id"],
        "source": source["name"],
        "region": source["region"],
        "totalFetched": len(raw_items),
        "ok": True,
    }

    return raw_items, stats, errors


def _build_clusters(raw_items: list[dict]) -> list[list[dict]]:
    used = [False] * len(raw_items)
    clusters = []
    for i, anchor in enumerate(raw_items):
        if used[i]:
            continue
        group = [anchor]
        used[i] = True
        for j in range(i + 1, len(raw_items)):
            if used[j]:
                continue
            if _title_match(anchor, raw_items[j]):
                used[j] = True
                group.append(raw_items[j])
        clusters.append(group)
    return clusters


def _build_item(cluster: list[dict], min_sources: int) -> dict | None:
    if not cluster:
        return None
    rep = cluster[0]

    # Count independent origin evidence, not aggregator feed + publisher pair from same item.
    source_set = list(dict.fromkeys([s for story in cluster for s in story.get("sourceEvidence", [story.get("source", "")]) if s]))
    if len(source_set) < min_sources:
        return None

    display_sources = list(
        dict.fromkeys(
            [
                s
                for story in cluster
                for s in story.get("supportingSources", story.get("sourceEvidence", [story.get("source", "")]))
                if s
            ]
        )
    )

    all_tickers = list(dict.fromkeys([t for story in cluster for t in story.get("tickers", [])]))
    all_factors = list(dict.fromkeys([f for story in cluster for f in story.get("macroFactors", [])]))

    # News is information, never a trading recommendation or success probability.
    signal, confidence = "INFORMATION", None
    rank = _compute_rank(len(source_set), rep.get("publishedAt", ""))

    factor_text = all_factors[:2]
    factor_label = ", ".join([f.replace("-", " ") for f in factor_text]) if factor_text else "no strong macro trigger"
    why = f"Reported by {len(source_set)} source(s). Topic tags: {factor_label}. Source count is not independent fact verification."
    from src.services.news_context import india_channels

    return {
        "id": rep["id"],
        "title": rep["title"],
        "description": rep["description"],
        "source": " | ".join(display_sources),
        "url": rep.get("link"),
        "publishedAt": rep.get("publishedAt"),
        "signal": signal,
        "confidence": confidence,
        "tickers": all_tickers,
        "region": rep.get("region", "GLOBAL"),
        "marketCapBucket": rep.get("marketCapBucket", "LARGE"),
        "sectors": ["Macro"],
        "macroFactors": all_factors,
        "indiaImpact": india_channels(rep['title'], rep['description']),
        "verification": {
            "verified": False,
            "sources": source_set,
            "sourceCount": len(source_set),
            "clusterSize": len(cluster),
        },
        "rankScore": rank,
        "whyThisCall": why,
        "aiPreview": {
            "model": "NOT_RUN",
            "runId": "",
            "keyTakeaways": [
                f"We checked {len(source_set)} sources for this story: {', '.join(source_set)}.",
                "Informational coverage; possible India effects require confirmation from market data.",
            ],
        },
    }


def _build_market_mood(items: list[dict]) -> dict:
    counts = {}
    for item in items:
        for factor in item.get("macroFactors", []):
            counts[factor] = counts.get(factor, 0) + 1

    top = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:6]
    factors = [{"factor": k, "count": v} for k, v in top]

    risk_on = sum(v for k, v in top if "relaxation" in k)
    risk_off = sum(v for k, v in top if k in {"risk-aversion", "market-swing", "fed-path"})
    bias = "balanced"
    if risk_on > risk_off:
        bias = "risk-on"
    elif risk_off > risk_on:
        bias = "risk-off"

    return {"bias": bias, "topFactors": factors}


def _run_refresh_cycle() -> None:
    if not _server_writes():   # T-1159: AIAD is the news writer; this store is read-only evidence now
        return
    started = time.time()
    _state['refresh_started_at'] = started
    _state['sources_completed'] = 0
    raw_items = []
    stats = []
    errors = []

    active_sources = _select_active_sources()
    _state["last_active_sources"] = len(active_sources)

    # Per-source timeout gives each individual fetch up to _source_timeout_seconds().
    # The overall executor timeout (workers * per-source-timeout + headroom) ensures
    # the cycle always terminates even if some sources stall past their socket timeout
    # (e.g. slow DNS resolution on Windows that bypasses the socket-level timeout).
    per_source_timeout = _source_timeout_seconds()
    workers = _fetch_workers()
    overall_timeout = per_source_timeout * max(2, (len(active_sources) // workers) + 1) + 10

    executor = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {executor.submit(_fetch_source, source): source for source in active_sources}
        try:
            completed_iter = as_completed(futures, timeout=overall_timeout)
            for future in completed_iter:
                source = futures[future]
                try:
                    items, st, errs = future.result(timeout=per_source_timeout + 1)
                    raw_items.extend(items)
                    stats.append(st)
                    errors.extend(errs)
                    # First successful publisher can populate the cold-start page
                    # while slower sources continue fetching in this worker.
                    if items and not _state['items']:
                        interim = [built for cluster in _build_clusters(raw_items)
                                   if (built := _build_item(cluster, min_sources=1))]
                        interim.sort(key=_newest_first_key, reverse=True)
                        _state['items'] = interim
                        _state['items_by_id'] = {item['id']: item for item in interim}
                        _state['source_stats'] = list(stats)
                        _state['fetched_at'] = time.time()
                except Exception as exc:
                    stats.append({"sourceId": source["id"], "source": source["name"], "region": source["region"], "totalFetched": 0, "ok": False})
                    errors.append({"source": source["name"], "error": str(exc)})
                _state['source_stats'] = list(stats)
                _state['fetch_errors'] = list(errors)
                _state['sources_completed'] = len(stats)
        except Exception:
            # as_completed timed out — cancel remaining and record them as errors
            for future, source in futures.items():
                if not future.done():
                    future.cancel()
                    stats.append({"sourceId": source["id"], "source": source["name"], "region": source["region"], "totalFetched": 0, "ok": False})
                    errors.append({"source": source["name"], "error": "fetch_timeout_cancelled"})
    finally:
        executor.shutdown(wait=False, cancel_futures=True)

    clusters = _build_clusters(raw_items)
    processed = []
    for cluster in clusters:
        # Accept single-source stories — we already show source count in UI.
        # Higher thresholds are enforced at query time via the min_sources param.
        built = _build_item(cluster, min_sources=1)
        if built:
            processed.append(built)

    processed.sort(key=_newest_first_key, reverse=True)

    if not processed and _state.get("items"):
        errors.append(
            {
                "source": "system",
                "error": "refresh_yielded_no_items_preserving_previous_snapshot",
            }
        )
        processed = list(_state.get("items") or [])

    _state["items"] = processed
    _state["items_by_id"] = {item["id"]: item for item in processed if item.get("id")}
    _state["source_stats"] = stats
    _state["fetch_errors"] = errors
    _state["fetched_at"] = time.time()
    _state["last_refresh_ms"] = int((time.time() - started) * 1000)
    _state["last_raw_count"] = len(raw_items)
    _state["refresh_count"] += 1

    _persist_snapshot(processed, stats, errors)
    _state["persisted_rows"] = _db_total_records()


def _background_refresh() -> None:
    try:
        _run_refresh_cycle()
    except Exception as exc:
        errs = list(_state.get("fetch_errors") or [])
        errs.append({"source": "system", "error": f"background_refresh_failed: {exc}"})
        _state["fetch_errors"] = errs[-50:]
    finally:
        _state["is_refreshing"] = False
    if _ingestion_event_publisher:
        try:
            payload = list_news(
                region="IN",
                large_only=False,
                include_us_macro=True,
                min_sources=1,
                offset=0,
                limit=200,
                force=False,
            )
            _ingestion_event_publisher(payload)
            _ingestion_scheduler_state["publishedEvents"] = int(
                _ingestion_scheduler_state.get("publishedEvents") or 0
            ) + 1
        except Exception as exc:
            errs = list(_state.get("fetch_errors") or [])
            errs.append({"source": "system", "error": f"event_publish_failed: {exc}"})
            _state["fetch_errors"] = errs[-50:]


def start_news_refresh() -> bool:
    if not _server_writes():   # T-1159: never a second writer (reads, refresh=true and the old clock all land here)
        return False
    with _refresh_lock:
        if _state.get("is_refreshing", False):
            return False
        _state["is_refreshing"] = True
        thread = threading.Thread(
            target=_background_refresh,
            daemon=True,
            name="market-news-refresh",
        )
        try:
            thread.start()
        except Exception:
            _state["is_refreshing"] = False
            raise
    return True


def refresh_cache(force: bool = False) -> dict:
    now = time.time()
    cache_age = None if not _state["fetched_at"] else (now - _state["fetched_at"])
    cache_fresh = cache_age is not None and cache_age < CACHE_TTL_SECONDS

    if not force and cache_fresh:
        return _state

    # Cold-start fast path: hydrate last persisted live snapshot before network refresh.
    if not force and not _state["items"] and _hydrate_state_from_db():
        start_news_refresh()
        return _state

    # Serve stale data instantly and refresh in background when cache exists.
    if not force and _state["items"] and _state["fetched_at"]:
        start_news_refresh()
        return _state

    # Truly cold start with nothing to hydrate (fresh DB / first-ever boot) and
    # no explicit force: never block the calling request thread on a full
    # network refresh cycle (can take 30-60s+ across all sources), which is
    # what caused /settings and /metrics to 502/503 right after backend
    # restart. Kick the refresh off in the background and return the (empty)
    # in-memory state immediately; callers already tolerate empty state.
    if not force:
        start_news_refresh()
        return _state

    if _server_writes():
        _run_refresh_cycle()
    elif not _state["items"]:
        _hydrate_state_from_db()   # AIAD writes news: serve the stored headlines read-only

    return _state


def list_news(region: str, large_only: bool, include_us_macro: bool, min_sources: int, offset: int, limit: int, force: bool, window_hours: int = 72) -> dict:
    if force:
        start_news_refresh()
    state = refresh_cache(False)
    region = (region or "IN").upper()

    # Explicit publication window; older context never becomes a current update.
    cutoff_ts = time.time() - max(24, min(720, window_hours)) * 3600
    def _is_fresh(item: dict) -> bool:
        pub = item.get("publishedAt") or ""
        if not pub:
            return True  # keep items without a date rather than hiding them
        try:
            return datetime.fromisoformat(pub.replace("Z", "+00:00")).timestamp() >= cutoff_ts
        except Exception:
            return True

    candidates = [
        item for item in state["items"]
        if item.get("verification", {}).get("sourceCount", 0) >= min_sources
        and _is_fresh(item)
    ]

    if region == "IN":
        candidates = [
            item
            for item in candidates
            if item.get("region") == "IN" or (include_us_macro and item.get("region") == "US" and item.get("marketCapBucket") == "MACRO")
        ]
    elif region == "US":
        candidates = [item for item in candidates if item.get("region") == "US"]

    if large_only:
        candidates = [item for item in candidates if item.get("marketCapBucket") == "LARGE"]

    # Keep runtime live-only but avoid blank board when strict source threshold yields zero.
    # If no candidates, retry once with threshold=1 on the same live refresh snapshot.
    if not candidates and min_sources > 1:
        candidates = [item for item in state["items"] if item.get("verification", {}).get("sourceCount", 0) >= 1 and _is_fresh(item)]

    # Sanitize persisted snapshots from older versions as well as new ingestion.
    from src.services.news_context import india_channels
    candidates = [{**item, 'signal': 'INFORMATION', 'confidence': None,
        'indiaImpact': india_channels(item.get('title', ''), item.get('description', '')),
        'verification': {**item.get('verification', {}), 'verified': False},
        'whyThisCall': 'Reported information; no trade recommendation.'} for item in candidates]
    paged = candidates[offset : offset + limit]
    has_more = (offset + limit) < len(candidates)

    return {
        "items": paged,
        "total": len(candidates),
        "page": {
            "offset": offset,
            "limit": limit,
            "returned": len(paged),
            "hasMore": has_more,
            "nextOffset": offset + limit if has_more else None,
        },
        "marketMood": _build_market_mood(candidates),
        "ingestion": {
            "sourceCount": len([s for s in state["source_stats"] if s.get("ok")]),
            "activeSources": state.get("last_active_sources", 0),
            "sourcesCompleted": state.get('sources_completed', 0),
            "refreshElapsedSeconds": round(time.time()-state.get('refresh_started_at', time.time()), 1) if state.get('is_refreshing') else 0,
            "totalRawFetched": state["last_raw_count"],
            "dedupeMode": state["dedupe_mode"],
            "errors": state["fetch_errors"],
            "refreshing": bool(state.get("is_refreshing", False)),
        },
        "fetchedAt": datetime.fromtimestamp(state["fetched_at"], tz=timezone.utc).isoformat() if state["fetched_at"] else None,
    }


def get_news_item(item_id: str, force: bool) -> dict | None:
    state = refresh_cache(force)
    item = state["items_by_id"].get(item_id)
    if not item:
        return None

    details = dict(item)
    details["aiAnalysis"] = {
        "model": None,  # deterministic text built from the item; AI lives in AIAD
        "runId": f"run-{item_id}-{int(time.time())}",
        "thesis": item.get("whyThisCall"),
        "confidenceRationale": "Source coverage is not a calibrated confidence or trading probability.",
        "keyTakeaways": item.get("aiPreview", {}).get("keyTakeaways", []),
        "riskFlags": ["Market conditions can change quickly. Re-check before taking action."],
        "explain": {
            "inSimpleWords": item.get("whyThisCall"),
            "whyThisSuggestion": item.get("whyThisCall"),
        },
    }
    details["fullSpec"] = {
        "objective": "Fetch, dedupe, verify, rank, and explain opportunities using Python services.",
        "pipeline": ["fetch-rss", "normalize", "dedupe", "source-attribution", "context", "serve"],
        "sourceConsensus": item.get("verification", {}),
    }
    details['signal'] = 'INFORMATION'
    details['confidence'] = None
    details["recommendation"] = {"priority": "INFORMATION", "reason": "News does not generate trade recommendations.",
        "confidence": 0, "risk": "Effects require confirmation", "financial_impact": "Not quantified",
        "suggested_action": "Read original sources and verify market context", "deadline": "Not applicable"}
    return details


def get_metrics() -> dict:
    state = refresh_cache(False)
    source_count = len([s for s in state["source_stats"] if s.get("ok")])
    raw = max(1, state["last_raw_count"])
    processed = max(1, len(state["items"]))
    duplicate_ratio = max(0.0, min(0.95, 1.0 - (processed / raw)))
    avg_sources = 0.0
    if state["items"]:
        avg_sources = sum(i.get("verification", {}).get("sourceCount", 0) for i in state["items"]) / len(state["items"])

    ai_port = int(os.environ.get("AI_PORT", "8000"))
    scheduler_state = news_ingestion_scheduler_state()
    interval = max(1, int((scheduler_state.get("intervalSeconds") or 60) / 60))
    db_path = _db_path()
    db_size = _db_size_bytes()
    db_records = _db_total_records()
    scanner_stats = _db_scanner_stats()

    next_run_at = scheduler_state.get("nextRunAt")
    next_run_in_seconds = None
    if next_run_at:
        try:
            next_run_in_seconds = max(0, int(datetime.fromisoformat(str(next_run_at).replace("Z", "+00:00")).timestamp() - time.time()))
        except Exception:
            next_run_in_seconds = None

    return {
        "scheduler": {
            "enabled": bool(scheduler_state.get("enabled", True)),
            "running": bool(scheduler_state.get("running", False)),
            "intervalMinutes": interval,
            "nextRunInSeconds": next_run_in_seconds,
            "lastRunAt": scheduler_state.get("lastRunAt"),
            "lastDurationMs": int(scheduler_state.get("lastDurationMs") or 0),
            "lastStatus": scheduler_state.get("lastStatus") or "idle",
            "lastError": scheduler_state.get("lastError"),
            "runs": int(scheduler_state.get("runs") or 0),
            "publishedEvents": int(scheduler_state.get("publishedEvents") or 0),
        },
        "quality": {
            "refreshCount": state["refresh_count"],
            "dedupeFallbackCount": 0,
            "lastRefreshDurationMs": state["last_refresh_ms"],
            "avgRefreshDurationMs": state["last_refresh_ms"],
            "avgVerificationSources": round(avg_sources, 2),
            "duplicateCompressionRatio": round(duplicate_ratio, 3),
            "lastRefreshAt": datetime.fromtimestamp(state["fetched_at"], tz=timezone.utc).isoformat() if state["fetched_at"] else None,
        },
        "cache": {
            "fetchedAt": datetime.fromtimestamp(state["fetched_at"], tz=timezone.utc).isoformat() if state["fetched_at"] else None,
            "dedupeMode": state["dedupe_mode"],
            "sourceCount": source_count,
            "totalItems": len(state["items"]),
            "historicalItems": db_records,
        },
        "db": {
            "path": db_path,
            "sizeBytes": db_size,
            "records": db_records,
            "storageMaxGb": int(os.environ.get("STORAGE_MAX_GB", "200")),
            "retentionDays": int(os.environ.get("NEWS_RETENTION_DAYS", "90")),
        },
        "scanner": scanner_stats,
        "ai": {"provider": "local AI", "note": "Models, GPU and knowledge store are managed by the AI service"},
        "service": {"name": "server", "port": ai_port},
    }
