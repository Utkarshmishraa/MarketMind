"""T-3611 step 8: GET /api/ideas/backtest/event-studies serves backtest.event_studies.view (an instrument's side card), and a
failed read is stated, never an empty card. Failed before step 8: the route did not exist."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backtest import event_studies
from ideas import backtest_view


def _client(tmp_path):
    app = FastAPI()
    app.include_router(backtest_view.build_router(tmp_path / "trading.db", view=object()))
    return TestClient(app)


def test_the_route_serves_the_event_studies_view(tmp_path, monkeypatch):
    monkeypatch.setattr(event_studies, "view", lambda: {"state": "OK", "groups": {"OFFICIAL": {"units": 3}}})
    assert _client(tmp_path).get("/api/ideas/backtest/event-studies").json()["groups"]["OFFICIAL"]["units"] == 3


def test_a_failed_read_is_stated(tmp_path, monkeypatch):
    def broken():
        raise OSError("disk")

    monkeypatch.setattr(event_studies, "view", broken)
    got = _client(tmp_path).get("/api/ideas/backtest/event-studies").json()
    assert got["state"] == "UNAVAILABLE" and "OSError" in got["reason"]
