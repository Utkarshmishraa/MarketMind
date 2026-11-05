"""T-1221: the board's Start AI button. GET /v1/model (state words) and POST /v1/model/warm (one background load,
client token + capability model/warm, 429 while running or within the interval). Fails on the old app: no such routes."""
import threading
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.api.model_warm import ModelWarmer, loaded_models
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

AT = datetime(2026, 10, 22, 5, 30, tzinfo=UTC)   # 11:00 IST


class FakeOllama:
    def __init__(self):
        self.models: list[dict] | None = []
        self.release = threading.Event()
        self.calls = 0

    def ps(self):
        return None if self.models is None else list(self.models)

    def warm(self):
        self.calls += 1
        self.release.wait(5)
        self.models = [{"name": "qwen3.5:9b", "expires_at": "2026-10-22T15:45:00+05:30", "size_vram": 1}]
        return {"status": "loaded", "model": "qwen3.5:9b", "keep_alive": "17100s"}


@pytest.fixture
def svc(tmp_path):
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    narrow = create_client(c, "reader", capabilities=["news/read"])
    c.close()
    fake = FakeOllama()
    clock = [1000.0]
    warmer = ModelWarmer(fake.warm, fake.ps, clock=lambda: clock[0], now=lambda: AT)
    client = TestClient(create_app("ui-session-token", db_path=db, model_warmer=warmer), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, {"Authorization": f"Bearer {narrow}"}, fake, warmer, clock


def test_routes_need_a_client_token_and_refuse_browsers(svc):
    client, auth, *_ = svc
    assert client.get("/v1/model").status_code == 401
    assert client.post("/v1/model/warm").status_code == 401
    assert client.post("/v1/model/warm", headers={"X-AIAD-Token": "ui-session-token"}).status_code == 401
    assert client.post("/v1/model/warm", headers={**auth, "Origin": "http://evil"}).status_code == 403


def test_a_client_without_model_warm_is_refused(svc):
    client, _, narrow, fake, *_ = svc
    assert client.post("/v1/model/warm", headers=narrow).status_code == 403
    assert fake.calls == 0


def test_idle_then_loading_then_loaded(svc):
    client, auth, _, fake, warmer, _ = svc
    body = client.get("/v1/model", headers=auth).json()
    assert body["state"] == "idle" and body["checked_at"] == "2026-10-22T05:30:00+00:00"
    started = client.post("/v1/model/warm", headers=auth)
    assert started.status_code == 202 and started.json()["state"] == "loading"
    assert client.get("/v1/model", headers=auth).json()["state"] == "loading"
    fake.release.set()
    warmer.join(5)
    body = client.get("/v1/model", headers=auth).json()
    assert body["state"] == "loaded" and body["models"][0]["name"] == "qwen3.5:9b"
    assert body["last_start"]["status"] == "loaded" and body["last_start"]["keep_alive"] == "17100s"
    assert fake.calls == 1


def test_one_start_at_a_time_and_one_per_minute(svc):
    client, auth, _, fake, warmer, clock = svc
    assert client.post("/v1/model/warm", headers=auth).status_code == 202
    assert client.post("/v1/model/warm", headers=auth).status_code == 429   # still running
    fake.release.set()
    warmer.join(5)
    clock[0] += 30
    assert client.post("/v1/model/warm", headers=auth).status_code == 429   # finished, but under a minute ago
    clock[0] += 31
    fake.models = []
    assert client.post("/v1/model/warm", headers=auth).status_code == 202
    warmer.join(5)
    assert fake.calls == 2


def test_ollama_down_is_unavailable_and_a_failed_load_is_said(svc):
    client, auth, _, fake, warmer, _ = svc
    fake.models = None
    body = client.get("/v1/model", headers=auth).json()
    assert body["state"] == "unavailable" and body["detail"] == "Ollama is not answering"
    w = ModelWarmer(lambda: (_ for _ in ()).throw(RuntimeError("boom")), lambda: [], now=lambda: AT)
    assert w.start()[0] is True
    w.join(5)
    assert w.state()["last_start"]["status"] == "error" and "boom" in w.state()["last_start"]["detail"]


def test_loaded_models_reads_ollama_ps():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/ps"
        return httpx.Response(200, json={"models": [{"name": "qwen3.5:9b", "expires_at": "x", "size_vram": 5}]})
    assert loaded_models("http://ollama", transport=httpx.MockTransport(handler)) == [
        {"name": "qwen3.5:9b", "expires_at": "x", "size": None, "size_vram": 5, "gpu_percent": None,
         "placement_warning": None}]
    down = httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused")))
    assert loaded_models("http://ollama", transport=down) is None
