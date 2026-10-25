"""T-1928 (live 25 Oct: decisions /api/orchestrator/inbox p95 738 ms over 142 reads, 0.5-1.2 s outliers with caller
browser, while a cold run takes 35-110 ms off-market): the log could not say which step of the read took the time.
Now the inbox read times its steps (lapses, rows, annotate, shape, counts, encode), sends them as the standard
Server-Timing header, and RequestTelemetry records them as ``steps_ms`` on the request's http_request event. Old code:
no header, no steps. SIMULATED store; no Kite, no network, no orders."""
from __future__ import annotations

from fastapi.testclient import TestClient
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

import market_observability.client as obs_client
from market_observability.client import RequestTelemetry
from market_observability.step_timing import StepTimer, parse_server_timing
from orchestrator.api import create_app
from orchestrator.tests.test_runtime import make_settings

INBOX_STEPS = ["lapses", "rows", "annotate", "shape", "counts", "encode"]


def test_the_inbox_read_names_its_steps(tmp_path):
    with TestClient(create_app(make_settings(tmp_path / "o.sqlite3", insight=False))) as client:
        for query in ("mode=live", "mode=live&view=history&limit=200", "mode=live&view=full"):
            response = client.get(f"/api/orchestrator/inbox?{query}")
            assert response.status_code == 200
            steps = parse_server_timing(response.headers.get("server-timing"))
            assert list(steps) == INBOX_STEPS, query
            assert all(ms >= 0 for ms in steps.values())


class _Sink:
    dropped = 0

    def __init__(self):
        self.events = []

    def emit(self, event, **data):
        self.events.append((event, data))


def test_request_telemetry_records_the_handlers_steps(monkeypatch):
    monkeypatch.setattr(obs_client, "_request_sample", lambda *a, **k: 1.0)   # keep every request (no sampling)

    async def timed(_request):
        return JSONResponse({"ok": True}, headers={"Server-Timing": "rows;dur=12.5, annotate;dur=480.0"})

    async def plain(_request):
        return JSONResponse({"ok": True})
    sink = _Sink()
    app = RequestTelemetry(Starlette(routes=[Route("/timed", timed), Route("/plain", plain)]), sink)
    client = TestClient(app)
    client.get("/timed")
    client.get("/plain")
    by_path = {data["path"]: data for event, data in sink.events if event == "http_request"}
    assert by_path["/timed"]["steps_ms"] == {"rows": 12.5, "annotate": 480.0}
    assert "steps_ms" not in by_path["/plain"]


def test_server_timing_round_trip_and_bad_entries():
    steps = StepTimer()
    steps.lap("rows")
    steps.lap("annotate")
    steps.lap("rows")
    parsed = parse_server_timing(steps.header())
    assert list(parsed) == ["rows", "annotate"]
    assert parse_server_timing(b"ok;dur=1.5, bad entry, x;desc=y, y;dur=abc") == {"ok": 1.5}
    assert parse_server_timing(None) == {}
