"""T-1215: GET /v1/operations/summary for the host AI admin board (client token, shape, empty database)."""
import json
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api import operations_summary
from aiad.api.app import create_app
from aiad.hardware import admission
from aiad.security.clients import create_client
from aiad.providers.ollama_discovery import DiscoveryResult
from aiad.storage.db import connect, migrate

REACHABLE = DiscoveryResult(endpoint="http://127.0.0.1:11434", status="ok", loopback=True)

KEYS = {"schema", "generated_at", "runtime", "queue", "requests", "latency", "errors", "usefulness", "knowledge", "retrieval",
        "jobs", "read_only"}


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    monkeypatch.setenv("AIAD_NEWS_DB", str(tmp_path / "news.sqlite3"))
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    monkeypatch.setattr(api_app, "snapshot", lambda: object())
    monkeypatch.setattr(api_app, "should_probe_gguf", lambda snap: False)
    monkeypatch.setattr(api_app, "max_model_weight_for_gguf_probe", lambda snap: None)
    monkeypatch.setattr(api_app, "discover", lambda **kw: REACHABLE)   # T-2474: the runtime answered (no model listed)
    monkeypatch.setattr(api_app, "build_registry", lambda found: [])
    monkeypatch.setattr(admission, "status", lambda snap, models, conn: {
        "loaded": ["qwen3:8b"], "models": [{"id": "qwen3:8b"}],
        "gpus": [{"name": "RTX 2060", "vram_total": 6, "vram_free": 2, "utilization_percent": 40.0}],
        "decisions": {"text/generate": {"action": "run_local", "model_id": "qwen3:8b"}}})
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, token, db


def test_a_client_token_is_required(svc):
    client, _, _ = svc
    assert client.get("/v1/operations/summary").status_code == 401
    assert client.get("/v1/operations/summary", headers={"Authorization": "Bearer nope"}).status_code == 401
    assert client.get("/v1/operations/summary", headers={"X-AIAD-Token": "ui-session-token"}).status_code == 401
    assert client.get("/v1/operations/summary", headers={"Authorization": f"Bearer {svc[1]}",
                                                         "Origin": "http://evil"}).status_code == 403


def test_empty_database_answers_the_full_shape_with_zero_counts(svc):
    client, token, _ = svc
    body = client.get("/v1/operations/summary", headers={"Authorization": f"Bearer {token}"}).json()
    assert set(body) == KEYS and body["read_only"] is True
    assert body["requests"]["total"] == 0 and len(body["requests"]["by_day"]) == 7
    assert body["latency"]["p50_seconds"] is None and body["errors"]["error_rate"] is None
    assert body["usefulness"]["ratings"]["state"] == "NOT_RECORDED"
    assert body["queue"]["queued"] == 0 and body["runtime"]["state"] == "READY"
    assert body["runtime"]["loaded"] == ["qwen3:8b"] and body["runtime"]["gpus"][0]["vram_free"] == 2
    assert body["knowledge"]["documents"] == 0 and body["knowledge"]["indexed_today"] == 0
    assert [j["id"] for j in body["jobs"]] == ["aiad-news", "aiad-knowledge-intake", "aiad-knowledge-refresh", "aiad-reference-daily"]
    assert [j["status"] for j in body["jobs"]] == ["NO_RUNS", "NO_RUNS", "NO_RUNS", "NOT_SCHEDULED"]
    assert token not in str(body)


def test_t2142_news_job_comes_from_aiads_own_runs_and_the_reference_job_says_it_has_no_scheduler(svc, monkeypatch):
    """Owner 29 Oct: the Jobs page showed the server's dead news scheduler (IDLE, never run) and the reference
    comparison as 'NO_RUNS, one report at 16:30' although nothing schedules it in Docker."""
    from aiad.news import store as news_store
    client, token, _ = svc
    conn = news_store.connect()
    news_store.record_run(conn, datetime(2026, 10, 28, 21, 41, tzinfo=UTC),
                          {"status": "OK", "source_ok": 24, "source_total": 24, "raw": 952, "stored": 60, "new": 7})
    conn.close()
    jobs = client.get("/v1/operations/jobs", headers={"Authorization": f"Bearer {token}"}).json()["jobs"]
    news = jobs[0]
    assert news["id"] == "aiad-news" and news["status"] == "OK"
    assert news["last_run_at"].startswith("2026-10-28T21:41") and news["interval_seconds"] == 900
    assert news["result"] == {"sources_ok": 24, "sources_total": 24, "stored": 60, "new": 7}
    ref = jobs[-1]
    assert ref["status"] == "NOT_SCHEDULED" and ref["interval_seconds"] is None
    assert "16:30" not in ref["coverage"] and "Not scheduled" in ref["coverage"]
    monkeypatch.setenv("MARKETMIND_NEWS_WRITER", "server")   # the server writes the news: AIAD lists no news job
    jobs = client.get("/v1/operations/jobs", headers={"Authorization": f"Bearer {token}"}).json()["jobs"]
    assert [j["id"] for j in jobs] == ["aiad-knowledge-intake", "aiad-knowledge-refresh", "aiad-reference-daily"]


def test_requests_are_counted_by_day_task_client_with_latency_and_errors(tmp_path):
    conn = connect(tmp_path / "x.sqlite3")
    migrate(conn)
    now = datetime(2026, 10, 22, 6, 0, tzinfo=UTC)
    rows = [(now - timedelta(hours=1), "mia", "text/generate", "ok", 2.0),
            (now - timedelta(hours=2), "mia", "text/generate", "ok", 4.0),
            (now - timedelta(hours=3), "orchestrator", "market/explain_decision", "error", 10.0),
            (now - timedelta(hours=4), "mia", "knowledge/search", "ok", 0.01),
            (now - timedelta(days=3), "mia", "text/generate", "ok", 1.0),
            (now - timedelta(days=9), "mia", "text/generate", "ok", 1.0)]   # outside the 7-day window
    for at, client, cap, status, seconds in rows:
        conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status,"
                     " seconds, context_json) VALUES (?,?,?,?,?,?,?,?)",
                     (at.isoformat(), client, "r", cap, "normal", status, seconds, "{}"))
    out = operations_summary.requests_view(conn, now)
    assert out["total"] == 5
    assert {r["client"]: r["count"] for r in out["by_client"]} == {"mia": 4, "orchestrator": 1}
    assert out["by_task"][0] == {"task": "text/generate", "count": 3, "by_status": {"ok": 3}, "by_reason": {}}
    assert out["by_day"][-1] == {"day": "2026-10-22", "count": 4}
    assert out["latency"]["sample_size"] == 3 and out["latency"]["p50_seconds"] == 4.0   # knowledge excluded
    assert out["latency"]["p95_seconds"] == 10.0
    assert out["errors"]["requests"] == 4 and out["errors"]["errors"] == 1 and out["errors"]["error_rate"] == 0.25


# T-2177: result shapes as runner.py / request_log.py store them (live 22-28 Oct explain failures)
def _path(*steps):
    return [{"model_id": "qwen3:8b", "mode": "fast", "outcome": o, "failure_type": f, "location": "local"} for o, f in steps]


WITHHELD = {"status": "unavailable", "withheld": {"reason": "Answer withheld: ...", "rule": "trade instruction"},
            "model_path": _path(("fail", "VALIDATION_FAILURE"), ("fail", "VALIDATION_FAILURE"), ("error", "CONTEXT_FAILURE")),
            "warnings": ["Answer withheld: the model's answer contained a trade instruction (\"buy\").",
                         "analysis unavailable: Output was truncated at 2500 tokens; raise the budget or split the task."]}
BAD_PATH = {"status": "unavailable", "model_path": _path(*[("fail", "VALIDATION_FAILURE")] * 3),
            "warnings": ["analysis unavailable: these evidence paths do not exist: setup.state"]}
TRUNCATED = {"status": "unavailable", "model_path": _path(("fail", "VALIDATION_FAILURE"), ("error", "CONTEXT_FAILURE")),
             "warnings": ["analysis unavailable: Output was truncated at 2500 tokens"]}
TIMEOUT = {"status": "unavailable", "model_path": _path(("error", "RESOURCE_FAILURE")),
           "warnings": ["analysis unavailable: no response within 300s"]}
BUSY = {"status": "unavailable", "model_path": [],
        "warnings": ["local analysis unavailable: no local model can run safely now (qwen3:8b: CPU load 96% exceeds "
                     "limit 85%); LOCAL_ONLY forbids cloud escalation"]}
DOWN = {"status": "unavailable", "model_path": _path(("error", "ENVIRONMENT_FAILURE")),
        "warnings": ["generation unavailable: Ollama is not reachable"]}
CANCELLED = {"status": "unavailable", "model_path": _path(("fail", "VALIDATION_FAILURE")),
             "warnings": ["analysis unavailable: cancelled"]}
COMPACTED_WITHHELD = {"compacted": True, "status": "unavailable", "model_path": _path(("fail", "VALIDATION_FAILURE")),
                      "warnings": ["Answer withheld: the model's answer contained a trade instruction (\"buy\")."]}


@pytest.mark.parametrize("status,result,reason", [
    ("unavailable", WITHHELD, "answer_withheld"), ("unavailable", COMPACTED_WITHHELD, "answer_withheld"),
    ("unavailable", BAD_PATH, "answer_failed_checks"), ("unavailable", TRUNCATED, "answer_too_long"),
    ("unavailable", TIMEOUT, "model_timeout"), ("unavailable", BUSY, "model_busy"), ("unavailable", DOWN, "model_down"),
    ("unavailable", CANCELLED, "request_cancelled"), ("rejected", {"status": "rejected"}, "request_rejected"),
    ("error", {"error": "the analysis failed unexpectedly"}, "service_error"), ("error", None, "service_error"),
    ("unavailable", {"status": "unavailable"}, "unknown_reason")])
def test_t2177_each_stored_failure_shape_has_one_reason_code(status, result, reason):
    assert operations_summary.failure_reason(status, result) == reason
    assert reason in operations_summary.FAILURE_REASONS


def test_t2177_by_task_counts_failure_reasons_from_the_request_records_and_never_reads_good_answers(tmp_path):
    conn = connect(tmp_path / "r.sqlite3")
    migrate(conn)
    now = datetime(2026, 10, 29, 2, 0, tzinfo=UTC)
    rows = ([("market/explain_decision", "unavailable", WITHHELD)] * 3 + [("market/explain_decision", "unavailable", BAD_PATH)] * 2
            + [("market/explain_decision", "unavailable", TIMEOUT), ("market/explain_decision", "ok", "not json at all"),
               ("market/answer_question", "unavailable", BUSY), ("knowledge/intake", "error", {"error": "boom"})])
    for i, (cap, status, result) in enumerate(rows):
        conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status,"
                     " seconds, context_json, result_json) VALUES (?,?,?,?,?,?,?,?,?)",
                     ((now - timedelta(hours=i + 1)).isoformat(), "orchestrator", "r", cap, "normal", status, 3.0, "{}",
                      result if isinstance(result, str) else json.dumps(result)))
    by_task = {t["task"]: t for t in operations_summary.requests_view(conn, now)["by_task"]}
    explain = by_task["market/explain_decision"]
    assert explain["by_status"] == {"unavailable": 6, "ok": 1}
    assert explain["by_reason"] == {"answer_withheld": 3, "answer_failed_checks": 2, "model_timeout": 1}
    assert list(explain["by_reason"]) == ["answer_withheld", "answer_failed_checks", "model_timeout"]   # most first
    assert by_task["market/answer_question"]["by_reason"] == {"model_busy": 1}
    assert by_task["knowledge/intake"]["by_reason"] == {"service_error": 1}


def test_a_failing_hardware_probe_is_a_state_not_an_error():
    def boom():
        raise RuntimeError("ollama down")
    view = operations_summary.runtime_view(boom, lambda s: REACHABLE, lambda found: [], lambda s, m: {})
    assert view["state"] == "UNKNOWN" and view["reason"] == "RuntimeError"
    assert view["runtime_reachable"] is False and view["text_ready"] is False


RUN_TEXT = {"loaded": [], "models": [], "gpus": [], "decisions": {
    "market/explain_decision": {"action": "run_local", "model_id": "qwen3:8b"},
    "text/generate": {"action": "run_local", "model_id": "qwen3:8b"}}}


def test_t2474_an_unreachable_model_runtime_is_never_ready():
    """T-2474 (live 30 Oct 21:17): the night rest had stopped Ollama; the summary still said READY (the admission
    decisions alone decided it) and System > Health said 'AI Ready' while Ask failed. Old code: state READY here."""
    down = DiscoveryResult(endpoint="http://127.0.0.1:11434", status="unreachable", loopback=True,
                           error="Ollama is not reachable.")
    view = operations_summary.runtime_view(lambda: object(), lambda s: down, lambda found: [], lambda s, m: RUN_TEXT)
    assert view["state"] == "NO_RUNTIME" and view["runtime_reachable"] is False and view["text_ready"] is False
    error = DiscoveryResult(endpoint="http://127.0.0.1:11434", status="error", loopback=True)
    assert operations_summary.runtime_view(lambda: object(), lambda s: error, lambda found: [],
                                           lambda s, m: RUN_TEXT)["state"] == "NO_RUNTIME"


def test_t2474_a_reachable_runtime_says_whether_a_text_model_would_run():
    up = operations_summary.runtime_view(lambda: object(), lambda s: REACHABLE, lambda found: [], lambda s, m: RUN_TEXT)
    assert up["state"] == "READY" and up["runtime_reachable"] is True and up["text_ready"] is True
    no_text = {**RUN_TEXT, "decisions": {**RUN_TEXT["decisions"], "text/generate": {"action": "refuse", "model_id": None}}}
    view = operations_summary.runtime_view(lambda: object(), lambda s: REACHABLE, lambda found: [], lambda s, m: no_text)
    assert view["runtime_reachable"] is True and view["text_ready"] is False


def test_knowledge_intake_does_not_claim_a_fixed_two_minute_schedule(tmp_path):
    conn = connect(tmp_path / "jobs.sqlite3")
    migrate(conn)
    jobs = operations_summary.jobs_view(conn, [])
    conn.close()
    intake = next(job for job in jobs if job["id"] == "aiad-knowledge-intake")
    assert intake["interval_seconds"] is None
    assert intake["coverage"] == "No fixed interval is published by the AI service."
