"""T-3970 (17 Nov 2026: the page's own timing post, POST /api/ideas/operations/events, answered 503 on about one load in
three): the batch handler hopped to a worker thread once PER EVENT (up to 100 waits for a free thread of the busiest
service's pool per page load). The whole batch is now one hop; the answer counts are unchanged (accepted / rejected).
Fails on the old handler (one hop per event)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.operations import Operations
from ideas.storage import Repository


def rows(n_good: int) -> list[dict]:
    now = datetime.now(timezone.utc).isoformat()
    good = [{"event_id": f"g{i}", "service": "CLIENT", "event": "page_timing", "timestamp": now, "data": {"ms": 5}}
            for i in range(n_good)]
    return good + [{"event_id": "bad", "service": "NOPE", "event": "x", "timestamp": now}]


def test_a_batch_of_events_takes_one_worker_thread_hop_and_keeps_its_counts(tmp_path, monkeypatch):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    app = FastAPI()
    app.include_router(ops.router())
    hops = []
    real = asyncio.to_thread

    async def counted(func, *args, **kwargs):
        hops.append(getattr(func, "__name__", str(func)))
        return await real(func, *args, **kwargs)

    monkeypatch.setattr("ideas.operations.asyncio.to_thread", counted)
    with TestClient(app) as client:
        done = client.post("/api/ideas/operations/events", json=rows(30))
    assert done.status_code == 200 and done.json() == {"status": "accepted", "accepted": 30, "rejected": 1}
    assert hops == ["accept_batch"]


def test_one_bad_row_never_drops_the_rows_after_it(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    batch = rows(2)
    assert ops.accept_batch([batch[2], *batch[:2]]) == 1          # the bad row first
    assert ops.accept_batch(batch[:2]) == 0                        # the same rows again: the key makes it a no-op
