"""T-2842 (perf probe 5 Nov: /api/oi/analytics over its 500 ms read budget): after the served chain, the route read the
day's OI timeline, the day's recorder gaps and the previous session's chain from the snapshot store one after another,
each its own trip through the shared worker-thread pool, so the answer took their sum (plus three queue waits behind the
signal models in session). They are independent reads, so they now run together. Here each read can finish only once
all three have started (a barrier): old code (one after another) breaks the barrier and the route fails.
SIMULATED Kite, recorded fixture snapshots, fixed clock; no network, no orders."""
from __future__ import annotations

import threading

from market_data.tests.test_t1955_option_context import CountingKite, _client


def test_the_three_store_reads_run_together(tmp_path, monkeypatch):
    client, store = _client(tmp_path, monkeypatch, CountingKite())
    barrier = threading.Barrier(3, timeout=1.0)
    timeline, gaps, previous = store.timeline, store.gaps, store.previous_chain_oi

    def together(read):
        def wrapped(*args, **kwargs):
            barrier.wait()                       # sequential code: the second read never starts, BrokenBarrierError
            return read(*args, **kwargs)
        return wrapped

    monkeypatch.setattr(store, "timeline", together(timeline))
    monkeypatch.setattr(store, "gaps", together(gaps))
    monkeypatch.setattr(store, "previous_chain_oi", together(previous))
    response = client.get("/api/oi/analytics/NIFTY")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["symbol"] == "NIFTY" and isinstance(body["timeline"], list) and body["timeline"]
    assert isinstance(body["timeline_gaps"], list) and "timeline_status" in body
