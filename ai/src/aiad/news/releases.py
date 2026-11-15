"""T-3611: when a scheduled release actually came out, as the news collector first saw its issuer's own announcement.

The schedule itself (dates and times, with their primary source) is core's event calendar (config/event_calendar.yaml
and the market_events store); this module only records the ACTUAL side: an official item whose title is the issuer's
standard announcement title for a release, by a fixed rule table (never a model). Read by core market_events
(`release_actuals`) over GET /v1/news/releases, which pairs each sighting with its scheduled entry.

A sighting is append-only: the first time the store saw it is kept (INSERT OR IGNORE), so a re-fetch or a corrected
item never moves the actual release time later or earlier.
"""
from __future__ import annotations

import re
import sqlite3
from datetime import UTC, datetime

# (source id, title rule, release id): the issuers' standard announcement titles. UNCALIBRATED: none of them was in the
# 14 Nov 2026 feeds (no decision that week); a title the rule misses leaves the actual time unknown, never wrong.
RULES: tuple[tuple[str, re.Pattern, str], ...] = (
    ("fed-press-all", re.compile(r"^Federal Reserve issues FOMC statement\b", re.I), "US_FOMC"),
    ("ecb-press", re.compile(r"^Monetary policy decisions\b", re.I), "EU_ECB_POLICY"),
    ("rbi-press-releases", re.compile(r"\bMonetary Policy Statement\b|\bResolution of the Monetary Policy Committee\b",
                                      re.I), "IN_RBI_MPC"),
)
TABLE = """
    CREATE TABLE IF NOT EXISTS news_release_sightings (release TEXT NOT NULL, source_id TEXT NOT NULL,
        title TEXT NOT NULL, link TEXT NOT NULL, published_at TEXT, first_seen_at TEXT NOT NULL,
        PRIMARY KEY (release, link));
"""


def match(source_id: str, title: str) -> str | None:
    """The release an official item announces, or None."""
    for sid, rule, release in RULES:
        if sid == source_id and rule.search(title or ""):
            return release
    return None


def record(conn: sqlite3.Connection, reports: list[dict], now: datetime) -> int:
    """Every report that names a release, kept as first seen; returns how many were new."""
    conn.executescript(TABLE)
    seen_at = now.astimezone(UTC).isoformat()
    new = 0
    with conn:
        for r in reports:
            if not r.get("release") or not r.get("link"):
                continue
            cur = conn.execute("INSERT OR IGNORE INTO news_release_sightings VALUES (?, ?, ?, ?, ?, ?)",
                               (r["release"], str(r.get("sourceId") or ""), str(r.get("title") or "")[:260],
                                str(r["link"]), r.get("publishedAt") or None, seen_at))
            new += cur.rowcount
    return new


def since(conn: sqlite3.Connection, moment: datetime, limit: int = 200) -> list[dict]:
    """Sightings first seen at or after ``moment``, oldest first."""
    conn.executescript(TABLE)
    rows = conn.execute("SELECT release, source_id, title, link, published_at, first_seen_at FROM news_release_sightings "
                        "WHERE first_seen_at >= ? ORDER BY first_seen_at LIMIT ?",
                        (moment.astimezone(UTC).isoformat(), max(1, min(int(limit), 1000)))).fetchall()
    return [{"release": r[0], "source_id": r[1], "title": r[2], "link": r[3], "published_at": r[4], "first_seen_at": r[5]}
            for r in rows]
