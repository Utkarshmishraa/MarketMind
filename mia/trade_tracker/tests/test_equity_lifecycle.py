"""T-222 (F-05-2, F-05-4): equity (cash) idea lifecycle — target, stop, stale quote, restart persistence.

All prices are SIMULATED test values; the Orchestrator quote route is a mock transport (no live service)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from market_contracts.trades import EquityIdea
from trade_tracker.api import create_app
from trade_tracker.lifecycle import equity_quote_problem, equity_transition, quote_max_age_seconds
from trade_tracker.monitor import poll_equity_once
from trade_tracker.storage import TradeRepository

BASE = "http://localhost:8001"
NOW = datetime(2026, 10, 5, 5, 0, tzinfo=timezone.utc)  # 10:30 IST


def idea(side="BUY", idea_id="eq-1", **over) -> EquityIdea:
    levels = {"BUY": {"entry": 100.0, "stop": 95.0, "targets": [110.0]},
              "SELL": {"entry": 100.0, "stop": 105.0, "targets": [90.0]}}[side]
    body = {"idea_id": idea_id, "symbol": "SIMTEST", "side": side, "horizon": "INTRADAY", **levels,
            "triggered_at": NOW - timedelta(minutes=10), "instrument_token": 4242,
            "reasons": ["SIMULATED test idea"]}
    body.update(over)
    return EquityIdea.model_validate(body)


def repo_with(tmp_path, *ideas) -> TradeRepository:
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    for item in ideas:
        assert repo.accept_equity_idea(item) is True
    return repo


def quote(price, observed_at, quality="VALID", mode="LIVE", event_id=None):
    return {"event_id": event_id or f"q-{price}-{observed_at.isoformat()}", "observed_at": observed_at.isoformat(),
            "instrument_token": "4242", "symbol": "SIMTEST", "price": price, "quality": quality, "mode": mode}


class Quotes:
    """Mock `/api/orchestrator/equity-quote`; records every request (GET only)."""

    def __init__(self, *responses):
        self.responses, self.requests = list(responses), []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.method == "GET" and request.url.path == "/api/orchestrator/equity-quote"
        self.requests.append(request)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        return item if isinstance(item, httpx.Response) else httpx.Response(200, json=item)


async def poll(repo, quotes: Quotes, now):
    async with httpx.AsyncClient(transport=httpx.MockTransport(quotes.handler)) as client:
        await poll_equity_once(repo, client, BASE, now)


def state(repo, idea_id="eq-1"):
    return next(row for row in repo.tracked_equity_setups() if row["idea_id"] == idea_id)


# --- pure state machine -------------------------------------------------------------------------------------

@pytest.mark.parametrize("side,price,expected", [
    ("BUY", 95.0, "STOP_HIT"), ("BUY", 94.0, "STOP_HIT"), ("BUY", 110.0, "TARGET_HIT"), ("BUY", 100.0, "ACTIVE"),
    ("SELL", 105.0, "STOP_HIT"), ("SELL", 90.0, "TARGET_HIT"), ("SELL", 100.0, "ACTIVE"),
])
def test_equity_transition_levels(side, price, expected):
    assert equity_transition(idea(side).model_dump(mode="json"), "ACTIVE", price) == expected


@pytest.mark.parametrize("terminal", ["TARGET_HIT", "STOP_HIT", "CLOSED"])
def test_equity_terminal_states_are_sticky(terminal):
    setup = idea().model_dump(mode="json")
    assert equity_transition(setup, terminal, 200.0) == terminal
    assert equity_transition(setup, terminal, 1.0) == terminal


def test_degraded_equity_recovers_on_a_fresh_price():
    assert equity_transition(idea().model_dump(mode="json"), "DATA_DEGRADED", 100.0) == "ACTIVE"


# --- monitor: target / stop / outbox ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_buy_target_emits_one_event_and_stops_polling(tmp_path):
    repo = repo_with(tmp_path, idea())
    await poll(repo, Quotes(quote(111.0, NOW - timedelta(seconds=5))), NOW)
    assert state(repo)["state"] == "TARGET_HIT"
    events = repo.pending_notifications()
    assert [e["event_type"] for e in events] == ["TARGET_HIT"]
    assert events[0]["kind"] == "EQUITY" and events[0]["previous_state"] == "ACTIVE"
    assert events[0]["observed_at"] == (NOW - timedelta(seconds=5)).isoformat()

    quotes = Quotes(quote(80.0, NOW + timedelta(seconds=5)))
    await poll(repo, quotes, NOW + timedelta(seconds=10))
    assert quotes.requests == [] and state(repo)["state"] == "TARGET_HIT"  # terminal: no further quotes


@pytest.mark.asyncio
async def test_sell_stop_and_no_event_without_change(tmp_path):
    repo = repo_with(tmp_path, idea("SELL"))
    await poll(repo, Quotes(quote(100.0, NOW - timedelta(seconds=2))), NOW)
    assert state(repo)["state"] == "ACTIVE" and repo.pending_notifications() == []
    await poll(repo, Quotes(quote(106.0, NOW + timedelta(seconds=1))), NOW + timedelta(seconds=3))
    assert state(repo)["state"] == "STOP_HIT"
    assert [e["event_type"] for e in repo.pending_notifications()] == ["STOP_HIT"]


def test_duplicate_quote_event_returns_the_same_event(tmp_path):
    repo = repo_with(tmp_path, idea())
    first = repo.observe_equity("eq-1", 111.0, "same", NOW, NOW - timedelta(seconds=1))
    again = repo.observe_equity("eq-1", 111.0, "same", NOW + timedelta(seconds=5), NOW + timedelta(seconds=4))
    assert again == first and len(repo.pending_notifications()) == 1


# --- stale-quote guard (same rules as options) ---------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("payload,reason", [
    (quote(200.0, NOW - timedelta(seconds=120)), "QUOTE_STALE"),
    (quote(200.0, NOW + timedelta(seconds=30)), "QUOTE_STALE"),          # future-dated
    (quote(200.0, NOW - timedelta(seconds=1), quality="STALE"), "QUOTE_NOT_VALID"),
    (quote(200.0, NOW - timedelta(minutes=30)), "QUOTE_STALE"),
])
async def test_stale_or_invalid_quote_degrades_and_never_targets(tmp_path, payload, reason):
    repo = repo_with(tmp_path, idea())
    await poll(repo, Quotes(payload), NOW)
    assert state(repo)["state"] == "DATA_DEGRADED"
    (event,) = repo.pending_notifications()
    assert event["event_type"] == "DATA_DEGRADED" and event["reason"] == reason
    assert event["price_available"] is False and state(repo)["last_observed_at"] is None


def test_guard_rules_quote_before_trigger_and_every_idea_needs_live():
    # T-2134: no trading mode; every equity idea needs a LIVE quote (old code: only an ALERT-mode idea did)
    assert equity_quote_problem(idea(), NOW - timedelta(seconds=1), "VALID", "SIMULATED", NOW) == "QUOTE_NOT_LIVE"
    assert equity_quote_problem(idea(), NOW - timedelta(seconds=1), "VALID", "LIVE", NOW) is None
    late = idea(triggered_at=NOW - timedelta(seconds=5))
    assert equity_quote_problem(late, NOW - timedelta(seconds=10), "VALID", "LIVE", NOW) == "QUOTE_BEFORE_TRIGGER"
    assert equity_quote_problem(idea(), (NOW - timedelta(seconds=1)).replace(tzinfo=None), "VALID", "LIVE",
                                NOW) == "QUOTE_TIMEZONE_MISSING"


def test_t2134_no_mode_and_a_stored_alert_label_is_migrated(tmp_path):
    """T-2134: the contract refuses the retired mode, and a setup stored with its old "ALERT" label still loads after
    the repository starts (the migration strips it once), so the monitor keeps watching it."""
    import json
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        EquityIdea.model_validate({**idea().model_dump(mode="json"), "mode": "ALERT"})
    repo = repo_with(tmp_path, idea())
    with repo.connect() as conn:   # as stored before T-2134
        conn.execute("UPDATE equity_setups SET payload=? WHERE idea_id='eq-1'",
                     (json.dumps({**idea().model_dump(mode="json"), "mode": "ALERT"}),))
    restarted = TradeRepository(tmp_path / "tracker.sqlite3")
    restarted.initialize()
    (row,) = restarted.tracked_equity_setups()
    assert "mode" not in row["setup"] and EquityIdea.model_validate(row["setup"]).idea_id == "eq-1"
    assert "mode" not in restarted.observe_equity("eq-1", 111.0, "q1", NOW, NOW - timedelta(seconds=1))


def test_max_quote_age_is_configurable(monkeypatch):
    monkeypatch.delenv("TRACKER_QUOTE_MAX_AGE_SECONDS", raising=False)
    assert quote_max_age_seconds() == 60.0
    monkeypatch.setenv("TRACKER_QUOTE_MAX_AGE_SECONDS", "150")
    assert equity_quote_problem(idea(), NOW - timedelta(seconds=120), "VALID", "LIVE", NOW) is None
    monkeypatch.setenv("TRACKER_QUOTE_MAX_AGE_SECONDS", "not-a-number")
    assert quote_max_age_seconds() == 60.0


# --- F-05-4: compare quote time with the previous quote's time, not the poll time ------------------------------

@pytest.mark.asyncio
async def test_last_observed_is_the_quote_time_not_the_poll_time(tmp_path):
    repo = repo_with(tmp_path, idea())
    first_quote = NOW - timedelta(seconds=20)
    await poll(repo, Quotes(quote(100.0, first_quote)), NOW)
    assert state(repo)["last_observed_at"] == first_quote.isoformat()
    # Observed after the previous quote but before the previous poll: a real new price, must be used.
    await poll(repo, Quotes(quote(111.0, NOW - timedelta(seconds=10))), NOW + timedelta(seconds=2))
    assert state(repo)["state"] == "TARGET_HIT"


@pytest.mark.asyncio
async def test_repeated_quote_is_not_a_new_observation(tmp_path):
    repo = repo_with(tmp_path, idea())
    same = quote(100.0, NOW - timedelta(seconds=5), event_id="q1")
    await poll(repo, Quotes(same), NOW)
    await poll(repo, Quotes({**same, "price": 111.0, "event_id": "q2"}), NOW + timedelta(seconds=2))
    assert state(repo)["state"] == "ACTIVE"


# --- outage and restart persistence -------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_outage_degrades_then_recovers_after_restart(tmp_path):
    repo = repo_with(tmp_path, idea())
    await poll(repo, Quotes(httpx.Response(503, json={"detail": "Market session is not active"})), NOW)
    assert state(repo)["state"] == "DATA_DEGRADED"

    restarted = TradeRepository(repo.database_path)
    restarted.initialize()
    assert state(restarted)["state"] == "DATA_DEGRADED"
    await poll(restarted, Quotes(quote(111.0, NOW + timedelta(seconds=1))), NOW + timedelta(seconds=3))
    assert state(restarted)["state"] == "TARGET_HIT"
    assert [e["event_type"] for e in restarted.pending_notifications()] == ["DATA_DEGRADED", "TARGET_HIT"]


@pytest.mark.asyncio
async def test_setup_state_and_outbox_survive_restart(tmp_path):
    repo = repo_with(tmp_path, idea(), idea("SELL", idea_id="eq-2"))
    await poll(repo, Quotes(quote(94.0, NOW - timedelta(seconds=3))), NOW)  # BUY eq-1 stops; SELL eq-2 stays ACTIVE
    restarted = TradeRepository(repo.database_path)
    restarted.initialize()
    assert state(restarted, "eq-1")["state"] == "STOP_HIT"
    assert state(restarted, "eq-2")["state"] == "ACTIVE"
    assert state(restarted, "eq-1")["setup"] == idea().model_dump(mode="json")
    assert [e["idea_id"] for e in restarted.pending_notifications()] == ["eq-1"]
    assert restarted.accept_equity_idea(idea()) is False  # already tracked; the original setup is kept


# --- API ----------------------------------------------------------------------------------------------------

def test_equity_idea_routes(tmp_path):
    repo = repo_with(tmp_path)
    client = TestClient(create_app(repo))  # no `with`: lifespan workers are not started
    body = idea().model_dump(mode="json")
    assert client.post("/api/equity-ideas", json=body).json() == {"status": "accepted", "idea_id": "eq-1"}
    assert client.post("/api/equity-ideas", json=body).json()["status"] == "already_tracked"
    assert client.post("/api/equity-ideas", json={**body, "stop": 120.0}).status_code == 422
    assert [row["idea_id"] for row in client.get("/api/equity-ideas/active").json()["items"]] == ["eq-1"]
    repo.observe_equity("eq-1", 111.0, "q", NOW, NOW)
    assert client.get("/api/equity-ideas/active").json()["items"] == []
