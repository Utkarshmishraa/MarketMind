"""T-402: the news feed is ordered by publishedAt (newest first, undated last), not by rankScore; and market_feed opens
SQLite only through the shared wealth_db.connect_db() (CLAUDE.md: WAL + busy_timeout)."""
import json
import sys
from pathlib import Path

AI_APP_ROOT = Path(__file__).resolve().parents[1]
for candidate in (AI_APP_ROOT,):
    if str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from src.services import market_feed  # noqa: E402
from src.services import wealth_db  # noqa: E402

# rankScore deliberately disagrees with publication time.
ITEMS = [
    {"id": "old-high-rank", "publishedAt": "2026-10-08T03:00:00+00:00", "rankScore": 99},
    {"id": "undated", "publishedAt": "", "rankScore": 80},
    {"id": "newest-low-rank", "publishedAt": "2026-10-09T05:00:00+00:00", "rankScore": 1},
    {"id": "middle", "publishedAt": "2026-10-09T01:30:00Z", "rankScore": 50},
]
EXPECTED = ["newest-low-rank", "middle", "old-high-rank", "undated"]


def _fresh_db(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)


def test_sort_key_newest_first_undated_last():
    ordered = sorted(ITEMS, key=market_feed._newest_first_key, reverse=True)
    assert [i["id"] for i in ordered] == EXPECTED


def test_refresh_cycle_orders_by_published_at(monkeypatch, tmp_path):
    _fresh_db(monkeypatch, tmp_path)
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")  # T-1159: the old collector runs only as the rollback writer
    monkeypatch.setattr(market_feed, "_select_active_sources",
                        lambda: [{"id": "s1", "name": "S1", "region": "GLOBAL", "url": "http://x"}])
    monkeypatch.setattr(market_feed, "_fetch_source",
                        lambda source: ([dict(i) for i in ITEMS], {"sourceId": "s1", "ok": True}, []))
    monkeypatch.setattr(market_feed, "_build_clusters", lambda raw: [[r] for r in raw])
    monkeypatch.setattr(market_feed, "_build_item", lambda cluster, min_sources=1: dict(cluster[0]))
    monkeypatch.setattr(market_feed, "_persist_snapshot", lambda *a, **k: None)
    monkeypatch.setitem(market_feed._state, "items", [])
    market_feed._run_refresh_cycle()
    assert [i["id"] for i in market_feed._state["items"]] == EXPECTED


def test_cold_start_hydration_orders_by_published_at(monkeypatch, tmp_path):
    _fresh_db(monkeypatch, tmp_path)
    market_feed._ensure_db()
    with market_feed._connect_db() as conn:
        for n, item in enumerate(ITEMS):
            conn.execute(
                "INSERT INTO news_history (item_id, captured_at, capture_date, title, region, signal, confidence,"
                " rank_score, source_count, payload_json) VALUES (?, strftime('%Y-%m-%dT%H:%M:%fZ','now'), ?, ?,"
                " 'GLOBAL', 'INFORMATION', 0, ?, 1, ?)",
                (item["id"], f"2026-10-0{n + 1}", item["id"], item["rankScore"], json.dumps(item)),
            )
    monkeypatch.setitem(market_feed._state, "items", [])
    assert market_feed._hydrate_state_from_db() is True
    assert [i["id"] for i in market_feed._state["items"]] == EXPECTED


def test_connect_db_goes_through_shared_connect_db(monkeypatch, tmp_path):
    _fresh_db(monkeypatch, tmp_path)
    calls = []
    real = wealth_db.connect_db

    def spy(path=None, timeout=30):
        calls.append((path, timeout))
        return real(path, timeout=timeout)

    monkeypatch.setattr(market_feed, "_shared_connect_db", spy, raising=False)
    conn = market_feed._connect_db()
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        busy = conn.execute("PRAGMA busy_timeout").fetchone()[0]
    finally:
        conn.close()
    assert calls and calls[0][0] == str(tmp_path / "news.db")
    assert mode.lower() == "wal" and busy == 30000


def test_market_feed_has_no_bare_sqlite_connect():
    source = Path(market_feed.__file__).read_text(encoding="utf-8")
    assert "sqlite3.connect(" not in source
