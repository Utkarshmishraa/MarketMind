"""T-1206: POST /v1/knowledge/intake runs one knowledge intake for a bearer-token client (MIA's jobs loop), one at a
time (409 while one runs), and refuses requests without a valid token or from a browser. Old code: no such route, so
under Docker nothing ran the intake (the WSL timers were deleted). SIMULATED MIA answers."""
import threading

import httpx
import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.knowledge import intake
from aiad.security.clients import create_client
from aiad.storage.db import connect, migrate

IDEA = {"idea_id": "i1", "events": [{"type": "OPENED", "at": "2026-10-05T04:00:00+00:00"},
                                    {"type": "STOP_HIT", "at": "2026-10-05T05:00:00+00:00"}]}


def _mia(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/orchestrator/ideas":
        return httpx.Response(200, json={"items": [IDEA]})
    if request.url.path == "/api/orchestrator/ideas/i1/review":
        return httpx.Response(200, json={"idea_id": "i1", "instrument": "SIMULATED", "outcome": "STOP"})
    return httpx.Response(404)


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "knowledge.sqlite3"))
    db = tmp_path / "aiad.sqlite3"
    conn = connect(db)
    migrate(conn)
    token = create_client(conn, "mia")
    conn.close()
    app = create_app("ui-session-token", db_path=db, mia_url="http://127.0.0.1:8001",
                     mia_transport=httpx.MockTransport(_mia))
    return TestClient(app, base_url="http://127.0.0.1:8766"), {"Authorization": f"Bearer {token}"}


def test_a_client_runs_one_intake_and_a_run_is_recorded(api):
    client, auth = api
    r = client.post("/v1/knowledge/intake", headers=auth)
    assert r.status_code == 200 and r.json()["status"] == "OK" and r.json()["observed"] == 1
    assert intake.recent_runs()[0]["status"] == "OK"


def test_no_token_a_bad_token_or_a_browser_is_refused(api):
    client, auth = api
    assert client.post("/v1/knowledge/intake").status_code == 401
    assert client.post("/v1/knowledge/intake", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.post("/v1/knowledge/intake", headers={**auth, "Origin": "http://127.0.0.1:4000"}).status_code == 403


def test_a_second_request_while_one_runs_is_409(api, monkeypatch):
    client, auth = api
    started, release = threading.Event(), threading.Event()

    def slow(connector):
        started.set()
        release.wait(5)
        return {"status": "OK"}
    monkeypatch.setattr(intake, "run_once", slow)
    first: dict = {}
    worker = threading.Thread(target=lambda: first.update(r=client.post("/v1/knowledge/intake", headers=auth)))
    worker.start()
    assert started.wait(5)
    assert client.post("/v1/knowledge/intake", headers=auth).status_code == 409
    release.set()
    worker.join(5)
    assert first["r"].status_code == 200
