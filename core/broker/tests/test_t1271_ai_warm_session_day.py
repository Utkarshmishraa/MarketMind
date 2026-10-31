"""T-1271: the server's Start AI relay sends MIA's market-calendar answer for today to AIAD (session_day +
trading_day), so AIAD does not keep the model to 15:45 on an NSE holiday that falls on a weekday. Fails on the old
relay: POST /v1/model/warm went with no body, and AIAD fell back to its own weekday rule."""
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.app_factory import create_app  # noqa: E402
from src.controllers import system_controller  # noqa: E402


def test_session_today_uses_the_one_market_calendar():
    holiday = system_controller._session_today(datetime(2026, 11, 10, 5, 0, tzinfo=timezone.utc))   # Tue, NSE holiday
    assert holiday == {"session_day": "2026-11-10", "trading_day": False}
    open_day = system_controller._session_today(datetime(2026, 10, 22, 5, 0, tzinfo=timezone.utc))
    assert open_day == {"session_day": "2026-10-22", "trading_day": True}
    # 23:30 UTC on 21 Oct is already 22 Oct in IST: the IST day is sent, not the UTC one
    assert system_controller._session_today(datetime(2026, 10, 21, 23, 30, tzinfo=timezone.utc))["session_day"] == "2026-10-22"


def test_an_unreadable_calendar_is_sent_as_unknown(monkeypatch):
    from src.services import market_state_service

    monkeypatch.setattr(market_state_service, "is_trading_day", lambda day: (_ for _ in ()).throw(OSError("gone")))
    assert system_controller._session_today()["trading_day"] is None


def test_the_warm_relay_carries_the_session_body(monkeypatch, tmp_path):
    from src.services import ai_gateway

    token_file = tmp_path / "service-token"
    token_file.write_text("t1271-token", encoding="utf-8")
    monkeypatch.setenv("MARKETMIND_SERVICE_TOKEN_FILE", str(token_file))
    sent = []

    def fake_request(method, path, *, timeout=10.0, **kw):
        sent.append((method, path, kw.get("json")))
        return httpx.Response(202, json={"state": "loading", "started": True})
    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", fake_request)
    monkeypatch.setattr(system_controller, "_session_today", lambda now=None: {"session_day": "2026-11-10", "trading_day": False})
    client = TestClient(create_app(), headers={"X-MarketMind-Service-Token": "t1271-token"})
    assert client.post("/ai/model/warm").status_code == 202
    assert client.get("/ai/model").status_code == 200
    assert sent[0] == ("POST", "/v1/model/warm", {"session_day": "2026-11-10", "trading_day": False})
    assert sent[1][2] is None   # the read sends no body
