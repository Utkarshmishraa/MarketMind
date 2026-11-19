"""T-4119: GET /news/drishti/intelligence relays ai's Drishti view (the window passed on, a longer wait than a page read,
the window checked here too), labelled when ai is off. Fails on the old code: no such route (the read fell into
/news/{item_id} and answered "not found")."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import knowledge_controller
from src.services import ai_gateway, news_reader

VIEW = {"store_status": "OK", "schema": "aiad.news.drishti_intel.v1", "label": "Provider label, context not a signal",
        "credits": 0, "items": []}


class Answer:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def _client():
    app = FastAPI()
    app.include_router(knowledge_controller.router)
    return TestClient(app)


def test_the_route_relays_the_ai_view_with_its_window_and_a_longer_wait(monkeypatch):
    asked = []

    def request(method, path, params=None, timeout=None):
        asked.append((method, path, params, timeout))
        return Answer(VIEW)

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", request)
    client = _client()
    assert client.get("/news/drishti/intelligence?days=14").json() == VIEW
    assert asked == [("GET", "/v1/news/drishti/intelligence", {"days": 14}, news_reader.DRISHTI_VIEW_TIMEOUT)]
    assert client.get("/news/drishti/intelligence").json() == VIEW and asked[-1][2] == {"days": 30}
    assert client.get("/news/drishti/intelligence?days=0").status_code == 422 and len(asked) == 2


def test_the_ai_app_off_is_a_labelled_answer(monkeypatch):
    def down(method, path, params=None, timeout=None):
        raise httpx.ConnectError("Name or service not known")

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", down)
    body = _client().get("/news/drishti/intelligence").json()
    assert body["store_status"] == "UNAVAILABLE" and body["reason"]
