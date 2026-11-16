import asyncio
import json
import threading

import pytest
from fastapi.testclient import TestClient

from aiad.api.app import create_app
from aiad.api.sse import BUSY_EVENT, stream_sync_events
from aiad.storage.db import connect, migrate

H = {"X-AIAD-Token": "tok"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    db = tmp_path / "api.sqlite3"
    migrate(connect(db))

    app = create_app("tok", db_path=db)
    return TestClient(app, base_url="http://127.0.0.1:8766"), tmp_path


def test_the_old_browser_chat_is_deleted(client):
    """T-2458: POST /v1/chat (the retired ai web app's chat) is gone; Ask MarketMind (POST /v1/ask) answers."""
    c, _ = client
    assert c.post("/v1/chat", json={"messages": [{"role": "user", "content": "hi"}]}, headers=H).status_code == 404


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
