"""T-3749: GET /news/event-classes relays ai's measured past effect of each kind of official filing (the window and a name
passed on, a longer wait than a page read, the window checked here too), labelled when ai is off. Fails on the old code:
no such route (the read fell into /news/{item_id} and answered "not found")."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import knowledge_controller
from src.services import ai_gateway, news_reader

VIEW = {"store_status": "OK", "schema": "aiad.news.event_classes.v1", "credits": 0, "by_kind": []}


class Answer:
    def __init__(self, body, status=200):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def _client():
    app = FastAPI()
    app.include_router(knowledge_controller.router)
    return TestClient(app)


def test_the_route_relays_the_view_and_a_names_read(monkeypatch):
    asked = []
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request",
                        lambda method, path, params=None, timeout=None: asked.append((path, params, timeout)) or Answer(VIEW))
    client = _client()
    assert client.get("/news/event-classes?days=30").json() == VIEW
    assert client.get("/news/event-classes").json() == VIEW
    assert client.get("/news/event-classes?symbol=infy").json() == VIEW
    wait = news_reader.DRISHTI_VIEW_TIMEOUT
    assert asked == [("/v1/news/event_classes", {"days": 30}, wait), ("/v1/news/event_classes", {"days": 90}, wait),
                     ("/v1/news/event_classes", {"days": 90, "symbol": "INFY"}, wait)]
    assert client.get("/news/event-classes?days=0").status_code == 422 and len(asked) == 3


def test_the_ai_app_off_is_a_labelled_answer(monkeypatch):
    def down(method, path, params=None, timeout=None):
        raise httpx.ConnectError("Name or service not known")
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", down)
    body = _client().get("/news/event-classes").json()
    assert body["store_status"] == "UNAVAILABLE" and body["reason"]
