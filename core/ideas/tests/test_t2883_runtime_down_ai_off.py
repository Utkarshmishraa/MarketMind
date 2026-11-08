"""T-2883 (live Thu 5 Nov 2026): Ollama was not running all session on a host whose AI runs always; AIAD answered every
Desk AI note with "generation unavailable: no installed local model with the required capabilities (text);
LOCAL_ONLY forbids cloud escalation", and the card showed that raw text. AIAD now marks such an answer
(data_quality.runtime = NO_RUNTIME) and the Orchestrator turns it into the plain off state, so the Desk says
"AI is off: start it on System" with ai_off true (T-1195). Old code: the raw warning text, no ai_off.
SIMULATED AIAD responses; no AI, no Kite, no orders."""
from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_state
from ideas import aiad_text, loopback_url

REQ = httpx.Request("POST", "http://ai:8766/v1/intelligence/analyze")
RAW = ("generation unavailable: no installed local model with the required capabilities (text); "
       "LOCAL_ONLY forbids cloud escalation")


def _aiad_answers(monkeypatch, data_quality: dict) -> None:
    monkeypatch.setenv("MARKETMIND_AI_MODE", "always")   # the live host: the ai container runs, Ollama does not
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")
    body = {"status": "done", "result": {"status": "unavailable", "warnings": [RAW], "data_quality": data_quality}}

    async def answered(coro, _deadline):
        coro.close()
        return httpx.Response(200, json=body, request=REQ)

    monkeypatch.setattr(loopback_url, "within", answered)


def test_a_down_model_runtime_is_the_ai_off_text(monkeypatch):
    _aiad_answers(monkeypatch, {"purpose": "desk_explain", "runtime": ai_state.RUNTIME_DOWN})
    with pytest.raises(aiad_text.AiadUnavailable, match="^AI is off: start it on System$"):
        asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))


def test_no_model_fitting_with_the_runtime_up_is_still_a_failure(monkeypatch):
    _aiad_answers(monkeypatch, {"purpose": "desk_explain"})
    with pytest.raises(aiad_text.AiadUnavailable) as err:
        asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))
    assert str(err.value).startswith("generation unavailable: no installed local model")

