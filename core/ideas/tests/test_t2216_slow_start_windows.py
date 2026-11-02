"""T-2216 (slow list 31 Oct, off-market, eight deploys in a day): routes read 5-13 s for 'service' callers while their
browser p95 was 18-350 ms. The 'service' rows were the start-up warm's own reads (ideas/startup_warm.py, the cold build
after each start) and the first reads after each start. Rows inside a start window (a restart the probe reports show, or
this process's start / a deploy mark, plus operations.startup_grace_seconds: the operations board's one start window)
are now shown apart in the answer's ``startup`` block, never judged against a budget. The old code judged them, so
desk/watch read over budget. SIMULATED rows, fixed figures."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ops_board
from ideas.operations import Operations
from ideas.storage import Repository
from shared.observability import page_timing

NOW = datetime.now(timezone.utc).replace(microsecond=0)
RESTART = NOW - timedelta(hours=2)          # the probe report that first saw the new process
ROUTE = "/api/ideas/desk/watch"


def _iso(at: datetime) -> str:
    return at.isoformat()


def _report(conn, at: datetime, pid: int) -> None:
    payload = {"captured_at": _iso(at), "services": [{"service": "ideas", "runtime": {"pid": pid, "cpu_seconds": 5.0}},
                                                     {"service": "trades", "runtime": {"pid": pid + 100, "cpu_seconds": 3.0}}]}
    conn.execute("INSERT INTO operational_reports VALUES (?,?)", (_iso(at), json.dumps(payload)))


def _request(i: int, at: datetime, ms: float, caller: str) -> dict:
    return {"event_id": f"r{i}", "service": "ORCHESTRATOR", "event": "http_request", "timestamp": _iso(at),
            "data": {"method": "GET", "path": ROUTE, "route": ROUTE, "status": 200, "duration_ms": ms,
                     "streaming": False, "caller": caller}}


def _ops(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    ops.start_signal = lambda now: None          # this test process's own start is not a stack start
    with ops.store.connect() as conn:
        _report(conn, RESTART - timedelta(minutes=2), 1)     # old processes
        _report(conn, RESTART - timedelta(minutes=1), 1)
        _report(conn, RESTART, 2)                            # both restarted: a deploy
        _report(conn, RESTART + timedelta(minutes=1), 2)
    app = FastAPI()
    app.include_router(ops.router())
    return ops, TestClient(app)


def test_reads_inside_a_start_window_are_shown_apart_never_judged(tmp_path, monkeypatch):
    ops, client = _ops(tmp_path, monkeypatch)
    cold = [_request(i, RESTART + timedelta(seconds=20 + i), 9000.0, "service") for i in range(10)]
    cold += [_request(10 + i, RESTART + timedelta(seconds=40 + i), 2500.0, "browser") for i in range(5)]
    warm = [_request(100 + i, RESTART + timedelta(minutes=30, seconds=i), 40.0, "browser") for i in range(40)]
    assert client.post("/api/ideas/operations/events", json=cold + warm).json()["accepted"] == 55
    ops.writer.flush()
    body = client.get("/api/ideas/operations/slow").json()
    # old code: 15 of 55 rows at 2.5-9 s put the p95 at 9 s, 18x the 500 ms budget
    assert [i["id"] for i in body["items"]] == []
    start = body["startup"]
    assert start["grace_seconds"] == ops_board.startup_grace_seconds() and start["requests_left_out"] == 15
    (window,) = start["windows"]
    assert window["since"] <= (RESTART - timedelta(seconds=20)).strftime("%Y-%m-%dT%H:%M:%S")
    assert window["until"] == (RESTART + timedelta(seconds=start["grace_seconds"])).strftime("%Y-%m-%dT%H:%M:%S")
    (shown,) = start["over_budget_in_start"]
    assert shown["id"] == f"ORCHESTRATOR {ROUTE}" and shown["n"] == 15 and shown["p95_ms"] == 9000.0


def test_a_slow_route_outside_any_start_window_is_still_over_budget(tmp_path, monkeypatch):
    """The start window never hides a steady slow read: the same route slow half an hour after the start is listed."""
    ops, client = _ops(tmp_path, monkeypatch)
    slow = [_request(i, RESTART + timedelta(minutes=30, seconds=i), 900.0, "browser") for i in range(25)]
    client.post("/api/ideas/operations/events", json=slow)
    ops.writer.flush()
    (item,) = client.get("/api/ideas/operations/slow").json()["items"]
    assert item["id"] == f"ORCHESTRATOR {ROUTE}" and item["p95_ms"] == 900.0 and item["budget_ms"] == 500.0


def test_the_newest_restart_signal_opens_a_window_too():
    """This process's own start (or a deploy mark) opens a window before any probe report saw the restart."""
    started = NOW - timedelta(minutes=3)
    signal = {"at": started, "why": "this service started"}
    capture = {"apiMinSamples": 3, "apiReads": [], "defaults": {"readMs": 500}}
    rows = [(started.strftime("%Y-%m-%dT%H:%M:%S"), f"ORCHESTRATOR {ROUTE}", 8000.0, 1.0, "service")] * 5
    grace = 300.0
    start = {"windows": [(started.strftime("%Y-%m-%dT%H:%M:%S"),
                          (started + timedelta(seconds=grace)).strftime("%Y-%m-%dT%H:%M:%S"))], "grace_seconds": grace}
    assert page_timing.slow_model([], capture, NOW, rows)["items"]                  # the old answer: over budget
    assert page_timing.slow_model([], capture, NOW, rows, None, start)["items"] == []
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE operational_reports (captured_at TEXT, payload TEXT)")
    assert ops_board.start_windows(conn, NOW - timedelta(hours=24), NOW, grace, signal) == [
        (started, started + timedelta(seconds=grace))]
