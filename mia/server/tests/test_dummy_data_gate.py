"""8 Oct 2026 (live-demo rule): The server never serves its fixed F&O example values during market hours.

/fno/analytics answers 503 "no live data" while the F&O session is open (or the session is
unverified); outside market hours the example stays available and labelled DEMO / UNAVAILABLE."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.controllers import fno_controller
from src.services import market_state_service

IST = timezone(timedelta(hours=5, minutes=30))


def _client(monkeypatch, state):
    monkeypatch.setattr(market_state_service, "get_market_state", lambda now=None: state)
    app = FastAPI()
    app.include_router(fno_controller.router)
    return TestClient(app)


OPEN = {"isOpen": True, "session": "open", "istTime": "", "reason": "within_trading_hours"}
UNVERIFIED = {"isOpen": False, "session": "unverified", "istTime": "", "reason": "session schedule unavailable"}
AFTER = {"isOpen": False, "session": "post_market", "istTime": "", "reason": "after_close"}


@pytest.mark.parametrize("state", [OPEN, UNVERIFIED])
def test_example_values_refused_while_market_live(monkeypatch, state):
    c = _client(monkeypatch, state)
    r = c.get("/fno/analytics")
    assert r.status_code == 503
    assert "No live data" in r.json()["detail"] and "8004" in r.json()["detail"]
    assert c.get("/fno/risk-gate").status_code == 404   # T-1177: the server's second F&O risk gate is retired


def test_example_values_labelled_outside_market_hours(monkeypatch):
    c = _client(monkeypatch, AFTER)
    body = c.get("/fno/analytics").json()
    assert body["freshness_status"] == "UNAVAILABLE"
    assert any(o.startswith("DEMO:") for o in body["observations"])


def test_real_schedule_weekday_session_is_live():
    # Thu 8 Oct 2026 11:00 IST is inside the F&O session of the shared schedule; Sat 10 Oct is not.
    allowed, why = market_state_service.demo_data_allowed(datetime(2026, 10, 8, 11, 0, tzinfo=IST))
    assert allowed is False and "market hours" in why
    assert market_state_service.demo_data_allowed(datetime(2026, 10, 10, 11, 0, tzinfo=IST))[0] is True
