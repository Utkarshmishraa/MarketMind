"""T-3337 (12 Nov, web hotfixes 09:21 / 09:32 / 09:40 IST): the slow list's start windows (ops_board.start_windows) came
only from services whose probe reports carry a pid; the web (CLIENT) serves no /api/runtime, so a web restart opened no
window and browser reads during a web hotfix were judged over budget / 5xx (live slow list: no window 03:51-04:10 UTC).
The probe now reads the web's build stamp (GET /api/shell/machine 'build') and restart_events counts a pid-less
service's restart when that build changes, or when it answers again after refusing connections. SIMULATED reports,
fixed clock."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import httpx

from ideas import ops_board
from ideas import ops_board_history
from ideas.operations import Operations
from ideas.storage import Repository

T0 = datetime(2026, 11, 12, 3, 40, tzinfo=timezone.utc)   # 09:10 IST, trading day
GRACE = 300.0


def _conn(reports: list[list[dict]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE operational_reports (captured_at TEXT, payload TEXT)")
    for i, services in enumerate(reports):
        at = (T0 + timedelta(minutes=i)).isoformat()
        conn.execute("INSERT INTO operational_reports VALUES (?,?)",
                     (at, json.dumps({"captured_at": at, "services": services})))
    return conn


def _ideas(pid: int = 1) -> dict:
    return {"service": "ORCHESTRATOR", "status": "UP", "runtime": {"pid": pid, "cpu_seconds": 5.0}}


def _web(build: str | None = None, status: str = "UP", error: str | None = None) -> dict:
    item = {"service": "CLIENT", "status": status, "http_status": 200}
    if status == "UP":
        item["build"] = build
    if error:
        item["error_type"] = error
    return item


def test_a_new_web_build_is_a_restart_and_opens_a_start_window():
    conn = _conn([[_ideas(), _web("aaaa1111")], [_ideas(), _web("aaaa1111")],
                  [_ideas(), _web("bbbb2222")],             # the 09:12 IST web hotfix
                  [_ideas(), _web("bbbb2222")]])
    names, events = ops_board_history.restart_events(conn, T0 - timedelta(minutes=1))
    assert "CLIENT" in names
    (event,) = events        # old code: no event, the web has no pid
    assert event["services"] == {"CLIENT"} and event["stack"] is False
    assert event["at"] == T0 + timedelta(minutes=2) and event["previous_at"] == T0 + timedelta(minutes=1)
    windows = ops_board.start_windows(conn, T0 - timedelta(hours=1), T0 + timedelta(minutes=5), GRACE)
    assert windows == [(T0 + timedelta(minutes=1), T0 + timedelta(minutes=2, seconds=GRACE))]
    own, _stack = ops_board_history.restart_history(conn, T0 + timedelta(minutes=5))
    assert own["CLIENT"] == 1 and own["ORCHESTRATOR"] == 0


def test_answering_again_after_refused_connections_is_a_restart_from_the_last_answer():
    conn = _conn([[_ideas(), _web("aaaa1111")],
                  [_ideas(), _web(status="UNAVAILABLE", error="ConnectError")],
                  [_ideas(), _web(status="UNAVAILABLE", error="ConnectError")],
                  [_ideas(), _web("aaaa1111")]])            # same build: a plain restart
    _names, (event,) = ops_board_history.restart_events(conn, T0 - timedelta(minutes=1))
    assert event["services"] == {"CLIENT"} and event["at"] == T0 + timedelta(minutes=3)
    assert event["previous_at"] == T0           # the last report the old process answered


def test_a_slow_web_or_an_unreadable_build_is_never_a_restart():
    """A timeout is a slow web (never excused as a start); a build stamp that could not be read changes nothing."""
    conn = _conn([[_ideas(), _web("aaaa1111")],
                  [_ideas(), _web(status="UNAVAILABLE", error="ReadTimeout")],
                  [_ideas(), _web("aaaa1111")], [_ideas(), _web(None)], [_ideas(), _web("aaaa1111")]])
    assert ops_board_history.restart_events(conn, T0 - timedelta(minutes=1))[1] == []


def test_the_probe_reads_the_web_build_stamp(tmp_path, monkeypatch):
    seen = []

    class FakeClient:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, timeout=None, headers=None):
            seen.append((url, headers))
            body = {"build": "bbbb2222", "role": "live"} if url.endswith("/api/shell/machine") else {}
            return httpx.Response(200, request=httpx.Request("GET", url), json=body)

    import ideas.operations as ops_mod
    monkeypatch.setattr(ops_mod.httpx, "AsyncClient", FakeClient)
    host = {"Host": "127.0.0.1:3000"}
    ops = Operations(Repository(tmp_path / "ops.db"),
                     {"CLIENT": ("http://web:3000/home", host, "http://web:3000/api/shell/machine")})
    (item,) = asyncio.run(ops.probe())["services"]
    assert seen == [("http://web:3000/home", host), ("http://web:3000/api/shell/machine", host)]
    assert item["status"] == "UP" and item["build"] == "bbbb2222"
