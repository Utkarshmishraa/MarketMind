import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api.app import create_app
from aiad.models.registry import ModelDefinition
from aiad.storage.db import connect, migrate
from aiad.storage.observations import Observation, record
from tests.test_foundation import _ok, _report
from tests.test_phase2 import ok_chat, ollama, snap  # noqa: F401

H = {"X-AIAD-Token": "tok"}
GIB = 1024**3


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "api.sqlite3"
    conn = connect(db)
    migrate(conn)
    for outcome in ("pass", "pass", "fail"):
        record(conn, Observation(model_id="qwen3:8b", model_digest="d8", task_category="documentation",
                                 outcome=outcome, validator="v"))
    conn.close()
    model = ModelDefinition(id="qwen3:8b", digest="d8", size_bytes=int(4.9 * GIB), local_verified=True,
                            declared_capabilities=["text", "coding"])
    monkeypatch.setattr(api_app, "snapshot", lambda: snap(6))
    monkeypatch.setattr(api_app, "discover", lambda *a, **k: object())
    monkeypatch.setattr(api_app, "build_registry", lambda d: [model])
    return TestClient(create_app("tok", db_path=db), base_url="http://127.0.0.1:8765")


@pytest.mark.parametrize("path", ["/v1/status", "/v1/evidence", "/v1/trust", "/v1/route?category=documentation"])
def test_new_endpoints_require_token_host_and_origin(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert client.get(path, headers={**H, "Host": "evil.example"}).status_code == 403


def test_evidence_and_trust(client):
    ev = client.get("/v1/evidence", headers=H).json()["rows"][0]
    assert (ev["model_id"], ev["runs"], ev["passed"], ev["failed"]) == ("qwen3:8b", 3, 2, 1)
    t = client.get("/v1/trust", headers=H).json()["assessments"][0]
    assert t["level"] == "OBSERVED" and t["pass_rate"] == pytest.approx(2 / 3) and t["model_id"] == "qwen3:8b"
    assert any("reviewed" in r for r in t["reasons"])


def test_route_preview_is_read_only_and_explains(client):
    d = client.get("/v1/route?category=documentation", headers=H).json()
    assert d["action"] == "run_local" and d["model_id"] == "qwen3:8b" and d["review_required"] is True
    blocked = client.get("/v1/route?category=architecture&security_sensitive=true", headers=H).json()
    assert blocked["action"] == "blocked" and blocked["escalation_provider"] == "claude"


def test_route_preview_validates_input(client):
    assert client.get("/v1/route?category=x&risk=EXTREME", headers=H).status_code == 422
    assert client.get("/v1/route?category=x&privacy=ANYTHING", headers=H).status_code == 422
    assert client.get("/v1/route?category=%20", headers=H).status_code == 422
    assert client.get("/v1/route", headers=H).status_code == 422


def test_status_redacts_warnings(client, monkeypatch):
    rep = _report(_ok)
    rep.warnings.append("probe failed token=abcdef123456abcdef")
    monkeypatch.setattr(api_app, "run_doctor", lambda: rep)
    body = client.get("/v1/status", headers=H).text
    assert "abcdef123456abcdef" not in body and "[REDACTED]" in body


def test_runs_lists_newest_first_with_filters_and_no_text(client):
    body = client.get("/v1/runs", headers=H).json()
    assert [r["outcome"] for r in body["runs"]] == ["fail", "pass", "pass"]  # newest first
    assert body["categories"] == ["documentation"]
    row = body["runs"][0]
    assert {"id", "model_id", "task_category", "outcome", "failure_type", "tokens_per_second", "reviews"} <= set(row)
    assert not any(k in row for k in ("prompt", "reply", "content", "text"))
    only_fail = client.get("/v1/runs?outcome=fail", headers=H).json()["runs"]
    assert [r["outcome"] for r in only_fail] == ["fail"]
    assert client.get("/v1/runs?category=nothing-here", headers=H).json()["runs"] == []
    assert len(client.get("/v1/runs?limit=1", headers=H).json()["runs"]) == 1


@pytest.mark.parametrize("query", ["limit=0", "limit=201", "outcome=weird", "category=" + "x" * 65, "limit=abc"])
def test_runs_validates_input(client, query):
    assert client.get("/v1/runs?" + query, headers=H).status_code == 422


def test_runs_requires_token_host_and_origin(client):
    assert client.get("/v1/runs").status_code == 401
    assert client.get("/v1/runs", headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert client.get("/v1/runs", headers={**H, "Host": "evil.example"}).status_code == 403


def test_runs_does_not_interpolate_user_input_into_sql(client):
    evil = "x' OR '1'='1"
    assert client.get("/v1/runs", params={"category": evil}, headers=H).json()["runs"] == []
