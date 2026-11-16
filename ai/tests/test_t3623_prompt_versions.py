"""T-3623 (owner 15 Nov 2026): the fixed test set, prompt versions scored on it, promotion only when better, and the LoRA data.

Old code: no test set, one unversioned prompt, nothing scored nightly, no LoRA pipeline. Mocked model answers, fixed clock."""
from __future__ import annotations

import itertools
import json
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.intelligence import pullback, pullback_eval, pullback_lora, pullback_prompts, pullback_testset, runner, text
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution, Validation, ValidationCheck
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 11, 15, 12, 0, tzinfo=UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "aiad.sqlite3")
    migrate(c)
    yield c
    c.close()


def fake_runner(read_for: dict[str, str], hallucinate: set[str] = frozenset()):
    """A mocked read path: each version answers one fixed call; a version in ``hallucinate`` has its answers rejected."""
    def run(req, conn, *, prompt_version=None, **kw):
        base = IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable")
        base.usage.seconds = 1.0
        if prompt_version in hallucinate:
            base.model_path.append(ModelExecution(model_id="qwen3:8b", mode="fast", outcome="fail", failure_type="VALIDATION_FAILURE"))
            base.validation = Validation(passed=False, checks=[ValidationCheck(
                name="cites_the_facts_given", passed=False, detail="this line states figures its cited facts do not hold: 61")])
            return base
        base.status, base.provider = "ok", "local"
        base.model_path.append(ModelExecution(model_id="qwen3:8b", mode="fast", outcome="pass"))
        base.result = {"json": {"read": read_for[prompt_version], "confidence": "moderate", "add_lots": 0,
                                "why": [{"text": "Nothing sets it apart.", "cites": ["verdict"]}]}}
        return base
    return run


def ticks(step: float = 2.0):
    counter = itertools.count()
    return lambda: next(counter) * step


def test_the_test_set_is_development_only_split_by_year_with_known_outcomes():
    for split, (first, last) in {"train": (2018, 2021), "validation": (2022, 2023), "held_back": (2024, 2024)}.items():
        rows = pullback_testset.items(split)
        assert rows and all(first <= date.fromisoformat(r["date"]).year <= last for r in rows)
        assert all(date.fromisoformat(r["date"]) < date(2024, 4, 26) for r in rows)   # the holdout (2024-04-30 on) and its embargo never read
        assert all(isinstance(r["outcome"]["held_day"], bool) for r in rows)
        assert {r["lane"] for r in rows} == {"index", "stock"}
    with pytest.raises(ValueError):
        pullback_testset.items("holdout")


def test_a_test_touch_is_a_live_shaped_read_with_its_unheld_facts_marked():
    stock = next(i for i in pullback_testset.items("validation") if i["lane"] == "stock")
    index = next(i for i in pullback_testset.items("validation") if i["lane"] == "index")
    s = pullback.PullbackContext.model_validate(pullback_testset.context_of(stock))
    assert pullback.verdict_of(s)["source"] == "numeric model"
    assert s.facts["book"] == {"available": False, "why": pullback_testset.NOT_HELD} and s.news["available"] is False
    v = pullback.verdict_of(pullback.PullbackContext.model_validate(pullback_testset.context_of(index)))
    # old code: no prices kept, so the index measure read "distance to the failure level not held"
    assert v["source"] == "base rate" and v["measure"]["atr_to_failure_level"] is not None
    assert v["measure"]["minutes_left"] == pullback_testset.facts_of(index)["time_left"]["session_minutes_left"]


def test_v2_trims_unheld_facts_and_caps_the_answer_but_the_checks_read_everything():
    ctx = pullback.PullbackContext.model_validate(pullback_testset.context_of(pullback_testset.items("validation")[0]))
    v1, v2 = (pullback.text_context(ctx, pullback_prompts.spec(v)) for v in ("v1", "v2"))
    assert "book" in v1.evidence and "book" not in v2.evidence and "book" in v2.evidence["not_held"]
    assert (v1.max_tokens, v2.max_tokens) == (400, 260)
    assert len(text.build_prompt(v2)) < len(text.build_prompt(v1))
    bad = {"read": "FAILING", "confidence": "low", "add_lots": 0, "why": [{"text": "No book.", "cites": ["book"]}]}
    assert "not available" in "; ".join(pullback.check_answer(bad, ctx))
    assert pullback_prompts.prompt_sha("v1") != pullback_prompts.prompt_sha("v2")


def test_scores_set_the_call_against_fails_every_time_with_brier_hallucinations_and_latency():
    rows = [{"held": h, "state": "READY", "read": r, "confidence": "moderate", "verdict": "FAILING", "reason": None, "model": "m", "seconds": s}
            for h, r, s in ((True, "HOLDING", 1.0), (False, "HOLDING", 2.0), (False, "FAILING", 3.0), (False, "UNCLEAR", 4.0))]
    rows.append({"held": False, "state": "REJECTED", "read": None, "confidence": None, "verdict": "FAILING", "seconds": 9.0, "model": None,
                 "reason": "AI read rejected: this line cites a fact that was not given: x"})
    s = pullback_eval.score(rows, "abc", "v1")
    assert (s["called"], s["right"], s["fails_right"], s["unclear"]) == (3, 2, 2, 1)
    assert s["edge"] == 0.0 and s["no_worse_than_base_rate"] is True
    assert s["brier"] == round(((0.7 - 1) ** 2 + 0.7 ** 2 + 0.3 ** 2) / 3, 4) and s["brier_base_rate"] == round((0.8 ** 2 + 0.2 ** 2 * 2) / 3, 4)
    assert (s["hallucinations"], s["hallucination_rate"]) == (1, 0.2)
    assert (s["p50_seconds"], s["p90_seconds"], s["verdict_right"]) == (3.0, 9.0, 4)
    assert s["calibration"]["HOLDING moderate"] == {"n": 2, "held": 1, "said": 0.7}


def test_a_version_replaces_the_one_in_use_only_when_it_beats_it(conn):
    assert pullback_prompts.current(conn) == "v1"
    out = pullback_eval.nightly(conn, run=fake_runner({"v1": "HOLDING", "v2": "FAILING"}), now=NOW, limit=10, clock=ticks())
    assert out["in_use_before"] == "v1" and out["in_use"] == "v2" and pullback_prompts.current(conn) == "v2"
    assert out["scores"]["v2"]["edge"] == 0.0 and out["scores"]["v1"]["edge"] < 0
    # next night v1 answers better but hallucinates: v2 stays
    again = pullback_eval.nightly(conn, run=fake_runner({"v1": "FAILING", "v2": "FAILING"}, {"v1"}), now=NOW, limit=10, clock=ticks())
    assert again["in_use"] == "v2"
    rows = {r["version"]: r for r in pullback_prompts.latest(conn)}
    assert rows["v2"]["in_use"] and rows["v2"]["decision"] == "SCORED" and rows["v1"]["decision"] == "KEPT"
    assert "no HOLDING or FAILING call" in rows["v1"]["why"]
    assert rows["v2"]["scores"]["p50_seconds"] == 2.0


def test_the_read_path_uses_the_version_in_use(conn, monkeypatch):
    seen = {}

    def text_path(req, conn, *, ctx_override, extra_check, **kw):
        seen["max_tokens"] = ctx_override.max_tokens
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="unavailable")
    monkeypatch.setattr(runner, "_run_text", text_path)
    from aiad.intelligence.contracts import IntelligenceRequest
    req = IntelligenceRequest(domain=pullback.DOMAIN, task=pullback.TASK, context=pullback_testset.context_of(pullback_testset.items("validation")[0]))
    runner.run_intelligence(req, conn)
    assert seen["max_tokens"] == 400
    pullback_prompts.record_run(conn, "v2", {"testset": "x"}, pullback_prompts.PROMOTED, "test", NOW)
    runner.run_intelligence(req, conn)
    assert seen["max_tokens"] == 260


def test_the_eval_route_is_off_market_only_and_records_the_versions(tmp_path, monkeypatch):
    db = tmp_path / "aiad.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    monkeypatch.setattr(runner, "run_intelligence", fake_runner({"v1": "HOLDING", "v2": "FAILING"}))
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    auth = {"Authorization": f"Bearer {token}"}
    assert client.post("/v1/pullback/eval", json={"off_market": False}, headers=auth).status_code == 409
    body = client.post("/v1/pullback/eval", json={"off_market": True, "limit": 10}, headers=auth).json()
    assert body["label"] == "AI" and body["in_use"] == "v2"
    from aiad.intelligence import pullback_prompts
    c = connect(db)
    assert pullback_prompts.current(c) == "v2" and [v["version"] for v in pullback_prompts.latest(c)] == ["v2", "v1"]
    c.close()


def test_lora_dry_run_prepares_grounded_disjoint_data_and_trains_nothing(tmp_path):
    report = pullback_lora.dry_run(tmp_path, limit=6)
    assert report["data_ok"] and report["trained"] is False and report["slice"] == {"train": 6, "validation": 6}
    row = json.loads((tmp_path / "train.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert row["label"].startswith("TARGET") and json.loads(row["messages"][1]["content"])["read"] in ("HOLDING", "FAILING")
    assert pullback_lora.disjoint({"train": [{"date": "2022-01-03"}], "validation": [{"date": "2022-01-03"}]})
    assert pullback_lora.main(["--dry-run", "--out", str(tmp_path)]) == 2   # refused without --off-market
    ok, _why = pullback_lora.ship_decision({"testset": "a", "called": 5, "edge": 0.1, "brier": 0.2, "hallucination_rate": 0.1},
                                           {"testset": "a", "edge": 0.0, "brier": 0.2, "hallucination_rate": 0.0})
    assert not ok   # better edge but more hallucinations: it does not ship
