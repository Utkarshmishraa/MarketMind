"""ai's news store (T-1158/T-1159): one row per story under its dedup key, aliases, run history and a writer lease.

File: AI_NEWS_DB, else <ai data dir>/news.sqlite3 (WAL + busy_timeout through connect_db).
Retention: stories not seen for AI_NEWS_RETENTION_DAYS (default 90, T-1067) are pruned after each run, except a
company's results and corporate actions (aiad.news.retention), and every prune is counted in news_retention_runs.
core's server keeps
its own old store (news.db) untouched as evidence until the owner verifies the move; its copy (T-1257,
`aiad.news.archive`) lives in news_archive / news_archive_captures, which the prune never touches.
"""
from __future__ import annotations

import functools
import json
import logging
import os
import re
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiad.news.contracts import RETENTION_DAYS_DEFAULT, STALE_AFTER_SECONDS, NewsEvidence
from aiad.storage.db import connect_db

LEASE_SECONDS = 15 * 60
MAX_SCAN = 5000
MAX_SCAN_WINDOW = 40000   # T-3099: a page's window (30 days: about 14,300 stories; MAX_SCAN cut it to 6 days)
log = logging.getLogger(__name__)   # routed through shared logging by the service setup


def db_path() -> Path:
    override = (os.environ.get("AI_NEWS_DB") or os.environ.get("AIAD_NEWS_DB") or "").strip()
    if override:
        return Path(override)
    from aiad.storage.db import default_data_dir
    return default_data_dir() / "news.sqlite3"


def retention_days() -> int:
    try:
        days = int(os.environ.get("AI_NEWS_RETENTION_DAYS", str(RETENTION_DAYS_DEFAULT)))
    except ValueError:
        return RETENTION_DAYS_DEFAULT
    return max(1, min(3650, days))


def _stored(payload: str) -> dict:
    """A stored story. T-3169: rows written before T-3119 hold the retired ai_summary key inside their JSON, and the page contract
    refuses unknown keys, so one old row emptied the whole News page (live 7 Nov). The stored rows stay as they are (D: data)."""
    story = json.loads(payload)
    story.pop("ai_summary", None)
    return story


def connect(timeout: float = 3.0) -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect_db(str(path), timeout=timeout)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS news_items (
            dedup_key TEXT PRIMARY KEY, published_at TEXT, ingested_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
            region TEXT NOT NULL, source_count INTEGER NOT NULL, market_cap_bucket TEXT NOT NULL,
            rag_indexed INTEGER NOT NULL DEFAULT 0, payload_json TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS idx_news_items_published ON news_items(published_at);
        CREATE TABLE IF NOT EXISTS news_aliases (alias_key TEXT PRIMARY KEY, dedup_key TEXT NOT NULL);
        -- T-3220: a story's content hash (aiad.news.sanitize.fingerprint): the same text under another link is the
        -- same story (pruned with it)
        CREATE TABLE IF NOT EXISTS news_fingerprints (fingerprint TEXT PRIMARY KEY, dedup_key TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS news_runs (run_at TEXT PRIMARY KEY, status TEXT NOT NULL, source_ok INTEGER NOT NULL,
            source_total INTEGER NOT NULL, raw INTEGER NOT NULL, stored INTEGER NOT NULL, new INTEGER NOT NULL,
            errors_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS news_writer_lease (id INTEGER PRIMARY KEY CHECK (id = 1), holder TEXT NOT NULL,
            expires_at TEXT NOT NULL);
        -- T-1257: the copy of MIA's stored headlines (aiad.news.archive); outside the retention prune
        CREATE TABLE IF NOT EXISTS news_archive (dedup_key TEXT PRIMARY KEY, published_at TEXT,
            first_captured_at TEXT NOT NULL, last_captured_at TEXT NOT NULL, rep_captured_at TEXT NOT NULL,
            rep_item_id TEXT NOT NULL, payload_json TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS news_archive_captures (item_id TEXT NOT NULL, capture_date TEXT NOT NULL,
            captured_at TEXT NOT NULL, dedup_key TEXT NOT NULL, row_sha256 TEXT NOT NULL,
            PRIMARY KEY (item_id, capture_date));
        CREATE INDEX IF NOT EXISTS idx_news_archive_captures_date ON news_archive_captures(capture_date);
        -- the AI meaning vectors and story briefings went with the AI removal; their space is freed
        DROP TABLE IF EXISTS news_vectors;
        DROP TABLE IF EXISTS news_briefings;
        -- your names (the broker's holdings and today's ideas), symbols only
        CREATE TABLE IF NOT EXISTS news_watch (id INTEGER PRIMARY KEY CHECK (id = 1), symbols_json TEXT NOT NULL,
            updated_at TEXT NOT NULL);
        -- T-4079: the parts of that list the broker could not read on its last push and kept from an earlier read
        CREATE TABLE IF NOT EXISTS news_watch_kept (id INTEGER PRIMARY KEY CHECK (id = 1), kept_json TEXT NOT NULL);
        -- T-1067: every retention prune, counted (never a silent delete)
        CREATE TABLE IF NOT EXISTS news_retention_runs (run_at TEXT PRIMARY KEY, window_days INTEGER NOT NULL,
            rows_before INTEGER NOT NULL, rows_after INTEGER NOT NULL, pruned INTEGER NOT NULL,
            kept_company_events INTEGER NOT NULL);
    """)
    from aiad.news import filing_match, health, history
    history.ensure(conn)   # T-3609: every report as first seen, its versions and topic versions
    health.ensure(conn)    # T-3609: per-source health
    filing_match.ensure(conn)   # T-4067: a filing both exchanges publish is one card
    return conn


def newest_rows(conn: sqlite3.Connection, limit: int, *, since: str = "", columns: str = "payload_json",
                where: str = "", args: tuple = ()) -> list[tuple]:
    """Up to ``limit`` stored reports, newest publication first, the undated ones last: ``columns`` of each, of those
    published at or after ``since`` (ISO text; "" = every dated one) that also pass ``where``.
    T-4161 (live 19 Nov 2026: News > 30 days answered "the AI news store could not be read (OperationalError)"): the
    reads asked SQLite for ``ORDER BY COALESCE(published_at, '') DESC LIMIT n`` over whole story rows. No index gives
    that order, so SQLite sorted the rows with their bodies in a temporary b-tree, which it writes to /tmp once it
    outgrows its small cache; the ai container's /tmp is a 64 MB tmpfs (read-only root), a 30-day window's rows did not
    fit, and the read ended "database or disk is full". Here the rows come in the order of idx_news_items_published
    (two reads: dated, then undated), so nothing is sorted and no temporary space is used at any store size."""
    extra = f" AND ({where})" if where else ""
    rows = conn.execute(f"SELECT {columns} FROM news_items WHERE published_at >= ?{extra} ORDER BY published_at DESC "
                        "LIMIT ?", (since, *args, limit)).fetchall()
    if len(rows) < limit:
        rows += conn.execute(f"SELECT {columns} FROM news_items WHERE published_at IS NULL{extra} LIMIT ?",
                             (*args, limit - len(rows))).fetchall()
    return rows


def unreadable(exc: sqlite3.Error) -> str:
    """The reason a news read gives when the store did not answer, and (T-4161: the cause was in no log) one log line
    with SQLite's own words."""
    log.warning("news_store_read_failed error=%s detail=%s", type(exc).__name__, exc)
    return f"the AI news store could not be read ({type(exc).__name__})"


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def acquire_lease(conn: sqlite3.Connection, holder: str, now: datetime) -> bool:
    """One writer at a time across ai processes (serve's scheduler and a manual `ai-router news ingest`). A lease
    left by a crashed run expires after LEASE_SECONDS and is taken over (restart recovery)."""
    with conn:
        conn.execute("INSERT OR IGNORE INTO news_writer_lease VALUES (1, '', ?)", (_iso(now - timedelta(seconds=1)),))
        cur = conn.execute("UPDATE news_writer_lease SET holder = ?, expires_at = ? WHERE id = 1 AND (holder = ? OR expires_at < ?)",
                           (holder, _iso(now + timedelta(seconds=LEASE_SECONDS)), holder, _iso(now)))
    return cur.rowcount == 1


def release_lease(conn: sqlite3.Connection, holder: str, now: datetime) -> None:
    with conn:
        conn.execute("UPDATE news_writer_lease SET expires_at = ? WHERE id = 1 AND holder = ?",
                     (_iso(now - timedelta(seconds=1)), holder))


# T-3609 (audit 14 Nov: a re-fetch rewrote a story's publish time and text): what the story said when first stored is
# kept; a later version of a report lives in aiad.news.history (news_observations), never over the original.
ORIGINAL_FIELDS = ("source_id", "url", "title", "publisher", "published_at", "summary", "topic", "provider_sentiment",
                   "provider_category")


def provider_links(story: dict) -> list[dict]:
    """T-4118: the symbol evidence a news provider gave (Drishti names every company of a story), kept as given."""
    return [dict(e) for e in story.get("symbol_evidence") or [] if isinstance(e, dict) and e.get("where") == "provider"]


def _with_provider_links(old: dict, new: dict) -> tuple[list[str], list[dict]]:
    """The newest tags, and with their evidence the companies a provider linked the story to, now or before (T-4118: a
    later feed's tags never drop the links). T-3738: a link is evidence only, never one of the story's ``symbols``;
    those are the resolver's answer."""
    evidence = [e for e in new.get("symbol_evidence") or [] if not isinstance(e, dict) or e.get("where") != "provider"]
    links = {link["symbol"]: link for link in provider_links(old) + provider_links(new)}
    return list(new.get("symbols") or []), evidence + list(links.values())


def merge_stories(old: dict, new: dict, *, keep_first: bool = True) -> dict:
    """The same story seen again: its first text, publish time and link kept (T-3609), the newest tags, the union of its
    sources, its first ingestion time kept. T-1882: the tags are not unioned run after run (one wrong cluster stuck).
    keep_first=False: `new` is the representative (the T-1257 copy of core's captures orders them itself)."""
    po, pn = old.get("provenance") or {}, new.get("provenance") or {}
    union = {f: list(dict.fromkeys((po.get(f) or []) + (pn.get(f) or []))) for f in ("feed_ids", "sources", "display_sources")}
    kept = {f: old[f] for f in ORIGINAL_FIELDS if old.get(f)} if keep_first else {}
    symbols, evidence = _with_provider_links(old, new)
    merged = {**old, **new, **kept, "ingested_at": old["ingested_at"], "dedup_key": old["dedup_key"],
              "symbols": symbols, "symbol_evidence": evidence,
              "mentions": list(new.get("mentions") or []),
              "provenance": {**po, **pn, **union, "source_count": len(union["sources"]),
                             "cluster_size": max(int(po.get("cluster_size") or 1), int(pn.get("cluster_size") or 1))}}
    return NewsEvidence.model_validate(merged).model_dump(mode="json")


def content_print(story: dict) -> str | None:
    """T-3220: the story's content hash, or None when its text is too short to show a copy (headline only)."""
    from aiad.news.sanitize import FINGERPRINT_MIN_BODY, fingerprint

    from aiad.news import official

    if official.is_official(story.get("source_id")):   # T-3609: two filings with one wording stay two filings
        return None
    summary = str(story.get("summary") or "")
    if len(summary) < FINGERPRINT_MIN_BODY or summary == "No summary provided by source.":
        return None
    return fingerprint(str(story.get("title") or ""), summary)


def upsert(conn: sqlite3.Connection, stories: list[tuple[dict, list[str]]], now: datetime, *,
           matches: dict[str, dict] | None = None, stats: dict | None = None) -> list[str]:
    """Store each (story, member keys). A story whose report is already known (any alias), or whose text is a known
    story's under another link (T-3220: content hash), updates that row; the rest are new. Returns the dedup keys of
    NEW stories. Idempotent: running the same batch twice adds nothing.
    T-4067: ``matches`` (first member key -> aiad.news.filing_match.info_for) lets an exchange filing that the OTHER
    exchange already published join that story as its second source (one card, both sources named); the story's own
    text, link and time are the first-seen report's, except that a public source's report replaces an owner-only one's
    (a viewer never gets BSE's link). ``stats['filing_twins']`` counts those joins."""
    from aiad.news import filing_match, official

    stamp, new_keys = _iso(now), []
    with conn:
        for story, keys in stories:
            if not keys:
                continue
            placeholders = ",".join("?" * len(keys))
            hit = conn.execute(f"SELECT dedup_key FROM news_aliases WHERE alias_key IN ({placeholders}) LIMIT 1", keys).fetchone()
            printed = content_print(story)
            if not hit and printed:
                hit = conn.execute("SELECT f.dedup_key FROM news_fingerprints f JOIN news_items i ON i.dedup_key = f.dedup_key "
                                   "WHERE f.fingerprint = ?", (printed,)).fetchone()
            twin = (matches or {}).get(keys[0])
            twin_key = filing_match.find(conn, twin) if twin and not hit else None
            if twin_key:
                hit = (twin_key,)
                if stats is not None:
                    stats["filing_twins"] = stats.get("filing_twins", 0) + 1
            key = hit[0] if hit else keys[0]
            row = conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (key,)).fetchone()
            fresh = NewsEvidence.model_validate({**story, "dedup_key": key, "ingested_at": stamp, "last_seen_at": stamp}).model_dump(mode="json")
            if row:
                old = _stored(row[0])
                # the first report stays the story's text; an owner-only source's (BSE) gives way to a public one's
                first = not (twin_key and official.owner_only(old.get("source_id")) and not official.owner_only(story.get("source_id")))
                evidence = merge_stories(old, fresh, keep_first=first)
            else:
                evidence = fresh
                new_keys.append(key)
            conn.execute(
                "INSERT INTO news_items (dedup_key, published_at, ingested_at, last_seen_at, region, source_count, "
                "market_cap_bucket, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(dedup_key) DO UPDATE SET "
                "published_at = COALESCE(news_items.published_at, excluded.published_at), last_seen_at = excluded.last_seen_at, region = excluded.region, "
                "source_count = excluded.source_count, market_cap_bucket = excluded.market_cap_bucket, "
                "payload_json = excluded.payload_json",
                (key, evidence["published_at"], evidence["ingested_at"], stamp, evidence["region"],
                 evidence["provenance"]["source_count"], evidence["market_cap_bucket"], json.dumps(evidence, sort_keys=True)))
            conn.executemany("INSERT OR IGNORE INTO news_aliases VALUES (?, ?)", [(k, key) for k in keys])
            if twin:
                filing_match.record(conn, key, twin)
            if printed:
                conn.execute("INSERT OR IGNORE INTO news_fingerprints VALUES (?, ?)", (printed, key))
    return new_keys


def prune(conn: sqlite3.Connection, now: datetime) -> dict:
    """T-1067: remove the stories not seen for retention_days(), except a company's results and corporate actions
    (aiad.news.retention.company_event). Returns and stores (news_retention_runs) the counts: rows before and after,
    removed, and old company events kept. The copied archive (news_archive) is never touched."""
    from aiad.news.retention import company_event
    window = retention_days()
    cutoff = _iso(now - timedelta(days=window))
    with conn:
        before = conn.execute("SELECT COUNT(1) FROM news_items").fetchone()[0]
        old = conn.execute("SELECT dedup_key, payload_json FROM news_items WHERE last_seen_at < ?", (cutoff,)).fetchall()
        drop, kept = [], 0
        for key, payload in old:
            try:
                story = _stored(payload)
            except ValueError:
                story = {}
            if company_event(story):
                kept += 1
            else:
                drop.append((key,))
        conn.executemany("DELETE FROM news_items WHERE dedup_key = ?", drop)
        removed = len(drop)
        conn.execute("DELETE FROM news_aliases WHERE dedup_key NOT IN (SELECT dedup_key FROM news_items) "
                     "AND dedup_key NOT IN (SELECT dedup_key FROM news_archive)")   # the copied old ids stay resolvable
        conn.execute("DELETE FROM news_fingerprints WHERE dedup_key NOT IN (SELECT dedup_key FROM news_items)")   # T-3220
        from aiad.news import filing_match
        filing_match.prune(conn)   # T-4067
        from aiad.news import history
        history.prune(conn, window, now)   # T-3609: an article's history goes with its story, after the same window
        conn.execute("DELETE FROM news_runs WHERE run_at NOT IN (SELECT run_at FROM news_runs ORDER BY run_at DESC LIMIT 200)")
        after = conn.execute("SELECT COUNT(1) FROM news_items").fetchone()[0]
        conn.execute("INSERT OR REPLACE INTO news_retention_runs VALUES (?, ?, ?, ?, ?, ?)",
                     (_iso(now), window, before, after, removed, kept))
        conn.execute("DELETE FROM news_retention_runs WHERE run_at NOT IN "
                     "(SELECT run_at FROM news_retention_runs ORDER BY run_at DESC LIMIT 200)")
    return {"window_days": window, "rows_before": before, "rows_after": after, "pruned": removed,
            "kept_company_events": kept}


def record_run(conn: sqlite3.Connection, now: datetime, result: dict) -> None:
    with conn:
        conn.execute("INSERT OR REPLACE INTO news_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (_iso(now), result["status"], result["source_ok"], result["source_total"], result["raw"],
                      result["stored"], result["new"], json.dumps(result.get("errors", [])[:20])))


# T-3210 / T-3224 (perf probe 11 Nov: the News page's "about" read, four ai pages, took 0.9-1.3 s in session): the tag
# check runs every name of the keyword map (hundreds) as its own regex over each report's headline and lede, for every
# report of every story on the page, on every read. Its answer depends only on that text and the map, so it is kept per
# (map, google, headline, lede) and a read re-checks only text it has not seen. Bounded: cleared past _TAGS_MAX entries.
_TAGS: dict[tuple, dict] = {}
_TAGS_MAX = 50000


def _tag_evidence(map_key: int, keyword_map: list[tuple[str, str]], google: bool, title: str, summary: str,
                  filing: bool = False, ambiguous: tuple[str, ...] = ()) -> dict:
    from aiad.news import collector

    key = (map_key, google, title, summary, filing, ambiguous)
    held = _TAGS.get(key)
    if held is None:
        if len(_TAGS) >= _TAGS_MAX:
            _TAGS.clear()
        held = _TAGS[key] = collector.story_tags(google, title, summary, keyword_map, filing=filing,
                                                 ambiguous=list(ambiguous))
    return held


def _tag_context() -> tuple:
    """The name list the resolver reads (map, its shared names, a key for the kept answers), looked up once per read: a
    lookup per story was 77 microseconds each (the universe file's path, the name list's copies) over every story."""
    from aiad.news import sources

    keyword_map = sources.keyword_ticker_map()
    return keyword_map, tuple(sources.ambiguous_names()), hash(tuple(keyword_map))


def _tags_of(story: dict, ctx: tuple) -> dict:
    """The resolver's answer for one stored story (kept per text: _tag_evidence)."""
    from aiad.news import collector, official

    keyword_map, shared, map_key = ctx
    source_id = story.get("source_id", "")
    return _tag_evidence(map_key, keyword_map, collector.is_google_item(source_id, story.get("url") or ""),
                         story.get("title", ""), story.get("summary", ""), official.is_filing(source_id), shared)


def verified_tags(stories: list[dict], ctx: tuple | None = None) -> list[dict]:
    """T-1882: each story's stock tags re-checked against its own headline and lede on every read, so a tag stored by an
    older collector (Google's related-coverage list, a joined report's stocks, "SBI Securities" as SBIN) is dropped
    without waiting for the story to be seen again.
    Owner 16 Nov 2026 (collector.TAG_VERSION 2): a stored tag that is not the story's main stock now (a list article's
    other stocks) is served as a mention, and the served copy says ``tags_corrected`` when its tags differ from the
    stored row's; the stored row keeps its own tags and ``tag_version`` (history is never re-labelled in place).
    T-3738: the read also serves the one resolver's ``entity`` (aiad.news.entities), the same answer the tags come
    from (an exchange filing resolved from its company part), so a story with no main stock says why in words.
    T-3738 (reopened 19 Nov 2026: served stories carried company chips the resolver had not given): the served tags
    ARE the resolver's answer of today, whatever the stored row holds, so the chips and the ``entity`` can never
    disagree; a company a news provider linked the story to (T-4118, Drishti names every company of a roundup) is
    served as a mention, never a tag."""
    ctx = ctx or _tag_context()
    out = []
    for story in stories:
        tags = _tags_of(story, ctx)
        stored = list(story.get("symbols") or [])
        kept = list(tags["symbols"])
        linked = [e["symbol"] for e in provider_links(story)]
        mentions = [m for m in dict.fromkeys([*tags["mentions"], *linked]) if m not in kept][:8]
        out.append({**story, "symbols": kept, "symbol_evidence": [dict(e) for e in tags["symbol_evidence"]],
                    "mentions": mentions, "entity": dict(tags["entity"]), "tags_corrected": kept != stored})
    return out


def public_view(story: dict) -> dict | None:
    """T-4067: a served story as someone other than the owner may see it. A story whose own source is owner-only (BSE
    alone) is not served at all (None); a story an owner-only source only JOINED (NSE's filing that BSE also carried)
    is served without that source's name, feed id and report, its source count back to the public sources'."""
    from aiad.news import official

    if official.owner_only(story.get("source_id")):
        return None
    prov = story.get("provenance") or {}
    hidden_feeds = [f for f in prov.get("feed_ids") or [] if official.owner_only(f)]
    if not hidden_feeds:
        return story
    names = {official.shown_name(s) for s in official.OFFICIAL_SOURCES if s["id"] in hidden_feeds}
    sources = [s for s in prov.get("sources") or [] if s not in names]
    reports = [r for r in story.get("reports") or [] if r.get("publisher") not in names]
    return {**story, "reports": reports, "report_count": len(reports) or 1,
            "provenance": {**prov, "feed_ids": [f for f in prov["feed_ids"] if f not in hidden_feeds], "sources": sources,
                           "display_sources": [s for s in prov.get("display_sources") or [] if s not in names],
                           "source_count": len(sources)}}


def visible(conn: sqlite3.Connection, key: str, *, owner: bool = False) -> bool:
    """T-4234: whether the story under ``key`` may be shown to this reader: an owner-only source's story (BSE) is the
    owner's only, whatever route asks for it. A key the store does not hold is "visible" (the route answers 404 itself)."""
    from aiad.news import official

    if owner:
        return True
    row = (conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (key,)).fetchone()
           or conn.execute("SELECT payload_json FROM news_archive WHERE dedup_key = ?", (key,)).fetchone())
    return row is None or not official.owner_only(_stored(row[0]).get("source_id"))


def get(conn: sqlite3.Connection, key: str, *, owner: bool = False) -> dict | None:
    """A story by dedup key: a current one, else one copied from core's old store (T-1257). T-4067: an owner-only
    source's story (BSE) is served to the owner only (``public_view``)."""
    row = (conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (key,)).fetchone()
           or conn.execute("SELECT payload_json FROM news_archive WHERE dedup_key = ?", (key,)).fetchone())
    if not row:
        return None
    from aiad.news import grouping
    story = grouping.merged_story(verified_tags([_stored(row[0])]))
    return story if owner else public_view(story)


def recent_runs(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """T-2142: the newest news job runs, newest first (the Jobs page's history of the news job)."""
    rows = conn.execute("SELECT run_at, status, source_ok, source_total, raw, stored, new, errors_json FROM news_runs "
                        "ORDER BY run_at DESC LIMIT ?", (max(1, int(limit)),)).fetchall()
    return [{"at": r[0], "status": r[1], "sources_ok": r[2], "sources_total": r[3], "raw": r[4], "stored": r[5],
             "new": r[6], "error_count": len(json.loads(r[7] or "[]"))} for r in rows]


def ingestion(conn: sqlite3.Connection, now: datetime | None = None) -> dict:
    """The last run's counts and errors, and (T-3609) each official and publisher feed's own health, as of ``now`` (the
    page's own clock: a page asked for a given time judged the feeds by the wall clock, so a fixed-clock test of a feed's
    health passed on its day only until 45 minutes had gone by)."""
    from aiad.news import health
    sources = health.view(conn, now)
    last = conn.execute("SELECT run_at, source_ok, source_total, raw, errors_json FROM news_runs ORDER BY run_at DESC LIMIT 1").fetchone()
    ok = conn.execute("SELECT MAX(run_at) FROM news_runs WHERE status = 'OK'").fetchone()
    if not last:
        return {"last_run_at": None, "last_ok_at": ok[0] if ok else None, "sources": sources}
    return {"last_run_at": last[0], "last_ok_at": ok[0] if ok else None, "source_ok_count": last[1],
            "source_total_count": last[2], "total_raw_fetched": last[3], "errors": json.loads(last[4]), "sources": sources}


def epoch_of(value: str | None) -> float | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp()


SYMBOL_WINDOW_HOURS = (1, 72)   # T-2778: the hours a symbol-count read may ask for


def symbol_counts(conn: sqlite3.Connection, *, window_hours: int = 24, now: datetime | None = None) -> dict:
    """T-2778 (5 Nov 2026 news-impact study: a stock moves 1.3-1.8x its normal size after news): per NSE symbol the
    stories that name it (tags re-checked as on every read, ``verified_tags``) published (else first captured) within
    ``window_hours`` before ``now``: {symbols: {SYMBOL: {stories, latest_at}}, window_hours, as_of, status, reason}.
    A fact about the news store for an advisory label; never a direction, a score or a trade input."""
    from aiad.news import official

    now = now or datetime.now(UTC)
    hours = max(SYMBOL_WINDOW_HOURS[0], min(SYMBOL_WINDOW_HOURS[1], int(window_hours)))
    cutoff = now.timestamp() - hours * 3600
    rows = newest_rows(conn, MAX_SCAN, columns="payload_json, ingested_at")
    fresh = []
    for payload, ingested in rows:
        story = _stored(payload)
        if official.owner_only(story.get("source_id")):   # T-4234: a BSE-only filing is the owner's, never a public count
            continue
        when = story.get("published_at") or ingested
        ts = epoch_of(when)
        if ts is not None and cutoff <= ts <= now.timestamp():
            fresh.append({**story, "_at": when, "_ts": ts})
    out: dict[str, dict] = {}
    for story in verified_tags(fresh):
        for symbol in story.get("symbols") or []:
            row = out.setdefault(str(symbol).upper(), {"stories": 0, "latest_at": None, "_ts": 0.0})
            row["stories"] += 1
            if story["_ts"] > row["_ts"]:
                row.update(latest_at=story["_at"], _ts=story["_ts"])
    info = ingestion(conn, now)
    last_ok = epoch_of(info.get("last_ok_at"))
    if last_ok is None:
        status, reason = "UNAVAILABLE", "no news has been ingested by the AI service yet"
    elif now.timestamp() - last_ok > STALE_AFTER_SECONDS:
        status, reason = "STALE", "the last successful news run is older than 45 minutes"
    else:
        status, reason = "OK", None
    return {"symbols": {s: {"stories": r["stories"], "latest_at": r["latest_at"]} for s, r in sorted(out.items())},
            "window_hours": hours, "as_of": now.isoformat(), "status": status, "reason": reason}


# T-3099: grouping is the costly part of a read and only changes when the store does, so each window's groups are kept
# for the store's state, one entry per window (read-only for the callers). A run replaces the default window
# (warm_default_window) and drops the longer ones, which cost the most memory and are seldom open.
_WINDOWS: dict[tuple[str, int], tuple[tuple, float, list[tuple[dict, list[dict]]]]] = {}
_WINDOW_BUILD = threading.Lock()
DEFAULT_WINDOW_HOURS = 72
HOME_WINDOW_HOURS = 24   # Home's first news read; warm it with the News page's default after each collection run.


def _window_groups(conn: sqlite3.Connection, hours: int, now: datetime) -> list[tuple[dict, list[dict]]]:
    """Every (merged story, its reports) published in the last `hours` (undated stories too), newest first."""
    from aiad.news import grouping

    cutoff = now.timestamp() - hours * 3600
    state = tuple(conn.execute("SELECT COUNT(1), MAX(last_seen_at) FROM news_items").fetchone())
    key = (str(db_path()), hours)

    def kept() -> list[tuple[dict, list[dict]]] | None:
        held = _WINDOWS.get(key)
        return held[2] if held and held[0] == state and abs(held[1] - cutoff) < 3600 else None

    groups = kept()
    if groups is not None:
        return groups
    # T-3953 (live 19 Nov 2026: the first switch to '7 days' once printed "AI news service unavailable"): a window
    # choice sends the feed read and the reads of your names together; each found the window not grouped yet and
    # grouped it for itself, at the same time. One read groups it, the others wait and take its answer.
    with _WINDOW_BUILD:
        groups = kept()
        if groups is not None:
            return groups
        since = datetime.fromtimestamp(cutoff - 86400, UTC).isoformat()   # text order; the exact check is on each story
        rows = newest_rows(conn, MAX_SCAN_WINDOW, since=since)
        stories = []
        for row in rows:
            story = _stored(row[0])
            ts = epoch_of(story.get("published_at"))
            if ts is None or ts >= cutoff:   # stories without a date are kept rather than hidden (server rule)
                stories.append(story)
        stories.sort(key=lambda s: (epoch_of(s.get("published_at")) is not None, epoch_of(s.get("published_at")) or 0.0,
                                    float(s.get("rank_score") or 0)), reverse=True)
        groups = [(grouping.merged_story(g), g) for g in grouping.group_stories(stories)]
        _WINDOWS[key] = (state, cutoff, groups)
        return groups


_VISIBLE: dict[tuple[bool, int], tuple[list, list, list]] = {}   # (owner, id(window)) -> (window, visible groups, news groups)
_VISIBLE_LOCK = threading.Lock()
_VISIBLE_MAX = 6    # a few windows by two readers; the oldest goes first, and a news run drops them all (warm_default_window)


def _visible_news(window: list, owner: bool) -> tuple[list, list]:
    """The window's groups this reader may see, and of those the ones that are news. Pure in the window, so they are kept
    for the window object (a read of every page of a long list, and every window switch, redid it for ~4,000 groups each:
    owner-only check and the not-news patterns, about 0.1 s a page). A new window object replaces the entry."""
    from aiad.news import grouping

    held = _VISIBLE.get((owner, id(window)))
    if held is not None and held[0] is window:
        return held[1], held[2]
    visible = window if owner else [g for g in window if public_view(g[0]) is not None]
    news = [g for g in visible if not grouping.is_not_news(g[0])]
    with _VISIBLE_LOCK:   # the API serves reads on worker threads
        while len(_VISIBLE) >= _VISIBLE_MAX:
            del _VISIBLE[next(iter(_VISIBLE))]
        _VISIBLE[(owner, id(window))] = (window, visible, news)
    return visible, news


def warm_default_window(conn: sqlite3.Connection, now: datetime) -> None:
    """After a news run: Home's 24-hour window and News's 72-hour default are ready; other windows are let go."""
    hot_windows = (HOME_WINDOW_HOURS, DEFAULT_WINDOW_HOURS)
    for key in [k for k in _WINDOWS if k[0] == str(db_path()) and k[1] not in hot_windows]:
        del _WINDOWS[key]
    with _VISIBLE_LOCK:
        _VISIBLE.clear()   # the old windows' groups are let go with them
    for hours in hot_windows:
        _window_groups(conn, hours, now)


STORY_SEARCH_HOURS = 96   # a report's story is found among the reports this close to it (grouping joins within 48 h)


def story_group(conn: sqlite3.Connection, key: str, now: datetime | None = None) -> list[dict]:
    """T-3109: every report of the story that holds report `key`, newest first (the same rule as the page: grouping). The
    default window's groups when it is held there, else the reports around it; [] for a key not in news_items."""
    from aiad.news import grouping

    row = conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (key,)).fetchone()
    if not row:
        return []
    now = now or datetime.now(UTC)
    for _, group in _window_groups(conn, DEFAULT_WINDOW_HOURS, now):
        if any(s.get("dedup_key") == key for s in group):
            return group
    story = _stored(row[0])
    at = epoch_of(story.get("published_at"))
    if at is None:
        return [story]
    lo = datetime.fromtimestamp(at - STORY_SEARCH_HOURS * 3600, UTC).isoformat()
    hi = datetime.fromtimestamp(at + STORY_SEARCH_HOURS * 3600, UTC).isoformat()
    rows = conn.execute("SELECT payload_json FROM news_items WHERE published_at >= ? AND published_at <= ? "
                        "ORDER BY published_at DESC", (lo, hi)).fetchall()
    for group in grouping.group_stories([_stored(r[0]) for r in rows]):
        if any(s.get("dedup_key") == key for s in group):
            return group
    return [story]


def _about(story: dict, terms: list[str], ctx: tuple | None = None, reports: list[dict] | None = None) -> bool:
    """A story that names one of `terms`: by its stock tags, or (an index is rarely tagged) as a word of its headline.
    T-3571: "NSE/BSE" in a headline names the exchange, not BSE Ltd (collector.mask_exchange_mentions).
    ``reports``: the reports the story joins (its tags are the union of theirs, and the page serves the resolver's answer
    on each of them, so each is checked)."""
    from aiad.news import collector

    if not terms:
        return False
    stored = set(terms) & set(story.get("symbols") or [])
    # T-4174: a stored tag is only a lead (an older collector, an older name list); the resolver's answer of today
    # decides, as it does for the tags the page serves (verified_tags), so the total and the page agree
    if stored:
        ctx = ctx or _tag_context()
        if any(stored & set(_tags_of(r, ctx)["symbols"]) for r in (reports or [story])):
            return True
    title = collector.mask_exchange_mentions(str(story.get("title") or "")).upper()
    return bool(_headline_words(tuple(terms)).search(title))


@functools.lru_cache(maxsize=64)
def _headline_words(terms: tuple[str, ...]) -> re.Pattern:
    """T-3952: one pattern for every term of an `about` read. The News page asks for all your names at once (positions,
    holdings and today's ideas: 60 and more), and one search per term per story of a 30-day window was 700,000 searches
    a read; the longest name first, so "NIFTY BANK" is not cut short at "NIFTY"."""
    names = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.compile(rf"(?<![A-Z0-9&])(?:{names})(?![A-Z0-9&])")


def page(conn: sqlite3.Connection, *, region: str = "IN", large_only: bool = False, include_us_macro: bool = True,
         min_sources: int = 1, offset: int = 0, limit: int = 18, window_hours: int = 72, linked_only: bool = False,
         about: str = "", now: datetime | None = None, category: str = "", severity: str = "", official_only: bool = False,
         source: str = "", sector: str = "", owner: bool = False) -> dict:
    """A page of stories, newest publication first (undated last), with the server's list_news filters.
    T-4067: an owner-only source's stories (BSE) are in the page only when ``owner`` (the web front door's owner mark,
    through the broker); anyone else gets none of them, no trace of them on a joined story and no health row for the
    source (fail closed: the default is the public page). T-3099: a story
    is every report of it (aiad.news.grouping), and the filters run here, before the page is cut: the web asked for the
    newest 60 of everything and filtered those, so News > India drew 21 of 2,786 stories. region WORLD = outside India;
    linked_only = names a stock; about = comma-separated symbols or names. T-3611 step 8: category, severity, official_only,
    source and sector (aiad.news.marks) filter the same way, and every story on the page carries its marks."""
    from aiad.news import grouping, marks

    now = now or datetime.now(UTC)
    window, news = _visible_news(_window_groups(conn, max(24, min(720, window_hours)), now), owner)

    def count(s: dict) -> int:
        return int((s.get("provenance") or {}).get("source_count") or 0)

    region = (region or "IN").upper()
    candidates = [g for g in news if count(g[0]) >= min_sources]
    if region == "IN":
        candidates = [g for g in candidates if g[0].get("region") == "IN"
                      or (include_us_macro and g[0].get("region") == "US" and g[0].get("market_cap_bucket") == "MACRO")]
    elif region == "US":
        candidates = [g for g in candidates if g[0].get("region") == "US"]
    elif region == "WORLD":
        candidates = [g for g in candidates if g[0].get("region") != "IN"]
    if large_only:
        candidates = [g for g in candidates if g[0].get("market_cap_bucket") == "LARGE"]
    if not candidates and min_sources > 1:   # avoid a blank board under a strict threshold (server rule)
        candidates = [g for g in news if count(g[0]) >= 1]
    if linked_only:
        candidates = [g for g in candidates if g[0].get("symbols")]
    terms = [t.strip().upper() for t in str(about or "").split(",") if t.strip()]
    if terms:
        ctx = _tag_context()
        candidates = [g for g in candidates if _about(g[0], terms, ctx, g[1])]
    candidates = marks.apply_filters(conn, candidates, now, category=category, severity=severity,
                                     official_only=official_only, source=source, sector=sector)
    # the tags of each report are re-checked here (verified_tags: only the page, it is the slow part), then joined
    cut = candidates[offset: offset + limit]
    tag_ctx = _tag_context()
    paged = [{**grouping.merged_story(verified_tags(g[1], tag_ctx)), "marks": m}
             for g, m in zip(cut, marks.marks_for(conn, cut, now))]
    if not owner:
        paged = [public_view(s) for s in paged]
    has_more = offset + limit < len(candidates)
    merged = [g[0] if owner else public_view(g[0]) for g in candidates]
    info = ingestion(conn, now)
    if not owner:
        info["sources"] = [s for s in info["sources"] if not s.get("owner_only")]
    from aiad.news import universe
    info["names"] = universe.freshness(now)   # T-3837: the page says when the company names are not current
    last_ok = epoch_of(info.get("last_ok_at"))
    if last_ok is None and not window:
        status, reason = "UNAVAILABLE", "no news has been ingested by the AI service yet"
    elif last_ok is None or now.timestamp() - last_ok > STALE_AFTER_SECONDS:
        status, reason = "STALE", "the last successful news run is older than 45 minutes; stored stories are shown"
    else:
        status, reason = "OK", None
    from aiad.news.collector import market_mood
    return {"status": status, "reason": reason, "items": paged, "total": len(candidates),
            "page": {"offset": offset, "limit": limit, "returned": len(paged), "hasMore": has_more,
                     "nextOffset": offset + limit if has_more else None},
            "market_mood": market_mood(merged), "ingestion": info, "fetched_at": info.get("last_ok_at"),
            "retention_days": retention_days(), "reports_total": sum(len(g[1]) for g in candidates),
            "hidden_not_news": len(window) - len(news)}


# ---- your names (told by the broker; followed by mood and company research) ----

def save_watch(conn: sqlite3.Connection, symbols: list[str], now: datetime, *, kept: list[dict] | None = None) -> int:
    """``kept`` (T-4079): the parts the broker could not read this time and sent from an earlier read, with that read's time."""
    clean = sorted({str(s).strip().upper() for s in symbols if re.fullmatch(r"[A-Za-z0-9&_. -]{1,40}", str(s).strip())})[:500]
    with conn:
        conn.execute("INSERT OR REPLACE INTO news_watch VALUES (1, ?, ?)", (json.dumps(clean), now.astimezone(UTC).isoformat()))
        conn.execute("INSERT OR REPLACE INTO news_watch_kept VALUES (1, ?)", (json.dumps(list(kept or [])),))
    return len(clean)


def watch_symbols(conn: sqlite3.Connection) -> set[str]:
    row = conn.execute("SELECT symbols_json FROM news_watch WHERE id = 1").fetchone()
    return set(json.loads(row[0])) if row else set()


def watch_freshness(conn: sqlite3.Connection, now: datetime) -> dict:
    """T-4079: how old the watch list is and which of its parts are kept from an earlier read, each with its age in
    minutes and a plain note (the broker keeps a part's last good names when a read fails, never sends an empty list)."""
    row = conn.execute("SELECT updated_at FROM news_watch WHERE id = 1").fetchone()
    kept_row = conn.execute("SELECT kept_json FROM news_watch_kept WHERE id = 1").fetchone()
    updated_at = row[0] if row else None

    def minutes_since(stamp: str) -> int:
        return max(0, int((now - datetime.fromisoformat(stamp)).total_seconds() // 60))

    kept = []
    for part in json.loads(kept_row[0]) if kept_row else []:
        age = minutes_since(part["as_of"])
        kept.append({"part": part["part"], "as_of": part["as_of"], "age_minutes": age,
                     "note": f"Your {part['part']} could not be read just now: the names from {age} min ago are kept."})
    return {"updated_at": updated_at, "age_minutes": minutes_since(updated_at) if updated_at else None, "kept": kept}
