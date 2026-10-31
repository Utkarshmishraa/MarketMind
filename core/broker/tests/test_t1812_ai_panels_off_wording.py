"""T-1812: the server's AI panels (news summary, holding / ticker commentary, finance explanations) say
"AI is off: start it on System" when the AI service is stopped, like the status line (T-1195).

Root cause: ai_gateway._generate swallowed the refused connection and returned "", so the panels showed an empty
summary; the news read said "AIAD did not answer (ConnectError)" and the System model call "AI service unreachable
(ConnectError): it may be off". All three now read core/ai_state. A host that runs the AI always keeps the failure
wording. SIMULATED transport; no AI, no Kite, no orders."""
from __future__ import annotations

import httpx

import ai_state
from src.services import ai_gateway, news_reader


def _refused(*_a, **_k):
    raise httpx.ConnectError("[Errno -2] Name or service not known",
                             request=httpx.Request("POST", "http://ai:8766/v1/intelligence/analyze"))


def _setup(monkeypatch, mode=None):
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")
    if mode:
        monkeypatch.setenv("MARKETMIND_AI_MODE", mode)
    else:
        monkeypatch.delenv("MARKETMIND_AI_MODE", raising=False)
    monkeypatch.setattr(ai_gateway, "request", _refused)


def test_a_stopped_ai_says_off_in_every_text_panel(monkeypatch):
    _setup(monkeypatch)
    items = [{"signal": "BULLISH", "title": "SIMULATED headline"}]
    assert ai_gateway.summarise_news(items, ticker="SIMCO") == ai_state.AI_OFF_TEXT
    assert ai_gateway.analyse_holding("SIMCO", {"trend": "UP"}) == ai_state.AI_OFF_TEXT
    assert ai_gateway.explain_forecast({"balance": 1}) == ai_state.AI_OFF_TEXT
    assert ai_gateway.last_telemetry()["error"] == ai_state.AI_OFF_TEXT


def test_an_always_on_host_keeps_the_failure_as_no_text(monkeypatch):
    _setup(monkeypatch, "always")
    assert ai_gateway.summarise_news([{"title": "SIMULATED"}]) == ""
    assert ai_gateway.last_telemetry()["error"] == "ConnectError"


def test_the_news_read_says_off_for_a_stopped_ai(monkeypatch):
    _setup(monkeypatch)
    news_reader._DOWN.clear()
    page, why = news_reader._from_aiad({"region": "IN"})
    assert page is None and why == ai_state.AI_OFF_TEXT
    news_reader._DOWN.clear()
