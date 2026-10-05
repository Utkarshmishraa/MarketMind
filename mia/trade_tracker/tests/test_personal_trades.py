"""Personal trades: the user's own positions tracked against MIA rule levels (mocked Athena / Orchestrator)."""
from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from trade_tracker.personal_trades import IST, PREFIX, PersonalConfig, PersonalTracker, market_open, personal_router
from trade_tracker.storage import TradeRepository

NOW = datetime(2026, 10, 5, 10, 0, tzinfo=IST)


class Upstream:
    """Athena + Orchestrator stand-in. Records every request; only GET to Athena, POST to Orchestrator."""

    def __init__(self):
        self.ltp, self.open, self.athena_status = 52.0, True, 200
        self.limit = 7000  # per-trade limit above the 6,300 rule risk, so only the limit test sees LIMIT_* events
        self.calls: list[tuple[str, str, dict | None]] = []
        self.inbox: list[dict] = []

    def position(self, quantity=700):
        return {"tradingsymbol": "APLAPOLLO26OCT2140PE", "exchange": "NFO", "instrument_token": 1, "product": "NRML",
                "quantity": quantity, "overnight_quantity": 0, "average_price": 51.0, "last_price": self.ltp,
                "pnl": (self.ltp - 51.0) * quantity, "kind": "OPTION", "underlying": "APLAPOLLO",
                "expiry": "2026-10-27", "strike": 2140.0, "option_type": "PE", "lot_size": 350, "lots": 2,
                "buy_price": 51.0, "sell_price": None if quantity else 60.0, "realised": None if quantity else 6300}

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else None
        self.calls.append((request.method, request.url.path, body))
        if request.url.path == "/broker/kite/positions":
            assert request.method == "GET"
            if self.athena_status != 200:
                return httpx.Response(self.athena_status, json={"detail": "Kite session not valid on this machine today (T-207)"})
            open_rows = [self.position()] if self.open else []
            return httpx.Response(200, json={"status": "AVAILABLE", "open": open_rows,
                                             "net": open_rows or [self.position(0)], "day": []})
        if request.url.path == "/api/orchestrator/levels":
            trail = (body or {}).get("trail_state")
            moved = bool(trail and trail.get("peak", 0) >= 55.5)
            stop = 54.25 if moved else 42.0
            return httpx.Response(200, json={
                "status": "AVAILABLE", "label": "MIA rule levels — decision support, not advice", "stop": 42.0,
                "targets": [60.0, 65.0, 72.0], "underlying_invalidation": 2178.0, "method": "staged.staged_levels",
                "config_version": "abc", "entry_price": 51.0,
                "trailing": {"mode": "apply", "step_r": 0.5, "lock_r": 0.75, "moved": moved, "trailing_stop": stop,
                             "state": {"peak": (trail or {}).get("peak"), "stop": stop, "trail_level": 61.0 if moved else None,
                                       "notices": 1 if moved else 0, "targets_hit": 0}},
                "risk": {"rupees_to_stop": 6300.0, "per_trade_limit": self.limit, "within_limit": 6300.0 <= self.limit,
                         "reward_risk_t1": 1.0}})
        if request.url.path == "/api/orchestrator/inbox/personal-events":
            self.inbox.append(body)
            return httpx.Response(200, json={"status": "accepted", "event_id": body["event_id"]})
        return httpx.Response(404)

    def count(self, path):
        return sum(1 for _, p, _ in self.calls if p == path)


@pytest.fixture
def setup(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    upstream = Upstream()
    cfg = PersonalConfig()
    cfg.inbox_path, cfg.stop_near_pct_of_risk, cfg.sync_min_seconds = "/api/orchestrator/inbox/personal-events", 25, 0
    tracker = PersonalTracker(repo, cfg, transport=httpx.MockTransport(upstream.handler))
    return tracker, upstream, repo


def run(coro):
    return asyncio.run(coro)


def types(tracker):
    return [e["type"] for item in tracker.positions(NOW)["items"] for e in item["events"]]


def test_open_levels_once_events_deduped_and_delivered(setup):
    tracker, upstream, repo = setup
    run(tracker.sync_once(NOW))
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    view = tracker.positions(NOW)["items"][0]
    assert view["source"] == "PERSONAL" and view["status"] == "OPEN" and view["lots"] == 2
    assert view["levels"]["stop"] == 42.0 and view["levels"]["targets"] == [60.0, 65.0, 72.0]
    assert view["levels"]["label"] == "MIA rule levels — decision support, not advice"
    assert view["risk"]["rupees_to_stop"] == 6300.0 and view["risk"]["within_limit"] is True
    assert upstream.count("/api/orchestrator/levels") == 1  # asked once per new position
    assert types(tracker) == ["PERSONAL_OPENED"]
    assert [e["event_type"] for e in upstream.inbox] == ["PERSONAL_OPENED"]
    event = upstream.inbox[0]
    assert event["category"] == "PERSONAL_TRADE" and event["source"] == "PERSONAL" and event["mode"] != "SHADOW"
    assert event["message"].startswith(PREFIX)
    assert {m for m, p, _ in upstream.calls if p == "/broker/kite/positions"} == {"GET"}
    # Personal trades never enter MIA's own risk-day state.
    day = repo.risk_day(NOW.date().isoformat())
    assert day["trades_taken"] == 0 and day["daily_loss_rupees"] == 0


def test_stop_near_then_stop_hit_once_each(setup):
    tracker, upstream, _ = setup
    run(tracker.sync_once(NOW))
    upstream.ltp = 44.0  # 2 points above the stop = 22% of the 9-point risk (threshold 25%)
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    run(tracker.sync_once(NOW + timedelta(minutes=2)))
    upstream.ltp = 41.5
    run(tracker.sync_once(NOW + timedelta(minutes=3)))
    run(tracker.sync_once(NOW + timedelta(minutes=4)))
    assert types(tracker) == ["PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT"]
    assert [e["event_type"] for e in upstream.inbox] == ["PERSONAL_OPENED", "STOP_NEAR", "STOP_HIT"]


def test_target_and_trailing_then_close_with_net_pnl(setup):
    tracker, upstream, _ = setup
    run(tracker.sync_once(NOW))
    upstream.ltp = 61.0
    run(tracker.sync_once(NOW + timedelta(minutes=5)))
    run(tracker.sync_once(NOW + timedelta(minutes=6)))
    assert types(tracker) == ["PERSONAL_OPENED", "TARGET_1_HIT", "TRAIL_MOVED"]
    view = tracker.positions(NOW)["items"][0]
    assert view["levels"]["current_stop"] == 54.25 and view["levels"]["trailing_stop"] == 54.25
    trail_calls = [b for _, p, b in upstream.calls if p == "/api/orchestrator/levels" and b.get("trail_state")]
    assert len(trail_calls) == 1 and trail_calls[0]["trail_state"]["peak"] == 61.0

    upstream.open = False  # gone from net positions; Kite day row carries the average exit
    run(tracker.sync_once(NOW + timedelta(minutes=30)))
    assert types(tracker)[-1] == "PERSONAL_CLOSED"
    trades = tracker.closed_trades(NOW.date(), NOW.date())["items"]
    assert len(trades) == 1
    trade = trades[0]
    assert trade["exit_price"] == 60.0 and trade["exit_price_basis"] == "KITE_DAY_AVERAGE_EXIT"
    assert trade["gross_pnl"] == 6300.0 and trade["net_pnl"] is not None and trade["net_pnl"] < 6300.0
    assert trade["r_multiple"] == 1.0 and trade["outcome"] == "T1_BEFORE_STOP" and trade["hold_minutes"] == 30.0
    assert trade["levels_at_entry"]["stop"] == 42.0


def test_failed_read_never_closes_or_emits(setup):
    tracker, upstream, _ = setup
    run(tracker.sync_once(NOW))
    upstream.athena_status = 503
    state = run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert state["last_sync_status"] == "DEGRADED" and "T-207" in state["last_error"]
    assert tracker.positions(NOW)["items"][0]["status"] == "OPEN"
    assert types(tracker) == ["PERSONAL_OPENED"]


def test_levels_unavailable_is_retried_after_the_configured_wait(setup):
    tracker, upstream, _ = setup
    original = upstream.handler

    def down(request):
        if request.url.path == "/api/orchestrator/levels":
            upstream.calls.append((request.method, request.url.path, None))
            return httpx.Response(200, json={"status": "UNAVAILABLE", "reasons": ["underlying daily ATR unavailable"]})
        return original(request)
    tracker.transport = httpx.MockTransport(down)
    tracker.cfg.levels_retry_seconds = 300
    run(tracker.sync_once(NOW))
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert upstream.count("/api/orchestrator/levels") == 1
    view = tracker.positions(NOW)["items"][0]
    assert view["levels"]["status"] == "UNAVAILABLE" and view["levels"]["stop"] is None
    run(tracker.sync_once(NOW + timedelta(minutes=6)))
    assert upstream.count("/api/orchestrator/levels") == 2


def test_market_hours_from_calendar(tmp_path):
    cfg = PersonalConfig()
    cfg.calendar_path = tmp_path / "cal.json"
    cfg.calendar_path.write_text(json.dumps({"year": 2026, "sources": ["nse"], "holidays": ["2026-10-02"],
                                             "special_sessions_pending_times": []}))
    assert market_open(NOW, cfg) == (True, "OPEN")
    assert market_open(datetime(2026, 10, 2, 10, 0, tzinfo=IST), cfg)[1] == "MARKET_CLOSED_TODAY"
    assert market_open(datetime(2026, 10, 4, 10, 0, tzinfo=IST), cfg)[1] == "MARKET_CLOSED_TODAY"
    assert market_open(datetime(2026, 10, 5, 16, 0, tzinfo=IST), cfg)[1] == "OUTSIDE_SESSION_HOURS"
    assert market_open(datetime(2027, 1, 4, 10, 0, tzinfo=IST), cfg)[1] == "CALENDAR_UNVERIFIED"


def test_non_local_upstream_refused(setup):
    tracker, upstream, _ = setup
    tracker.cfg.athena_base = "https://example.com"
    state = run(tracker.sync_once(NOW))
    assert state["last_sync_status"] == "DEGRADED" and upstream.calls == []


def test_routes_and_sync_guard(setup):
    tracker, upstream, _ = setup
    from market_observability.web_guard import install_cross_site_guard
    app = FastAPI()
    app.include_router(personal_router(tracker))
    install_cross_site_guard(app)
    client = TestClient(app)
    assert client.post("/api/tracker/personal/sync", headers={"Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/tracker/personal/sync").json()["last_sync_status"] == "OK"
    body = client.get("/api/tracker/personal/positions").json()
    assert body["source"] == "PERSONAL" and len(body["items"]) == 1
    assert client.get("/api/tracker/personal/trades", params={"from": "2026-10-01", "to": "2026-10-05"}).json()["items"] == []
    assert client.get("/api/tracker/personal/trades", params={"from": "2026-10-05", "to": "2026-10-01"}).status_code == 422


def test_tracker_app_registers_personal_routes(tmp_path):
    from trade_tracker.api import create_app
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    paths = {r.path for r in create_app(repo).routes}
    assert {"/api/tracker/personal/positions", "/api/tracker/personal/trades", "/api/tracker/personal/sync"} <= paths


def test_outside_session_positions_and_levels_load_without_price_alerts(setup):
    """User 5 Oct: a carried position must show before the open; stop/target alerts only in session hours."""
    tracker, upstream, _ = setup
    upstream.ltp = 41.5                       # below the stop, but it is a stale off-hours price
    run(tracker.sync_once(NOW, price_alerts=False))
    assert types(tracker) == ["PERSONAL_OPENED"]
    item = tracker.positions(NOW)["items"][0]
    assert item["levels"]["stop"] is not None  # levels loaded off-hours
    run(tracker.sync_once(NOW + timedelta(minutes=1), price_alerts=True))
    assert types(tracker)[-1] == "STOP_HIT"   # in session the same price raises the alert once


def test_inbox_payload_carries_the_contract_and_average_price(setup):
    """T-218: the approval card needs the option contract and the average price, not the current premium."""
    tracker, upstream, _ = setup
    run(tracker.sync_once(NOW))
    opened = next(e for e in upstream.inbox if e["event_type"] == "PERSONAL_OPENED")
    payload = opened.get("payload", opened)
    assert payload["avg_price"] is not None
    if payload.get("kind") == "OPTION":
        assert payload["contract"]["option_type"] in ("CE", "PE") and payload["contract"]["tradingsymbol"]


def test_limit_stop_advised_once_then_exit_at_the_limit(setup):
    """T-226: the rule stop risks Rs 6,300 vs a Rs 1,500 limit -> advise 51 - 1500/700 = 48.86 once; EXIT there."""
    tracker, upstream, _ = setup
    upstream.limit = 1500
    run(tracker.sync_once(NOW))
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert types(tracker) == ["PERSONAL_OPENED", "LIMIT_STOP_ADVISED"]
    advised = [e for e in upstream.inbox if e["event_type"] == "LIMIT_STOP_ADVISED"][0]
    assert "48.86" in advised["message"] and "1,500" in advised["message"]
    upstream.ltp = 48.5
    run(tracker.sync_once(NOW + timedelta(minutes=2)))
    run(tracker.sync_once(NOW + timedelta(minutes=3)))
    assert types(tracker).count("LIMIT_LOSS_EXIT") == 1
    assert [e for e in upstream.inbox if e["event_type"] == "LIMIT_LOSS_EXIT"][0]["message"].startswith(PREFIX + ". EXIT")


def test_limit_stop_readvised_only_after_a_material_change(setup):
    """Session study 2026-10-05: 31 LIMIT_STOP_ADVISED for 20 positions — every partial fill / averaging moved the
    limit stop by a few paise and re-advised. Now once per position, again only when the limit stop moves by at
    least PERSONAL_LIMIT_READVISE_PCT_OF_RISK (25) % of limit/quantity. SIMULATED position."""
    tracker, upstream, _ = setup
    upstream.limit = 1500
    quantity = {"now": 700}
    base = upstream.position
    upstream.position = lambda q=None: base(quantity["now"] if q is None else q)
    run(tracker.sync_once(NOW))                                   # 51 - 1500/700 = 48.86
    quantity["now"] = 710                                         # small fill: 48.89, moved 0.03 < 25% of 2.11
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    quantity["now"] = 720
    run(tracker.sync_once(NOW + timedelta(minutes=2)))
    assert types(tracker).count("LIMIT_STOP_ADVISED") == 1
    quantity["now"] = 1050                                        # averaging: 49.57, moved 0.71 >= 25% of 1.43
    run(tracker.sync_once(NOW + timedelta(minutes=3)))
    run(tracker.sync_once(NOW + timedelta(minutes=4)))
    advised = [e for e in upstream.inbox if e["event_type"] == "LIMIT_STOP_ADVISED"]
    assert len(advised) == 2 and "48.86" in advised[0]["message"] and "49.57" in advised[1]["message"]
    assert "LIMIT_LOSS_EXIT" not in types(tracker)                # LTP 52 is above both limit stops


def test_limit_readvise_threshold_comes_from_env(monkeypatch):
    monkeypatch.setenv("PERSONAL_LIMIT_READVISE_PCT_OF_RISK", "40")
    assert PersonalConfig().limit_readvise_pct_of_risk == 40
    monkeypatch.delenv("PERSONAL_LIMIT_READVISE_PCT_OF_RISK")
    assert PersonalConfig().limit_readvise_pct_of_risk == 25


def test_a_rejected_event_does_not_block_later_ones(setup):
    """One event the inbox refuses (422) is set aside; the next event is still delivered. An outage retries."""
    tracker, upstream, repo = setup
    original = upstream.handler
    refused = {"PERSONAL_OPENED"}

    def handler(request):
        if request.url.path == "/api/orchestrator/inbox/personal-events":
            body = json.loads(request.content)
            if body["event_type"] in refused:
                return httpx.Response(422, json={"detail": "bad"})
        return original(request)

    tracker.transport = httpx.MockTransport(handler)
    upstream.ltp = 44.0
    run(tracker.sync_once(NOW))
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert [e["event_type"] for e in upstream.inbox] == ["STOP_NEAR"]
    with repo.connect() as conn:
        states = dict(conn.execute("SELECT type, delivered FROM personal_events").fetchall())
    assert states["PERSONAL_OPENED"] == 2 and states["STOP_NEAR"] == 1


def test_status_filter_and_server_verdict(setup):
    """T-229: status=open|closed|all (default all, unchanged) and open_only; OPEN items carry the verdict."""
    tracker, upstream, _ = setup
    run(tracker.sync_once(NOW))
    opened = tracker.positions(NOW, "open")["items"]
    assert len(opened) == 1 and opened[0]["status"] == "OPEN" and opened[0]["first_seen"]
    assert opened[0]["verdict"]["action"] == "HOLD" and opened[0]["verdict"]["stop"] == 42.0
    assert tracker.positions(NOW, "closed")["items"] == []
    upstream.open = False
    run(tracker.sync_once(NOW + timedelta(minutes=1)))
    assert tracker.positions(NOW, "open")["items"] == []
    closed = tracker.positions(NOW, "closed")["items"]
    assert len(closed) == 1 and closed[0]["status"] == "CLOSED" and closed[0]["verdict"] is None
    assert len(tracker.positions(NOW)["items"]) == 1   # default all: open plus closed today, as before
    with pytest.raises(ValueError):
        tracker.positions(NOW, "bogus")


def test_positions_route_filters(setup):
    tracker, upstream, _ = setup
    app = FastAPI()
    app.include_router(personal_router(tracker))
    client = TestClient(app)
    run(tracker.sync_once())
    assert len(client.get("/api/tracker/personal/positions", params={"status": "open"}).json()["items"]) == 1
    upstream.open = False
    run(tracker.sync_once())
    assert client.get("/api/tracker/personal/positions", params={"open_only": "true"}).json()["items"] == []
    assert client.get("/api/tracker/personal/positions", params={"status": "open"}).json()["items"] == []
    assert len(client.get("/api/tracker/personal/positions").json()["items"]) == 1
    assert client.get("/api/tracker/personal/positions", params={"status": "bogus"}).status_code == 422
