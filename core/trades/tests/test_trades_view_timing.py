"""Owner 8 Nov 2026 (Trades rebuild): GET /api/trades/personal/view answers from memory under the 300 ms route budget
(a few ms; the build runs on change, never on the request). Wall-clock: run in the gate's serial phase (T-1709)."""
from __future__ import annotations

import time

import pytest

from trades.tests.test_trades_view import app_of, make

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase


def test_the_route_answers_from_memory_under_the_budget():
    tracker, view = make()
    view.build()
    client = app_of(view)
    started = time.perf_counter()
    for _ in range(20):
        assert client.get("/api/trades/personal/view").status_code == 200
    per_read_ms = (time.perf_counter() - started) * 1000 / 20
    print(f"trades view route: {per_read_ms:.2f} ms a read from memory (20 reads)")
    assert tracker.calls["positions"] == 1   # one build for twenty reads
    assert per_read_ms < 300, per_read_ms   # owner 8 Nov 2026: the route < 300 ms
