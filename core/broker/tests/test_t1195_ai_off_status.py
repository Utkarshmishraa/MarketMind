"""T-1195: the server's AI status says "AI is off: start it on System" (and off: true) when the AI service is stopped.

Old code: error "AIAD unreachable: ConnectError" for a stopped on-demand AI. A host that runs the AI always keeps the
failure wording. SIMULATED transport; no AI, no Kite, no orders."""
from __future__ import annotations

import httpx

import ai_state
from src.services import ai_gateway


def _refused(*_a, **_k):
    raise httpx.ConnectError("[Errno -2] Name or service not known",
                             request=httpx.Request("GET", "http://ai:8766/v1/intelligence/status"))


def test_a_stopped_ai_is_the_plain_off_state(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")
    monkeypatch.delenv("MARKETMIND_AI_MODE", raising=False)
    monkeypatch.setattr(ai_gateway, "request", _refused)
    status = ai_gateway._read_status()
    assert status["available"] is False and status["off"] is True
    assert status["error"] == ai_state.AI_OFF_TEXT == "AI is off: start it on System"


def test_an_always_on_host_still_reports_the_failure(monkeypatch):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")
    monkeypatch.setenv("MARKETMIND_AI_MODE", "always")
    monkeypatch.setattr(ai_gateway, "request", _refused)
    status = ai_gateway._read_status()
    assert status["off"] is False and status["error"] == "AI service unreachable: ConnectError"
