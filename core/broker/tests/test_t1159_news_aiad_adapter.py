"""T-1159 / T-1257: the AI app is the one news writer. The server registers no news writer (the switch and its old
collector are deleted), /news reads the AI app through the adapter in the legacy shape, and with the AI app off it
serves the last stored headlines read-only, labelled STALE (on the local copy: "stored news, not refreshed")."""
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from src.app_factory import create_app
from src.dto.news_dto import NewsDetailResponse, NewsListResponse
from src.services import ai_gateway, market_feed, news_reader
from tests.news_store_fixture import write_rows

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
    monkeypatch.setenv("MARKETMIND_ROLE", "live")   # the live app; the local copy's label has its own test
    monkeypatch.setattr(market_feed, "_state", {**market_feed._state, "items": [], "items_by_id": {}, "fetched_at": None})
    published = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    item = {"id": "raw-old-1", "title": "HDFC Bank deposits grow in the quarter", "description": "Deposit growth",
            "source": "Mint Markets", "url": None, "publishedAt": published, "signal": "INFORMATION", "confidence": None,
            "tickers": ["HDFCBANK"], "region": "IN", "marketCapBucket": "LARGE", "sectors": ["Macro"],
            "macroFactors": ["banking-liquidity"], "verification": {"verified": False, "sources": ["Mint Markets"],
                                                                    "sourceCount": 1, "clusterSize": 1},
            "rankScore": 10.0, "whyThisCall": "x", "aiPreview": {"model": "NOT_RUN", "runId": "", "keyTakeaways": []}}
    write_rows(db_path, [item])   # the old store, as the deleted collector left it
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


# ---- no writer on the server ----

def test_no_read_path_writes_the_old_store(stored, monkeypatch):
    aiad_answers(monkeypatch, httpx.ConnectError("refused"))
    before = rows(stored)
    market_feed.refresh_cache(force=True)
    news_reader.list_news("IN", False, True, 1, 0, 18, True)
    TestClient(create_app()).get("/news", params={"refresh": "true"})
    assert rows(stored) == before


def test_the_server_has_no_news_writer_left():
    for gone in ("start_news_refresh", "start_news_ingestion_scheduler", "_run_refresh_cycle", "_fetch_source",
                 "_persist_snapshot", "configure_ingestion_event_publisher"):
        assert not hasattr(market_feed, gone), gone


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
    # T-3609: each official feed's own health reaches the page (the News feed card), its failure named
    [sebi] = body["ingestion"]["sources"]
    assert (sebi["sourceId"], sebi["tier"], sebi["health"], sebi["lastError"]) == ("sebi-updates", "OFFICIAL", "FAILING",
                                                                                    "HTTP Error 503")
    assert sebi["lastItemAt"] == "2026-10-21T08:30:00+00:00" and sebi["licence"] == "UNCLEAR"


def test_owner_7_nov_a_read_about_named_symbols_may_be_long_and_hold_more_than_one_page(monkeypatch, stored):
    page = json.loads(FIXTURE.read_text(encoding="utf-8"))
    page["page"] = {**page["page"], "hasMore": True, "nextOffset": 60}
    calls = aiad_answers(monkeypatch, FakeResponse(200, page))
    about = ",".join(f"SYMBOL{i}" for i in range(60))
    assert len(about) > 200
    params = {"region": "ALL", "large_only": "false", "min_sources": 1, "about": about, "limit": 200}
    assert TestClient(create_app()).get("/news", params=params).status_code == 200
    assert calls[0]["params"]["about"] == about and calls[1]["params"]["offset"] == 60
    assert calls[1]["params"]["limit"] == 60               # 1 of 200 read: the next full page is asked for
    calls.clear()
    TestClient(create_app()).get("/news", params={k: v for k, v in params.items() if k != "about"})
    # T-3268: the plain feed is cut at 120 (the News page's one first read): after 1 story the next full page (60) is
    # asked for, where the 60 cut asked for 59 (the route's cap itself: test_t3099 test_t3268_...)
    assert calls[1]["params"]["limit"] == 60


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


# ---- the local copy: no writer, honest label ----

def test_the_local_copy_labels_its_stored_news_as_not_refreshed(monkeypatch, stored):
    """T-1257: the local copy (machine role dev) runs no news writer. Old code: the rollback switch made the server
    the writer there and labelled its own fetch OK; now the stored headlines say they are not refreshed."""
    monkeypatch.setenv("MARKETMIND_ROLE", "dev")
    aiad_answers(monkeypatch, httpx.ConnectError("connection refused"))
    body = news_reader.list_news("IN", False, True, 1, 0, 18, False)
    assert [i["id"] for i in body["items"]] == ["raw-old-1"]
    assert body["freshness"]["status"] == "STALE" and body["freshness"]["source"] == "server-store"
    assert body["freshness"]["reason"] == "Stored news, not refreshed on the local copy (read-only)"
