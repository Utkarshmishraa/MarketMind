"""T-1159: AIAD owns news. The server registers no news writer (unless rolled back), /news reads AIAD through the
adapter in the legacy shape, and with AIAD off it serves the last stored headlines read-only, labelled STALE."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.app_factory import create_app, news_scheduler_enabled
from src.dto.news_dto import NewsDetailResponse, NewsListResponse
from src.services import ai_gateway, market_feed, news_reader

FIXTURE = Path(__file__).resolve().parents[3] / "ai" / "tests" / "fixtures" / "news" / "page_v1.json"


@pytest.fixture(autouse=True)
def _aiad_not_marked_down():
    """T-1515: each case starts with AIAD not remembered as down (news_reader skips it for a minute after a miss)."""
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()   # T-1689: nor with a page of an earlier case reused
    yield
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()


class FakeResponse:
    def __init__(self, status_code: int, body: dict):
        self.status_code, self._body = status_code, body

    def json(self):
        return self._body


@pytest.fixture
def stored(monkeypatch, tmp_path):
    """The server's old news store with one recent headline (the evidence kept until the owner verifies the move)."""
    db_path = tmp_path / "news.db"
    monkeypatch.setenv("DB_PATH", str(db_path))
    monkeypatch.delenv("MARKETMIND_NEWS_WRITER", raising=False)
    monkeypatch.setattr(market_feed, "_ensure_db_done", False)
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}, "fetched_at": None,
                                                "source_stats": [], "fetch_errors": [], "is_refreshing": False})
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    item = {"id": "raw-old-1", "title": "HDFC Bank deposits grow in the quarter", "description": "Deposit growth",
            "source": "Mint Markets", "url": None, "publishedAt": published, "signal": "INFORMATION", "confidence": None,
            "tickers": ["HDFCBANK"], "region": "IN", "marketCapBucket": "LARGE", "sectors": ["Macro"],
            "macroFactors": ["banking-liquidity"], "verification": {"verified": False, "sources": ["Mint Markets"],
                                                                    "sourceCount": 1, "clusterSize": 1},
            "rankScore": 10.0, "whyThisCall": "x", "aiPreview": {"model": "NOT_RUN", "runId": "", "keyTakeaways": []}}
    market_feed._persist_snapshot([item], [], [])   # fixture setup writes the old store directly

    def no_network(_source):
        raise AssertionError("the server must not fetch news while the AI service is the writer")

    monkeypatch.setattr(market_feed, "_fetch_source", no_network)
    return db_path


def rows(db_path) -> int:
    with sqlite3.connect(db_path) as conn:
        return conn.execute("SELECT COUNT(1) FROM news_history").fetchone()[0]


def aiad_answers(monkeypatch, answer):
    calls = []

    def request(method, path, *, timeout=10.0, **kw):
        calls.append({"method": method, "path": path, "timeout": timeout, **kw})
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return calls


# ---- exactly one writer ----

@pytest.mark.parametrize("value, server", [("", False), ("aiad", False), ("bogus", False), ("server", True), (" SERVER ", True)])
def test_the_server_registers_its_news_clock_only_as_the_rollback_writer(monkeypatch, value, server):
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", value)
    monkeypatch.setattr(market_feed, "_ingestion_scheduler_started", False)
    monkeypatch.setattr(market_feed, "_ingestion_scheduler_state", {**market_feed._ingestion_scheduler_state, "enabled": True})
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "is_refreshing": False})
    started = []

    class FakeThread:
        def __init__(self, *a, **k):
            pass

        def start(self):
            started.append(True)

    monkeypatch.setattr(market_feed.threading, "Thread", FakeThread)
    enabled = type("Settings", (), {"news_ingestion_enabled": True})()
    assert news_scheduler_enabled(enabled) is server              # app_factory's registration condition
    assert news_scheduler_enabled(type("Settings", (), {"news_ingestion_enabled": False})()) is False
    assert market_feed.start_news_ingestion_scheduler() is server
    assert market_feed.start_news_refresh() is server             # reads and refresh=true cannot start a writer either
    assert bool(started) is server


def test_with_aiad_writing_no_read_path_fetches_or_writes_the_old_store(stored, monkeypatch):
    aiad_answers(monkeypatch, httpx.ConnectError("refused"))
    before = rows(stored)
    market_feed.refresh_cache(force=True)
    news_reader.list_news("IN", False, True, 1, 0, 18, True)
    TestClient(create_app()).get("/news", params={"refresh": "true"})
    assert rows(stored) == before and not market_feed._state["is_refreshing"]


# ---- adapter parity ----

def test_news_route_returns_the_aiad_page_in_the_legacy_shape(monkeypatch, stored):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls = aiad_answers(monkeypatch, FakeResponse(200, page))
    body = TestClient(create_app()).get("/news", params={"region": "ALL", "large_only": "false", "min_sources": 1,
                                                         "offset": 0, "limit": 18}).json()
    NewsListResponse.model_validate(body)
    story, item = page["items"][0], body["items"][0]
    assert item["id"] == item["dedupKey"] == story["dedup_key"] and item["sourceId"] == "et-markets"
    assert item["title"] == story["title"] and item["url"] == story["url"] and item["publishedAt"] == story["published_at"]
    assert item["source"] == "Economic Times Markets | Moneycontrol Markets" and item["tickers"] == ["RELIANCE"]
    assert item["verification"] == {"verified": False, "sources": story["provenance"]["sources"], "sourceCount": 2, "clusterSize": 2}
    assert item["signal"] == "INFORMATION" and item["confidence"] is None and item["ingestedAt"] == story["ingested_at"]
    assert body["page"] == page["page"] and body["total"] == 1 and body["fetchedAt"] == page["fetched_at"]
    assert body["marketMood"] == {"bias": "balanced", "topFactors": [{"factor": "earnings-momentum", "count": 1}]}
    assert body["freshness"] == {"status": "OK", "source": "aiad", "reason": None, "asOf": page["fetched_at"],
                                 "contract": "aiad.news.v1"}
    assert calls[0]["path"] == "/v1/news" and calls[0]["timeout"] <= 3 and calls[0]["params"]["limit"] == 18


def test_a_large_read_pages_through_aiad(monkeypatch, stored):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    pages = []

    def request(method, path, *, timeout=10.0, params=None, **kw):
        pages.append(dict(params))
        nxt, count = params["offset"] + params["limit"], min(params["limit"], 130 - params["offset"])
        body = {**page, "total": 130, "page": {"offset": params["offset"], "limit": params["limit"], "returned": count,
                                               "hasMore": nxt < 130, "nextOffset": nxt if nxt < 130 else None},
                "items": page["items"] * count}
        return FakeResponse(200, body)

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    out = news_reader.list_news("IN", False, True, 1, 0, 200, False)
    assert [p["offset"] for p in pages] == [0, 60, 120] and all(p["limit"] <= 60 for p in pages)
    assert len(out["items"]) == 130 and out["page"]["nextOffset"] is None


def test_detail_route_reads_the_aiad_story(monkeypatch, stored):
    story = json.loads(FIXTURE.read_text(encoding="utf-8"))["items"][0]
    aiad_answers(monkeypatch, FakeResponse(200, story))
    response = TestClient(create_app()).get(f"/news/{story['dedup_key']}")
    assert response.status_code == 200
    NewsDetailResponse.model_validate(response.json())
    assert response.json()["dedupKey"] == story["dedup_key"]


# ---- AIAD off -> STALE stored headlines ----

@pytest.mark.parametrize("answer, reason", [
    (httpx.ConnectError("connection refused"), "AI is off: start it on System"),   # T-1812
    (httpx.ReadTimeout("slow"), "AI service did not answer (ReadTimeout)"),
    (FakeResponse(403, {"detail": "capability news/read is not granted"}), "AI service refused the news read (HTTP 403)"),
    (FakeResponse(200, {"schema_version": "aiad.news.v1", "status": "UNAVAILABLE", "reason": "no news has been ingested by the AI service yet",
                        "items": []}), "no news has been ingested by the AI service yet"),
    (FakeResponse(200, {"schema_version": "aiad.news.v2", "status": "OK"}), "AI service answered an unknown news schema ('aiad.news.v2')"),
    (FakeResponse(200, {"schema_version": "aiad.news.v1", "status": "OK", "items": [{"title": "no key"}]}),
     "AI service answered a malformed news page (KeyError)"),
])
def test_aiad_off_serves_the_stored_headlines_labelled_stale(monkeypatch, stored, answer, reason):
    aiad_answers(monkeypatch, answer)
    before = rows(stored)
    response = TestClient(create_app()).get("/news", params={"region": "IN", "large_only": "false", "min_sources": 1})
    assert response.status_code == 200
    body = response.json()
    assert [i["id"] for i in body["items"]] == ["raw-old-1"]
    assert body["freshness"]["status"] == "STALE" and body["freshness"]["source"] == "server-store"
    assert body["freshness"]["reason"].startswith(reason) and "read-only" in body["freshness"]["reason"]
    assert body["freshness"]["asOf"]                       # the capture time of the newest stored headline
    assert rows(stored) == before                          # read-only: the old evidence is never rewritten


def test_no_client_token_is_stale_too(monkeypatch, stored):
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    body = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert body["freshness"]["status"] == "STALE" and "not configured" in body["freshness"]["reason"]


# ---- rollback ----

def test_rollback_serves_the_server_feed_and_never_calls_aiad(monkeypatch, stored):
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")
    calls = aiad_answers(monkeypatch, AssertionError("AI service must not be called"))
    monkeypatch.setattr(market_feed, "list_news", lambda **kw: {"items": [], "total": 0, "fetchedAt": "t", "kw": kw})
    out = news_reader.list_news("IN", False, True, 1, 0, 18, True)
    assert out["freshness"]["source"] == "server" and out["kw"]["force"] is True and calls == []
