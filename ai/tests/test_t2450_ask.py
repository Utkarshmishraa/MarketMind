"""T-2450 Ask MarketMind: POST /v1/ask takes MarketMind's facts and returns only sentences that passed the wording guard
and the figure check, with library sources, the provider label and the conversation kept in ai's database."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.intelligence import ask
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.intelligence.safety import forbidden_content
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

FACTS = {
    "symbol": "TATASTEEL", "as_of": "2026-10-30T09:02:00+00:00", "data_mode": "LIVE session",
    "items": {
        "price": {"available": True, "last": 812.5, "change_pct": 1.4, "source": "Kite", "time": "14:32"},
        "levels": {"available": True, "support": 801.0, "resistance": 826.0, "source": "MarketMind levels"},
        "trend": {"available": False, "reason": "not available: no regime read for this share"},
        "ban_list": {"available": True, "in_ban": False},
    },
}
DOC = {"documentId": "d1", "title": "Tata Steel September sales up", "publishedAt": "2026-10-30T05:00:00+00:00",
       "sourceType": "news", "sourceName": "Economic Times", "citations": [{"excerpt": "sales rose 9 per cent"}]}


class FixedDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        fixed = cls(2026, 10, 30, 9, 2, tzinfo=UTC)
        return fixed.astimezone(tz) if tz is not None else fixed.replace(tzinfo=None)


def answer_with(text: str, seen: list | None = None):
    def fake(req, conn, **kw):
        if seen is not None:
            seen.append(req.context)
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                                  result={"text": text}, provider="local",
                                  model_path=[ModelExecution(model_id="qwen3:8b", mode="fast", outcome="pass")])
    return fake


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setattr(ask, "datetime", FixedDateTime)
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    narrow = create_client(c, "narrow", capabilities=["news/read"])
    c.close()
    monkeypatch.setattr(api_app.knowledge, "search_knowledge", lambda q, limit=8, **kw: {"results": [DOC]})
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, token, narrow, db


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_facts_in_checked_sentences_out_with_sources_provider_and_history(svc, monkeypatch):
    client, token, _, db = svc
    seen: list = []
    monkeypatch.setattr(api_app, "run_intelligence",
                        answer_with("TATASTEEL last traded at 812.5 at 14:32 (Kite). Support is 801 and resistance "
                                    "is 826. The trend is not available.", seen))
    r = client.post("/v1/ask", json={"question": "How is TATASTEEL doing today?", "facts": FACTS}, headers=auth(token))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["available"] is True and body["withheld"] is None and body["advisory"] is True
    assert body["sentences"] == ["TATASTEEL last traded at 812.5 at 14:32 (Kite).",
                                 "Support is 801 and resistance is 826.",
                                 "Not available right now: this share's trend."]   # T-3045: the one gaps line, not the model's sentence
    assert body["provider"]["label"] == "Local AI (qwen3:8b) · explanation only · not advice"
    assert body["subject"] == "TATASTEEL" and len(body["conversation_id"]) == 32
    assert [s["title"] for s in body["sources"]] == [DOC["title"]]
    sent = seen[0]["evidence"]
    assert sent["facts"]["price"]["last"] == 812.5 and sent["library"][0]["source"] == "Economic Times"
    # a follow-up in the same conversation: the subject and the earlier turn come from ai's database
    r2 = client.post("/v1/ask", json={"question": "And what is the news?", "facts": {},
                                      "conversation_id": body["conversation_id"]}, headers=auth(token))
    assert r2.json()["subject"] == "TATASTEEL"
    earlier = seen[1]["evidence"]["earlier_in_this_conversation"]
    assert earlier[0]["question"] == "How is TATASTEEL doing today?" and "812.5" in earlier[0]["answer"]
    conn = connect(db)
    rows = conn.execute("SELECT conversation_id, question FROM ask_messages ORDER BY id").fetchall()
    assert [q for _, q in rows] == ["How is TATASTEEL doing today?", "And what is the news?"]
    assert {c for c, _ in rows} == {body["conversation_id"]}


def test_a_sentence_with_a_figure_not_in_the_evidence_stops_the_answer(svc, monkeypatch):
    client, token, _, _ = svc
    monkeypatch.setattr(api_app, "run_intelligence",
                        answer_with("It last traded at 812.5. It could reach 905.25 soon. Support is 801."))
    body = client.post("/v1/ask", json={"question": "How is it?", "facts": FACTS}, headers=auth(token)).json()
    assert body["sentences"] == ["It last traded at 812.5."]
    assert body["withheld"] == ask.WITHHELD_FIGURES
    assert "905.25" not in str(body) and "Support" not in str(body["sentences"])


def test_advice_wording_is_never_returned_and_an_advice_question_gets_the_fixed_line(svc, monkeypatch):
    client, token, _, db = svc
    monkeypatch.setattr(api_app, "run_intelligence",
                        answer_with("It last traded at 812.5. You should buy it now before it runs."))
    body = client.post("/v1/ask", json={"question": "Should I buy TATASTEEL now?", "facts": FACTS},
                       headers=auth(token)).json()
    assert body["sentences"] == [ask.ADVICE_LINE, "It last traded at 812.5."]
    assert body["withheld"] == ask.WITHHELD_WORDS and "buy it" not in str(body)
    assert forbidden_content(ask.ADVICE_LINE) == []
    stored = connect(db).execute("SELECT answer FROM ask_messages").fetchone()[0]
    assert "buy" not in stored   # withheld text is never kept


def test_an_unavailable_ai_still_answers_with_the_reason(svc, monkeypatch):
    client, token, _, _ = svc

    def off(req, conn, **kw):
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable",
                                  warnings=["generation unavailable: no local model fits"])
    monkeypatch.setattr(api_app, "run_intelligence", off)
    body = client.post("/v1/ask", json={"question": "How is NIFTY?", "facts": FACTS}, headers=auth(token)).json()
    assert body["available"] is False and "no local model fits" in body["reason"] and body["sentences"] == []


def test_the_route_needs_the_answer_capability_a_client_token_and_a_valid_conversation(svc, monkeypatch):
    client, token, narrow, _ = svc
    monkeypatch.setattr(api_app, "run_intelligence", answer_with("Fine."))
    assert client.post("/v1/ask", json={"question": "How is NIFTY?"}).status_code == 401
    assert client.post("/v1/ask", json={"question": "How is NIFTY?"}, headers=auth(narrow)).status_code == 403
    assert client.post("/v1/ask", json={"question": "How is NIFTY?", "conversation_id": "../x"},
                       headers=auth(token)).status_code == 422
    secret = {"items": {"api_key": "sk-abcdefabcdefabcdefabcdef"}}
    body = client.post("/v1/ask", json={"question": "How is NIFTY?", "facts": secret}, headers=auth(token)).json()
    assert body["available"] is False and "credentials" in body["reason"]


def test_sentences_split_without_breaking_rupees_or_decimals():
    assert ask.split_sentences("Price is Rs. 812.50 now. Support is 801! Is it live? Yes.") == [
        "Price is Rs. 812.50 now.", "Support is 801!", "Is it live?", "Yes."]
