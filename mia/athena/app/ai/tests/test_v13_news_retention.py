"""T-450: news history retention is opt-in; the default keeps all rows."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from src.services import market_feed


@pytest.fixture
def history_db(tmp_path, monkeypatch):
    path = tmp_path / "news.sqlite3"
    monkeypatch.setattr(market_feed, "_shared_db_path", lambda: str(path))
    market_feed._ensure_db_done = False
    market_feed._ensure_db()
    yield
    market_feed._ensure_db_done = False


def _add_row(captured_at: datetime, item_id: str) -> None:
    with market_feed._connect_db() as conn:
        conn.execute(
            """INSERT INTO news_history
               (item_id,captured_at,capture_date,title,region,signal,confidence,rank_score,source_count,payload_json)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (item_id, captured_at.isoformat(), captured_at.date().isoformat(), item_id, "IN", "HOLD", 0.5, 0, 1,
             json.dumps({"id": item_id})),
        )


def _ids() -> set[str]:
    with market_feed._connect_db() as conn:
        return {row[0] for row in conn.execute("SELECT item_id FROM news_history")}


@pytest.mark.parametrize("configured", [None, "0", "-1", "invalid"])
def test_history_is_kept_when_retention_is_unset_or_not_positive(history_db, monkeypatch, configured):
    if configured is None:
        monkeypatch.delenv("NEWS_HISTORY_DAYS", raising=False)
    else:
        monkeypatch.setenv("NEWS_HISTORY_DAYS", configured)
    _add_row(datetime.now(timezone.utc) - timedelta(days=365), "old")

    market_feed._persist_snapshot([], [], [])

    assert _ids() == {"old"}


def test_positive_retention_prunes_old_history_and_keeps_boundary(history_db, monkeypatch):
    monkeypatch.setenv("NEWS_HISTORY_DAYS", "30")
    now = datetime.now(timezone.utc)
    _add_row(now - timedelta(days=31), "expired")
    _add_row(now - timedelta(days=29), "recent")

    market_feed._persist_snapshot([], [], [])

    assert _ids() == {"recent"}
