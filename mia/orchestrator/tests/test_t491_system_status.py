"""T-491 (01 ADR-13, P1-2): cached `/api/system/status` - one cheap platform-health answer for the shell strip.

Cache at most every N s with single flight, never block the event loop, fail per source (UNAVAILABLE with a
reason), never fake OK, label every source with its evidence age, never expose a Kite key or token."""
from __future__ import annotations

import asyncio
import json
import os
import threading
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from orchestrator import system_status as ss
from orchestrator.api import create_app
from orchestrator.providers import ProviderManager
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 10, 12, 11, 0, tzinfo=IST)     # Mon 12 Oct 2026 11:00 IST


class Clock:
    def __init__(self):
        self.mono, self.wall = 1000.0, NOW

    def monotonic(self):
        return self.mono

    def now(self):
        return self.wall

    def advance(self, seconds):
        self.mono += seconds
        self.wall += timedelta(seconds=seconds)


def ok_source(name, observed=None, calls=None):
    def fn():
        if calls is not None:
            calls.append(name)
        return {"status": ss.OK, "observed_at": (observed or NOW).isoformat()}
    return ss.Source(name, fn)


def model(sources, clock, ttl=5.0, timeout=1.0):
    return ss.SystemStatus(sources, ttl=ttl, source_timeout=timeout, monotonic=clock.monotonic, now=clock.now)


# ── cache, single flight, serve-time ages ──────────────────────────────────────────────────────────────────────

def test_computed_at_most_once_per_ttl_and_ages_are_relative_to_serve_time():
    clock, calls = Clock(), []
    status = model([ok_source("a", observed=NOW - timedelta(seconds=30), calls=calls)], clock)

    async def run():
        first = await status.get()
        clock.advance(4)
        second = await status.get()
        clock.advance(2)
        third = await status.get()
        return first, second, third
    first, second, third = asyncio.run(run())
    assert calls == ["a", "a"] and status.computations == 2            # 0 s and 6 s; the 4 s read was cached
    assert first["sources"]["a"]["age_seconds"] == 30.0
    assert second["sources"]["a"]["age_seconds"] == 34.0 and second["cache_age_seconds"] == 4.0
    assert third["cache_age_seconds"] == 0.0 and first["overall"] == "OK" and first["schema"] == "mm.system_status.v1"


def test_concurrent_requests_share_one_computation():
    clock = Clock()

    async def run():
        release = asyncio.Event()
        started = []

        async def slow():
            started.append(1)
            await release.wait()
            return {"status": ss.OK, "observed_at": NOW.isoformat()}
        status = model([ss.Source("slow", slow, blocking=False)], clock)
        first = asyncio.ensure_future(status.get())
        second = asyncio.ensure_future(status.get())
        while not started:
            await asyncio.sleep(0)
        release.set()
        return status, await first, await second
    status, a, b = asyncio.run(run())
    assert status.computations == 1 and a["computed_at"] == b["computed_at"]


def test_a_refresh_in_progress_never_queues_a_caller_that_has_an_earlier_answer():
    clock = Clock()

    async def run():
        release, entered = asyncio.Event(), asyncio.Event()
        state = {"n": 0}

        async def source():
            state["n"] += 1
            if state["n"] == 2:
                entered.set()
                await release.wait()
            return {"status": ss.OK, "observed_at": NOW.isoformat()}
        status = model([ss.Source("s", source, blocking=False)], clock)
        await status.get()
        clock.advance(6)                                   # expired: the next call refreshes
        refresh = asyncio.ensure_future(status.get())
        await entered.wait()
        served = await status.get()                        # answered at once from the previous snapshot
        release.set()
        return served, await refresh
    served, refreshed = asyncio.run(run())
    assert served["refreshing"] is True and served["cache_age_seconds"] == 6.0
    assert refreshed["refreshing"] is False and refreshed["cache_age_seconds"] == 0.0


# ── per-source failure, never fake OK ──────────────────────────────────────────────────────────────────────────

def test_a_failing_source_is_unavailable_with_its_reason_and_the_others_still_report():
    clock = Clock()

    def broken():
        raise RuntimeError("database is locked")
    status = model([ok_source("good"), ss.Source("bad", broken), ss.Source("junk", lambda: {"status": "GREAT"})],
                   clock)
    body = asyncio.run(status.get())
    assert body["sources"]["good"]["status"] == "OK"
    assert body["sources"]["bad"] == {"status": "UNAVAILABLE", "observed_at": None,
                                      "reason": "RuntimeError: database is locked", "age_seconds": None}
    assert body["sources"]["junk"]["status"] == "UNAVAILABLE"
    assert body["overall"] == "DEGRADED" and body["unavailable_sources"] == ["bad", "junk"]


def test_a_hung_blocking_source_times_out_without_blocking_the_loop_and_is_not_started_twice():
    clock = Clock()
    release, calls = threading.Event(), []

    def hung():
        calls.append(1)
        release.wait(30)                                   # held until the test releases it (no sleep)
        return {"status": ss.OK, "observed_at": NOW.isoformat()}
    status = model([ss.Source("hung", hung), ok_source("fine")], clock, timeout=0.2)

    async def run():
        first = await status.get()      # the timeout can only fire because the read is off the loop
        clock.advance(6)
        second = await status.get()
        release.set()                   # let the worker thread end before asyncio.run joins the executor
        return first, second
    try:
        first, second = asyncio.run(run())
    finally:
        release.set()
    assert first["sources"]["hung"]["status"] == "UNAVAILABLE"
    assert first["sources"]["hung"]["reason"] == "did not answer within 0.2 s"
    assert first["sources"]["fine"]["status"] == "OK"
    assert "still running" in second["sources"]["hung"]["reason"] and calls == [1]


def test_an_alarm_from_any_source_makes_the_platform_fault_and_is_listed():
    clock = Clock()
    alarm = {"status": ss.FAULT, "observed_at": NOW.isoformat(), "alarms": [{"code": "KITE_EXPIRED", "message": "x"}]}
    body = asyncio.run(model([ok_source("a"), ss.Source("kite", lambda: alarm)], clock).get())
    assert body["overall"] == "FAULT" and body["alarms"] == [{"source": "kite", "code": "KITE_EXPIRED", "message": "x"}]


# ── the individual sources ─────────────────────────────────────────────────────────────────────────────────────

class FakeSupervisor:
    """The two reads workers_source makes of market_observability.supervisor.Supervisor (no loop is degraded here)."""
    def __init__(self, states):
        self._states = states

    def states(self):
        return self._states

    def degraded(self):
        return []


def _w(state, required=True):
    return {"state": state, "required": required, "restarts": 0, "last_error": None, "last_error_at": None,
            "seconds_since_heartbeat": 3.0, "max_silence": 300}


def test_workers_source_faults_on_a_stale_required_loop_only():
    clock = Clock()
    read = ss.workers_source(FakeSupervisor({"a": _w("running"), "b": _w("stale")}), clock.now)
    out = asyncio.run(read())
    assert out["status"] == "FAULT" and out["required_failing"] == ["b"] and out["alarms"][0]["code"] == "WORKER_NOT_READY"
    optional = asyncio.run(ss.workers_source(FakeSupervisor({"a": _w("running"), "o": _w("failed", False)}), clock.now)())
    assert optional["status"] == "WARN" and "alarms" not in optional
    assert asyncio.run(ss.workers_source(FakeSupervisor({}), clock.now)())["status"] == "UNAVAILABLE"


def test_kite_source_reports_state_only_redacts_detail_and_alarms_when_expired():
    clock = Clock()
    leaked = {"state": "unverified", "checked_at": None, "detail": "failed: access_token=SECRET123 api_key=KEY9"}
    out = asyncio.run(ss.kite_source(lambda: leaked, None, clock.now)())
    assert out["status"] == "WARN" and "SECRET123" not in json.dumps(out) and "KEY9" not in json.dumps(out)

    async def witness():
        return {"state": "EXPIRED", "detail": "TokenException"}
    expired = asyncio.run(ss.kite_source(lambda: leaked, witness, clock.now)())
    assert expired["state"] == "expired" and expired["status"] == "FAULT" and expired["judged_by"] == "insight_data"
    assert expired["alarms"][0]["code"] == "KITE_EXPIRED"
    unknown = asyncio.run(ss.kite_source(lambda: {"state": None, "detail": "file unreadable"}, None, clock.now)())
    assert unknown["status"] == "UNAVAILABLE"


def test_data_source_counts_stale_quotes_only_while_the_market_trades():
    clock = Clock()
    rows = [{"source": "ZERODHA", "status": "VALID", "last_success_at": (NOW - timedelta(seconds=200)).isoformat()},
            {"source": "INSIGHT", "status": "UNCONFIGURED", "last_success_at": None},
            {"source": "OTHER", "status": "VALID", "last_success_at": None}]
    decision = {"created_at": (NOW - timedelta(seconds=90)).isoformat()}
    trading = ss.data_source(lambda: rows, lambda: decision, 60, lambda _: True, clock.now)()
    assert trading["status"] == "WARN" and [p["source"] for p in trading["providers"]] == ["ZERODHA", "INSIGHT"]
    assert trading["providers"][0]["stale"] is True and trading["providers"][1]["stale"] is False
    assert trading["latest_decision_age_seconds"] == 90.0
    closed = ss.data_source(lambda: rows, lambda: None, 60, lambda _: False, clock.now)()
    assert closed["status"] == "OK" and "not trading" in closed["reason"]
    assert ss.data_source(lambda: [], lambda: None, 60, lambda _: True, clock.now)()["status"] == "UNAVAILABLE"
    never = [{"source": "ZERODHA", "status": "DISCONNECTED", "last_success_at": None}]
    assert ss.data_source(lambda: never, lambda: None, 60, lambda _: False, clock.now)()["status"] == "UNAVAILABLE"


def _incident(log: Path, at: datetime, **report) -> None:
    with log.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), "actions": [],
                             "disk": {"level": "ok"}, "storage": {"state": "ok"}, "kernel": {"level": "ok"}, **report}) + "\n")


def test_incidents_source_reads_the_docker_watchdog_log_today_ist_and_alarms_on_handover(tmp_path):
    # T-1282: the Docker watchdog writes incidents.jsonl; the WSL .md folder it used to read never exists in Docker
    clock, log = Clock(), tmp_path / "incidents.jsonl"
    _incident(log, NOW - timedelta(days=1), actions=[{"service": "trades", "action": "handover", "reason": "old"}])
    _incident(log, NOW - timedelta(minutes=90), actions=[{"service": "server", "action": "report", "reason": "unhealthy"}])
    _incident(log, NOW - timedelta(minutes=80), actions=[{"service": "server", "action": "report", "reason": "unhealthy"}])
    read = ss.incidents_source(log, clock.now)
    out = read()
    assert out["status"] == "WARN" and out["count_today"] == 1 and out["needs_human_today"] == 0
    assert out["latest"][0]["title"] == "server: report (unhealthy)" and out["latest"][0]["count"] == 2
    _incident(log, NOW - timedelta(minutes=30), actions=[{"service": "decisions", "action": "handover", "reason": "budget"}])
    out = read()
    assert out["status"] == "FAULT" and out["needs_human_today"] == 1 and out["alarms"][0]["code"] == "INCIDENT_NEEDS_HUMAN"
    assert ss.incidents_source(tmp_path / "missing.jsonl", clock.now)()["status"] == "UNAVAILABLE"


def _stamp(at: datetime) -> str:
    return at.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def test_incidents_source_sums_the_watchdog_repeat_count_of_one_ongoing_row(tmp_path):
    # T-1504: since T-1497 an ongoing condition is ONE row the watchdog rewrites with count+1 and last_at; counting
    # rows showed 1 for a condition seen on 45 runs. A row that began yesterday but is still seen today counts today.
    clock, log = Clock(), tmp_path / "incidents.jsonl"
    unhealthy = [{"service": "server", "action": "report", "reason": "unhealthy"}]
    _incident(log, NOW - timedelta(hours=2), actions=unhealthy, count=45, last_at=_stamp(NOW - timedelta(minutes=5)))
    _incident(log, NOW - timedelta(days=1), actions=[{"service": "web", "action": "report", "reason": "down"}],
              count=3, last_at=_stamp(NOW - timedelta(minutes=10)))
    _incident(log, NOW - timedelta(days=1), actions=[{"service": "trades", "action": "report", "reason": "old"}],
              count=9, last_at=_stamp(NOW - timedelta(days=1)))
    out = ss.incidents_source(log, clock.now)()
    by_title = {r["title"]: r for r in out["latest"]}
    assert out["count_today"] == 2 and set(by_title) == {"server: report (unhealthy)", "web: report (down)"}
    assert by_title["server: report (unhealthy)"]["count"] == 45
    assert by_title["server: report (unhealthy)"]["at"] == ss._iso(NOW - timedelta(minutes=5))
    assert by_title["server: report (unhealthy)"]["first_at"] == ss._iso(NOW - timedelta(hours=2))
    assert by_title["web: report (down)"]["count"] == 3
    _incident(log, NOW - timedelta(minutes=2), actions=unhealthy)   # the condition came back after a gap: new row
    assert {r["title"]: r for r in ss.incidents_source(log, clock.now)()["latest"]}[
        "server: report (unhealthy)"]["count"] == 46


def test_watchdog_source_faults_when_the_last_check_is_older_than_three_runs(tmp_path):
    clock = Clock()
    status_file = tmp_path / "status.json"
    assert ss.watchdog_source(status_file, clock.now)()["status"] == "UNAVAILABLE"
    status_file.write_text(json.dumps({"checked_at": (NOW - timedelta(seconds=50)).isoformat(), "platform": "ok",
                                       "required_failing": ""}), encoding="utf-8")
    assert ss.watchdog_source(status_file, clock.now)()["status"] == "OK"
    clock.advance(200)
    stale = ss.watchdog_source(status_file, clock.now)()
    assert stale["status"] == "FAULT" and stale["alarms"][0]["code"] == "WATCHDOG_STALE"


def test_watchdog_source_reads_the_docker_watchdog_report_on_its_own_interval(tmp_path):
    """T-1276: under Docker the card said '/var/lib/marketmind/status.json is missing: the watchdog has never run'
    while the host watchdog (deploy/docker/watchdog.py, every 2 min) was running. Its status.json carries its own
    interval, so a 4-minute-old check is fresh, a 7-minute-old one stale, and the age reaches the board header."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location(
        "mm_watchdog_t1276", Path(__file__).resolve().parents[3] / "deploy" / "docker" / "watchdog.py")
    watchdog = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(watchdog)
    clock = Clock()
    report = {"at": (NOW - timedelta(minutes=4)).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ"), "maintenance": False,
              "actions": [{"service": "trades", "action": "report", "reason": "container exited"}],
              "disk": {"level": "ok"}, "kernel": {"level": "ok"}, "storage": {"state": "ok"}}
    status_file = tmp_path / "status.json"
    status_file.write_text(json.dumps(watchdog.status_body(report, interval_seconds=120)), encoding="utf-8")
    out = ss.watchdog_source(status_file, clock.now)()
    assert out["status"] == "WARN" and out["watchdog"] == "docker" and out["required_failing"] == ["trades"]
    assert out["age_seconds"] == 240.0 and out["stale_after_seconds"] == 360.0 and out["maintenance"] is False
    clock.advance(180)
    assert ss.watchdog_source(status_file, clock.now)()["status"] == "FAULT"


def test_http_errors_source_reports_the_5xx_share_and_no_traffic_is_not_ok():
    clock = Clock()
    summary = {"window": "last hour", "request_metrics": {"ORCHESTRATOR": {"sample_size": 200, "errors": 2},
                                                          "SERVER": {"sample_size": 0, "errors": 0}}}
    out = ss.http_errors_source(lambda: summary, clock.now)()
    assert out["status"] == "WARN" and out["rate_5xx"] == 0.01 and out["errors_5xx"] == 2
    # services are sorted by name (ORCHESTRATOR before SERVER since the rename of the old first-sorting service)
    assert [s["service"] for s in out["services"]] == ["ORCHESTRATOR", "SERVER"]
    assert out["services"][0] == {"service": "ORCHESTRATOR", "requests": 200, "errors_5xx": 2, "unavailable_answers": 0,
                                  "rate_5xx": 0.01}
    assert out["services"][1] == {"service": "SERVER", "requests": 0, "errors_5xx": 0, "unavailable_answers": 0,
                                  "rate_5xx": None}
    empty = ss.http_errors_source(lambda: {"request_metrics": {}}, clock.now)()
    assert empty["status"] == "UNAVAILABLE"


class FakeStore:
    def __init__(self, payload):
        self.payload = payload

    def connect(self):
        payload = self.payload

        class Conn:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, *_):
                class Cur:
                    def fetchone(self):
                        return None if payload is None else {"payload": json.dumps(payload)}
                return Cur()
        return Conn()


def test_services_source_uses_the_latest_probe_report_and_refuses_an_old_one():
    clock = Clock()
    report = {"captured_at": (NOW - timedelta(seconds=20)).isoformat(), "interval_seconds": 60, "services": [
        {"service": "SERVER", "status": "UNAVAILABLE", "error_type": "ConnectError"},
        {"service": "TRACKER", "status": "UP"}]}
    out = ss.services_source(FakeStore(report), clock.now)()
    assert out["status"] == "FAULT" and out["down"] == ["SERVER"] and out["alarms"][0]["code"] == "SERVICE_DOWN"
    clock.advance(400)
    assert ss.services_source(FakeStore(report), clock.now)()["status"] == "UNAVAILABLE"
    assert ss.services_source(FakeStore(None), clock.now)()["status"] == "UNAVAILABLE"


# ── the route on the real Orchestrator app ─────────────────────────────────────────────────────────────────────

def test_route_is_served_by_the_orchestrator_and_never_reports_ok_without_evidence(monkeypatch, tmp_path):
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    monkeypatch.setenv("SESSION_LOG_DIR", str(tmp_path / "no-logs"))
    monkeypatch.setenv("MARKETMIND_STATE_DIR", str(tmp_path / "no-state"))
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_data_url="http://127.0.0.1:9")
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    app = create_app(settings, repo, manager)
    with TestClient(app) as client:
        response = client.get("/api/system/status")
        again = client.get("/api/system/status")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["schema"] == "mm.system_status.v1" and body["read_only"] is True
    assert set(body["sources"]) == {"workers", "services", "kite", "data", "incidents", "watchdog", "http_5xx"}
    for row in body["sources"].values():
        assert row["status"] in ss.STATUSES and "observed_at" in row and "age_seconds" in row
    assert body["sources"]["watchdog"]["status"] == "UNAVAILABLE"
    assert body["sources"]["incidents"]["status"] == "UNAVAILABLE"
    assert body["sources"]["data"]["status"] == "UNAVAILABLE"        # no provider has succeeded: never OK
    assert body["overall"] != "OK"
    assert body["market_session"] and isinstance(body["market_open"], bool)
    assert "test-token" not in response.text and "test-key" not in response.text
    assert again.json()["computed_at"] == body["computed_at"]          # second poll inside the TTL: cached
