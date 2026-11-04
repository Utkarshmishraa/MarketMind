"""As-of news features from the live news store the AI news service writes (T-014, T-2780). Read-only; never writes it.

Store: the AI service's ``news.sqlite3`` (``ai/src/aiad/news/store.py``; ``news_items``: one row per story, its
``payload_json`` holds the stock tags in ``symbols``). T-2780: the old source, the server's ``news.db news_history``,
stopped on 22 Oct 2026 when news moved to the AI service, and nothing checked where its coverage ended, so every
signal after that read "0 stories, OK" (= wrongly "no news").

A story counts for symbol S at signal time t only when it had been captured by t: its known time is ``ingested_at``,
the store's first capture (publishedAt is ignored: a story published earlier but captured later was not available).
Coverage is checked at both ends, so "no news" and "news not collected" are never confused:
- before the first complete capture -> NO_COVERAGE. The store prunes stories not seen for its retention window
  (``news_retention_runs``), so coverage starts at the later of the first stored story and the newest cutoff of a
  prune that removed rows;
- after the store's last capture (the newest story or successful news run) -> NOT_COVERED.
Sentiment is UNAVAILABLE: stories carry none by design (news is information, not a recommendation).
"""
from __future__ import annotations

import json
import os
import sqlite3
from bisect import bisect_right
from datetime import datetime, timedelta
from pathlib import Path

from backtest.selection import resolve

UNAVAILABLE = "UNAVAILABLE"
NO_COVERAGE = "NO_COVERAGE"
NOT_COVERED = "NOT_COVERED"
OK = "OK"
STORE_ENV = "AIAD_NEWS_DB"      # the same override the AI news store itself reads (aiad.news.store.db_path)


def _parse(value) -> datetime | None:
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


def _store_path(cfg: dict) -> Path | None:
    override = os.environ.get(STORE_ENV, "").strip()
    for candidate in ([override] if override else []) + list(cfg["databases"]):
        path = resolve(candidate)
        if path.is_file():
            return path
    return None


def _complete_from(conn: sqlite3.Connection, tables: set[str], first: datetime | None) -> datetime | None:
    """The first capture time from which the store still holds every story: after a prune that removed rows, stories
    first captured before that run's cutoff may be gone."""
    if first is None or "news_retention_runs" not in tables:
        return first
    start = first
    for run_at, days in conn.execute("SELECT run_at, window_days FROM news_retention_runs WHERE pruned > 0"):
        at = _parse(run_at)
        if at is not None:
            start = max(start, at - timedelta(days=int(days)))
    return start


class NewsFeatures:
    def __init__(self, stories: dict[str, list[datetime]], coverage_start: datetime | None, status: str,
                 config: dict, detail: str = "", coverage_end: datetime | None = None) -> None:
        self.stories = {k: sorted(v) for k, v in stories.items()}
        self.coverage_start, self.coverage_end = coverage_start, coverage_end
        self.status, self.detail, self.config = status, detail, config

    @classmethod
    def unavailable(cls, config: dict, detail: str) -> "NewsFeatures":
        return cls({}, None, UNAVAILABLE, config, detail)

    @classmethod
    def from_store(cls, config: dict, until: datetime | None = None) -> "NewsFeatures":
        path = _store_path(config["news"])
        if path is None:
            return cls.unavailable(config, "news store not found")
        try:
            conn, mode = open_read_only(path)
        except sqlite3.Error as exc:
            return cls.unavailable(config, f"news store not readable: {type(exc).__name__}")
        try:
            with conn:
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
                if "news_items" not in tables:
                    return cls.unavailable(config, f"{path} has no news_items table (not the AI news store)")
                first, last = conn.execute("SELECT MIN(ingested_at), MAX(ingested_at) FROM news_items").fetchone()
                last_run = conn.execute("SELECT MAX(run_at) FROM news_runs WHERE status = 'OK'").fetchone()[0] \
                    if "news_runs" in tables else None
                start = _complete_from(conn, tables, _parse(first) if first else None)
                rows = conn.execute("SELECT dedup_key, ingested_at, payload_json FROM news_items").fetchall()
        except sqlite3.Error as exc:
            return cls.unavailable(config, f"news query failed: {type(exc).__name__}")
        finally:
            conn.close()
        ends = [t for t in (_parse(last) if last else None, _parse(last_run) if last_run else None) if t]
        return cls.from_rows(rows, start, config, until, f"{path} ({mode})", coverage_end=max(ends) if ends else None)

    @classmethod
    def from_rows(cls, rows, coverage_start: datetime | None, config: dict, until: datetime | None = None,
                  detail: str = "", coverage_end: datetime | None = None) -> "NewsFeatures":
        """``rows`` = (story key, first capture time ISO, payload JSON with a ``symbols`` list)."""
        stories: dict[str, list[datetime]] = {}
        for _, known, payload in rows:
            at = _parse(known)
            if at is None or (until is not None and at > until):
                continue
            try:
                symbols = json.loads(payload or "{}").get("symbols") or []
            except (ValueError, AttributeError):
                continue
            for tag in {str(t).strip().upper() for t in symbols if str(t).strip()}:
                stories.setdefault(tag, []).append(at)
        status = OK if coverage_start and coverage_end else UNAVAILABLE
        return cls(stories, coverage_start, status, config, detail, coverage_end)

    def features(self, symbol: str, at: datetime) -> dict:
        windows = self.config["news"]["windows_hours"]
        keys = [f"news_count_{name}" for name in windows]
        if self.status != OK:
            return {**dict.fromkeys(keys), "news_status": self.status, "news_sentiment": None}
        if at < self.coverage_start:
            return {**dict.fromkeys(keys), "news_status": NO_COVERAGE, "news_sentiment": None}
        if at > self.coverage_end:      # T-2780: after the last capture the store cannot say "no news"
            return {**dict.fromkeys(keys), "news_status": NOT_COVERED, "news_sentiment": None}
        times = self.stories.get(symbol.upper(), [])
        upto = bisect_right(times, at)                  # known at or before the signal time only
        out = {"news_status": OK, "news_sentiment": None}
        for name, hours in windows.items():
            start = at - timedelta(hours=hours)
            out[f"news_count_{name}"] = float(upto - bisect_right(times, start)) if start >= self.coverage_start else None
        return out
