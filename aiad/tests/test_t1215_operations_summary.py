"""T-1215: GET /v1/operations/summary for the host AI admin board (client token, shape, empty database)."""
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api import operations_summary
from aiad.api.app import create_app
from aiad.hardware import admission
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

KEYS = {"schema", "generated_at", "runtime", "queue", "requests", "latency", "errors", "usefulness", "knowledge",
        "jobs", "read_only"}


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    monkeypatch.setattr(api_app, "snapshot", lambda: object())
    monkeypatch.setattr(api_app, "should_probe_gguf", lambda snap: False)
    monkeypatch.setattr(api_app, "max_model_weight_for_gguf_probe", lambda snap: None)
    monkeypatch.setattr(api_app, "discover", lambda **kw: [])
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
    assert [j["id"] for j in body["jobs"]] == ["aiad-knowledge-intake", "aiad-reference-daily"]
    assert all(j["status"] == "NO_RUNS" for j in body["jobs"])
    assert token not in str(body)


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
    assert out["by_task"][0] == {"task": "text/generate", "count": 3, "by_status": {"ok": 3}}
    assert out["by_day"][-1] == {"day": "2026-10-22", "count": 4}
    assert out["latency"]["sample_size"] == 3 and out["latency"]["p50_seconds"] == 4.0   # knowledge excluded
    assert out["latency"]["p95_seconds"] == 10.0
    assert out["errors"]["requests"] == 4 and out["errors"]["errors"] == 1 and out["errors"]["error_rate"] == 0.25


def test_a_failing_hardware_probe_is_a_state_not_an_error():
    def boom():
        raise RuntimeError("ollama down")
    view = operations_summary.runtime_view(boom, lambda s: [], lambda s, m: {})
    assert view["state"] == "UNKNOWN" and view["reason"] == "RuntimeError"


def test_knowledge_intake_does_not_claim_a_fixed_two_minute_schedule(tmp_path):
    conn = connect(tmp_path / "jobs.sqlite3")
    migrate(conn)
    jobs = operations_summary.jobs_view(conn, [])
    conn.close()
    intake = next(job for job in jobs if job["id"] == "aiad-knowledge-intake")
    assert intake["interval_seconds"] is None
    assert intake["coverage"] == "No fixed interval is published by AIAD."
