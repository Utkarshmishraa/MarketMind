"""As-of news features from the server's stored news (T-014). Read-only; never writes the news store.

A story counts for symbol S at signal time t only when MIA had captured it by t: its known time is the
FIRST ``captured_at`` of the item (publishedAt is ignored — a story published earlier but captured later
was not available to MIA). Before the store's first capture the features are None with status
NO_COVERAGE, so "no news" and "news not collected yet" are never confused. Sentiment is UNAVAILABLE: the
store keeps ``signal = INFORMATION`` for every row by design (news is not a recommendation).
"""
from __future__ import annotations

import sqlite3
from bisect import bisect_right
from datetime import datetime, timedelta
from pathlib import Path

from replay_lab.selection import resolve

UNAVAILABLE = "UNAVAILABLE"
NO_COVERAGE = "NO_COVERAGE"
OK = "OK"


def _parse(value: str) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else None   # naive timestamps cannot be placed safely; skipped


def open_read_only(path: Path) -> tuple[sqlite3.Connection, str]:
    """Open the store read-only. ``mode=ro`` first; if the file's directory is not writable for this user
    (no -shm can be created) fall back to ``immutable=1``, which reads the committed file as-is and is
    reported in the dataset metadata."""
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=30)
        conn.execute("PRAGMA busy_timeout = 30000")
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        return conn, "read_only"
    except sqlite3.OperationalError:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=30)
        return conn, "immutable_snapshot"


class NewsFeatures:
    def __init__(self, stories: dict[str, list[datetime]], coverage_start: datetime | None, status: str,
                 config: dict, detail: str = "") -> None:
        self.stories = {k: sorted(v) for k, v in stories.items()}
        self.coverage_start, self.status, self.detail, self.config = coverage_start, status, detail, config

    @classmethod
    def unavailable(cls, config: dict, detail: str) -> "NewsFeatures":
        return cls({}, None, UNAVAILABLE, config, detail)

    @classmethod
    def from_store(cls, config: dict, until: datetime | None = None) -> "NewsFeatures":
        cfg = config["news"]
        path = next((resolve(p) for p in cfg["databases"] if resolve(p).is_file()), None)
        if path is None:
            return cls.unavailable(config, "news store not found")
        try:
            conn, mode = open_read_only(path)
        except sqlite3.Error as exc:
            return cls.unavailable(config, f"news store not readable: {type(exc).__name__}")
        column, table = cfg["known_time_column"], cfg["table"]
        try:
            with conn:
                first = conn.execute(f"SELECT MIN({column}) FROM {table}").fetchone()[0]
                rows = conn.execute(f"SELECT item_id, MIN({column}), MAX(ticker_tags) FROM {table} "
                                    f"WHERE ticker_tags != '' GROUP BY item_id").fetchall()
        except sqlite3.Error as exc:
            return cls.unavailable(config, f"news query failed: {type(exc).__name__}")
        finally:
            conn.close()
        return cls.from_rows(rows, _parse(first) if first else None, config, until, f"{path} ({mode})")

    @classmethod
    def from_rows(cls, rows, coverage_start: datetime | None, config: dict, until: datetime | None = None,
                  detail: str = "") -> "NewsFeatures":
        """``rows`` = (item_id, first known time ISO, comma-separated ticker tags)."""
        stories: dict[str, list[datetime]] = {}
        for _, known, tags in rows:
            at = _parse(known)
            if at is None or (until is not None and at > until):
                continue
            for tag in {t.strip().upper() for t in (tags or "").split(",") if t.strip()}:
                stories.setdefault(tag, []).append(at)
        return cls(stories, coverage_start, OK if coverage_start else UNAVAILABLE, config, detail)

    def features(self, symbol: str, at: datetime) -> dict:
        windows = self.config["news"]["windows_hours"]
        keys = [f"news_count_{name}" for name in windows]
        if self.status != OK:
            return {**dict.fromkeys(keys), "news_status": self.status, "news_sentiment": None}
        if self.coverage_start is None or at < self.coverage_start:
            return {**dict.fromkeys(keys), "news_status": NO_COVERAGE, "news_sentiment": None}
        times = self.stories.get(symbol.upper(), [])
        upto = bisect_right(times, at)                  # known at or before the signal time only
        out = {"news_status": OK, "news_sentiment": None}
        for name, hours in windows.items():
            start = at - timedelta(hours=hours)
            out[f"news_count_{name}"] = float(upto - bisect_right(times, start)) \
                if at - timedelta(hours=hours) >= self.coverage_start else None
        return out
