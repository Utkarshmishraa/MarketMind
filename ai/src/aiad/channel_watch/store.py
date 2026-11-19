"""The channel watch's own local SQLite: raw posts (so a better parser can be re-run over them), trades (one per idea, its
whole life), the evidence per trade and one report row per day. File: AIAD_CHANNEL_DB, else <ai data dir>/channel_watch.sqlite3.
Never committed, never shown to a viewer (the front door treats it as an owner-only read). One short connection per call.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from aiad.channel_watch.contracts import IST, Post
from aiad.channel_watch.parser import Applied, Trade
from aiad.knowledge.store import connect_db

SCHEMA = """
CREATE TABLE IF NOT EXISTS posts (
    post_id TEXT PRIMARY KEY, at TEXT NOT NULL, day TEXT NOT NULL, text TEXT NOT NULL, reply_to TEXT, has_image INTEGER NOT NULL,
    kind TEXT NOT NULL, flags TEXT NOT NULL, trade_id TEXT, linked_by TEXT, unlinked INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS trades (
    trade_id TEXT PRIMARY KEY, day TEXT NOT NULL, idea_time TEXT NOT NULL, underlying TEXT NOT NULL, side TEXT NOT NULL,
    closed INTEGER NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS evidence (
    trade_id TEXT PRIMARY KEY, at_idea TEXT, after_day TEXT, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reports (day TEXT PRIMARY KEY, body TEXT NOT NULL, built_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS post_edits (id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL, edited_at TEXT NOT NULL, old_text TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS trades_day ON trades(day);
CREATE INDEX IF NOT EXISTS posts_day ON posts(day);
"""


def db_path() -> Path:
    """AIAD_CHANNEL_DB, else channel_watch.sqlite3 in the ai data folder."""
    override = os.environ.get("AIAD_CHANNEL_DB", "").strip()
    if override:
        return Path(override)
    from aiad.storage.db import default_data_dir
    return default_data_dir() / "channel_watch.sqlite3"


def connect(path: Path | None = None) -> sqlite3.Connection:
    """A connection (WAL + busy timeout through connect_db) with the schema in place."""
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = connect_db(str(target), timeout=10.0)
    conn.executescript(SCHEMA)
    return conn


def save_post(conn: sqlite3.Connection, post: Post, applied: Applied) -> None:
    """Keep the post raw with what the parser made of it (idempotent on the post id)."""
    conn.execute("INSERT OR REPLACE INTO posts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (post.post_id, post.at.isoformat(timespec="seconds"), post.at.astimezone(IST).date().isoformat(), post.text,
                  post.reply_to, int(post.has_image), applied.kind, json.dumps(applied.flags),
                  applied.trade.trade_id if applied.trade else None, applied.linked_by, int(applied.unlinked)))
    conn.commit()


def save_late(conn: sqlite3.Connection, post: Post, why: str) -> None:
    """Keep a post that arrived outside the window (or as history) raw and flagged ``late read``; it is never processed."""
    conn.execute("INSERT OR IGNORE INTO posts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (post.post_id, post.at.isoformat(timespec="seconds"), post.at.astimezone(IST).date().isoformat(), post.text,
                  post.reply_to, int(post.has_image), "late read", json.dumps([why]), None, None, 0))
    conn.commit()


def post_row(conn: sqlite3.Connection, post_id: str) -> dict[str, Any] | None:
    """The kept post (text, kind) or None."""
    row = conn.execute("SELECT text, kind FROM posts WHERE post_id = ?", (post_id,)).fetchone()
    return {"text": row[0], "kind": row[1]} if row else None


def save_edit(conn: sqlite3.Connection, post: Post, applied: Applied | None, old_text: str, edited_at: datetime) -> None:
    """The channel edited a post: keep the previous text, then the new text with what the parser now makes of it."""
    conn.execute("INSERT INTO post_edits (post_id, edited_at, old_text) VALUES (?,?,?)", (post.post_id, edited_at.isoformat(timespec="seconds"), old_text))
    conn.execute("UPDATE posts SET text = ?, kind = ?, flags = ? WHERE post_id = ?",
                 (post.text, applied.kind if applied else "other", json.dumps(applied.flags if applied else []), post.post_id))
    conn.commit()


def post_exists(conn: sqlite3.Connection, post_id: str) -> bool:
    """True when this post id was already kept (a reconnect can deliver one twice)."""
    return conn.execute("SELECT 1 FROM posts WHERE post_id = ?", (post_id,)).fetchone() is not None


def save_trade(conn: sqlite3.Connection, trade: Trade) -> None:
    """Keep the trade as it is now."""
    conn.execute("INSERT OR REPLACE INTO trades VALUES (?,?,?,?,?,?,?)",
                 (trade.trade_id, trade.idea_time.astimezone(IST).date().isoformat(), trade.idea_time.isoformat(timespec="seconds"),
                  trade.contract.underlying, trade.contract.side, int(trade.closed), json.dumps(trade.to_dict())))
    conn.commit()


def open_trades(conn: sqlite3.Connection, today: str, days_back: int = 5) -> list[Trade]:
    """Trades not yet ended from the last few days (a trade can be held overnight)."""
    since = (datetime.fromisoformat(today) - timedelta(days=days_back)).date().isoformat()
    return [Trade.from_dict(json.loads(r[0])) for r in conn.execute("SELECT body FROM trades WHERE closed = 0 AND day >= ?", (since,))]


def trades_of(conn: sqlite3.Connection, day: str) -> list[dict[str, Any]]:
    """The day's trades with their evidence, newest first (what the owner's card and the report read)."""
    out = []
    for body, at_idea, after in conn.execute(
            "SELECT t.body, e.at_idea, e.after_day FROM trades t LEFT JOIN evidence e ON e.trade_id = t.trade_id "
            "WHERE t.day = ? ORDER BY t.idea_time DESC", (day,)):
        out.append({**json.loads(body), "evidence": json.loads(at_idea) if at_idea else None,
                    "after_day": json.loads(after) if after else None})
    return out


def latest_day(conn: sqlite3.Connection) -> str | None:
    """The newest day that holds a trade."""
    row = conn.execute("SELECT MAX(day) FROM trades").fetchone()
    return row[0] if row else None


def save_evidence(conn: sqlite3.Connection, trade_id: str, now: datetime, *, at_idea: dict | None = None, after_day: dict | None = None) -> None:
    """Keep the evidence of a trade (each half is written on its own; the other half is left as it was)."""
    row = conn.execute("SELECT at_idea, after_day FROM evidence WHERE trade_id = ?", (trade_id,)).fetchone() or (None, None)
    conn.execute("INSERT OR REPLACE INTO evidence VALUES (?,?,?,?)",
                 (trade_id, json.dumps(at_idea) if at_idea is not None else row[0],
                  json.dumps(after_day) if after_day is not None else row[1], now.isoformat(timespec="seconds")))
    conn.commit()


def trades_without_after_day(conn: sqlite3.Connection, day: str) -> list[Trade]:
    """The day's trades whose after-day check has not been written yet."""
    rows = conn.execute("SELECT t.body FROM trades t LEFT JOIN evidence e ON e.trade_id = t.trade_id "
                        "WHERE t.day = ? AND (e.after_day IS NULL)", (day,)).fetchall()
    return [Trade.from_dict(json.loads(r[0])) for r in rows]


def post_counts(conn: sqlite3.Connection, day: str) -> dict[str, int]:
    """Posts of the day by the kind the parser gave them."""
    return {k: n for k, n in conn.execute("SELECT kind, COUNT(*) FROM posts WHERE day = ? GROUP BY kind", (day,))}


def save_report(conn: sqlite3.Connection, day: str, body: dict[str, Any], now: datetime) -> None:
    """The day's report row (replaced when rebuilt)."""
    conn.execute("INSERT OR REPLACE INTO reports VALUES (?,?,?)", (day, json.dumps(body), now.isoformat(timespec="seconds")))
    conn.commit()


def report_of(conn: sqlite3.Connection, day: str | None = None) -> dict[str, Any] | None:
    """One day's report row, or the newest."""
    row = (conn.execute("SELECT body FROM reports WHERE day = ?", (day,)) if day else
           conn.execute("SELECT body FROM reports ORDER BY day DESC LIMIT 1")).fetchone()
    return json.loads(row[0]) if row else None


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    """A small status value (state, last post time, last error line)."""
    conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (key, json.dumps(value)))
    conn.commit()


def meta(conn: sqlite3.Connection) -> dict[str, Any]:
    """Every status value."""
    return {k: json.loads(v) for k, v in conn.execute("SELECT key, value FROM meta")}
