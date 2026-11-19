"""T-4067 (owner decision 19 Nov 2026): BSE's announcements are shown to the owner only. The web front door marks a proxied
read of the owner (and a tester) with x-marketmind-owner-read: 1 (a browser's own copy is always removed); /news and
/news/{id} pass that to the AI app as ``owner=true`` ONLY on a marked request, so the public page, its cache key and
every other caller (consolidation, the desk) never ask for BSE's stories. Each case failed before: the route took no mark."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import knowledge_controller
from src.services import ai_gateway, news_reader
from tests.test_t3099_news_details import STORY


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


def _page(items):
    return {"schema_version": "aiad.news.v1", "status": "OK", "items": items, "total": len(items),
            "page": {"offset": 0, "limit": 60, "returned": len(items), "hasMore": False, "nextOffset": None}}


@pytest.fixture
def ai(monkeypatch):
    seen = []

    def request(method, path, params=None, timeout=None):
        seen.append((path, dict(params or {})))
        return Answer(STORY if "/items/" in path else _page([STORY]))
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    return seen


def _client():
    app = FastAPI()
    app.include_router(knowledge_controller.router)
    return TestClient(app)


def test_the_list_asks_for_the_owner_only_sources_only_on_a_marked_request(ai):
    client = _client()
    assert client.get("/news", params={"large_only": "false", "min_sources": 1}).status_code == 200
    assert "owner" not in ai[-1][1]                                            # no mark: the public page, as before
    client.get("/news", params={"large_only": "false", "min_sources": 1}, headers={"x-marketmind-owner-read": "0"})
    assert "owner" not in ai[-1][1] and len(ai) == 1                           # not the mark: served from the same cached page
    client.get("/news", params={"large_only": "false", "min_sources": 1}, headers={"x-marketmind-owner-read": "1"})
    assert ai[-1][1]["owner"] == "true" and len(ai) == 2                       # the owner's page is its own cache entry
    client.get("/news", params={"large_only": "false", "min_sources": 1})
    assert len(ai) == 2 and "owner" not in ai[0][1]                            # and the public one is still the public one


def test_one_story_is_read_with_the_mark_only_for_the_owner(ai):
    client = _client()
    key = "a" * 32
    client.get(f"/news/{key}")
    assert ai[-1] == (f"/v1/news/items/{key}", {})
    client.get(f"/news/{key}", headers={"x-marketmind-owner-read": "1"})
    assert ai[-1] == (f"/v1/news/items/{key}", {"owner": "true"})


def test_the_other_readers_of_the_page_never_ask_for_the_owner_only_sources(ai):
    news_reader.list_news("IN", False, True, 1, 0, 60, False)
    assert "owner" not in ai[-1][1]
    news_reader.list_news("IN", False, True, 1, 0, 60, False, owner=True)
    assert ai[-1][1]["owner"] == "true"
