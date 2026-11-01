"""The server's old news store (news.db news_history) as test fixture data (T-1257): the server no longer writes it, so
tests that read stored headlines create the legacy table and their rows here, with the schema the old collector made
(columns, the UNIQUE key and the captured_at index)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS news_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL, captured_at TEXT NOT NULL, capture_date TEXT NOT NULL,
    title TEXT NOT NULL, region TEXT NOT NULL, signal TEXT NOT NULL, confidence REAL NOT NULL, rank_score REAL NOT NULL,
    source_count INTEGER NOT NULL, ticker_tags TEXT NOT NULL DEFAULT '', ai_summary TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL, UNIQUE(item_id, capture_date));
CREATE INDEX IF NOT EXISTS idx_news_history_captured ON news_history(captured_at, id);
"""


def write_rows(db_path: Path | str, items: list[dict], captured_at: datetime | None = None) -> None:
    """Store ``items`` (legacy /news item dicts) as one capture, the way the old collector did."""
    at = (captured_at or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript(SCHEMA)
        for item in items:
            conn.execute(
                "INSERT OR IGNORE INTO news_history (item_id, captured_at, capture_date, title, region, signal, confidence,"
                " rank_score, source_count, ticker_tags, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (item.get("id", ""), at, at[:10], item.get("title", "") or "", item.get("region", "GLOBAL"),
                 item.get("signal", "INFORMATION"), float(item.get("confidence") or 0), float(item.get("rankScore") or 0),
                 int((item.get("verification") or {}).get("sourceCount", 0)), ",".join(item.get("tickers") or []),
                 json.dumps(item, ensure_ascii=True)))
        conn.commit()
    finally:
        conn.close()
