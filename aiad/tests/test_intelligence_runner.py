import json
from copy import deepcopy
from datetime import UTC, datetime

import pytest

from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.providers import cli_agents
from aiad.providers.cli_agents import CloudAnswer
from aiad.storage.db import connect, migrate
from tests.test_agent import capture_handler
from tests.test_intelligence_market import FIXTURE, GOOD, NOW
from tests.test_phase2 import ollama, snap


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def request(context=None, **kw):
    return IntelligenceRequest(domain="market", task="explain_decision", context=context or FIXTURE, **kw)


def run(conn, replies, req=None, bodies=None, **kw):
    bodies = bodies if bodies is not None else []
    t = ollama(capture_handler([json.dumps(r) if isinstance(r, dict) else r for r in replies], bodies))
    return run_intelligence(req or request(), conn, now=NOW, transport=t, snap=snap(12), **kw), bodies


def test_a_valid_answer_returns_a_validated_advisory_result(conn):
    r, bodies = run(conn, [GOOD])
    assert r.status == "ok" and r.advisory is True and "not investment advice" in r.disclaimer.lower()
    assert r.provider == "local"
    assert r.result["drivers"][0]["evidence"] == ["setup.state", "setup.direction"]
    assert r.validation.passed and all(c.passed for c in r.validation.checks)
    assert all(c.provider == "local" for c in r.validation.checks)
    assert r.assessment is not None and r.assessment["rule"].startswith("aiad-market-v1")  # T-128
    assert r.data_quality["level"] == "LIVE_FRESH" and r.warnings == []
    assert [m.mode for m in r.model_path] == ["fast"] and r.usage.attempts == 1
    assert "setup.state" in r.evidence_refs and r.missing_information == ["Breadth data."]
    assert len(bodies) == 1 and bodies[0]["format"] == "json" and bodies[0]["think"] is False


def test_provider_is_labelled_without_changing_the_advisory_contract(conn):
    r, _ = run(conn, [GOOD])
    assert set(r.model_dump()) >= {"status", "result", "provider", "validation", "advisory", "data_quality"}
    assert r.provider == "local" and r.advisory is True
    assert r.model_path[0].model_id


def test_an_invented_number_is_repaired_with_a_specific_instruction(conn):
    bad = deepcopy(GOOD)
    bad["summary"] = "The index is at 24,650 and the software issued NO_TRADE."
    prompts_seen = []
    r, bodies = run(conn, [bad, GOOD])
    prompts_seen = [b["messages"][0]["content"] for b in bodies]
    assert r.status == "ok" and r.usage.attempts == 2
    assert "failed validation" in prompts_seen[1] and "24,650" in prompts_seen[1]
    rows = conn.execute("SELECT outcome, validator, task_category FROM capability_observations ORDER BY id").fetchall()
    assert rows == [("fail", "market-explain-grounded", "market-explain-decision"),
                    ("pass", "market-explain-grounded", "market-explain-decision")]


def test_when_every_attempt_fails_the_result_is_unavailable_never_a_bad_answer(conn):
    bad = deepcopy(GOOD)
    bad["summary"] = "You should buy now."
    r, _ = run(conn, [bad, bad, bad], think_attempts=1)
    assert r.status == "unavailable" and r.result is None and not r.validation.passed
    assert any("analysis unavailable" in w for w in r.warnings)
    assert any(c.name == "no_instructions_or_predictions" and not c.passed for c in r.validation.checks)


def test_cloud_answer_and_numeric_grounding_checks_name_the_provider(conn, monkeypatch):
    bad = deepcopy(GOOD)
    bad["summary"] = "The index is 99999."
    monkeypatch.setattr(cli_agents, "ask", lambda name, prompt: CloudAnswer(
        name, json.dumps(bad), None, "ok", 0.1))
    r, _ = run(conn, [], providers=["codex"])
    assert r.status == "unavailable" and r.result is None
    failed = next(c for c in r.validation.checks if c.name == "numeric_grounding")
    assert failed.provider == "codex" and not failed.passed
    assert any(w.startswith("codex: answer failed validation") for w in r.warnings)
    assert "The index is 99999." not in json.dumps(r.model_dump())


def test_a_valid_cloud_answer_is_labelled_with_its_provider(conn, monkeypatch):
    monkeypatch.setattr(cli_agents, "ask", lambda name, prompt: CloudAnswer(
        name, json.dumps(GOOD), None, "ok", 0.1))
    r, _ = run(conn, [], providers=["claude"])
    assert r.status == "ok" and r.provider == "claude"
    assert all(c.provider == "claude" for c in r.validation.checks)
    numeric = next(c for c in r.validation.checks if c.name == "numeric_grounding")
    assert numeric.provider == "claude" and numeric.passed


def test_deeper_reasoning_is_tried_after_the_fast_attempts_fail(conn):
    wrong = json.dumps({**GOOD, "summary": "Price is 99999."})
    bodies = []
    r, bodies = run(conn, [wrong, wrong, GOOD], bodies=bodies, max_attempts=2, think_attempts=1)
    assert r.status == "ok" and [m.mode for m in r.model_path] == ["fast", "fast", "think"]
    assert [b["think"] for b in bodies] == [False, False, True] and bodies[2]["options"]["num_ctx"] == 8192


# ---- input rejection ----

def test_credentials_in_the_context_are_rejected_before_any_model_call(conn):
    raw = deepcopy(FIXTURE)
    raw["provider_results"][0]["access_token"] = "abc123"
    r, bodies = run(conn, [GOOD], req=request(raw))
    assert r.status == "rejected" and "credentials" in r.warnings[0] and bodies == []
    assert "abc123" not in json.dumps(r.model_dump())


def test_unsupported_tasks_and_domains_are_rejected_clearly(conn):
    for domain, task in (("market", "place_trade"), ("sports", "explain_decision"), ("market", "predict_price")):
        r, bodies = run(conn, [GOOD], req=IntelligenceRequest(domain=domain, task=task, context=FIXTURE))
        assert r.status == "rejected" and "supported: market/answer_question, market/explain_decision" in r.warnings[0] and bodies == []


def test_a_context_that_is_not_a_decision_is_rejected(conn):
    r, bodies = run(conn, [GOOD], req=request({"hello": "world"}))
    assert r.status == "rejected" and "decision" in r.warnings[0] and bodies == []


def test_unknown_top_level_request_fields_are_refused():
    with pytest.raises(ValueError):
        IntelligenceRequest.model_validate({"domain": "market", "task": "explain_decision", "context": {},
                                            "place_order": True})


# ---- data quality ----

def test_stale_data_adds_a_warning_and_forces_an_honest_answer(conn):
    raw = deepcopy(FIXTURE)
    raw["observations"][0]["observed_at"] = "2026-09-30T04:10:00+00:00"
    silent, _ = run(conn, [GOOD] * 3, req=request(raw))
    assert silent.status == "unavailable" and silent.data_quality["level"] == "STALE"
    assert any("Data quality is STALE" in w for w in silent.warnings)
    honest = {**GOOD, "summary": "Prices are stale, so treat this with caution. " + GOOD["summary"]}
    ok, _ = run(conn, [honest], req=request(raw))
    assert ok.status == "ok" and ok.data_quality["level"] == "STALE" and any("STALE" in w for w in ok.warnings)
    assert ok.assessment["label"] == "INCONCLUSIVE" and silent.assessment["label"] == "UNAVAILABLE"  # T-128


def test_the_freshness_constraint_is_bounded_and_respected(conn):
    raw = deepcopy(FIXTURE)
    raw["observations"][0]["observed_at"] = "2026-09-30T04:29:50+00:00"  # 70 s old at NOW
    tight, _ = run(conn, [GOOD] * 3, req=request(raw, constraints={"freshness_seconds": 30}))
    assert tight.data_quality["level"] == "STALE"
    loose, _ = run(conn, [GOOD], req=request(raw, constraints={"freshness_seconds": 600}))
    assert loose.data_quality["level"] == "LIVE_FRESH" and loose.status == "ok"
    junk, _ = run(conn, [GOOD], req=request(raw, constraints={"freshness_seconds": "banana"}))
    assert junk.data_quality["level"] == "LIVE_FRESH"  # falls back to the default (120 s)


# ---- resources and privacy ----

def test_no_safe_local_plan_means_unavailable_with_the_reason_and_no_model_call(conn):
    t = ollama(capture_handler([json.dumps(GOOD)], bodies := []), running=[])
    r = run_intelligence(request(), conn, now=NOW, transport=t, snap=snap(6, cpu=97))
    assert r.status == "unavailable" and any("CPU load" in w for w in r.warnings) and bodies == []


def test_market_evidence_is_not_persisted_only_usage_numbers(conn):
    run(conn, [GOOD])
    dump = json.dumps(conn.execute("SELECT * FROM capability_observations").fetchall())
    for secret in ("24512", "WATCH_CE", "7f1e2c3a", "ZERODHA", "Breadth"):
        assert secret not in dump


def test_the_default_now_is_the_current_time(conn):
    t = ollama(capture_handler([json.dumps(GOOD)] * 3, []))
    r = run_intelligence(request(), conn, transport=t, snap=snap(12))  # real clock: the fixture is long stale
    assert r.data_quality["level"] == "STALE" and datetime.now(UTC) > NOW


def test_a_market_explanation_with_advice_is_withheld_with_the_same_reason(conn):
    """Review 8 Oct (should-fix 3): market/explain_decision uses the same guard and the same withheld reason."""
    bad = deepcopy(GOOD)
    bad["summary"] = "The software issued NO_TRADE. Don't sell."
    r, bodies = run(conn, [bad, bad, bad, bad], providers=["local"])
    assert r.status == "unavailable" and r.result is None
    assert r.withheld and r.withheld["phrase"] == "sell"
    assert r.withheld["reason"].startswith("Answer withheld: the model's answer contained a trade instruction (\"sell\").")
    assert r.withheld["provider"] and "(local)" in r.withheld["provider"] and r.warnings[0] == r.withheld["reason"]
    assert "the instruction word 'sell'" in bodies[1]["messages"][0]["content"]
    assert "Return the complete corrected JSON object only." in bodies[1]["messages"][0]["content"]
    assert "Don't sell" not in r.model_dump_json()
