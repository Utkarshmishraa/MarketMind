"""T-1195: with the AI service stopped (on-demand host) the Desk's AI panels say "AI is off: start it on System".

Old code: every AIAD call that could not connect raised "AIAD unreachable: ConnectError", shown as an error banner.
Now mia/ai_state.py is the one rule (server and Orchestrator): no connection on an on-demand host = off; a host that
runs the AI always, or a connected but slow AIAD, stays a failure. SIMULATED transport; no AI, no Kite, no orders."""
from __future__ import annotations

import asyncio

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_state
from orchestrator import aiad_text, desk_ai_router, loopback_url
from orchestrator.tests.test_desk_ai_router import Repo, Store

REQ = httpx.Request("POST", "http://ai:8766/v1/intelligence/analyze")


@pytest.mark.parametrize("mode, exc, off", [
    ("", httpx.ConnectError("refused", request=REQ), True),          # the ai container is stopped
    ("on-demand", httpx.ConnectTimeout("no route", request=REQ), True),
    ("always", httpx.ConnectError("refused", request=REQ), False),   # it should be running: a failure
    ("", httpx.ReadTimeout("slow", request=REQ), False),             # connected: running, slow
])
def test_off_only_when_no_connection_on_an_on_demand_host(monkeypatch, mode, exc, off):
    monkeypatch.setenv("MARKETMIND_AI_MODE", mode)
    assert ai_state.is_off(exc) is off
    assert ai_state.unreachable_reason(exc) == (ai_state.AI_OFF_TEXT if off else f"AIAD unreachable: {type(exc).__name__}")


def test_orchestrator_ai_calls_raise_the_off_text(monkeypatch):
    monkeypatch.delenv("MARKETMIND_AI_MODE", raising=False)
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")

    async def refused(coro, _deadline):
        coro.close()
        raise httpx.ConnectError("[Errno -2] Name or service not known", request=REQ)

    monkeypatch.setattr(loopback_url, "within", refused)
    with pytest.raises(aiad_text.AiadUnavailable, match="^AI is off: start it on System$"):
        asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))


def test_the_desk_explain_answer_carries_the_plain_off_state():
    async def stopped(question, evidence, purpose):
        raise aiad_text.AiadUnavailable(ai_state.AI_OFF_TEXT)

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None, answer_fn=stopped, inline_wait_s=2.0))
    body = TestClient(app).get("/api/orchestrator/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert body == {"available": False, "reason": "AI is off: start it on System", "label": desk_ai_router.LABEL,
                    "ai_off": True}
