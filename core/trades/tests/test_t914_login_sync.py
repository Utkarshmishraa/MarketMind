"""T-914 (owner 17 Oct 2026): after a Kite login the Tracker reads positions on its next worker pass, not on the
off-hours timer (the Trades page said "Kite has not completed a successful positions read" from 11:02 to 11:08)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from trades import personal_trades as pt
from trades import personal_config, personal_sync, personal_trades, personal_views
from trades.personal_routes import personal_router
from trades.storage import TradeRepository


def _tracker(min_seconds: float = 10) -> pt.PersonalTracker:
    cfg = pt.PersonalConfig()
    cfg.sync_min_seconds = min_seconds
    return pt.PersonalTracker(repo=None, cfg=cfg)


def _one_pass(monkeypatch, tracker: pt.PersonalTracker) -> list:
    """Run one worker pass outside the session, right after a DEGRADED read (the 10:52 failure)."""
    reads: list = []

    async def fake_sync(now=None, price_alerts=None):
        reads.append(price_alerts)
        return {}

    async def no_delivery():
        return 0

    async def stop(_seconds):
        raise asyncio.CancelledError

    tracker.state.update(last_sync_at=datetime.now(timezone.utc).isoformat(), last_sync_status="DEGRADED")
    # the tracker is split over modules (owner 9 Nov 2026): every module that calls it reads the patched one
    for mod in (personal_config, personal_trades, personal_sync, personal_views):
        if hasattr(mod, "market_open"):
            monkeypatch.setattr(mod, "market_open", lambda now, cfg: (False, "MARKET_CLOSED_TODAY"))
    monkeypatch.setattr(tracker, "sync_once", fake_sync)
    monkeypatch.setattr(tracker, "deliver_pending", no_delivery)
    monkeypatch.setattr(pt.asyncio, "sleep", stop)
    try:
        asyncio.run(tracker.worker())
    except asyncio.CancelledError:
        pass
    return reads


def _client(tracker) -> TestClient:
    from shared.observability.web_guard import install_cross_site_guard
    app = FastAPI()
    app.include_router(personal_router(tracker))
    install_cross_site_guard(app)
    return TestClient(app)


def test_t914_without_a_request_the_off_hours_worker_waits_for_its_timer(monkeypatch):
    assert _one_pass(monkeypatch, _tracker()) == []


def test_t914_sync_request_endpoint_makes_the_next_worker_pass_read(monkeypatch):
    tracker = _tracker()
    response = _client(tracker).post("/api/trades/personal/sync-request")
    assert response.status_code == 202 and response.json() == {"status": "QUEUED"}
    assert _one_pass(monkeypatch, tracker) == [False]   # one read, no price alerts outside the session
    assert tracker._sync_requested is False             # consumed: the pass after it waits for the timer again


def test_t914_repeated_logins_are_debounced_to_one_read(monkeypatch):
    tracker = _tracker(min_seconds=10)
    client = _client(tracker)
    assert client.post("/api/trades/personal/sync-request").json()["status"] == "QUEUED"
    second = client.post("/api/trades/personal/sync-request").json()
    assert second["status"] == "DEBOUNCED" and 0 < second["retry_after_seconds"] <= 10
    assert _one_pass(monkeypatch, tracker) == [False]


def test_t914_sync_request_refuses_a_cross_site_browser_post():
    tracker = _tracker()
    response = _client(tracker).post("/api/trades/personal/sync-request", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403 and tracker._sync_requested is False


def test_t914_tracker_app_registers_the_sync_request_route(tmp_path):
    from trades.api import create_app
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    from fastapi.routing import iter_route_contexts   # T-823: FastAPI >= 0.137 keeps included routers as a tree
    assert "/api/trades/personal/sync-request" in {r.path for r in iter_route_contexts(create_app(repo).routes)}
