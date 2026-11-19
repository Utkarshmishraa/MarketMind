"""T-3790 (reopened by the live checks of 17 and 19 Nov 2026): the code-template note reaches the reader.

The alert note's words are written by a code template in ai (no language model) since 17 Nov, but the route built that
block only inside the model-written note's generation: it waited behind "the AI is writing this explanation", and was
absent whenever the model was off, slow or failed. Here the model never answers (or is off) and the owner's read still
carries the template block, asked for once per alert and score. SIMULATED facts and scores, a real ideas store, no
network, no clock. Fails on the code before the fix (no ``explainer`` on a pending or AI-off answer)."""
from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import desk_ai_explain
from ideas.alerts import second_opinion as so
from ideas.tests.test_t3611_alert_news_context import store  # noqa: F401 - its fixture
from ideas.tests.test_t3656_alert_research_log import put_facts, score

OWNER = {"x-marketmind-owner-read": "1"}
TEMPLATE_CARD = {"status": "ok", "model": "code template (no language model)", "prompt_version": "template-1",
                 "why": [{"text": "The second-opinion model gives a 70 % chance.", "cites": ["verdict"]}], "unknown": [],
                 "validation": {"passed": True}, "latency_ms": 0, "at": "2026-11-16T10:00:05+00:00"}


@pytest.fixture
def client(store, monkeypatch):  # noqa: F811 - the imported fixture
    monkeypatch.setattr(so, "settings", lambda: {"enabled": True, "agree_margin": 0.05, "explainer": "owner"})
    monkeypatch.setattr("ideas.explain.idea_evidence",
                        lambda idea, review, quote: {"idea": {"direction": "bullish", "card_state": {}}})
    monkeypatch.setattr("ideas.explain.quote_basis", lambda cs: {})
    with store.connect() as conn:
        put_facts(conn, "a1", "IDEA-1", "2026-11-16T10:00:00+05:30", score(0.7))

    class Live:
        def idea(self, idea_id):
            return {"idea_id": idea_id, "status": "NEW", "kind": "EQUITY", "side": "BUY", "family": "BREAKOUT"}

        def connect(self):
            return store.connect()

    asked: list[dict] = []

    async def model_never_answers(question, evidence, purpose):
        await asyncio.Event().wait()

    app = FastAPI()
    app.include_router(desk_ai_explain.build_router(
        Live(), answer_fn=model_never_answers, explain_fn=lambda facts, sc: asked.append(sc) or dict(TEMPLATE_CARD)))
    with TestClient(app) as c:
        c.asked = asked
        yield c


def read(client, headers=OWNER):
    return client.get("/api/ideas/desk/ai/explain", params={"idea_id": "IDEA-1"}, headers=headers).json()


def test_the_template_note_is_served_while_the_model_is_still_writing(client, monkeypatch):
    monkeypatch.setattr("ideas.ai_text.runtime_off", lambda: False)
    body = read(client)
    assert body["pending"] is True and body["available"] is False          # the model-written note is not there yet
    block = body["explainer"]
    assert block["verdict"]["read"] == "WORKS"                               # the numeric verdict, from the score
    assert block["ai"]["status"] == "ok" and block["ai"]["model"] == "code template (no language model)"
    assert block["ai"]["why"][0]["cites"] == ["verdict"] and block["ai"]["validation"] == "passed"


def test_the_template_note_is_served_while_the_ai_is_off(client, monkeypatch):
    monkeypatch.setattr("ideas.ai_text.runtime_off", lambda: True)
    body = read(client)
    assert body["ai_off"] is True and body["explainer"]["ai"]["status"] == "ok"


def test_the_template_is_asked_once_per_alert_and_score_and_never_for_another_viewer(client, monkeypatch):
    monkeypatch.setattr("ideas.ai_text.runtime_off", lambda: True)
    assert "explainer" not in read(client, headers={}) and client.asked == []   # the owner-only flag: nothing read
    read(client)
    read(client)
    assert len(client.asked) == 1 and client.asked[0]["probability"] == 0.7
