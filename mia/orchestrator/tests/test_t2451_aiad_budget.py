"""T-2451: one timeout chain between the Orchestrator and AIAD. The Orchestrator sends its time budget with the request
(`constraints.budget_seconds`, the same value as the wait), its own HTTP deadline is that budget plus a network margin,
and an AIAD "timed out" answer becomes a plain AiadUnavailable. A 202 (an AIAD without the budget rule) stops the job
it will not collect instead of leaving the GPU working.

Old code: wait=150 with no budget, AIAD stopped waiting at 120 s and the 202 was dropped with the job still running.
SIMULATED transport; no AI, no Kite, no orders."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from orchestrator import aiad_text, loopback_url

OK = {"job_id": "j1", "status": "done", "result": {"status": "ok", "result": {"text": "SIMULATED"},
                                                     "model_path": [{"model_id": "qwen3:8b", "location": "local"}]}}


def _wire(monkeypatch, respond):
    seen: dict = {"requests": [], "deadlines": []}
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")

    def handler(request: httpx.Request) -> httpx.Response:
        seen["requests"].append(request)
        return respond(request)

    def client(timeout, **kw):
        seen["client_timeout"] = timeout
        return httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=timeout)

    async def within(coro, deadline):
        seen["deadlines"].append(deadline)
        return await coro

    monkeypatch.setattr(loopback_url, "service_client", client)
    monkeypatch.setattr(loopback_url, "within", within)
    return seen


def test_the_answer_sends_its_budget_and_waits_only_a_network_margin_longer(monkeypatch):
    seen = _wire(monkeypatch, lambda r: httpx.Response(200, json=OK))
    out = asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))
    assert out["answer"] == "SIMULATED"
    post = seen["requests"][0]
    assert post.url.params["wait"] == str(aiad_text.ANSWER_BUDGET_S)
    assert json.loads(post.content)["constraints"] == {"priority": "normal", "budget_seconds": aiad_text.ANSWER_BUDGET_S}
    assert seen["deadlines"] == [aiad_text.ANSWER_BUDGET_S + aiad_text.NETWORK_MARGIN_S]


def test_an_aiad_timed_out_answer_is_a_plain_unavailable(monkeypatch):
    _wire(monkeypatch, lambda r: httpx.Response(200, json={"job_id": "j1", "status": "timed_out",
                                                            "error": "no answer within the caller's time budget"}))
    with pytest.raises(aiad_text.AiadUnavailable, match=f"^AIAD timed out: no answer within {aiad_text.ANSWER_BUDGET_S} s"):
        asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))


def test_a_202_stops_the_job_nobody_will_collect(monkeypatch):
    def respond(request):
        if request.method == "POST":
            return httpx.Response(202, json={"job_id": "j9", "status": "queued_or_running"})
        return httpx.Response(200, json={"cancelled": True})

    seen = _wire(monkeypatch, respond)
    with pytest.raises(aiad_text.AiadUnavailable, match="timed out"):
        asyncio.run(aiad_text.generate("p", "review"))
    assert [(r.method, r.url.path) for r in seen["requests"]] == [
        ("POST", "/v1/intelligence/analyze"), ("DELETE", "/v1/intelligence/jobs/j9")]
    assert json.loads(seen["requests"][0].content)["constraints"]["budget_seconds"] == aiad_text.GENERATE_BUDGET_S
