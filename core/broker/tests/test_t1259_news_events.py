"""T-1259: with AIAD as the news writer the server's market_events are projected from AIAD's news pages (through the
one read adapter, in the background, never waited on), and every market_events reader labels how current they are."""
import copy
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from src.services import (ai_gateway, decision_evidence_service, knowledge_repository, market_feed, news_events,
                          news_reader, sentiment_collector)

FIXTURE = Path(__file__).resolve().parents[3] / "ai" / "tests" / "fixtures" / "news" / "page_v1.json"
NOW = datetime.now(timezone.utc)


class FakeResponse:
    def __init__(self, status_code: int, body: dict):
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body


class InlineThread:
    """The background projection, run when started, so a test sees its result deterministically."""
    started = 0

    def __init__(self, target, daemon, name):
        self.target = target

    def start(self):
        InlineThread.started += 1
        self.target()


def aiad_page(status="OK", age_minutes=10):
    page = copy.deepcopy(json.loads(FIXTURE.read_text(encoding="utf-8")))
    page["status"] = status
    page["reason"] = None if status == "OK" else "the last successful news run is older than 45 minutes"
    page["fetched_at"] = (NOW - timedelta(minutes=age_minutes)).isoformat()
    page["items"][0]["published_at"] = (NOW - timedelta(hours=1)).isoformat()
    return page


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "news.db"))
    monkeypatch.delenv("MARKETMIND_NEWS_WRITER", raising=False)
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}, "fetched_at": None,
                                                "source_stats": [], "fetch_errors": [], "is_refreshing": False})
    # only this module's thread runs inline (the adapter's own worker pool keeps real threads)
    monkeypatch.setattr(news_events, "threading", SimpleNamespace(Thread=InlineThread))
    InlineThread.started = 0

    def no_double_index(_snapshot):
        raise AssertionError("the AI service's own stories must not be published back into the AI service's knowledge store")

    monkeypatch.setattr(knowledge_repository, "index_market_snapshot", no_double_index)
    knowledge_repository.ensure_knowledge_schema()   # the server creates its tables at start-up
    news_events._state.clear()
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()
    yield tmp_path / "news.db"
    news_events._state.clear()
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()


def aiad_answers(monkeypatch, answer):
    calls = []

    def request(method, path, *, timeout=10.0, **kw):
        calls.append(path)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return calls


def events(db_path) -> list[tuple]:
    with sqlite3.connect(db_path) as conn:
        try:
            return conn.execute("SELECT event_key, symbol, headline FROM market_events").fetchall()
        except sqlite3.OperationalError:
            return []


def test_a_reader_gets_current_aiad_stories_as_market_events(monkeypatch, env):
    page = aiad_page()
    aiad_answers(monkeypatch, FakeResponse(200, page))
    story = page["items"][0]
    evidence = decision_evidence_service.get_news_evidence("RELIANCE")
    assert events(env) == [(f"{story['dedup_key']}:{story['published_at'][:10]}", "RELIANCE", story["title"])]
    assert evidence["eventCount"] == 1 and evidence["latestAt"] == story["published_at"]
    assert evidence["freshness"] == {"status": "OK", "source": "aiad", "asOf": page["fetched_at"], "reason": None}


def test_the_projection_runs_once_per_refresh_window_and_never_blocks_a_second_reader(monkeypatch, env):
    calls = aiad_answers(monkeypatch, FakeResponse(200, aiad_page()))
    assert news_events.refresh(now=1000.0) is True
    assert news_events.refresh(now=1000.0 + news_events.REFRESH_SECONDS - 1) is False
    assert news_events.refresh(now=1000.0 + news_events.REFRESH_SECONDS + 1) is True
    assert InlineThread.started == 2 and calls.count("/v1/news") == 1   # the adapter's page cache served the second
    assert news_events._lock.acquire(blocking=False)   # a finished projection leaves the single-flight lock free
    news_events._lock.release()


def test_a_running_projection_is_not_started_twice(monkeypatch, env):
    aiad_answers(monkeypatch, FakeResponse(200, aiad_page()))
    assert news_events._lock.acquire(blocking=False)
    try:
        assert news_events.refresh(now=5.0) is False and InlineThread.started == 0
    finally:
        news_events._lock.release()


def test_stale_aiad_news_is_projected_and_labelled_stale(monkeypatch, env):
    aiad_answers(monkeypatch, FakeResponse(200, aiad_page(status="STALE", age_minutes=90)))
    fresh = news_events.current()
    assert len(events(env)) == 1
    assert fresh["status"] == "STALE" and "AI news is stale" in fresh["reason"]


def test_aiad_off_projects_nothing_and_labels_the_events_stale(monkeypatch, env):
    aiad_answers(monkeypatch, httpx.ConnectError("refused"))
    result = sentiment_collector.analyse_recent_headlines(hours=24)
    assert events(env) == []
    assert result["freshness"]["status"] == "STALE" and "AI is off: start it on System" in result["freshness"]["reason"]   # T-1812


def test_no_aiad_on_the_machine_is_stale_without_starting_anything(monkeypatch, env):
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    assert news_events.refresh() is False and InlineThread.started == 0
    assert news_events.freshness()["reason"] == "The AI service is not configured on this machine (no client token)"


def test_before_the_first_projection_the_events_are_labelled_stale(env):
    assert news_events.freshness() == {"status": "STALE", "source": "aiad", "asOf": None,
                                       "reason": "news events not yet refreshed from the AI service since the server started"}


def test_an_old_projection_turns_stale(monkeypatch, env):
    page = aiad_page()
    aiad_answers(monkeypatch, FakeResponse(200, page))
    news_events.project_now()
    later = datetime.fromisoformat(page["fetched_at"]) + timedelta(seconds=news_events.STALE_AFTER_SECONDS + 1)
    assert news_events.freshness(now=later)["status"] == "STALE"
    assert news_events.freshness(now=datetime.fromisoformat(page["fetched_at"]))["status"] == "OK"


def test_rollback_writer_keeps_the_old_marketingested_path(monkeypatch, env):
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")
    calls = aiad_answers(monkeypatch, FakeResponse(200, aiad_page()))
    assert news_events.refresh() is False and calls == []
    assert news_events.freshness()["source"] == "server"
