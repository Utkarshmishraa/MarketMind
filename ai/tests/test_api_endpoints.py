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


@pytest.mark.parametrize("path", ["/v1/evidence"])
def test_new_endpoints_require_token_host_and_origin(client, path):
    assert client.get(path).status_code == 401
    assert client.get(path, headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert client.get(path, headers={**H, "Host": "evil.example"}).status_code == 403


def test_evidence(client):
    ev = client.get("/v1/evidence", headers=H).json()["rows"][0]
    assert (ev["model_id"], ev["runs"], ev["passed"], ev["failed"]) == ("qwen3:8b", 3, 2, 1)

