"""T-1605 (found by T-1578): approving a HELD_BACKTEST option card takes a fresh live quote, like a pending card.

Old code: the approve route's annotation fetched the option quote for PENDING_APPROVAL rows only, and approval_decision
asked for the quote on PENDING_APPROVAL rows only, so a held option card (approvable with a written reason since the
owner's 22 Oct decision) was approved on the reason alone: with no quote, a stale quote, or a live price past its stop.

Every quote and card here is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from orchestrator.api import create_app
from orchestrator.ideas import liquidity, monitor, risk_gate
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore
from orchestrator.tests.test_runtime import make_settings

CONTRACT = {"label": "X 27 OCT 100 CE", "tradingsymbol": "X26OCT100CE", "option_type": "CE", "lot_size": 1000,
            "expiry_display": "27 Oct 2026", "underlying": "X"}
CLOCK = datetime(2026, 10, 5, 10, 35, tzinfo=IST)
REASON = "SIMULATED: owner takes the held family knowingly, one lot"


def _leg(bid=9.9, ask=10.0, ltp=10.0, volume=200_000, oi=900_000):
    return {"tradingsymbol": "X26OCT100CE", "bidprice": bid, "askPrice": ask, "lastPrice": ltp,
            "totalTradedVolume": volume, "openInterest": oi}


def _chain(leg: dict, age_s: float = 10) -> dict:
    return {"symbol": "X", "source": "KITE_LIVE", "timestamp": (CLOCK - timedelta(seconds=age_s)).isoformat(),
            "lot_size": None, "strikes": [{"strikePrice": 100.0, "CE": leg, "PE": {}}]}


@pytest.fixture
def held(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor, "clock", lambda: CLOCK)
    monkeypatch.setattr(monitor, "sweep", lambda *a, **k: [])

    async def no_positions(url, timeout):
        return {"items": [], "day": {"trades": 0}, "sync": {"last_sync_at": None}}, None
    monkeypatch.setattr(monitor, "tracker_positions", no_positions)
    real_risk, version = risk_gate.load_config()
    risk = copy.deepcopy(real_risk)
    risk.setdefault("backtest_gate", {})["allow_override"] = True   # the owner's 22 Oct decision: held is approvable
    monkeypatch.setattr(risk_gate, "load_config", lambda *_a, **_k: (risk, version))
    settings = make_settings(tmp_path / "orchestrator.sqlite3", insight=False)
    store = IdeaStore(settings.database_path, "LIVE")
    store.initialize()
    store.inbox.accept(event_id="held-1", source="IDEAS", category="OPTION_IDEA", title="NEW IDEA · X (SIMULATED)",
                       message="SIMULATED held test idea", symbol="X", event_at="2026-10-05T10:30:00+05:30",
                       status="HELD_BACKTEST",
                       payload={"idea_id": "i-held", "kind": "OPTION", "event_type": "IDEA", "price": 10.0,
                                "contract": CONTRACT, "detail": {"stop": 8.0, "targets": [10.5, 11.0, 12.0]},
                                "backtest_hold": {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "reason": "negative"}})
    from orchestrator.ideas import ban_gate
    monkeypatch.setattr(ban_gate, "status", lambda _list, day: {"loaded": True, "symbols": set(),
                                                                "date": "2026-10-05", "basis": "TODAY"})
    state = {"chain": None, "calls": 0}

    async def quote(symbol, contract, limits, client_factory=None):   # the card's live quote, judged at the clock
        state["calls"] += 1
        return liquidity.build_quote(state["chain"], contract, limits, now=CLOCK)
    monkeypatch.setattr(liquidity, "option_quote", quote)
    with TestClient(create_app(settings)) as client:
        yield client, store, state


def _approve(client):
    return client.post("/api/orchestrator/inbox/held-1/approve", json={"override_reason": REASON})


def test_held_option_card_without_a_quote_is_refused(held):
    client, store, state = held
    state["chain"] = None
    r = _approve(client)
    assert state["calls"] >= 1, "the approve route never asked for the held card's live quote"
    assert r.status_code == 409 and "Not approvable" in r.text, r.text
    assert store.inbox.get("held-1")["status"] == "HELD_BACKTEST"


def test_held_option_card_with_a_stale_quote_is_refused(held):
    client, store, state = held
    state["chain"] = _chain(_leg(), age_s=3600)   # an hour old
    r = _approve(client)
    assert r.status_code == 409, r.text
    assert store.inbox.get("held-1")["status"] == "HELD_BACKTEST"


def test_held_option_card_with_a_live_price_past_its_stop_is_refused(held):
    client, store, state = held
    state["chain"] = _chain(_leg(bid=2.25, ask=2.33, ltp=2.31))   # live premium below the stop 8.0
    r = _approve(client)
    assert r.status_code == 409 and "quote_vs_levels" in r.text, r.text
    assert store.inbox.get("held-1")["status"] == "HELD_BACKTEST"


def test_held_option_card_with_a_fresh_quote_is_still_refused_as_watch_only(held):
    """T-2127 (owner 28 Oct, T-2111): a held card is a WATCH row (desk_action.py), so even with a fresh, liquid quote
    and a written reason the approve route refuses it with its watch reason (it used to approve it)."""
    client, store, state = held
    state["chain"] = _chain(_leg())
    card = client.get("/api/orchestrator/inbox/held-1", params={"fresh": "true"}).json()["item"]
    assert card["liquidity"]["verdict"] == "OK"
    calls = state["calls"]
    r = _approve(client)
    assert r.status_code == 409 and "Watch only - do not trade: Backtest held it" in r.text, r.text
    assert state["calls"] > calls, "approval must take its own fresh quote, not the earlier read's"
    assert store.inbox.get("held-1")["status"] == "HELD_BACKTEST"
