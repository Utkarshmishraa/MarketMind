"""T-1661 dev perf capture: GET /api/ideas/operations/slow end to end (telemetry in -> the answer out), the switch, the board's
INCIDENT cause, and the request telemetry's route template + caller class. SIMULATED rows, fixed figures."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from shared.observability.client import RequestTelemetry
from ideas import ops_board
from ideas.operations import Operations
from ideas.storage import Repository


def _ops(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    ops.start_signal = lambda now: None   # T-2216: the test process's own start is not a stack start window
    app = FastAPI()
    app.include_router(ops.router())
    return ops, TestClient(app)


def _at(minutes_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).isoformat()


def _view(i: int, settled_ms: float) -> dict:
    return {"event_id": f"v{i}", "service": "CLIENT", "event": "page_timing", "timestamp": _at(1 + i),
            "data": {"page": "/market-insight", "view": "load", "settled": True, "settled_ms": settled_ms, "reads_total": 2,
                     "reads": [{"path": "/api/market-insight/atm-signals", "duration_ms": 1500, "size_bytes": 900, "count": 1}]}}


def _request(i: int, ms: float, **extra) -> dict:
    return {"event_id": f"r{i}", "service": "INSIGHT_DATA", "event": "http_request", "timestamp": _at(2),
            "data": {"method": "GET", "path": "/api/market/quotes", "route": "/api/market/quotes", "status": 200,
                     "duration_ms": ms, "streaming": False, "caller": "service", **extra}}


def test_slow_answers_pages_reads_and_service_routes_worst_first(tmp_path, monkeypatch):
    monkeypatch.setenv("PERF_CAPTURE_ENABLED", "1")
    ops, client = _ops(tmp_path)
    events = [_view(i, 6500) for i in range(5)] + [_request(i, 1200) for i in range(25)]
    # a stream and a Kite-logged-out answer are never timed against a budget (existing rules)
    events += [_request(100 + i, 60000, streaming=True) for i in range(25)]
    events += [{**_request(200 + i, 9000), "data": {**_request(0, 9000)["data"], "path": "/api/market/candles",
                                                     "route": "/api/market/candles", "status": 503,
                                                     "unavailable": "KITE_LOGIN"}} for i in range(25)]
    assert client.post("/api/ideas/operations/events", json=events).json()["accepted"] == len(events)
    ops.writer.flush()
    body = client.get("/api/ideas/operations/slow").json()
    assert body["schema"] == "mm.operations_slow.v1" and body["enabled"] is True
    kinds = {(i["kind"], i["id"]) for i in body["items"]}
    assert kinds == {("page", "/market-insight"), ("read", "/api/market-insight/atm-signals"),
                     ("api", "INSIGHT_DATA /api/market/quotes")}
    # worst first by p95 / budget: the read 3.0x, the route 2.4x, the page 2.17x (6.5 s against 3 s)
    assert body["incidents"] == 3 and [i["kind"] for i in body["items"]] == ["read", "api", "page"]
    assert body["items"][2]["text"].startswith("Options takes 6.5 s to finish (budget 3.0 s); slowest read: ATM signals 1.5 s")
    # the fields the live probe's auto-tickets read (deploy/docker/perf_capture.py slow_rows)
    assert [(i["kind"], i["name"], i["over_s"] >= 900) for i in body["items"]] == [
        ("read", "atm-signals", True), ("api", "market-data /api/market/quotes", True), ("page", "/market-insight", True)]
    assert all(i["budget_ms"] and i["p95_ms"] == i["ms"] for i in body["items"])
    api = next(i for i in body["items"] if i["kind"] == "api")
    assert api["recent"]["requests"] == 25 and api["callers"]["service"]["p95_ms"] == 1200
    assert body["samples"]["page_views_day"] == 5


def test_switch_off_keeps_no_rows_and_answers_disabled(tmp_path, monkeypatch):
    ops, client = _ops(tmp_path)
    monkeypatch.delenv("PERF_CAPTURE_ENABLED", raising=False)      # deploy/ops.conf without the key = off
    client.post("/api/ideas/operations/events", json=[_view(i, 6500) for i in range(5)])
    ops.writer.flush()
    assert ops.events(["page_timing"]) == []
    body = client.get("/api/ideas/operations/slow").json()
    assert body["enabled"] is False and body["items"] == [] and body["incidents"] == 0


def test_board_turns_an_incident_into_a_warn_cause():
    slow = {"incidents": 1, "items": [{"incident": True, "text": "Options takes 6.5 s to finish (budget 2.0 s)"},
                                      {"incident": False, "text": "Dashboard takes 2.6 s"}]}
    assert ops_board.slow_causes(slow) == [{"id": "slow", "label": "Slow pages and APIs", "status": "WARN",
                                            "reason": "Options takes 6.5 s to finish (budget 2.0 s)"}]
    assert ops_board.slow_causes({"incidents": 0, "items": [{"incident": False, "text": "x"}]}) == []
    assert ops_board.slow_causes(None) == []


def test_request_telemetry_records_the_route_template_and_caller_class_never_the_agent():
    class Sink:
        dropped = 0
        rows: list = []
        def emit(self, event, **data):
            self.rows.append(data)
    sink = Sink()
    app = FastAPI()
    app.add_middleware(RequestTelemetry, client=sink)

    @app.get("/api/market/history/{symbol}")
    def history(symbol: str):
        return {"symbol": symbol}
    import os
    os.environ["MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE"] = "1"
    from shared.observability import settings
    settings.reload()
    try:
        with TestClient(app) as client:
            client.get("/api/market/history/NIFTY?from=2026-10-01", headers={"User-Agent": "python-httpx/0.27"})
            client.get("/api/market/history/BANKNIFTY", headers={"User-Agent": "Mozilla/5.0 (secret build)"})
            client.get("/api/market/history/X", headers={"X-MarketMind-Caller": "jobs"})
    finally:
        os.environ.pop("MIA_LOGGING_REQUEST_SUCCESS_GET_SAMPLE", None)
        settings.reload()
    assert [r["route"] for r in sink.rows] == ["/api/market/history/{symbol}"] * 3
    assert [r["caller"] for r in sink.rows] == ["service", "browser", "jobs"]
    assert all("Mozilla" not in str(r) and "from=" not in str(r) for r in sink.rows)
