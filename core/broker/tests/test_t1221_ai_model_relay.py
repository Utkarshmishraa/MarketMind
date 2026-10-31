"""T-1221: the server relays the board's Start AI button and model state to AIAD with its own client token (the browser
never holds it). AIAD off or unreachable is state 'unavailable', not an error page. Fails on the old app: no routes."""
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_state  # noqa: E402
from src.app_factory import create_app  # noqa: E402


def _client(monkeypatch, responder, tmp_path, configured=True):
    from src.services import ai_gateway

    # T-1190: the Start AI POST is a write, so it carries the machine's service token (the web server adds it)
    token_file = tmp_path / "service-token"
    token_file.write_text("t1221-token", encoding="utf-8")
    monkeypatch.setenv("MARKETMIND_SERVICE_TOKEN_FILE", str(token_file))

    calls = []

    def fake_request(method, path, *, timeout=10.0, **kw):
        calls.append((method, path))
        return responder(method, path)

    monkeypatch.setattr(ai_gateway, "configured", lambda: configured)
    monkeypatch.setattr(ai_gateway, "request", fake_request)
    client = TestClient(create_app(), headers={"X-MarketMind-Service-Token": "t1221-token"})
    return client, calls


def test_state_and_start_are_relayed_to_aiad(monkeypatch, tmp_path):
    def responder(method, path):
        if method == "GET":
            return httpx.Response(200, json={"state": "idle", "models": [], "checked_at": "2026-10-22T05:30:00+00:00"})
        return httpx.Response(202, json={"state": "loading", "started": True, "checked_at": "2026-10-22T05:30:01+00:00"})
    client, calls = _client(monkeypatch, responder, tmp_path=tmp_path)
    assert client.get("/ai/model").json()["state"] == "idle"
    started = client.post("/ai/model/warm")
    assert started.status_code == 202 and started.json()["state"] == "loading"
    assert calls == [("GET", "/v1/model"), ("POST", "/v1/model/warm")]


def test_aiad_off_is_unavailable_and_a_busy_start_keeps_429(monkeypatch, tmp_path):
    def down(method, path):
        raise httpx.ConnectError("refused")
    client, _ = _client(monkeypatch, down, tmp_path=tmp_path)
    body = client.get("/ai/model").json()
    # T-1812: a stopped AI service gives the one off wording, not the old "may be off" text
    assert body["state"] == "unavailable" and body["detail"] == ai_state.AI_OFF_TEXT and body["checked_at"]

    client, _ = _client(monkeypatch, lambda m, p: httpx.Response(429, json={"detail": "a model start is already running"}), tmp_path=tmp_path)
    busy = client.post("/ai/model/warm")
    assert busy.status_code == 429 and "already running" in busy.json()["detail"]

    client, calls = _client(monkeypatch, down, configured=False, tmp_path=tmp_path)
    assert client.get("/ai/model").json()["state"] == "unavailable" and calls == []
