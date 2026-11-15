"""T-3650: the server relays the AI page's training rounds from AIAD (GET /v1/model/rounds) with its own client token; the
numbers are AIAD's, passed through unchanged. AIAD off is state 'unavailable', not an error page. Fails on the old app: no
route."""
import sys
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_state  # noqa: E402
from src.app_factory import create_app  # noqa: E402

ROUNDS = {"schema": "mm.ai_rounds.v1", "label": "AI", "rounds": [{"id": "round-2", "headline": {"accuracy": 0.5333}}], "trend": []}


def _client(monkeypatch, responder, tmp_path):
    from src.services import ai_gateway

    token_file = tmp_path / "service-token"
    token_file.write_text("t3650-token", encoding="utf-8")
    monkeypatch.setenv("MARKETMIND_SERVICE_TOKEN_FILE", str(token_file))
    calls = []

    def fake_request(method, path, *, timeout=10.0, **kw):
        calls.append((method, path))
        return responder(method, path)

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", fake_request)
    return TestClient(create_app(), headers={"X-MarketMind-Service-Token": "t3650-token"}), calls


def test_rounds_are_relayed_unchanged(monkeypatch, tmp_path):
    client, calls = _client(monkeypatch, lambda m, p: httpx.Response(200, json=ROUNDS), tmp_path)
    assert client.get("/ai/model/rounds").json() == ROUNDS
    assert calls == [("GET", "/v1/model/rounds")]


def test_ai_off_is_unavailable(monkeypatch, tmp_path):
    def down(method, path):
        raise httpx.ConnectError("refused")
    client, _ = _client(monkeypatch, down, tmp_path)
    body = client.get("/ai/model/rounds").json()
    assert body["state"] == "unavailable" and body["detail"] == ai_state.AI_OFF_TEXT
