"""T-2451: the server's AIAD text gateway sends its wait as the request's time budget, so AIAD answers (or says "timed
out", job stopped) inside it, and a timed-out answer is recorded as TIMEOUT, not as an unknown failure.
Old code: no budget, so a slow job outlived the wait and kept the GPU working. SIMULATED transport; no AI, no orders."""
from __future__ import annotations

import httpx

from src.services import ai_gateway


def _call(monkeypatch, reply):
    sent: dict = {}

    def fake_request(method, path, *, timeout=10.0, **kw):
        sent.update(kw, timeout=timeout)
        return httpx.Response(200, json=reply, request=httpx.Request(method, "http://ai:8766" + path))

    monkeypatch.setattr(ai_gateway, "configured", lambda: True)
    monkeypatch.setattr(ai_gateway, "request", fake_request)
    out = ai_gateway._generate("p", system="", task="t2451", fmt="text", max_tokens=64)
    return out, sent


def test_the_wait_is_sent_as_the_time_budget(monkeypatch):
    out, sent = _call(monkeypatch, {"status": "done", "result": {"status": "ok", "result": {"text": "SIMULATED"},
                                                                 "model_path": [{"model_id": "qwen3:8b"}]}})
    assert out == "SIMULATED"
    assert sent["json"]["constraints"]["budget_seconds"] == ai_gateway._WAIT_SECONDS == sent["params"]["wait"]


def test_a_timed_out_answer_is_recorded_as_timeout(monkeypatch):
    out, _ = _call(monkeypatch, {"job_id": "j", "status": "timed_out", "error": "no answer within the budget"})
    assert out is None
    assert ai_gateway.last_telemetry()["error"] == "TIMEOUT"
