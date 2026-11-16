"""T-1296 (live 22 Oct 10:45): News said 'AI is off: not analysed' while the model was loaded and answering. Root cause:
GET /v1/operations/summary ran the GPU probe, Ollama discovery and the knowledge store inline, so with the model busy it
took longer than core's 8 s status read, and core reported the AI as not answering. Now those facts come from the last
background read (checked_at, age_seconds) and the summary answers at once."""
import threading
import time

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

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

SLOW_SECONDS = 3.0   # a busy GPU probe; the summary must not wait for it


@pytest.fixture
def svc(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    db = tmp_path / "svc.sqlite3"
    c = connect(db)
    migrate(c)
    token = create_client(c, "mia")
    c.close()
    busy = {"on": False}
    monkeypatch.setattr(api_app, "snapshot", lambda: (time.sleep(SLOW_SECONDS) if busy["on"] else None) or object())
    monkeypatch.setattr(api_app, "should_probe_gguf", lambda snap: False)
    monkeypatch.setattr(api_app, "max_model_weight_for_gguf_probe", lambda snap: None)
    monkeypatch.setattr(api_app, "discover", lambda **kw: REACHABLE)   # T-2474: the runtime answered (no model listed)
    monkeypatch.setattr(api_app, "build_registry", lambda found: [])
    monkeypatch.setattr(admission, "status", lambda snap, models, conn: {
        "loaded": ["qwen3:8b"], "models": [{"id": "qwen3:8b"}], "gpus": [],
        "decisions": {"text/generate": {"action": "run_local", "model_id": "qwen3:8b"}}})
    client = TestClient(create_app("ui-session-token", db_path=db), base_url="http://127.0.0.1:8766")
    return client, {"Authorization": f"Bearer {token}"}, busy


def test_a_busy_gpu_probe_never_makes_the_summary_slow(svc):
    client, auth, busy = svc
    first = client.get("/v1/operations/summary", headers=auth).json()
    assert first["runtime"]["state"] == "READY" and first["runtime"]["checked_at"]
    busy["on"] = True   # the model is now busy: every GPU probe takes SLOW_SECONDS (the old summary waited on it)
    started = time.monotonic()
    body = client.get("/v1/operations/summary", headers=auth).json()
    elapsed = time.monotonic() - started
    assert elapsed < 1.0, f"the summary waited {elapsed:.1f} s on the GPU probe"
    assert body["runtime"]["state"] == "READY" and body["runtime"]["loaded"] == ["qwen3:8b"]   # last known facts
    assert isinstance(body["runtime"]["age_seconds"], float)


def test_cached_view_serves_the_last_value_and_refreshes_once_in_the_background():
    now = [100.0]
    calls = []
    gate = threading.Event()

    def compute():
        calls.append(1)
        if len(calls) > 1:
            gate.wait(5)
        return {"state": "READY", "n": len(calls)}

    view = operations_summary.CachedView(compute, max_age=15.0, first_wait=2.0, clock=lambda: now[0])
    assert view.get()["n"] == 1 and view.get()["age_seconds"] == 0.0
    now[0] += 20.0                                   # older than max_age: one refresh starts, the old value is served
    started = time.monotonic()
    a, b = view.get(), view.get()
    assert time.monotonic() - started < 0.5
    assert a["n"] == b["n"] == 1 and a["age_seconds"] == 20.0 and a["refreshing"] is True
    assert len(calls) == 2                           # one background refresh, not one per caller
    gate.set()
    for _ in range(100):
        if view.get()["n"] == 2:
            break
        time.sleep(0.02)
    assert view.get()["n"] == 2 and view.get()["refreshing"] is False


def test_no_facts_yet_is_checking_not_off():
    gate = threading.Event()
    view = operations_summary.CachedView(lambda: gate.wait(5) and {"state": "READY"}, first_wait=0.05)
    out = view.get()
    assert out["state"] == "CHECKING" and out["checked_at"] is None
    gate.set()


def test_a_failed_refresh_is_a_state():
    view = operations_summary.CachedView(lambda: 1 / 0)
    assert view.get()["state"] == "UNKNOWN" and view.get()["reason"] == "ZeroDivisionError"
