"""T-3040 (live 5-6 Nov 2026): with Ollama stopped all session AIAD logged 2,157 requests in a day (about 500 on other
days), nearly all failing at once: each open Desk re-asked its six queued cards every two minutes, because a failed
answer takes no time and nothing remembered that the model was off. Now one "runtime down" answer stops the requests;
AIAD's read-only GET /v1/model is looked at every OFF_RECHECK_S and ends the off state. Old code: every ask was a request.
SIMULATED AIAD responses; no AI, no Kite, no orders."""
from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_state
from ideas import aiad_text, aiad_validation, desk_ai_router, loopback_url
from ideas.tests.test_desk_ai_router import Repo, Store

REQ = httpx.Request("POST", "http://ai:8766/v1/intelligence/analyze")
DOWN = {"purpose": "desk_explain", "runtime": ai_state.RUNTIME_DOWN}


@pytest.fixture
def posts(monkeypatch):
    """Every AI request the code sends; AIAD answers "runtime down"."""
    monkeypatch.setenv("AIAD_CLIENT_TOKEN", "SIMULATED-token")
    sent = []
    body = {"status": "done", "result": {"status": "unavailable", "warnings": ["no model"], "data_quality": DOWN}}

    async def answered(coro, _deadline):
        coro.close()
        sent.append(1)
        return httpx.Response(200, json=body, request=REQ)

    monkeypatch.setattr(loopback_url, "within", answered)
    return sent


def _ask() -> None:
    with pytest.raises(aiad_text.AiadUnavailable, match=f"^{ai_state.AI_OFF_TEXT}$"):
        asyncio.run(aiad_text.answer("why?", {"idea": {}}, "desk_explain"))


def _recheck_due() -> None:
    aiad_text._off_checked_at = time.monotonic() - aiad_text.OFF_RECHECK_S - 1


def _model_read(monkeypatch, *, state=None, status=200, error=None) -> list:
    reads = []

    def get(url, **_kw):
        reads.append(url)
        if error is not None:
            raise error
        return httpx.Response(status, json={"state": state}, request=httpx.Request("GET", url))

    monkeypatch.setattr(aiad_text.httpx, "get", get)
    return reads


def test_one_runtime_down_answer_stops_the_requests(posts, monkeypatch):
    reads = _model_read(monkeypatch, state="unavailable")
    for _ in range(6):
        _ask()
    assert len(posts) == 1
    assert reads == []   # within the recheck window nothing at all is sent


def test_the_model_read_keeps_it_off_then_ends_the_off_state(posts, monkeypatch):
    _ask()
    reads = _model_read(monkeypatch, state="unavailable")
    _recheck_due()
    _ask()
    _ask()   # one read per window
    assert len(posts) == 1 and len(reads) == 1 and reads[0].endswith("/v1/model")
    _model_read(monkeypatch, state="loaded")
    _recheck_due()
    assert aiad_text.runtime_off() is False
    _ask()   # the runtime answered, so a real request goes out again
    assert len(posts) == 2


@pytest.mark.parametrize("read,off", [
    ({"state": "idle"}, False),                                          # Ollama up, nothing loaded: a call loads it
    ({"state": "loading"}, False),
    ({"state": "unavailable", "status": 500}, False),                    # not a clear answer: a real call says what is wrong
    ({"error": httpx.ConnectError("refused")}, True),                    # the AI service is not there at all
])
def test_what_the_model_read_means(posts, monkeypatch, read, off):
    _ask()
    _model_read(monkeypatch, **read)
    _recheck_due()
    assert aiad_text.runtime_off() is off


def test_a_good_answer_ends_the_off_state():
    aiad_text.note_runtime({"data_quality": DOWN})
    assert aiad_text.runtime_off() is True
    aiad_text.note_runtime({"status": "ok", "data_quality": {"level": "LIVE_FRESH"}})
    assert aiad_text.runtime_off() is False


def test_no_mark_means_no_read_and_no_wait(monkeypatch):
    reads = _model_read(monkeypatch, state="unavailable")
    assert aiad_text.runtime_off() is False and reads == []


def test_a_desk_card_read_while_off_says_off_at_once_without_a_generation(posts):
    aiad_text.note_runtime({"data_quality": DOWN})
    app = FastAPI()
    app.include_router(desk_ai_router.build_router(Repo(), Store(), None))
    body = TestClient(app).get("/api/ideas/desk/ai/explain", params={"idea_id": "i-1"}).json()
    assert body == {"available": False, "reason": ai_state.AI_OFF_TEXT, "label": desk_ai_router.LABEL, "ai_off": True}
    assert posts == []


class _Repo:
    def __init__(self):
        self.rows = []


def test_a_decision_review_while_off_sends_nothing_and_is_recorded(monkeypatch):
    aiad_text.note_runtime({"data_quality": DOWN})
    rows, calls = [], []
    monkeypatch.setattr(aiad_validation, "_write", lambda _repo, row: rows.append(row))
    monkeypatch.setattr(aiad_validation, "_call", lambda *a, **k: calls.append(1) or {})
    with aiad_validation._lock:
        aiad_validation._pending += 1
    aiad_validation._run(_Repo(), {"decision_id": "d-1", "decision": "IDEA_X"}, {}, {"url": "u", "token": "t"})
    assert calls == []
    assert rows[0]["status"] == "UNAVAILABLE" and rows[0]["error_code"] == "AIAD_UNAVAILABLE"


def test_a_decision_review_answer_marks_the_runtime(monkeypatch):
    rows = []
    monkeypatch.setattr(aiad_validation, "_write", lambda _repo, row: rows.append(row))
    monkeypatch.setattr(aiad_validation, "_call", lambda *a, **k: {"status": "unavailable", "data_quality": DOWN})
    with aiad_validation._lock:
        aiad_validation._pending += 1
    aiad_validation._run(_Repo(), {"decision_id": "d-2", "decision": "IDEA_X"}, {}, {"url": "u", "token": "t"})
    assert aiad_text.runtime_off() is True
