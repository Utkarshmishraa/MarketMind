"""T-1696 (live 24 Oct on c899f2c4: GET /api/ideas/operations/slow first read 3.41 s, then 12 ms from its 30 s cache).

Root cause: the services' request rows of the whole 24 h window (44 000 rows live, each row's JSON decoded by SQLite) were
read again on the first read after a start and every 300 s after it, on the request path. They are now kept
incrementally (each read fetches only the rows from the last read's short-window start on) and the first full read runs
in the operations worker at start-up (Operations.warm_slow). SIMULATED rows."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability import page_timing
from ideas.operations import Operations
from ideas.storage import Repository


def _ops(path):
    ops = Operations(Repository(path), {})
    ops.start_signal = lambda now: None   # T-2216: the test process's own start is not a stack start window
    app = FastAPI()
    app.include_router(ops.router())
    return ops, TestClient(app)


def _request(i: int, minutes_ago: float, ms: float, route: str = "/api/market/quotes") -> dict:
    at = (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()
    return {"event_id": f"r{i}-{minutes_ago}", "service": "INSIGHT_DATA", "event": "http_request", "timestamp": at,
            "data": {"method": "GET", "path": route, "route": route, "status": 200, "duration_ms": ms,
                     "streaming": False, "caller": "service"}}


def _post(ops, client, events):
    assert client.post("/api/ideas/operations/events", json=events).json()["accepted"] == len(events)
    ops.writer.flush()


def _spy(monkeypatch):
    since: list[datetime] = []
    real = page_timing.api_rows_since
    monkeypatch.setattr(page_timing, "api_rows_since", lambda conn, start: since.append(start) or real(conn, start))
    return since


def test_after_the_start_up_warm_no_read_fetches_the_whole_day(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    ops, client = _ops(tmp_path / "ops.db")
    _post(ops, client, [_request(i, 180, 1200) for i in range(25)])        # three hours ago: the long window only
    ops.warm_slow()                                                         # the operations worker's first step
    since = _spy(monkeypatch)
    for _ in range(3):
        ops._slow_cache = None                                              # each read after the 30 s cache
        body = client.get("/api/ideas/operations/slow").json()
    assert [i["id"] for i in body["items"]] == ["INSIGHT_DATA /api/market/quotes"]
    oldest = datetime.now(timezone.utc) - timedelta(minutes=20)
    assert since and all(s >= oldest for s in since), f"a read fetched rows since {min(since)} (the whole day)"


def test_the_incremental_rows_give_the_same_answer_as_a_full_read(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    path = tmp_path / "ops.db"
    ops, client = _ops(path)
    _post(ops, client, [_request(i, 300, 1500) for i in range(30)] + [_request(i, 60 * 25, 9000) for i in range(30)]
          + [_request(i, 14, 2000, "/api/market/indices") for i in range(25)])   # short window at the warm read
    ops.warm_slow()
    _post(ops, client, [_request(i, 2, 1300) for i in range(25)])           # new rows after the warm read
    ops._slow_cache = None
    ops.slow(now=datetime.now(timezone.utc) + timedelta(minutes=5))         # a later read: indices rows now settled
    ops._slow_cache = None
    now = datetime.now(timezone.utc) + timedelta(minutes=6)
    incremental = ops.slow(now=now)
    fresh, _ = _ops(path)
    full = fresh.slow(now=now)
    strip = lambda m: [(i["id"], i["recent"], i["day"], i["incident"]) for i in m["items"]]  # noqa: E731
    assert strip(incremental) == strip(full)
    assert incremental["samples"] == full["samples"]
    ids = {i["id"] for i in full["items"]}
    assert ids == {"INSIGHT_DATA /api/market/quotes", "INSIGHT_DATA /api/market/indices"}   # 25 h old rows left out
