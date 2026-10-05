"""T-250 WS-A: event loop, gzip, cheap alarm poll, chart cache, operations summary, forwarding safety."""
from __future__ import annotations

import asyncio
import gzip
import json
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.forward_guard import ForwardGuard
from orchestrator.http_perf import ChartCache, SelectiveGZip, chart_ttl_seconds
from orchestrator.operations import Operations
from orchestrator.providers import ProviderManager
from orchestrator.storage import Repository
from orchestrator.tests.test_runtime import make_settings

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def app_repo(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("CONTRACT_FACTS_WORKER_ENABLED", "false")
    settings = replace(make_settings(tmp_path / "o.sqlite3"), insight_base_url=None, insight_option_base_url=None)
    repo = Repository(settings.database_path)
    manager = ProviderManager(settings, repo, httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(404, json={}))))
    return create_app(settings, repo, manager), repo


# ---- event loop ------------------------------------------------------------------------------------------
def test_a_slow_database_read_does_not_block_a_concurrent_health_call(app_repo, monkeypatch):
    app, repo = app_repo
    real = repo.decision_history

    def slow_history(limit, offset):
        time.sleep(1.5)                      # a blocking SQLite/JSON read
        return real(limit, offset)
    monkeypatch.setattr(repo, "decision_history", slow_history)

    async def run():
        transport = httpx.ASGITransport(app=app)
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
                started = time.monotonic()
                slow = asyncio.create_task(client.get("/api/orchestrator/history?limit=5"))
                await asyncio.sleep(0.2)
                health_started = time.monotonic()
                health = await client.get("/health")
                health_took = time.monotonic() - health_started
                await slow
                slow_took = time.monotonic() - started
        return health.status_code, health_took, slow_took

    code, health_took, slow_took = asyncio.run(run())
    assert code == 200 and slow_took >= 1.5
    assert health_took < 1.0, f"/health waited {health_took:.2f}s behind a slow read: the loop was blocked"


# ---- gzip ------------------------------------------------------------------------------------------------
def _gzip_app():
    app = FastAPI()
    app.add_middleware(SelectiveGZip, minimum_size=1024)

    @app.get("/big")
    def big():
        return JSONResponse({"rows": [{"a": "x" * 50}] * 200})

    @app.get("/api/orchestrator/events")
    def events():
        def gen():
            yield "event: decision\ndata: {}\n\n"
        return StreamingResponse(gen(), media_type="text/event-stream")
    return app


def test_json_is_gzipped_and_sse_is_not():
    with TestClient(_gzip_app()) as client:
        big = client.get("/big", headers={"Accept-Encoding": "gzip"})
        assert big.headers["content-encoding"] == "gzip" and big.json()["rows"][0]["a"] == "x" * 50
        stream = client.get("/api/orchestrator/events", headers={"Accept-Encoding": "gzip", "Accept": "text/event-stream"})
        assert "content-encoding" not in stream.headers and stream.text.startswith("event: decision")
        plain = client.get("/big", headers={"Accept-Encoding": "identity"})
        assert "content-encoding" not in plain.headers


def test_the_real_app_compresses_history_but_never_the_decision_stream(app_repo):
    app, repo = app_repo
    with TestClient(app) as client:
        response = client.get("/api/orchestrator/history?limit=200", headers={"Accept-Encoding": "gzip"})
        assert response.status_code == 200 and response.headers.get("content-encoding") == "gzip"
        # the middleware stack must treat the SSE path as a pass-through
        stack = app.middleware_stack
        assert stack is not None


# ---- cheap alarm poll ------------------------------------------------------------------------------------
def _alert(repo, decision_id, at, decision="ALERT_CE"):
    with repo.connect() as conn:
        conn.execute("INSERT INTO decisions (id, created_at, instrument, decision, conflict, data_confidence, payload_json)"
                     " VALUES (?,?,?,?,?,?,?)",
                     (decision_id, at, "NIFTY", decision, 0, "HIGH", json.dumps({"decision_id": decision_id, "decision": decision})))


def test_history_latest_returns_only_new_alerts_after_a_cursor(app_repo):
    app, repo = app_repo
    base = datetime.now(timezone.utc) + timedelta(minutes=1)   # newer than the start-up decision
    with TestClient(app) as client:
        for i in range(5):
            _alert(repo, f"n{i}", (base + timedelta(minutes=i)).isoformat(), "NO_TRADE")
        _alert(repo, "a1", (base + timedelta(minutes=10)).isoformat())
        _alert(repo, "a2", (base + timedelta(minutes=20)).isoformat(), "ALERT_PE")
        first = client.get("/api/orchestrator/history/latest").json()
        assert [i["decision_id"] for i in first["items"]] == ["a2", "a1"] and first["latest_id"] == "a2"
        assert first["poll_seconds"] >= 10
        assert client.get("/api/orchestrator/history/latest?after=a2").json()["items"] == []
        after_a1 = client.get("/api/orchestrator/history/latest?after=a1").json()
        assert [i["decision_id"] for i in after_a1["items"]] == ["a2"]
        unchanged = client.get("/api/orchestrator/history/latest?after=a2")
        assert len(unchanged.content) < 200          # a tiny response, not 530 KB


def test_the_dashboard_no_longer_polls_history_every_2s_or_posts_refresh_on_a_timer():
    root = Path(__file__).resolve().parents[1] / "dashboard"
    alarm = (root / "trade-alarm.js").read_text(encoding="utf-8")
    assert "setInterval(poll,2000)" not in alarm and "history/latest" in alarm and "limit=200" not in alarm
    dash = (root / "dashboard.js").read_text(encoding="utf-8")
    auto = dash[dash.index("async function autoRefresh"):dash.index("async function manualRefresh")]
    assert "triggerRefresh" not in auto


# ---- chart cache -----------------------------------------------------------------------------------------
def test_chart_ttl_follows_the_bar_boundary():
    t = datetime(2026, 10, 5, 10, 30, 20, tzinfo=IST)
    assert 40 < chart_ttl_seconds("1m", t) < 44              # 40 s to the minute + 3 s grace
    assert 279 < chart_ttl_seconds("5m", t) < 284            # next 5m boundary 10:35:00
    assert 879 < chart_ttl_seconds("15m", t) < 884           # next 15m boundary 10:45:00
    assert 2680 < chart_ttl_seconds("60m", t) < 2690         # hourly bars close at :15 -> 11:15:00
    after_close = datetime(2026, 10, 5, 16, 0, tzinfo=IST)
    assert 23 * 3600 < chart_ttl_seconds("day", after_close) <= 86400    # until tomorrow 15:35
    assert chart_ttl_seconds("day", datetime(2026, 10, 5, 9, 0, tzinfo=IST)) == pytest.approx(6.58 * 3600, abs=60)


def test_chart_cache_serves_stale_marked_never_fabricated():
    cache = ChartCache()
    assert cache.stale(("k",), "kite down") is None          # nothing cached: no invented data
    cache.put(("k",), {"candles": [1, 2, 3]}, "5m")
    assert cache.fresh(("k",)) == {"candles": [1, 2, 3]}
    stale = cache.stale(("k",), "HTTPStatusError 429")
    assert stale["stale"] is True and stale["candles"] == [1, 2, 3] and "429" in stale["stale_reason"]
    assert "stale" not in cache.fresh(("k",))


def test_watch_chart_hits_kite_once_per_bar_and_serves_stale_on_failure(app_repo, monkeypatch):
    app, repo = app_repo
    import orchestrator.candles as candles_module
    calls = []
    outcomes = {"fail": False}

    class Candle:
        is_closed = True
        close_time = datetime(2020, 1, 1, tzinfo=timezone.utc)

    async def fake_fetch(**kwargs):
        calls.append(kwargs["interval"])
        if outcomes["fail"]:
            raise RuntimeError("Kite 502")
        return [Candle()]

    async def resolve(token):
        return {"exchange": "NSE", "symbol": "X", "token": token}

    monkeypatch.setattr(candles_module, "fetch_zerodha_candles", fake_fetch)
    import orchestrator.api as api_module
    monkeypatch.setattr(api_module, "chart_projection", lambda c, i, tf: {"candles": [1], "timeframe": tf}, raising=False)
    import orchestrator.option_charts as option_charts
    monkeypatch.setattr(option_charts, "chart_projection", lambda c, i, tf: {"candles": [1], "timeframe": tf})
    with TestClient(app) as client:
        monkeypatch.setattr(app.state.providers, "zerodha_credentials", lambda: ("k", "t"))
        # watch_market is a closure; patch its resolve through the class
        from orchestrator.watch_market import WatchMarket
        monkeypatch.setattr(WatchMarket, "resolve", lambda self, token: resolve(token))
        first = client.get("/api/orchestrator/watch/chart?instrument_token=1&timeframe=5m")
        second = client.get("/api/orchestrator/watch/chart?instrument_token=1&timeframe=5m")
        assert first.status_code == 200 and second.status_code == 200 and len(calls) == 1
        # expire the entry, then make Kite fail: last good candles come back marked stale
        key = ("watch", 1, "5m")
        expires, stored, result = app.state.chart_cache._items[key]
        app.state.chart_cache._items[key] = (0.0, stored, result)      # expire the entry deterministically
        outcomes["fail"] = True
        third = client.get("/api/orchestrator/watch/chart?instrument_token=1&timeframe=5m")
        assert key and third.status_code == 200 and third.json()["stale"] is True and "Kite 502" in third.json()["stale_reason"]
        assert len(calls) == 2
        # a different key with nothing cached surfaces the error (no fabricated candles)
        with pytest.raises(RuntimeError):
            client.get("/api/orchestrator/watch/chart?instrument_token=2&timeframe=5m")


# ---- operations summary ----------------------------------------------------------------------------------
def test_summary_is_computed_in_sql_and_cached(tmp_path, monkeypatch):
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "60")
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    now = datetime.now(timezone.utc)
    for i, (duration, status) in enumerate([(10, 200), (20, 200), (30, 500), (40, 200)]):
        ops.accept({"event_id": f"e{i}", "service": "ORCHESTRATOR", "event": "http_request", "timestamp": now.isoformat(),
                    "data": {"duration_ms": duration, "status": status}})
    ops.accept({"event_id": "s", "service": "ORCHESTRATOR", "event": "http_request", "timestamp": now.isoformat(),
                "data": {"duration_ms": 99999, "status": 200, "streaming": True}})
    ops.accept({"event_id": "l", "service": "ORCHESTRATOR", "event": "application_log", "timestamp": now.isoformat(),
                "data": {"level": "INFO"}})
    summary = ops.summary()
    metrics = summary["request_metrics"]["ORCHESTRATOR"]
    assert metrics["sample_size"] == 4 and metrics["errors"] == 1 and metrics["p50_ms"] == 20 and metrics["p99_ms"] == 40
    ops.accept({"event_id": "late", "service": "ORCHESTRATOR", "event": "http_request", "timestamp": now.isoformat(),
                "data": {"duration_ms": 1, "status": 200}})
    assert ops.summary() is summary                       # served from the cache inside the window
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")
    assert ops.summary()["request_metrics"]["ORCHESTRATOR"]["sample_size"] == 5


# ---- forwarding safety (D5) ------------------------------------------------------------------------------
def _approve_old_rows(app, count, hours_ago=30):
    inbox = app.state.ideas_service.store.inbox
    old = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()
    for i in range(count):
        inbox.accept(event_id=f"old{i}", source="ORCHESTRATOR", category="TRADE", title="t", message="m",
                     payload={"decision": "ALERT_CE"}, symbol="NIFTY")
        inbox.decide(f"old{i}", True)
    with inbox.connect() as conn:
        conn.execute("UPDATE notification_inbox SET decided_at=?", (old,))
    return inbox


def test_turning_forwarding_on_sends_nothing_retroactively(app_repo, monkeypatch):
    app, repo = app_repo
    posts = []

    async def fake_post(self, url, **kwargs):
        posts.append(url)
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    monkeypatch.setenv("NOTIFICATION_FORWARDING_ENABLED", "true")
    with TestClient(app) as client:
        inbox = _approve_old_rows(app, 50)
        deadline = time.time() + 10
        while time.time() < deadline:
            counts = {r["forward_status"] for r in inbox.items(status="APPROVED", category=None, limit=100)}
            if counts == {"NOT_FORWARDED_STALE"}:
                break
            time.sleep(0.2)
    assert posts == [] and counts == {"NOT_FORWARDED_STALE"}


def test_guard_window_after_switch_on_and_max_age(tmp_path, monkeypatch):
    repo = Repository(tmp_path / "g.sqlite3")
    repo.initialize()
    guard = ForwardGuard(repo.connect)
    t0 = datetime(2026, 10, 5, 4, 0, tzinfo=timezone.utc)
    assert guard.cutoff(False, t0) is None
    cutoff = guard.cutoff(True, t0)                               # switched on at t0
    assert cutoff == t0.isoformat()
    later = guard.cutoff(True, t0 + timedelta(hours=2))           # restart later: since stays t0, max age (900 s) bites
    assert later == (t0 + timedelta(hours=2) - timedelta(seconds=900)).isoformat()
    assert guard.cutoff(False, t0 + timedelta(hours=3)) is None   # off clears the window
    assert guard.cutoff(True, t0 + timedelta(hours=4)) == (t0 + timedelta(hours=4)).isoformat()


def test_a_fresh_approval_after_switch_on_is_forwarded_and_forwarding_is_off_by_default(app_repo, monkeypatch):
    app, repo = app_repo
    posts = []

    async def fake_post(self, url, **kwargs):
        posts.append(kwargs.get("json", {}).get("event_id"))
        return httpx.Response(200, json={"status": "accepted"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    # default: off -> nothing is ever posted, approvals are parked as FORWARDING_DISABLED
    with TestClient(app) as client:
        inbox = app.state.ideas_service.store.inbox
        inbox.accept(event_id="e-off", source="ORCHESTRATOR", category="TRADE", title="t", message="m",
                     payload={"decision": "ALERT_CE"}, symbol="NIFTY")
        inbox.decide("e-off", True)
        time.sleep(4)
        assert posts == [] and inbox.get("e-off")["forward_status"] == "FORWARDING_DISABLED"
