import json
from copy import deepcopy

import httpx
import pytest

from aiad.core.fixture_validation import CASES, GIB, validate_fixtures
from aiad.core.trial_defs import ai012_prompt, save_ai012
from aiad.core.trials import run_trial
from aiad.storage.db import connect, migrate
from aiad.storage.observations import summary
from tests.test_phase2 import ollama, snap


def good_case(spec):
    ram_total = spec["ram"] * GIB
    avail = min(ram_total // 2, spec.get("max_free_ram", 999) * GIB)
    gpus = [
        {"vendor": "nvidia", "name": f"G{i}", "index": i, "vram_total": spec["vram"] * GIB,
         "vram_used": GIB, "vram_free": spec["vram"] * GIB - GIB, "utilization_percent": 1.0,
         "source": "test"}
        for i in range(spec["gpus"])
    ]
    return {
        "taken_at": "2026-01-01T00:00:00Z", "environment": spec["env"],
        "cpu": {"model": "c", "physical_cores": 4, "logical_cores": 8,
                "utilization_percent": float(spec.get("min_cpu", 10))},
        "ram": {"total": ram_total, "available": avail, "used": ram_total - avail},
        "gpus": gpus, "missing": ["gpu.nvidia: not found"] if spec["gpus"] == 0 else [],
    }


@pytest.fixture
def valid():
    return {name: good_case(spec) for name, spec in CASES.items()}


def test_validator_accepts_correct_fixtures(valid):
    assert validate_fixtures(json.dumps(valid)) == []
    assert validate_fixtures("```json\n" + json.dumps(valid) + "\n```") == []


def test_validator_catches_typical_small_model_mistakes(valid):
    bad = deepcopy(valid)
    bad["vram8_ram16"]["gpus"][0]["vram_total"] = 8 * 1000**3  # GB vs GiB confusion
    bad["vram12_ram32"]["gpus"][0]["vram_free"] += 1  # free+used != total
    bad["cpu_only_ram32"]["missing"] = []
    bad["busy_cpu_vram12_ram32"]["cpu"]["utilization_percent"] = 50.0
    bad["wsl_vram8_ram16"]["environment"] = "windows"
    del bad["vram24_ram64"]
    errors = " | ".join(validate_fixtures(json.dumps(bad)))
    for expected in ("vram8_ram16: gpu 0 vram_total", "vram12_ram32: gpu 0: vram_free + vram_used",
                     "cpu_only_ram32: CPU-only", "busy_cpu", "wsl_vram8_ram16: environment",
                     "missing cases: vram24_ram64"):
        assert expected in errors


def test_validator_rejects_non_json_and_wrong_shape():
    assert "not valid JSON" in validate_fixtures("here you go")[0]
    assert "JSON object" in validate_fixtures("[1]")[0]


def test_save_refuses_invalid_output(tmp_path):
    with pytest.raises(AssertionError):
        save_ai012("{}", str(tmp_path / "x.json"))


def test_prompt_states_units_and_every_case():
    p = ai012_prompt()
    assert "1073741824" in p and all(name in p for name in CASES)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    return c


def chat_sequence(contents, prompts):
    it = iter(contents)

    def handler(request):
        prompts.append(json.loads(request.content)["messages"][0]["content"])
        return httpx.Response(200, json={"message": {"content": next(it)}, "eval_count": 5,
                                         "eval_duration": int(1e9), "total_duration": int(1e9)})
    return handler


def test_trial_repairs_with_concrete_errors_then_passes(conn, valid):
    prompts = []
    t = ollama(chat_sequence(["{}", json.dumps(valid)], prompts))
    out = run_trial(conn, "make fixtures", validate_fixtures, category="fx", validator_name="v",
                    transport=t, snap=snap(6))
    assert out.passed and len(out.attempts) == 2
    assert "missing cases" in prompts[1] and "failed validation" in prompts[1]
    row = summary(conn)[0]
    assert (row["runs"], row["passed"], row["failed"]) == (2, 1, 1)


def test_trial_stops_after_max_attempts_and_reports_escalation(conn):
    t = ollama(chat_sequence(["{}"] * 3, []))
    out = run_trial(conn, "p", validate_fixtures, category="fx", validator_name="v",
                    transport=t, snap=snap(6), max_attempts=3)
    assert not out.passed and len(out.attempts) == 3
    assert "escalation" in out.escalation_note
    assert summary(conn)[0]["failed"] == 3


def test_trial_does_not_retry_infrastructure_errors(conn):
    t = ollama(lambda r: httpx.Response(500, text="out of memory"))
    out = run_trial(conn, "p", validate_fixtures, category="fx", validator_name="v",
                    transport=t, snap=snap(6))
    assert not out.passed and len(out.attempts) == 1
    assert summary(conn)[0]["infra_errors"] == 1 and summary(conn)[0]["failed"] == 0


def test_validate_case_accepts_bare_or_wrapped(valid):
    from aiad.core.fixture_validation import validate_case

    name = "vram8_ram16"
    assert validate_case(name, json.dumps(valid[name])) == []
    assert validate_case(name, json.dumps({name: valid[name]})) == []
    assert validate_case(name, json.dumps(valid["vram12_ram32"]))  # wrong case content


def test_truncated_output_is_context_failure_not_model_failure_and_not_retried(conn):
    from aiad.core.types import FailureType

    def handler(request):
        return httpx.Response(200, json={"message": {"content": '{"cut'}, "done_reason": "length",
                                         "eval_count": 2400, "eval_duration": int(1e9)})

    out = run_trial(conn, "p", validate_fixtures, category="fx", validator_name="v",
                    transport=ollama(handler), snap=snap(6))
    assert not out.passed and len(out.attempts) == 1
    assert out.attempts[0].failure_type == FailureType.CONTEXT_FAILURE
    row = summary(conn)[0]
    assert (row["failed"], row["infra_errors"]) == (0, 1)


def test_repair_prompt_uses_task_specific_suffix_not_hardcoded_json(conn):
    prompts = []
    t = ollama(chat_sequence(["nope", "still nope"], prompts))
    run_trial(conn, "write a guide", lambda text: ["bad"], category="doc", validator_name="v",
              transport=t, snap=snap(6), max_attempts=2,
              repair_suffix="Return the complete corrected Markdown guide only.")
    assert "Markdown guide" in prompts[1] and "JSON" not in prompts[1]


def test_trial_reports_progress_and_honors_cancellation(conn):
    seen = []
    flag = {"stop": False}

    def on_attempt(n, report):
        seen.append((n, report.outcome))
        flag["stop"] = True  # cancel after the first attempt

    t = ollama(chat_sequence(["{}", "{}", "{}"], []))
    out = run_trial(conn, "p", validate_fixtures, category="fx", validator_name="v", transport=t,
                    snap=snap(6), max_attempts=3, on_attempt=on_attempt, cancelled=lambda: flag["stop"])
    assert seen == [(1, "fail")] and len(out.attempts) == 1
    assert out.final_errors == ["cancelled"] and "not a model result" in out.escalation_note


def test_attempt_options_can_override_the_timeout_for_later_attempts(conn, monkeypatch):
    from aiad.core import trials as trials_mod

    seen = []
    real = trials_mod.run_task

    def spy(prompt, conn_, **kw):
        seen.append((kw.get("timeout"), kw.get("max_tokens")))
        return real(prompt, conn_, **kw)

    monkeypatch.setattr(trials_mod, "run_task", spy)
    t = ollama(chat_sequence(["{}", "{}"], []))
    run_trial(conn, "p", validate_fixtures, category="fx", validator_name="v", transport=t, snap=snap(6),
              max_attempts=2, timeout=300.0, max_tokens=900,
              attempt_options=lambda n: {} if n == 1 else {"timeout": 900.0, "max_tokens": 2500})
    assert seen == [(300.0, 900), (900.0, 2500)]
