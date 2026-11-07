"""T-3119: the uncited after-close news summary (T-2151) is retired: a story's one AI text is its cited briefing (T-3109).
What stays of that job is the after-close trigger of the day's meaning vectors, POST /v1/news/embed. Mocked: nothing here
calls a model. The trade-words guard the summaries used keeps its own test (test_intelligence_safety.py)."""
from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

import json

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.news import briefing, store
from aiad.news.contracts import NewsPage, dedup_key
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 11, 6, 11, 0, tzinfo=UTC)


def _story(n: int) -> dict:
    title = f"Story {n}"
    key = dedup_key(f"https://example.invalid/{n}", title)
    return {"dedup_key": key, "source_id": "et-markets", "url": f"https://example.invalid/{n}", "title": title,
            "publisher": "Economic Times", "published_at": NOW.isoformat(), "ingested_at": NOW.isoformat(),
            "last_seen_at": NOW.isoformat(), "region": "IN", "summary": f"Source text of story {n}.",
            "provenance": {"sources": ["Economic Times"], "display_sources": ["Economic Times"], "source_count": 1}}


@pytest.fixture
def news(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    conn = store.connect()
    stories = [_story(1)]
    keys = store.upsert(conn, [(s, [s["dedup_key"]]) for s in stories], NOW)
    yield conn, keys, tmp_path / "news.sqlite3"
    conn.close()


def test_a_story_carries_no_summary_and_the_contract_refuses_one(news):
    conn, keys, _path = news
    assert "ai_summary" not in store.get(conn, keys[0])
    page = {**store.page(conn, now=NOW), "writer": "aiad"}
    assert "ai_summary" not in NewsPage.model_validate(page).model_dump(mode="json")["items"][0]
    page["items"][0]["ai_summary"] = {"text": "x"}
    with pytest.raises(ValueError):
        NewsPage.model_validate(page)


def test_a_store_that_had_the_summaries_table_loses_it(tmp_path, monkeypatch):
    path = tmp_path / "old.sqlite3"
    raw = sqlite3.connect(path)
    raw.execute("CREATE TABLE news_ai_summaries (dedup_key TEXT PRIMARY KEY, text TEXT NOT NULL)")
    raw.commit()
    raw.close()
    monkeypatch.setenv("AIAD_NEWS_DB", str(path))
    conn = store.connect()
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert "news_ai_summaries" in tables   # kept, unread: D: data goes only behind a verified E: copy (owner 6 Nov)


def test_the_embed_route_queues_the_vectors_for_the_jobs_client_only(news, tmp_path, monkeypatch):
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    jobs, reader = create_client(c, "mia"), create_client(c, "reader", capabilities=["news/read"])
    c.close()
    asked = []
    monkeypatch.setattr(briefing, "embed_after_close", lambda: asked.append(1) or True)
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    assert client.post("/v1/news/embed", headers={"Authorization": f"Bearer {reader}"}).status_code == 403
    assert not asked
    answer = client.post("/v1/news/embed", headers={"Authorization": f"Bearer {jobs}"})
    assert answer.status_code == 200 and answer.json() == {"status": "OK", "queued": True} and asked == [1]
    assert client.post("/v1/news/summaries", headers={"Authorization": f"Bearer {jobs}"}).status_code in (404, 405)


def test_a_row_saved_before_the_retirement_still_reads_t3169(news):
    """Live 7 Nov: every story saved before T-3119 held ai_summary in its JSON and the contract refused the whole page."""
    conn, keys, _path = news
    old = json.loads(conn.execute("SELECT payload_json FROM news_items WHERE dedup_key = ?", (keys[0],)).fetchone()[0])
    conn.execute("UPDATE news_items SET payload_json = ? WHERE dedup_key = ?", (json.dumps({**old, "ai_summary": None}), keys[0]))
    conn.commit()
    page = {**store.page(conn, now=NOW), "writer": "aiad"}
    assert len(NewsPage.model_validate(page).model_dump(mode="json")["items"]) == 1
    assert "ai_summary" not in store.get(conn, keys[0])

