"""T-1292 / T-1355 (reopened live 29 Oct 10:37): the Desk AI explanation said "The data is live" for SWIGGY NOV 185 PE
with no live quote, and "The idea has entered" for TATAELXSI NOV 3850 CE which the Desk shows as "no entry yet"; its
evidence carried "LIVE (shadow: not traded by MarketMind)", which reached the screen. The evidence now carries the
card's real state in plain fields (card_state: entered, quote live / stale / missing with its age) and no internal
trading-mode phrase. SIMULATED ideas and a fake AIAD; no model, no Kite, no orders."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import desk_ai_router
from orchestrator.explain import card_state, idea_evidence, quote_state

CONTRACT = {"tradingsymbol": "SIMTATA26NOV3850CE", "option_type": "CE", "strike": 3850, "expiry": "2026-11-25"}
WATCHING = {"idea_id": "sim-w", "symbol": "SIMTATA", "kind": "OPTION", "side": "BUY", "status": "WATCHLIST",
            "entry": 120.5, "contract": CONTRACT,
            "events": [{"type": "WATCHLIST", "at": "2026-10-29T10:01:00+05:30", "price": 118.0}]}
HELD = {**WATCHING, "idea_id": "sim-h", "status": "ACTIVE",
        "events": WATCHING["events"] + [{"type": "ACTIVATED", "at": "2026-10-29T10:20:00+05:30", "price": 120.5}]}
MISSING = {"state": "UNAVAILABLE", "bid": None, "ask": None, "ltp": None, "age_s": None, "reason": "no quote read"}


def test_a_never_entered_idea_says_not_entered_in_its_card_state():
    state = idea_evidence(WATCHING, {"mode": "LIVE"}, MISSING)["idea"]["card_state"]
    assert state["entered"] is False and state["entry"].startswith("not entered") and "no entry yet" in state["entry"]
    assert idea_evidence(HELD, {"mode": "LIVE"}, MISSING)["idea"]["card_state"]["entered"] is True


def test_the_quote_state_is_named_in_plain_words_with_its_age():
    assert quote_state(MISSING)["quote"] == "missing"
    assert quote_state(MISSING)["quote_words"].startswith("no live quote")
    stale = quote_state({"state": "STALE", "age_s": 412.6, "ltp": 31.2, "reason": "last tick 7 min ago"})
    assert stale["quote"] == "stale" and stale["quote_age_s"] == 413 and "413 seconds old" in stale["quote_words"]
    assert stale["quote_prices"] == {"ltp": 31.2}
    assert quote_state({"state": "LIVE", "age_s": 2, "bid": 30, "ask": 31})["quote"] == "live"
    assert quote_state(None)["quote"] == "not read"           # never assumed live
    assert card_state(WATCHING, {"state": "MARKET_CLOSED"})["quote"] == "market closed"


def test_no_internal_trading_mode_phrase_in_the_evidence():
    text = json.dumps(idea_evidence(WATCHING, {"mode": "LIVE"}, MISSING)).lower()
    assert "shadow" not in text                               # old: 'LIVE (shadow: not traded by MarketMind)'
    assert idea_evidence(WATCHING, {"mode": "LIVE"})["idea"]["data_mode"] == "LIVE session"


class _Store:
    def idea(self, idea_id, events="full"):
        return dict(WATCHING) if idea_id == "sim-w" else None

    def ideas(self, status=None, limit=200, session=None, events="full"):
        return [dict(WATCHING)]


class _Repo:
    def decision(self, decision_id):
        return None

    def decisions_for_date(self, iso_date):
        return []


def test_the_explain_route_sends_the_quote_inside_the_card_state(monkeypatch):
    from orchestrator.ideas import liquidity

    async def prefetch(contracts, wait=False):
        return {}                                             # no quote for the contract (the SWIGGY PE case)

    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", prefetch)
    seen = []

    async def answer_fn(question, evidence, purpose):
        seen.append((question, evidence))
        return {"answer": "Why it fired: SIMULATED. Data quality: no live quote for this option right now.",
                "provider": {"label": "qwen"}}

    async def personal_fn(day=None):
        return {"available": True, "closed_count": 0}

    app = FastAPI()
    app.include_router(desk_ai_router.build_router(_Repo(), _Store(), None, answer_fn=answer_fn, personal_fn=personal_fn, inline_wait_s=2.0))
    c = TestClient(app)
    assert c.get("/api/orchestrator/desk/ai/explain", params={"idea_id": "sim-w"}).json()["available"]
    question, evidence = seen[0]
    state = evidence["idea"]["card_state"]
    assert state["entered"] is False and state["quote"] == "missing"
    assert "quote_now" not in evidence and "card_state.entered" in question and "card_state.quote" in question
    # the ask route's focus row carries the same card state; no evidence note says SHADOW any more
    c.post("/api/orchestrator/desk/ai/ask", json={"question": "what about this one", "idea_id": "sim-w"})
    ask_evidence = seen[1][1]
    assert ask_evidence["focus"]["idea"]["card_state"]["quote"] == "missing"
    assert "shadow" not in json.dumps(ask_evidence).lower()
