"""T-2623 (in-app timing 1 Nov: GET /api/ideas/ideas p95 820 ms while a cold build alone takes 55-75 ms; the cause is
inside the live process and could not be named without per-step timings): a list build at or over SLOW_BUILD_MS keeps
its steps (queue, rows, levels, contracts, inbox, links, annotate, shape, encode) on GET /api/ideas/ideas/status
(timeliness.ideas_list.slow_builds) and the slow read sends them as Server-Timing (RequestTelemetry records them as
steps_ms on its http_request event). A fast build records and sends nothing. Old code: no steps anywhere.

The step clock is pinned (idea_lists.step_clock); no test here measures elapsed time. Every idea is SIMULATED."""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from ideas.api import create_app
from ideas.ideas.router import idea_lists
from ideas.ideas.series import IST
from ideas.ideas.store import IdeaStore
from ideas.tests.test_runtime import make_settings
from shared.observability.step_timing import StepTimer, parse_server_timing

URL = "/api/ideas/ideas"
STATUS = "/api/ideas/ideas/status"


def seed(db) -> None:
    store = IdeaStore(db, "LIVE")
    store.initialize()
    at = datetime(2026, 10, 30, 9, 20, tzinfo=IST)
    with store.connect() as conn:
        for n in range(3):
            idea_id = f"idea{n}"
            payload = {"idea_id": idea_id, "kind": "STOCK", "symbol": "X", "side": "BUY", "family": "SIMULATED",
                       "horizon": "INTRADAY", "entry": 10.0, "entry_at": (at + timedelta(minutes=n)).isoformat(),
                       "stop": 8.0, "targets": [11.0], "reasons": ["SIMULATED"], "opened_session": "2026-10-30",
                       "status": "ACTIVE"}
            conn.execute("INSERT INTO ideas (idea_id, mode, kind, symbol, side, family, horizon, status, opened_session,"
                         " entry_at, updated_at, payload_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (idea_id, "LIVE", "STOCK", "X", "BUY", "SIMULATED", "INTRADAY", "ACTIVE", "2026-10-30",
                          payload["entry_at"], payload["entry_at"], json.dumps(payload)))


def pinned(monkeypatch, rows_seconds: float) -> None:
    """The step clock stands still; the list's store.ideas call moves it by ``rows_seconds``."""
    now = [5000.0]
    monkeypatch.setattr(idea_lists, "step_clock", lambda: now[0])
    real = IdeaStore.ideas

    def ideas(self, *args, **kwargs):
        if "carry_open" in kwargs:   # the list build's read (other readers of the store leave the clock alone)
            now[0] += rows_seconds
        return real(self, *args, **kwargs)
    monkeypatch.setattr(IdeaStore, "ideas", ideas)


def test_a_slow_build_names_its_slow_step_on_the_status_read_and_in_server_timing(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    seed(db)
    pinned(monkeypatch, 0.9)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        listed = client.get(URL, params={"mode": "live", "limit": 50})
        status = client.get(STATUS).json()
    assert listed.status_code == 200, listed.text
    assert len(listed.json()["items"]) == 3
    block = status["timeliness"]["ideas_list"]                     # old code: no such block
    assert block["slow_build_ms"] == idea_lists.SLOW_BUILD_MS
    (record,) = block["slow_builds"]
    assert record["slowest"] == "rows"
    assert record["steps_ms"]["rows"] == 900.0
    assert record["total_ms"] == 900.0
    assert set(record["steps_ms"]) == {"queue", "rows", "levels", "contracts", "inbox", "links", "annotate", "shape",
                                       "encode"}
    assert record["mode"] == "live" and record["limit"] == 50 and record["events"] == "compact"
    # the read waited for that build: its Server-Timing (RequestTelemetry's steps_ms) names the same step
    steps = parse_server_timing(listed.headers.get("server-timing"))   # old code: no header
    assert steps["rows"] == 900.0
    assert max(steps, key=steps.get) == "rows"


def test_a_fast_build_records_and_sends_nothing(tmp_path, monkeypatch):
    db = tmp_path / "orchestrator.sqlite3"
    seed(db)
    pinned(monkeypatch, 0.0)
    with TestClient(create_app(make_settings(db, insight=False))) as client:
        listed = client.get(URL, params={"mode": "live", "limit": 50})
        status = client.get(STATUS).json()
    assert listed.status_code == 200 and len(listed.json()["items"]) == 3
    assert "server-timing" not in listed.headers
    assert status["timeliness"]["ideas_list"]["slow_builds"] == []


def test_slow_steps_keeps_only_a_build_at_or_over_the_threshold():
    now = [0.0]
    timer = StepTimer(clock=lambda: now[0])
    for name, seconds in (("queue", 0.01), ("rows", 0.02), ("links", 0.3)):
        now[0] += seconds
        timer.lap(name)
    slow = idea_lists.slow_steps(timer, threshold_ms=250.0)
    assert slow["slowest"] == "links" and slow["steps_ms"] == {"queue": 10.0, "rows": 20.0, "links": 300.0}
    assert idea_lists.slow_steps(timer, threshold_ms=1000.0) is None
    assert idea_lists.slow_steps(StepTimer(clock=lambda: 0.0)) is None
