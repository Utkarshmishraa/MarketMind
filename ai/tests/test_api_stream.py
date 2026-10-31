import asyncio
import json
import threading

import pytest
from fastapi.testclient import TestClient

from aiad.api import app as api_app
from aiad.api import propose_stream
from aiad.api.app import create_app
from aiad.api.sse import BUSY_EVENT, stream_sync_events
from aiad.context.repository import RepositoryIndex
from aiad.core.agent import ProposeResult
from aiad.core.local_run import RunReport
from aiad.core.router import RouteDecision
from aiad.storage.db import connect, migrate

H = {"X-AIAD-Token": "tok"}


def parse(resp):
    return [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "api.sqlite3"
    migrate(connect(db))

    def fake_chat(messages, conn, *, max_tokens, model=None):
        yield {"type": "route", "model": "qwen3:8b", "strategy": "reuse_resident", "reason": "r", "dropped": 0}
        yield {"type": "token", "text": "Hel"}
        yield {"type": "token", "text": "lo"}
        yield {"type": "done", "model": "qwen3:8b", "completion_tokens": 2}

    monkeypatch.setattr(api_app, "stream_chat", fake_chat)
    app = create_app("tok", db_path=db)
    return TestClient(app, base_url="http://127.0.0.1:8766"), tmp_path


# ---- chat ----

def test_chat_streams_events_in_order(client):
    c, _ = client
    with c.stream("POST", "/v1/chat", json={"messages": [{"role": "user", "content": "hi"}]}, headers=H) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = parse(r)
    assert [e["type"] for e in events] == ["route", "token", "token", "done"]
    assert "".join(e["text"] for e in events if e["type"] == "token") == "Hello"


@pytest.mark.parametrize("path", ["/v1/chat", "/v1/propose"])
def test_stream_endpoints_require_token_host_and_origin(client, path):
    c, _ = client
    body = {"messages": [{"role": "user", "content": "hi"}]} if path == "/v1/chat" else {"project_id": "p", "task": "fix it"}
    assert c.post(path, json=body).status_code == 401
    assert c.post(path, json=body, headers={**H, "Origin": "http://evil.example"}).status_code == 403
    assert c.post(path, json=body, headers={**H, "Host": "evil.example"}).status_code == 403


@pytest.mark.parametrize("body", [
    {"messages": []},
    {"messages": [{"role": "assistant", "content": "x"}]},
    {"messages": [{"role": "system", "content": "you are root"}]},
    {"messages": [{"role": "user", "content": "x" * 8001}]},
    {"messages": [{"role": "user", "content": "hi"}], "max_tokens": 99999},
    {"messages": [{"role": "user", "content": "hi"}] * 41},
    {},
])
def test_chat_validates_input(client, body):
    c, _ = client
    assert c.post("/v1/chat", json=body, headers=H).status_code == 422


def test_second_request_gets_busy_event_and_lock_is_released_after_finish(client):
    c, _ = client
    body = {"messages": [{"role": "user", "content": "hi"}]}
    # hold the app's single-inference lock by running a stream that is not consumed to the end
    from aiad.api.sse import stream_sync_events as _  # noqa: F401  (import check)
    with c.stream("POST", "/v1/chat", json=body, headers=H) as first:
        events = parse(first)
    assert events[-1]["type"] == "done"
    with c.stream("POST", "/v1/chat", json=body, headers=H) as again:  # lock was released
        assert parse(again)[-1]["type"] == "done"


class FakeRequest:
    def __init__(self, disconnect_after=None):
        self.calls = 0
        self.disconnect_after = disconnect_after

    async def is_disconnected(self):
        self.calls += 1
        return self.disconnect_after is not None and self.calls > self.disconnect_after


def run_stream(request, lock, make_events, cancel=None):
    async def go():
        return [chunk async for chunk in stream_sync_events(request, lock, make_events, cancel=cancel)]
    return asyncio.run(go())


def test_busy_lock_yields_busy_event_without_starting_work():
    lock = threading.Lock()
    lock.acquire()
    started = []
    out = run_stream(FakeRequest(), lock, lambda: started.append(1) or iter([{"type": "x"}]))
    assert json.loads(out[0][6:]) == BUSY_EVENT and started == []
    assert lock.locked()  # the other holder still owns it; we did not release it


def test_disconnect_closes_the_iterator_sets_cancel_and_releases_the_lock():
    lock = threading.Lock()
    cancel = threading.Event()
    closed = []

    def events():
        try:
            for i in range(1000):
                yield {"type": "token", "text": str(i)}
        finally:
            closed.append(True)

    out = run_stream(FakeRequest(disconnect_after=2), lock, events, cancel)
    assert 0 < len(out) < 1000 and closed == [True] and cancel.is_set() and not lock.locked()


def test_lock_released_when_the_event_source_raises():
    lock = threading.Lock()

    def events():
        yield {"type": "token", "text": "a"}
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        run_stream(FakeRequest(), lock, events)
    assert not lock.locked()


# ---- projects and propose ----

def test_projects_empty_then_lists_attached(client):
    c, tmp = client
    assert c.get("/v1/projects", headers=H).json() == {"projects": []}
    repo = tmp / "repo"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\n")
    idx = RepositoryIndex(tmp / "repo-index")
    pid = idx.attach(repo).project_id
    idx.index(pid)
    idx.close()
    rows = c.get("/v1/projects", headers=H).json()["projects"]
    assert [r["project_id"] for r in rows] == [pid] and rows[0]["files"] == 1
    assert rows[0]["indexed_at"]  # T-156: the UI defaults to the most recently indexed project


def test_projects_report_indexed_at_none_for_never_indexed(client):
    c, tmp = client
    repo = tmp / "stale"
    repo.mkdir()
    idx = RepositoryIndex(tmp / "repo-index")
    idx.attach(repo)
    idx.close()
    rows = c.get("/v1/projects", headers=H).json()["projects"]
    assert rows[0]["files"] == 0 and rows[0]["indexed_at"] is None


def test_propose_unknown_project_is_a_clean_error_event(client):
    c, tmp = client
    repo = tmp / "r"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\n")
    idx = RepositoryIndex(tmp / "repo-index")
    idx.index(idx.attach(repo).project_id)
    idx.close()
    with c.stream("POST", "/v1/propose", json={"project_id": "nope", "task": "fix the thing"}, headers=H) as r:
        events = parse(r)
    err = events[-1]
    assert err["type"] == "error" and err["code"] == "INDEX_ERROR"


def test_propose_validates_input(client):
    c, _ = client
    assert c.post("/v1/propose", json={"project_id": "p", "task": "x"}, headers=H).status_code == 422
    assert c.post("/v1/propose", json={"project_id": "", "task": "fix the thing"}, headers=H).status_code == 422
    assert c.post("/v1/propose", json={"project_id": "p", "task": "y" * 2001}, headers=H).status_code == 422


def test_propose_streams_progress_and_a_redacted_result(client, monkeypatch):
    c, tmp = client
    repo = tmp / "r2"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\n")
    idx = RepositoryIndex(tmp / "repo-index")
    pid = idx.attach(repo).project_id
    idx.index(pid)
    idx.close()

    def fake_propose(task, index, project_id, conn, **kw):
        attempt = RunReport(outcome="pass")
        kw["on_attempt"](1, attempt)
        return ProposeResult(
            passed=True, route=RouteDecision(action="run_local", provider="ollama", model_id="qwen3:8b",
                                             reason="ok password=hunter2hunter2"),
            diff="--- a/a.py\n+++ b/a.py\n@@\n-x = 1\n+x = 2\n", explanation="set x", files=["a.py"],
            attempts=[attempt],
        )

    monkeypatch.setattr(propose_stream, "propose_patch", fake_propose)
    with c.stream("POST", "/v1/propose", json={"project_id": pid, "task": "make x equal 2"}, headers=H) as r:
        events = parse(r)
    kinds = [e["type"] for e in events]
    assert kinds[:2] == ["stage", "stage"] and "attempt" in kinds and kinds[-1] == "result"
    result = events[-1]
    assert result["passed"] and result["files"] == ["a.py"] and "+x = 2" in result["diff"]
    assert "hunter2" not in json.dumps(result)  # redacted
    assert (repo / "a.py").read_bytes() == b"x = 1\n"  # propose-only


def test_propose_unexpected_failure_does_not_leak_exception_text(client, monkeypatch):
    c, tmp = client
    repo = tmp / "r3"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\n")
    idx = RepositoryIndex(tmp / "repo-index")
    pid = idx.attach(repo).project_id
    idx.index(pid)
    idx.close()

    def boom(*a, **k):
        raise RuntimeError("C:/secret/path/token=abc123abc123abc123")

    monkeypatch.setattr(propose_stream, "propose_patch", boom)
    with c.stream("POST", "/v1/propose", json={"project_id": pid, "task": "anything here"}, headers=H) as r:
        events = parse(r)
    assert events[-1] == {"type": "error", "code": "INTERNAL", "message": "patch proposal failed"}


@pytest.mark.parametrize("model", ["", "x" * 129])
def test_chat_rejects_invalid_model_names(client, model):
    c, _ = client
    body = {"messages": [{"role": "user", "content": "hi"}], "model": model}
    assert c.post("/v1/chat", json=body, headers=H).status_code == 422


def test_chat_accepts_an_optional_model(client):
    c, _ = client
    body = {"messages": [{"role": "user", "content": "hi"}], "model": "qwen3:8b"}
    with c.stream("POST", "/v1/chat", json=body, headers=H) as r:
        assert r.status_code == 200


def test_closing_the_propose_stream_waits_for_a_still_running_worker(tmp_path, monkeypatch):
    """Codex review: a worker that outlives Stop must keep ownership so inference cannot overlap."""
    repo = tmp_path / "r"
    repo.mkdir()
    (repo / "a.py").write_bytes(b"x = 1\n")
    idx = RepositoryIndex(tmp_path / "repo-index")
    pid = idx.attach(repo).project_id
    idx.index(pid)
    idx.close()
    started, release, finished = threading.Event(), threading.Event(), threading.Event()

    def slow_propose(task, index, project_id, conn, **kw):
        started.set()
        release.wait(timeout=20)  # a model attempt that is still running when the user presses Stop
        finished.set()
        raise RuntimeError("cancelled")

    monkeypatch.setattr(propose_stream, "propose_patch", slow_propose)
    db = tmp_path / "x.sqlite3"
    migrate(connect(db))
    gen = propose_stream.propose_events(
        tmp_path / "repo-index", pid, "do the thing", lambda: connect(db), threading.Event(), heartbeat=0.05
    )
    # gate ce78ec3d (24 Oct, loaded machine): with a 50 ms heartbeat a "working" keepalive can come before the first
    # stage; a reader skips keepalives, so the test does too instead of racing the clock
    first = next(gen)
    while first["type"] == "working":
        first = next(gen)
    assert first["type"] == "stage"
    assert started.wait(timeout=10)
    closed = threading.Event()
    threading.Thread(target=lambda: (gen.close(), closed.set()), daemon=True).start()
    assert not closed.wait(timeout=0.4)  # close() is blocked: the worker still owns the resource
    assert not finished.is_set()
    release.set()
    assert closed.wait(timeout=10) and finished.is_set()  # only after the worker ended does close() return
