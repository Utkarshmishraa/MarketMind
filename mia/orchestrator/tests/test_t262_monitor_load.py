"""T-262: GET /api/orchestrator/monitor under load (8 Oct live: 2.6-3.6 s per call, 5 concurrent calls serialised to
4.2-6.5 s, /health above 1 s while they ran).

Root cause: build_monitor and the queue annotation ran their SQLite reads / writes, YAML config reads, gate evaluation,
version hash and the 250 KB JSON encoding synchronously on the event loop, once per caller. These tests pin the fix:
concurrent callers share one computation, the loop stays free while it runs, writes end the reuse window, and the
body for the same state is unchanged. Every position is SIMULATED; no Kite, no orders."""
from __future__ import annotations

import asyncio
import json
import threading
import time as _time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import monitor, risk_gate
from orchestrator.ideas.router import shared as router_shared
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import Tracker, approve, at, make_idea, position
from orchestrator.tests.test_runtime import make_settings

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

MONITOR = "/api/orchestrator/monitor"
# T-826: the HTTP body adds the shared quote-feed state (from Insight /health) to the build_monitor result
QUOTE_FEED = {"state": "OK", "token_state": "VALID", "detail": "SIMULATED quote feed", "login": None}


@pytest.fixture
def client(tmp_path, monkeypatch):
    from orchestrator.ideas import liquidity
    from orchestrator.tests.test_monitor_links import simulated_eligible_evidence
    simulated_eligible_evidence(monkeypatch)

    async def quote_feed(client_factory=None):
        return QUOTE_FEED
    monkeypatch.setattr(liquidity, "quote_feed_state", quote_feed)   # no Insight call from the tests
    monkeypatch.setattr(monitor, "clock", lambda: at("10:05"))
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    with TestClient(create_app(settings)) as c:
        yield c, store, tracker


def count_builds(monkeypatch, delay: float = 0.0) -> list[int]:
    """Wrap build_monitor: count every computation; an async delay makes concurrent callers overlap."""
    calls: list[int] = []
    real = monitor.build_monitor

    async def counted(*args, **kwargs):
        calls.append(1)
        if delay:
            await asyncio.sleep(delay)
        return await real(*args, **kwargs)
    monkeypatch.setattr(monitor, "build_monitor", counted)
    return calls


def concurrently(c: TestClient, paths: list[str]) -> list:
    with ThreadPoolExecutor(len(paths)) as pool:
        return list(pool.map(c.get, paths))


def test_concurrent_monitor_calls_compute_once(client, monkeypatch):
    c, store, tracker = client
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    calls = count_builds(monkeypatch, delay=0.5)
    responses = concurrently(c, [MONITOR] * 6)
    assert [r.status_code for r in responses] == [200] * 6
    assert len(calls) == 1                                    # old behaviour: one full computation per caller (6)
    assert len({r.content for r in responses}) == 1           # every caller got the same body


def test_finished_body_is_reused_briefly_then_recomputed(client, monkeypatch):
    c, store, tracker = client
    calls = count_builds(monkeypatch)
    first = c.get(MONITOR)
    second = c.get(MONITOR)
    assert first.status_code == second.status_code == 200 and first.content == second.content
    assert len(calls) == 1
    monkeypatch.setattr(router_shared, "MONITOR_REUSE_SECONDS", 0.0)
    assert c.get(MONITOR).status_code == 200 and len(calls) == 1   # T-1380: unchanged and idle: still the snapshot
    from orchestrator.tests.test_t1380_monitor_snapshot import every_read_rebuilds
    every_read_rebuilds(monkeypatch)                                 # every window over: the next read computes again
    assert c.get(MONITOR).status_code == 200 and len(calls) == 2


def test_segments_are_separate_flights(client, monkeypatch):
    c, store, tracker = client
    calls = count_builds(monkeypatch)
    assert c.get(MONITOR).status_code == 200
    assert c.get(MONITOR, params={"segment": "fno"}).status_code == 200
    assert c.get(MONITOR, params={"segment": "STOCK"}).status_code == 200
    assert len(calls) == 3


def test_a_write_ends_the_reuse_window(client, monkeypatch):
    """A /monitor read after an approve / link change through the API never shows the state from before it."""
    c, store, tracker = client
    link = approve(store, make_idea("a", "X26OCT100CE", 1), "10:05")
    calls = count_builds(monkeypatch)
    before = c.get(MONITOR).json()
    assert [w["link_id"] for w in before["waiting"]] == [link["link_id"]]
    skipped = c.post(f"/api/orchestrator/links/{link['link_id']}/skip", json={"note": "SIMULATED: not taking it"})
    assert skipped.status_code == 200, skipped.text
    after = c.get(MONITOR).json()
    assert after["waiting"] == [] and len(calls) == 2
    # a rejected write (404) also ends the window: it went through the router
    assert c.post("/api/orchestrator/links/nope/skip", json={}).status_code == 404
    assert c.get(MONITOR).status_code == 200 and len(calls) == 3


def test_a_failed_computation_is_not_reused(client, monkeypatch):
    c, store, tracker = client
    real = monitor.load_monitoring
    state = {"fail": True}

    def flaky(params=None):
        if state["fail"]:
            raise monitor.MonitoringConfigError("SIMULATED broken config")
        return real(params)
    monkeypatch.setattr(monitor, "load_monitoring", flaky)
    failed = c.get(MONITOR)
    assert failed.status_code == 503 and "SIMULATED broken config" in failed.json()["detail"]
    state["fail"] = False
    assert c.get(MONITOR).status_code == 200   # the error is not served from the reuse window


@pytest.mark.parametrize("stage", ["config", "gate", "hash"])
def test_health_answers_while_monitor_is_computing(client, monkeypatch, stage):
    """Each synchronous stage of the read (config read, queue gate evaluation, version hash) is made to take 1.5 s; the
    old code held the event loop for it, so /health waited behind /monitor. Now /health answers at once."""
    c, store, tracker = client
    store.save_ideas([make_idea("a", "X26OCT100CE", 1)])   # one pending entry card: the gate runs on it
    tracker.items = [position("p1", "X26OCT100CE", "10:02")]
    slow = 1.5
    entered = threading.Event()
    if stage == "config":
        real_cfg = monitor.load_monitoring

        def slow_cfg(params=None):
            entered.set()
            _time.sleep(slow)
            return real_cfg(params)
        monkeypatch.setattr(monitor, "load_monitoring", slow_cfg)
    elif stage == "gate":
        real_eval = risk_gate.evaluate

        def slow_eval(*args, **kwargs):
            entered.set()
            _time.sleep(slow)
            return real_eval(*args, **kwargs)
        monkeypatch.setattr(risk_gate, "evaluate", slow_eval)
    else:
        real_hash = monitor.version_of

        def slow_hash(body):
            entered.set()
            _time.sleep(slow)
            return real_hash(body)
        monkeypatch.setattr(monitor, "version_of", slow_hash)
    c.get("/health")   # warm: first-call imports are not what this measures
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(c.get, MONITOR)
        assert entered.wait(10), "the monitor read never reached the slow stage"
        started = _time.monotonic()
        health = c.get("/health")
        took = _time.monotonic() - started
        probe = c.get("/api/orchestrator/test-mode")
        assert not pending.done(), "the slow stage should still be running"
        result = pending.result()
    assert result.status_code == 200, result.text
    assert health.status_code == 200 and probe.status_code == 200
    assert took < 1.0, f"/health took {took:.2f} s while /monitor was computing"


def test_body_is_unchanged_for_the_same_state(client):
    """Same state, same clock: the HTTP body equals the build_monitor result rendered the way FastAPI renders a returned
    dict, and repeated reads (shared, reused or recomputed) are identical. No pending idea card here, so the queue
    annotation (risk gate) has nothing to add and the direct build needs no gate."""
    c, store, tracker = client
    store.inbox.accept(event_id="p-alert", source="TRACKER", category="PERSONAL_TRADE", title="STOP_NEAR · X",
                       message="SIMULATED", payload={"event_type": "STOP_NEAR", "position_id": "p1"},
                       event_at=at("10:01").isoformat(), status="ALERT_ONLY")
    approve(store, make_idea("a", "X26OCT100CE", 1), "10:03")
    approve(store, make_idea("b", "Y26OCT100CE", 2, "09:40"), "09:45")
    tracker.items = [position("p1", "Y26OCT100CE", "10:02"), position("p2", "Z26OCT100CE", "09:30"),
                     position("p3", "W26OCT100CE", "09:20", status="CLOSED"),
                     position("p4", "V26OCT100CE", None, first_seen="09:15")]

    async def no_gate(items):
        return None
    # T-442: auto-link is the server-side worker pass (a GET never writes); run it once, then read
    asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), no_gate, bookkeeping=True))
    first = c.get(MONITOR)
    assert first.status_code == 200 and first.headers["content-type"] == "application/json"
    from orchestrator.ideas import liquidity   # T-976: the read values open option legs through the same quote path
    direct = asyncio.run(monitor.build_monitor(store, "http://tracker.test", (None, None), no_gate,
                                               quotes=liquidity.prefetch_contract_quotes))
    assert direct["queue"]["items"] == [] and direct["queue"]["blocked"] == []   # nothing for the gate to annotate
    direct = {**direct, "quote_feed": QUOTE_FEED}
    body = first.json()
    snapshot = body.pop("snapshot")   # T-1380: when this snapshot was built, its age and version (appended last)
    assert snapshot["version"] == direct["version"] and snapshot["built_at"]
    assert body == jsonable_encoder(direct)
    assert first.content == json.dumps(jsonable_encoder(direct), ensure_ascii=False, allow_nan=False,
                                       separators=(",", ":")).encode("utf-8")[:-1] +         b',"snapshot":' + json.dumps(snapshot, separators=(",", ":")).encode() + b"}"
    assert body["counts"]["active"] == 3 and body["waiting"][0]["idea_id"] == "a"
    assert body["active"][0]["link"]["idea_id"] == "b"         # auto-linked by the worker pass (T-442: not the read)
    again = c.get(MONITOR)
    assert again.content == first.content
