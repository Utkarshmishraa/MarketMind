"""T-3611 step 8: /news carries each story's marks from the AI app and passes the mark filters to it (only when set, so the
default page keeps its cache key); the old store, which has no marks, shows nothing as matching a filter it cannot apply;
GET /news/events/{event_id} and /news/exposure/{symbol} relay AIAD's views, labelled when AIAD is off. Each case failed
before step 8 (the marks were dropped, the filters and both routes did not exist)."""
import httpx
import pytest
from fastapi.testclient import TestClient

from src.dto.news_dto import NewsItem
from src.services import ai_gateway, market_feed, news_reader
from tests.test_t3099_news_details import STORY

MARKS = {"category": "COMPANY", "event_type": "RESULTS", "severity": "HIGH", "credibility": "OFFICIAL", "official": True,
         "sentiment": "UNKNOWN", "classified": "CLASSIFIED", "event_id": "ev_" + "1" * 24, "event_status": "CORRECTED",
         "corrections": 1}


@pytest.fixture(autouse=True)
def _fresh():
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()
    yield
    news_reader._DOWN.clear()
    news_reader._PAGES.clear()


class Answer:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def page(items):
    return {"schema_version": "aiad.news.v1", "status": "OK", "items": items, "total": len(items),
            "page": {"offset": 0, "limit": 60, "returned": len(items), "hasMore": False, "nextOffset": None}}


def test_the_marks_reach_the_page_and_the_filters_reach_the_ai_app_only_when_set(monkeypatch):
    seen = []
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", lambda m, path, params=None, timeout=None: seen.append(params) or Answer(page([{**STORY, "marks": MARKS}])))
    body = news_reader.list_news("IN", False, True, 1, 0, 60, False)
    item = body["items"][0]
    assert item["marks"] == MARKS and NewsItem.model_validate(item).marks == MARKS
    assert not {"category", "severity", "official_only", "source", "sector"} & set(seen[0])
    news_reader.list_news("IN", False, True, 1, 0, 60, False, category="COMPANY", severity="HIGH", official_only=True,
                          source="nse", sector="Information Technology")
    assert {k: seen[1][k] for k in ("category", "severity", "official_only", "source", "sector")} == {
        "category": "COMPANY", "severity": "HIGH", "official_only": "true", "source": "nse", "sector": "Information Technology"}
    assert news_reader.to_legacy_item(STORY)["marks"] is None   # a story without marks is not given made-up ones


def test_the_old_store_shows_nothing_as_matching_a_mark_filter(monkeypatch):
    monkeypatch.setattr(ai_gateway, "configured", lambda: False)
    monkeypatch.setattr(market_feed, "list_news", lambda **kw: {"items": [{"id": "old-1"}], "total": 1,
                                                                "page": {"offset": 0, "limit": 60, "returned": 1, "hasMore": False, "nextOffset": None}})
    monkeypatch.setattr(market_feed, "stored_as_of", lambda: None)
    plain = news_reader.list_news("IN", False, True, 1, 0, 60, False)
    assert plain["items"] == [{"id": "old-1"}]
    filtered = news_reader.list_news("IN", False, True, 1, 0, 60, False, severity="HIGH")
    assert filtered["items"] == [] and filtered["total"] == 0 and news_reader.FILTERS_NEED_AI in filtered["freshness"]["reason"]


def _client():
    from fastapi import FastAPI

    from src.controllers import knowledge_controller

    app = FastAPI()
    app.include_router(knowledge_controller.router)
    return TestClient(app)


def test_the_event_and_exposure_routes_relay_the_ai_views(monkeypatch):
    asked = []
    event = {"store_status": "OK", "event_id": "ev_" + "1" * 24, "status": "CORRECTED", "articles": [{"role": "CORRECTION"}]}

    def request(method, path, params=None, timeout=None):
        asked.append((path, params))
        if path.endswith("ev_" + "0" * 24):
            return Answer({}, 404)
        return Answer(event if "/events/" in path else {"store_status": "OK", "symbol": params["symbol"], "links": []})

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    client = _client()
    assert client.get("/news/events/ev_" + "1" * 24).json() == event
    assert client.get("/news/events/ev_" + "0" * 24).status_code == 404
    assert client.get("/news/exposure/ongc").json()["symbol"] == "ONGC"
    assert asked[-1] == ("/v1/news/exposure", {"symbol": "ONGC"})


def test_the_ai_app_off_is_a_labelled_answer_not_an_error(monkeypatch):
    def down(method, path, params=None, timeout=None):
        raise httpx.ConnectError("Name or service not known")

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", down)
    body = _client().get("/news/exposure/ONGC").json()
    assert body["store_status"] == "UNAVAILABLE" and body["reason"]
