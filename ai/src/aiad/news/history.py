"""T-3609: the news store's history: every report as first seen, its versions, its topic versions, and the read of what
was known before a moment (replays and backtests).

Three ids, never merged: an ARTICLE is one source's report (its own key, aiad.news.collector.article_key); a STORY is
the store's row in news_items that one or more articles feed (news_article_story, linked when first seen); an EVENT
(core/market_events) is not made here. Observations are immutable: a fetch whose content (title, text, publish time,
link) differs from the article's last version is a NEW revision with its own fetched_at; an unchanged re-fetch only
moves last_seen_at. Interpretations (a filing's topic, aiad.news.taxonomy) are versioned apart, each with classified_at
and available_at. `known_before(T)` returns, per article first seen at or before T, the version and the topic version
that were available at T, never a later correction.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta

from aiad.news import official
from aiad.news.contracts import STALE_AFTER_SECONDS

SCHEMA = "aiad.news.known_before.v1"
DEFAULT_LOOKBACK_HOURS = 72
MAX_ITEMS = 2000

TABLES = """
    CREATE TABLE IF NOT EXISTS news_observations (article_id TEXT NOT NULL, revision INTEGER NOT NULL,
        source_id TEXT NOT NULL, url TEXT, title TEXT NOT NULL, summary TEXT NOT NULL, published_at TEXT,
        published_raw TEXT, time_precision TEXT NOT NULL, content_hash TEXT NOT NULL, licence TEXT NOT NULL,
        first_seen_at TEXT NOT NULL, fetched_at TEXT NOT NULL, last_seen_at TEXT NOT NULL,
        PRIMARY KEY (article_id, revision));
    CREATE INDEX IF NOT EXISTS idx_news_observations_fetched ON news_observations(fetched_at);
    CREATE TABLE IF NOT EXISTS news_article_story (article_id TEXT PRIMARY KEY, story_id TEXT NOT NULL,
        linked_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS news_classifications (article_id TEXT NOT NULL, version INTEGER NOT NULL,
        topic TEXT NOT NULL, rule TEXT NOT NULL, taxonomy_version TEXT NOT NULL, subject TEXT NOT NULL,
        observation_revision INTEGER NOT NULL, classified_at TEXT NOT NULL, available_at TEXT NOT NULL,
        PRIMARY KEY (article_id, version));
"""


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLES)


def stamp(moment: datetime) -> str:
    """One fixed text form (UTC, microseconds), so stored times compare as text."""
    return moment.astimezone(UTC).isoformat(timespec="microseconds")


def content_hash(raw: dict) -> str:
    basis = json.dumps([raw.get("title") or "", raw.get("description") or "", raw.get("publishedAt") or "",
                        raw.get("link") or ""], ensure_ascii=False)
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def record(conn: sqlite3.Connection, reports: list[dict], now: datetime) -> dict:
    """Keep every report of a run (after store.upsert, so each article's story is known): a new article, a new version
    of a known one, or an unchanged re-fetch. Official items also get their topic, versioned. Returns the counts."""
    from aiad.news.collector import article_key

    at = stamp(now)
    counts = {"new_articles": 0, "new_versions": 0, "unchanged": 0, "classified": 0}
    with conn:
        for raw in reports:
            article, digest = article_key(raw), content_hash(raw)
            last = conn.execute("SELECT revision, content_hash, first_seen_at FROM news_observations WHERE article_id = ? "
                                "ORDER BY revision DESC LIMIT 1", (article,)).fetchone()
            if last and last[1] == digest:
                conn.execute("UPDATE news_observations SET last_seen_at = ? WHERE article_id = ? AND revision = ?",
                             (at, article, last[0]))
                counts["unchanged"] += 1
                revision = last[0]
            else:
                revision = (last[0] + 1) if last else 1
                conn.execute("INSERT INTO news_observations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (article, revision, raw.get("sourceId") or "", raw.get("link") or None, raw.get("title") or "",
                              raw.get("description") or "", raw.get("publishedAt") or None,
                              raw.get("publishedRaw") or None, raw.get("timePrecision") or _precision(raw),
                              digest, raw.get("licence") or "FEED_TEXT", last[2] if last else at, at, at))
                counts["new_versions" if last else "new_articles"] += 1
            story = conn.execute("SELECT dedup_key FROM news_aliases WHERE alias_key = ?", (article,)).fetchone()
            if story:
                conn.execute("INSERT OR IGNORE INTO news_article_story VALUES (?, ?, ?)", (article, story[0], at))
            topic = raw.get("topic")
            if topic:
                counts["classified"] += _classify(conn, article, topic, raw.get("subject") or "", revision, at)
    return counts


def _precision(raw: dict) -> str:
    return "EXACT" if raw.get("publishedAt") else "MISSING"


def _classify(conn: sqlite3.Connection, article: str, topic: dict, subject: str, revision: int, at: str) -> int:
    """A new topic version only when the topic, its rule or the table's version changed (a re-read adds nothing)."""
    last = conn.execute("SELECT version, topic, rule, taxonomy_version FROM news_classifications WHERE article_id = ? "
                        "ORDER BY version DESC LIMIT 1", (article,)).fetchone()
    if last and tuple(last[1:]) == (topic["topic"], topic["rule"], topic["taxonomy_version"]):
        return 0
    conn.execute("INSERT INTO news_classifications VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (article, (last[0] + 1) if last else 1, topic["topic"], topic["rule"], topic["taxonomy_version"],
                  subject[:300], revision, at, at))
    return 1


def _ok_runs(conn: sqlite3.Connection) -> list[datetime]:
    out = []
    for (value,) in conn.execute("SELECT run_at FROM news_runs WHERE status = 'OK'").fetchall():
        try:
            moment = datetime.fromisoformat(str(value))
        except ValueError:
            continue
        out.append(moment if moment.tzinfo else moment.replace(tzinfo=UTC))
    return out


def known_before(conn: sqlite3.Connection, before: datetime, *, lookback_hours: int = DEFAULT_LOOKBACK_HOURS,
                 source_ids: list[str] | None = None, limit: int = 500) -> dict:
    """What the store knew at `before`: each article first seen in the `lookback_hours` up to `before`, as the version
    and topic version available then, with its earlier versions; newest first. status says how complete that knowledge
    was: OK (a successful news run within STALE_AFTER_SECONDS before), STALE (the last one was older), UNAVAILABLE (no run
    had succeeded by then). An empty OK list means no report was seen, never that nothing happened elsewhere."""
    before = before if before.tzinfo else before.replace(tzinfo=UTC)
    upto, since = stamp(before), stamp(before - timedelta(hours=max(1, min(24 * 30, int(lookback_hours)))))
    limit = max(1, min(MAX_ITEMS, int(limit)))
    where, args = "", [upto, since, upto]
    if source_ids:
        where = f" AND o.source_id IN ({','.join('?' * len(source_ids))})"
        args += list(source_ids)
    rows = conn.execute(
        "WITH latest AS (SELECT article_id, MAX(revision) AS rev FROM news_observations WHERE fetched_at <= ? "
        "GROUP BY article_id) SELECT o.article_id, o.revision, o.source_id, o.url, o.title, o.summary, o.published_at, "
        "o.published_raw, o.time_precision, o.content_hash, o.licence, o.first_seen_at, o.fetched_at "
        "FROM news_observations o JOIN latest l ON o.article_id = l.article_id AND o.revision = l.rev "
        f"WHERE o.first_seen_at >= ? AND o.first_seen_at <= ?{where} "
        "ORDER BY COALESCE(o.published_at, o.first_seen_at) DESC LIMIT ?", (*args, limit)).fetchall()
    items = []
    for r in rows:
        article = r[0]
        versions = conn.execute("SELECT revision, fetched_at, content_hash, published_at FROM news_observations "
                                "WHERE article_id = ? AND fetched_at <= ? ORDER BY revision", (article, upto)).fetchall()
        topic = conn.execute("SELECT version, topic, rule, taxonomy_version, subject, observation_revision, classified_at, "
                             "available_at FROM news_classifications WHERE article_id = ? AND available_at <= ? "
                             "ORDER BY version DESC LIMIT 1", (article, upto)).fetchone()
        story = conn.execute("SELECT story_id FROM news_article_story WHERE article_id = ? AND linked_at <= ?",
                             (article, upto)).fetchone()
        official_item = official.is_official(r[2])
        items.append({
            "article_id": article, "story_id": story[0] if story else None, "source_id": r[2], "official": official_item,
            "url": r[3], "title": r[4], "summary": r[5], "published_at": r[6], "published_raw": r[7],
            "time_precision": r[8], "content_hash": r[9], "licence": r[10], "first_seen_at": r[11],
            "revision": r[1], "revision_at": r[12],
            "versions": [{"revision": v[0], "fetched_at": v[1], "content_hash": v[2], "published_at": v[3]} for v in versions],
            "classification": ({"version": topic[0], "topic": topic[1], "rule": topic[2], "taxonomy_version": topic[3],
                                "subject": topic[4], "observation_revision": topic[5], "classified_at": topic[6],
                                "available_at": topic[7]} if topic else None),
            "classification_status": "CLASSIFIED" if topic else "PENDING" if official_item else "NOT_APPLICABLE",
        })
    runs = [t for t in _ok_runs(conn) if t <= before]
    last_ok = max(runs) if runs else None
    if last_ok is None:
        status, reason = "UNAVAILABLE", "no news run had succeeded by then: nothing is known, which is not 'no news'"
    elif (before - last_ok).total_seconds() > STALE_AFTER_SECONDS:
        status, reason = "STALE", "the last successful news run before then was older than 45 minutes"
    else:
        status, reason = "OK", None
    return {"schema_version": SCHEMA, "known_before": before.isoformat(), "status": status, "reason": reason,
            "last_ok_run_at": last_ok.isoformat() if last_ok else None, "items": items, "returned": len(items)}


def prune(conn: sqlite3.Connection, keep_days: int, now: datetime) -> int:
    """History of articles last seen before the retention window goes with the stories (store.prune), except articles
    whose story is still kept (company results and actions). Returns the observation rows removed."""
    cutoff = stamp(now - timedelta(days=keep_days))
    old = [r[0] for r in conn.execute(
        "SELECT o.article_id FROM news_observations o LEFT JOIN news_article_story s ON s.article_id = o.article_id "
        "GROUP BY o.article_id HAVING MAX(o.last_seen_at) < ? AND (MAX(s.story_id) IS NULL OR MAX(s.story_id) NOT IN "
        "(SELECT dedup_key FROM news_items))", (cutoff,)).fetchall()]
    removed = 0
    for article in old:
        removed += conn.execute("DELETE FROM news_observations WHERE article_id = ?", (article,)).rowcount
        conn.execute("DELETE FROM news_classifications WHERE article_id = ?", (article,))
        conn.execute("DELETE FROM news_article_story WHERE article_id = ?", (article,))
    return removed
