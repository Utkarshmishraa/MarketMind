"""text/generate: a generic, validated, local-only capability for service clients (MIA's AI gateway)."""
import json

import pytest

from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_phase2 import ollama, snap


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def req(**context):
    ctx = {"purpose": "news_summary", "prompt": "Summarise: SIMULATED headline about NIFTY breadth.", **context}
    return IntelligenceRequest(domain="text", task="generate", context=ctx)


def run(conn, replies, request=None, bodies=None):
    bodies = bodies if bodies is not None else []
    t = ollama(capture_handler(list(replies), bodies))
    return run_intelligence(request or req(), conn, transport=t, snap=snap(12)), bodies


def test_plain_text_answer_is_cleaned_and_validated(conn):
    r, bodies = run(conn, ["<think>hidden</think>Breadth was mixed; banks lagged."])
    assert r.status == "ok" and r.result == {"text": "Breadth was mixed; banks lagged."}
    assert r.validation.passed and r.usage.attempts == 1 and r.model_path[0].model_id
    assert "Never give buy/sell" in json.dumps(bodies[0]) and bodies[0].get("format") != "json"


def test_json_format_is_enforced_and_repaired(conn):
    r, bodies = run(conn, ["not json", json.dumps({"summary": "ok"})], request=req(format="json"))
    assert r.status == "ok" and r.result == {"json": {"summary": "ok"}} and r.usage.attempts == 2
    assert bodies[0]["format"] == "json" and "not valid JSON" in json.dumps(bodies[1])


def test_trade_instructions_are_refused_and_never_returned(conn):
    r, _ = run(conn, ["You should buy NIFTY CE now.", "Place an order at the open."])
    assert r.status == "unavailable" and r.result is None
    assert any(not c.passed for c in r.validation.checks if c.name == "no_trade_instructions")


def test_invalid_or_secret_context_is_rejected_before_any_model_call(conn):
    for bad in (req(purpose="Bad Purpose!"), req(max_tokens=99999),
                IntelligenceRequest(domain="text", task="generate", context={"purpose": "x", "prompt": "p", "model": "qwen"}),
                req(prompt="use api_key=sk-THISISASECRETVALUE1234567890")):
        r, bodies = run(conn, ["fine"], request=bad)
        assert r.status == "rejected" and bodies == []
