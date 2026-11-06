"""T-2985: ideas reads p95 4,738 ms in the 5 minutes after a restart (12 restarts; steady 201 ms).

Root cause: the start-up warm (T-2198) builds ~13 Desk / page reads in process, together, before /health/ready says
ready (live 6 Nov: 3.5-12.9 s each). Those builds were logged as ordinary GETs (caller "other"), so they were about a
fifth of the reads in each 5-minute window after a restart and set its p95; the reliability restart measure and the
slow list judged the service's own cache build as a user's wait. Now the warm tags its reads (X-MarketMind-Caller:
startup-warm) and both measures leave them out. Two Desk reads that were still built cold on the first browser read
(alerts/history, risk-budget) are warmed too. SIMULATED rows only; fixed clocks; no network."""
from __future__ import annotations

import asyncio
import json
from datetime import timezone

from fastapi import FastAPI, Request

from ideas import reliability_day as rd
from ideas import loopback_url, startup_warm
from shared import startup_warm as shared_warm
from ideas.tests.test_t2198_startup_warm import _app, _wait_warm, warm_on  # noqa: F401 - warm_on: the warm switched on
from ideas.tests.test_t2443_reliability_day import DAY, NOW, ist, ops_store
from shared.observability.client import STARTUP_WARM_CALLER
from shared.observability import page_timing


def _with_callers(store, rows):
    with store.connect() as conn:
        for i, (at, ms, caller) in enumerate(rows):
            payload = {"data": {"duration_ms": ms, "status": 200, "method": "GET", "route": "/api/ideas/inbox",
                                "caller": caller}}
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"w{i}", at, "ORCHESTRATOR", "http_request", json.dumps(payload)))


def test_the_restart_measure_leaves_out_the_start_up_warm_reads(tmp_path):
    reports = [(ist(10, m), (100.0 + m if m < 5 else 1.0 + m, 50.0 + m)) for m in range(0, 11)]   # restart 10:04-10:05
    store = ops_store(tmp_path, reports, [])
    warm = [(ist(10, 4, 40 + i), 9000.0 + i, STARTUP_WARM_CALLER) for i in range(4)]    # the warm's own builds
    users = [(ist(10, 5, 10 + i), 120.0, "browser") for i in range(12)]                # the first browser reads
    later = [(ist(11, 0, i), 100.0, "browser") for i in range(20)]
    _with_callers(store, warm + users + later)
    lo, _hi = rd.day_bounds(DAY)
    with store.connect() as conn:
        out, _stack = rd.restart_latency(conn, lo, NOW.astimezone(timezone.utc), {"ORCHESTRATOR": 500.0})
        samples = page_timing.api_rows_since(conn, lo)
    svc = out["services"][0]
    # old code: 16 reads after the restart, p95 9,003 ms (the warm builds), over budget
    assert svc["after"]["reads"] == 12 and svc["after"]["p95_ms"] == 120.0 and svc["over_budget"] is False
    assert svc["steady"]["reads"] == 20
    assert len(samples) == 32                              # the slow list judges the 32 user reads only


def test_the_warm_tags_its_reads_as_its_own():
    seen = []
    app = FastAPI()

    async def x(request: Request):
        seen.append((request.headers.get("x-marketmind-caller"), request.headers.get("x-request-id")))
        return {}
    app.add_api_route("/api/ideas/x", x)   # a fixture route, not a service route (the route inventory counts decorators)
    assert asyncio.run(shared_warm.asgi_getter(app, loopback_url.service_client)("x", "/api/ideas/x")) == 200
    assert seen == [(STARTUP_WARM_CALLER, "startup-warm-x")]


def test_the_desks_alert_history_and_budget_reads_are_warmed(warm_on, tmp_path, monkeypatch):  # noqa: F811
    """Old code: neither read was warmed, so the Desk's first alert-history read after a start made the day's first
    full sync from the alert service on the request path."""
    from ideas import alert_history
    monkeypatch.setattr(alert_history, "SYNC_SECONDS", 1e9)      # no re-sync by age inside this test
    synced = []
    real = alert_history.AlertHistory.record
    monkeypatch.setattr(alert_history.AlertHistory, "record",
                        lambda self, rows: (synced.append(len(rows)), real(self, rows))[1])
    names = dict(startup_warm.DESK_READS)
    assert names["alert_history"] == "/api/ideas/alerts/history" and names["budget"] == "/api/ideas/risk-budget"
    from fastapi.testclient import TestClient
    with TestClient(_app(tmp_path / "o.sqlite3")) as c:
        _wait_warm(c)
        reads = c.get("/health/ready").json()["startup_warm"]["reads"]
        assert reads["alert_history"]["status"] == 200 and reads["budget"]["status"] == 200
        assert synced == [0]                                    # the warm made the day's sync
        today = alert_history.parse_day(None, __import__("datetime").datetime.now(timezone.utc))
        assert c.get("/api/ideas/alerts/history", params={"date": today}).status_code == 200
        assert synced == [0]                                    # the Desk's first read: no sync on the request path
