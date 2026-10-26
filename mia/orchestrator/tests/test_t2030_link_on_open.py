"""T-2030: a new position links to its idea when the Tracker reports it (alert timeliness review 26 Oct 2026, C5).

Live 26 Oct: ENTRY_DETECTED came a median 16.6 s (max 29.3 s) after the fill, while the same fill's PERSONAL_OPENED
reached the decisions service in 3-6 s. Root cause: the link (monitor.auto_link / auto_link_alerted) was made only by
the early-exit worker pass, every early_exit.yaml worker_interval_seconds (30 s); the open event that already arrives
(POST /api/orchestrator/inbox/personal-events) did nothing for the link.

Fix: on PERSONAL_OPENED / POSITION_ADDED the decisions service runs the SAME link step (monitor.link_positions, shared
with the worker pass) on one fresh Tracker read; the 30 s worker pass stays the safety net. Every idea and position
here is SIMULATED; fixed clock, no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from dataclasses import replace

from fastapi.testclient import TestClient

from orchestrator.alerts import service as alert_service
from orchestrator.api import create_app
from orchestrator.ideas import monitor
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_monitor_links import (DAY, Tracker, approve, at, build, make_idea, position,
                                                   simulated_eligible_evidence)
from orchestrator.tests.test_runtime import make_settings

SYMBOL = "X26OCT100CE"


def _env(tmp_path, monkeypatch):
    simulated_eligible_evidence(monkeypatch)
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    tracker = Tracker()
    monkeypatch.setattr(monitor, "tracker_positions", tracker)
    return store, tracker


def _entry_alerts(store) -> list[dict]:
    with store.connect() as conn:
        return [a for a in alert_service.read(conn, open_only=False, day=DAY.isoformat(), now=at("13:40"))
                if a["kind"] == "ENTRY_DETECTED"]


def test_t2030_a_new_position_on_the_ideas_exact_contract_links_on_the_first_read(tmp_path, monkeypatch):
    store, tracker = _env(tmp_path, monkeypatch)
    monkeypatch.setattr(alert_service, "_now", lambda: at("13:35"))   # the alert service's fixed clock
    waiting = approve(store, make_idea("a", SYMBOL, 1, "13:30"), "13:31")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    out = asyncio.run(monitor.link_on_open(store, "http://tracker.test", now=at("13:35")))
    link = store.link(waiting["link_id"])
    # old code: still WAITING_ENTRY until the next early-exit worker pass (up to 30 s later)
    assert link["state"] == "ENTERED" and link["position_id"] == "p1" and link["link_basis"] == "AUTO_SYMBOL"
    assert out == {"ambiguous": {}, "alerted": {}}
    assert len(_entry_alerts(store)) == 1
    build(store, "13:36")                                   # the worker pass (safety net) adds nothing
    assert [(ln["state"], ln["position_id"]) for ln in store.links()] == [("ENTERED", "p1")]
    assert len(_entry_alerts(store)) == 1


def test_t2030_an_alerted_unapproved_idea_links_on_the_open_event_too(tmp_path, monkeypatch):
    from orchestrator.tests.test_t1338_alert_links import alert
    store, tracker = _env(tmp_path, monkeypatch)
    alert(store, "750ba83d", SYMBOL, 1, "13:30")
    tracker.items = [position("p1", SYMBOL, "13:35")]
    asyncio.run(monitor.link_on_open(store, "http://tracker.test", now=at("13:35")))
    links = store.links()
    assert [(ln["link_basis"], ln["state"], ln["position_id"]) for ln in links] == [("AUTO_ALERT", "ENTERED", "p1")]


def test_t2030_an_unreachable_tracker_links_nothing_and_the_worker_pass_still_links(tmp_path, monkeypatch):
    store, tracker = _env(tmp_path, monkeypatch)
    waiting = approve(store, make_idea("a", SYMBOL, 1, "13:30"), "13:31")
    tracker.items = None
    out = asyncio.run(monitor.link_on_open(store, "http://tracker.test", now=at("13:35")))
    assert out["skipped"].startswith("Trade Tracker unreachable")
    assert store.link(waiting["link_id"])["state"] == "WAITING_ENTRY"
    tracker.items = [position("p1", SYMBOL, "13:35")]
    build(store, "13:36")
    assert store.link(waiting["link_id"])["state"] == "ENTERED"


def test_t2030_the_open_event_starts_the_link_step_and_other_events_do_not(tmp_path, monkeypatch):
    settings = replace(make_settings(tmp_path / "o.sqlite3", insight=False), trade_tracker_url="http://tracker.test")
    calls = []

    def link_on_open(store, url, now=None):                 # records the call made by the handler itself
        calls.append((getattr(store, "mode", None), url))

        async def done():
            return {}
        return done()
    monkeypatch.setattr(monitor, "link_on_open", link_on_open)
    base = {"category": "PERSONAL_TRADE", "source": "PERSONAL", "tradingsymbol": SYMBOL, "underlying": "X",
            "message": "SIMULATED", "event_timestamp": at("13:35").isoformat(), "position_id": "p1"}
    with TestClient(create_app(settings)) as client:
        for event_id, kind in (("e1", "STOP_NEAR"), ("e2", "PERSONAL_OPENED"), ("e3", "TRAIL_MOVED"),
                               ("e4", "POSITION_ADDED")):
            answer = client.post("/api/orchestrator/inbox/personal-events",
                                 json={**base, "event_id": event_id, "event_type": kind}).json()
            assert answer["status"] == "accepted"
    assert calls == [("LIVE", "http://tracker.test"), ("LIVE", "http://tracker.test")]
