"""T-3609: per-source health of the news collector: for every feed read, when it was last fetched, last answered, its
newest item's time and its last error. One failing source is its own row; it never stops the others (collector.collect).

A source's state on a read: OK, FAILING (its last fetch failed), STALE (no good answer within three cadences),
NEVER_READ, or the list's own state when it is not ENABLED (DISABLED, LICENSING_REVIEW, ...). Shown where news health
already shows: the News page's feed card (ingestion.sources) through the server's news read. T-3611: each row also
carries the registry fields (classification, attribution, retention, redistribution, polling) and its newest errors.
"""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from aiad.news import official, sources

TABLE = """
    CREATE TABLE IF NOT EXISTS news_source_health (source_id TEXT PRIMARY KEY, name TEXT NOT NULL,
        last_fetch_at TEXT, last_ok_at TEXT, last_item_at TEXT, last_error TEXT, last_error_at TEXT,
        consecutive_errors INTEGER NOT NULL DEFAULT 0, items_last INTEGER NOT NULL DEFAULT 0, last_items_at TEXT);
    CREATE TABLE IF NOT EXISTS news_source_errors (source_id TEXT NOT NULL, at TEXT NOT NULL, error TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS news_source_errors_by_source ON news_source_errors (source_id, at);
"""
PUBLISHER_STALE_SECONDS = 6 * 3600   # publisher feeds rotate through the batch, so they have no fixed cadence
ERROR_HISTORY = 20                   # T-3611: failures kept per source (the view shows the newest SHOWN_ERRORS)
SHOWN_ERRORS = 5
HOLD_WORDS = "not asked:"             # T-4234: how collector.fetch words a run that left the site alone (ON_HOLD)


def ensure(conn: sqlite3.Connection) -> None:
    conn.executescript(TABLE)
    have = {r[1] for r in conn.execute("PRAGMA table_info(news_source_health)").fetchall()}
    if "last_items_at" not in have:   # T-3738: a store made before keeps its rows; the column fills on the next good read
        conn.execute("ALTER TABLE news_source_health ADD COLUMN last_items_at TEXT")


def record(conn: sqlite3.Connection, stats: list[dict], now: datetime) -> None:
    """One row per source of the run (stats from collector.collect: source_id, name, ok, fetched, error, last_item_at)."""
    at = now.astimezone(UTC).isoformat()
    with conn:
        for s in stats:
            conn.execute("INSERT OR IGNORE INTO news_source_health (source_id, name) VALUES (?, ?)",
                         (s["source_id"], s.get("name") or s["source_id"]))
            if s.get("ok") and s.get("unchanged"):
                # T-4067: a good answer with nothing new (a 304, or a list whose items were all stored already): it is
                # a good read, but it leaves the last read's item count and "last read that listed items" as they were
                conn.execute("UPDATE news_source_health SET name = ?, last_fetch_at = ?, last_ok_at = ?, "
                             "consecutive_errors = 0 WHERE source_id = ?",
                             (s.get("name") or s["source_id"], at, at, s["source_id"]))
            elif s.get("ok"):
                conn.execute("UPDATE news_source_health SET name = ?, last_fetch_at = ?, last_ok_at = ?, "
                             "last_item_at = COALESCE(MAX(COALESCE(last_item_at, ''), ?), last_item_at), "
                             "consecutive_errors = 0, items_last = ? WHERE source_id = ?",
                             (s.get("name") or s["source_id"], at, at, s.get("last_item_at") or "", int(s.get("fetched") or 0),
                              s["source_id"]))
                if int(s.get("fetched") or 0) > 0:   # T-3738: the last read that listed items (an empty answer is not one)
                    conn.execute("UPDATE news_source_health SET last_items_at = ? WHERE source_id = ?",
                                 (at, s["source_id"]))
            else:
                conn.execute("UPDATE news_source_health SET name = ?, last_fetch_at = ?, last_error = ?, last_error_at = ?, "
                             "consecutive_errors = consecutive_errors + 1, items_last = 0 WHERE source_id = ?",
                             (s.get("name") or s["source_id"], at, str(s.get("error") or "fetch failed")[:220], at,
                              s["source_id"]))
                # T-3611: the error history, the newest ERROR_HISTORY kept per source. T-4234: a run that did not ask the
                # site (ON_HOLD: it asked us to wait) is one more line of the same wait, not a new failure each cadence
                last = conn.execute("SELECT error FROM news_source_errors WHERE source_id = ? ORDER BY at DESC, rowid DESC "
                                    "LIMIT 1", (s["source_id"],)).fetchone()
                if not (s.get("kind") == "ON_HOLD" and last and str(last[0]).startswith(HOLD_WORDS)):
                    conn.execute("INSERT INTO news_source_errors VALUES (?, ?, ?)",
                                 (s["source_id"], at, str(s.get("error") or "fetch failed")[:220]))
                conn.execute("DELETE FROM news_source_errors WHERE source_id = ? AND rowid NOT IN (SELECT rowid FROM "
                             "news_source_errors WHERE source_id = ? ORDER BY at DESC, rowid DESC LIMIT ?)",
                             (s["source_id"], s["source_id"], ERROR_HISTORY))
        conn.execute("UPDATE news_source_health SET last_item_at = NULL WHERE last_item_at = ''")


def last_fetches(conn: sqlite3.Connection) -> dict[str, str | None]:
    return {r[0]: r[1] for r in conn.execute("SELECT source_id, last_fetch_at FROM news_source_health").fetchall()}


def _age(value: str | None, now: datetime) -> float | None:
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return (now - (moment if moment.tzinfo else moment.replace(tzinfo=UTC))).total_seconds()


def view(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict]:
    """The official sources (every one in the list, whatever its state) and the direct publisher feeds, with health."""
    now = now or datetime.now(UTC)
    rows = {r[0]: r for r in conn.execute("SELECT source_id, name, last_fetch_at, last_ok_at, last_item_at, last_error, "
                                          "last_error_at, consecutive_errors, items_last, last_items_at "
                                          "FROM news_source_health")}
    errors: dict[str, list[dict]] = {}
    for sid, at, error in conn.execute("SELECT source_id, at, error FROM news_source_errors ORDER BY at DESC, rowid DESC"):
        if len(errors.setdefault(sid, [])) < SHOWN_ERRORS:
            errors[sid].append({"at": at, "error": error})
    listed = [(s, s.get("tier", "OFFICIAL"), s.get("state", "ENABLED"), int(s.get("cadence_seconds") or 900) * 3)
              for s in official.OFFICIAL_SOURCES]
    listed += [(s, "PUBLISHER", "ENABLED", PUBLISHER_STALE_SECONDS) for s in sources.INDIAN_DIRECT_RSS]
    out = []
    for source, tier, state, stale_after in listed:
        r = rows.get(source["id"])
        if state != "ENABLED":
            health = state
        elif r is None or not r[2]:
            health = "NEVER_READ"
        elif r[7]:
            health = "FAILING"
        else:
            age = _age(r[3], now)
            # T-4051: answered with a well-formed feed that lists nothing (SEBI on 17 Nov 2026): not failing, not fresh
            health = "STALE" if age is None or age > stale_after else "EMPTY" if not r[8] else "OK"
        licence = source.get("licence") or {}
        out.append({"source_id": source["id"], "name": source["name"], "tier": tier, "kind": source.get("kind", "PUBLISHER"),
                    "state": state, "health": health, "licence": licence.get("status", "PUBLISHER_FEED"),
                    "content": licence.get("content", "FEED_TEXT"),
                    "last_fetch_at": r[2] if r else None, "last_ok_at": r[3] if r else None,
                    "last_item_at": r[4] if r else None, "last_error": r[5] if r else None,
                    "last_error_at": r[6] if r else None, "consecutive_errors": int(r[7]) if r else 0,
                    "items_last": int(r[8]) if r else 0,
                    "last_items_at": r[9] if r else None,   # T-3738: its last good read (one that listed items)
                    # T-3611: the registry fields (aiad.news.source_list); a publisher feed is SECONDARY
                    "classification": source.get("classification", "SECONDARY"),
                    "attribution": licence.get("attribution") or f"Source: {source['name']}",
                    "retention_days": (source.get("retention") or {}).get("days"),
                    "redistribution": source.get("redistribution") or "NONE",
                    "owner_only": bool(source.get("owner_only")),   # T-4067: shown to the owner only (BSE)
                    "owner_decision": (source.get("owner_decision") or {}).get("decision"),
                    "polling_seconds": int(source["cadence_seconds"]) if source.get("cadence_seconds") else None,
                    "error_history": errors.get(source["id"], [])})
    out.append(_google_row(rows, errors, now))
    return out


GOOGLE_PREFIX = "google-"


def _google_row(rows: dict, errors: dict[str, list[dict]], now: datetime) -> dict:
    """T-4051: the Google News search feeds (aiad.news.sources.build_sources, one per query, read in rotation) as ONE
    row: how many answer, how many fail now, the newest good answer and the newest errors. Before, they had health rows
    but no place in the view, so most of a run's failures could not be seen on the News or System page."""
    mine = [r for sid, r in rows.items() if sid.startswith(GOOGLE_PREFIX)]
    read = [r for r in mine if r[2]]
    failing = [r for r in read if r[7]]
    last_ok = max((r[3] for r in read if r[3]), default=None)
    age = _age(last_ok, now)
    if not read:
        health = "NEVER_READ"
    elif len(failing) == len(read):
        health = "FAILING"
    elif age is None or age > PUBLISHER_STALE_SECONDS:
        health = "STALE"
    else:
        health = "DEGRADED" if failing else "OK"
    newest_error = max(failing, key=lambda r: r[6] or "", default=None)
    history = sorted((e for sid, rows_ in errors.items() if sid.startswith(GOOGLE_PREFIX) for e in rows_),
                     key=lambda e: e["at"], reverse=True)[:SHOWN_ERRORS]
    return {"source_id": "google-news", "name": f"Google News searches ({len(read)} feeds read)", "tier": "AGGREGATOR",
            "kind": "SEARCH_FEED", "state": "ENABLED", "health": health, "licence": "PERSONAL_FEED_READER",
            "content": "FEED_TEXT", "feeds_read": len(read), "feeds_failing": len(failing),
            "last_fetch_at": max((r[2] for r in read), default=None), "last_ok_at": last_ok,
            "last_item_at": max((r[4] for r in read if r[4]), default=None),
            "last_error": (f"{len(failing)} of {len(read)} searches failing; newest: {newest_error[5]}"
                           if newest_error else None),
            "last_error_at": newest_error[6] if newest_error else None,
            "consecutive_errors": max((int(r[7]) for r in read), default=0),
            "items_last": sum(int(r[8]) for r in read), "classification": "AGGREGATOR",
            "attribution": "Index: Google News; each story belongs to its publisher",
            "retention_days": None, "redistribution": "NONE", "polling_seconds": None, "error_history": history}
