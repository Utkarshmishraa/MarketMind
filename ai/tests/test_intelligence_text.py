"""text/generate: a generic, validated, local-only capability for service clients (core's AI gateway)."""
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
    assert r.provider == "local" and all(c.provider == "local" for c in r.validation.checks)
    assert r.validation.passed and r.usage.attempts == 1 and r.model_path[0].model_id
    assert "Never address the reader with an instruction" in json.dumps(bodies[0]) and bodies[0].get("format") != "json"


def test_json_format_is_enforced_and_repaired(conn):
    r, bodies = run(conn, ["not json", json.dumps({"summary": "ok"})], request=req(format="json"))
    assert r.status == "ok" and r.result == {"json": {"summary": "ok"}} and r.usage.attempts == 2
    assert bodies[0]["format"] == "json" and "not valid JSON" in json.dumps(bodies[1])


def test_explicit_evidence_is_sent_and_numbers_are_grounded(conn):
    context = {"evidence": {"index_price": 24512.35}}
    r, bodies = run(conn, ["The index is 99999.", "The index is 24512.4."], request=req(**context))
    assert r.status == "ok" and r.result == {"text": "The index is 24512.4."}
    assert r.provider == "local"
    numeric = next(c for c in r.validation.checks if c.name == "numeric_grounding")
    assert numeric.passed and numeric.provider == "local"
    assert '"index_price":24512.35' in bodies[0]["messages"][0]["content"]
    assert "99999" in json.dumps(bodies[1])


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


def test_the_prompt_forbids_instruction_verbs_and_shows_a_compliant_example(conn):
    _, bodies = run(conn, ["Breadth was mixed."])
    sent = json.loads(json.dumps(bodies[0]))
    blob = json.dumps(sent)
    for word in ("buy, sell, enter, exit, go long, go short", "what the data shows", "targets or levels as advice"):
        assert word in blob
    assert "Idea-1 is a long-side idea" in blob     # one compliant example
    assert "Avoid using buy, sell or short in your answer" in blob
    assert "Never put an instrument, strike, level or time after a side label" in blob


def test_the_compliant_wording_the_prompt_and_repair_teach_passes_the_guard():
    """The prompt must not teach wording the guard (HEAD's rules) rejects: that was the 8 Oct live failure."""
    from aiad.intelligence.safety import forbidden_content
    from aiad.intelligence.text import RULES
    example = RULES.split('Example: write "')[1].split('"')[0]
    assert forbidden_content(example) == [], example
    for phrase in ("a long-side idea", "a bearish idea", "buyers", "sellers", "buying", "selling pressure"):
        assert forbidden_content(f"Idea-1 is {phrase}.") == [], phrase


def test_the_repair_attempt_names_the_exact_violation(conn):
    r, bodies = run(conn, ["Buy NIFTY CE now.", "Idea-1 is a long-side idea; breadth was mixed."])
    assert r.status == "ok" and r.usage.attempts == 2
    repair = json.dumps(bodies[1])
    assert "your answer contained the instruction word 'buy'" in repair.lower()
    assert "restate it as a description of what the data shows, with no instruction" in repair


def test_a_withheld_answer_carries_a_plain_reason_provider_and_attempt_path(conn):
    r, _ = run(conn, ["Buy NIFTY CE now.", "Sell it at the open."])
    assert r.status == "unavailable" and r.result is None
    w = r.withheld
    assert w is not None and w["rule"] == "trade instruction" and w["phrase"] == "sell"
    assert w["reason"].startswith("Answer withheld: the model's answer contained a trade instruction (\"sell\").")
    assert "MarketMind never gives trade advice" in w["reason"] and "Try asking what the data shows" in w["reason"]
    assert w["provider"] and "(local)" in w["provider"]
    assert len(w["attempts"]) == 2 and all("VALIDATION_FAILURE" in a for a in w["attempts"])
    assert r.warnings[0] == w["reason"]
    assert "Buy NIFTY" not in r.model_dump_json() and "Sell it" not in r.model_dump_json()  # never returned


def test_an_answer_that_fails_for_another_reason_is_not_labelled_withheld(conn):
    r, _ = run(conn, ["not json", "still not json"], request=req(format="json"))
    assert r.status == "unavailable" and r.withheld is None
