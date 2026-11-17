"""T-2111 / T-2112: the Desk's one take-or-watch rule (ideas/ideas/desk_action.py) and its READY_TO_TAKE alert.

Before T-2111 the Desk had no server verdict: every PENDING card was offered as "Ready to take" on arrival and held
cards sat in "Take with care". These tests fail on that code (no desk_action module, no desk_action field, no alert).
Fixed clock, SIMULATED values only; no Kite, no network, no orders."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone

import pytest

from ideas.alerts import service
from ideas.ideas import desk_action, monitor_cards
from ideas.ideas.store import IdeaStore


@pytest.fixture(autouse=True)
def _no_idea_cost(monkeypatch):
    """T-3153's cost figure is its own test's (test_t3153); here the verdict's other words are compared whole."""
    from ideas.ideas import desk_action as _desk
    monkeypatch.setattr(_desk, "plan_cost", lambda item, costs=None: None)

T0 = datetime(2026, 10, 28, 5, 0, tzinfo=timezone.utc)   # 10:30 IST, SIMULATED
LIMITS = {"max_spread_pct": 2.0, "min_volume_lots": 100, "min_oi_lots": 250}


@pytest.fixture(autouse=True)
def _paper_switch_off(monkeypatch):
    monkeypatch.delenv("OPTION_PAPER_ONLY", raising=False)


def take_card(**over) -> dict:
    """A long option entry card on which every check passes (SIMULATED)."""
    card = {"event_id": "ev-1", "status": "PENDING_APPROVAL", "category": "OPTION_IDEA", "segment": "FNO",
            "payload": {"idea_id": "I-1", "event_type": "ACTIVATED", "kind": "OPTION", "side": "BUY", "price": 121.68,
                        "symbol": "SIMCO", "contract": {"tradingsymbol": "SIMCO26OCT500CE", "lot_size": 100},
                        # T-2952: checked with the NIFTY day (market_now.judge stamps it at the bar close)
                        "detail": {"stop": 100.0, "targets": [150.0, 170.0], "market_now": {
                            "alignment": "WITH", "held": False, "with_day": {
                                "ok": True, "answer": "yes", "detail": "NIFTY +0.40% since the open, +0.10% over the "
                                                                      "last 60 min",
                                "text": "With the NIFTY day: yes (NIFTY +0.40% since the open, +0.10% over the last "
                                        "60 min)"}}},
                        "backtest_gate": {"verdict": "HOLD", "expectancy": 420.0, "code": "UNPROVEN_FAMILY"}},
            "liquidity": {"verdict": "OK", "bid": 122.0, "ask": 122.4, "ltp": 122.2, "spread_pct": 0.33,
                          "volume_lots": 900, "oi_lots": 1200, "reasons": [], "limits": LIMITS},
            "risk_gate": {"verdict": "PASS", "reasons": [], "checks": [
                {"name": "market_session", "status": "PASS"}, {"name": "last_entry_time", "status": "PASS"},
                {"name": "expiry", "status": "PASS"}]},
            "sizing": {"loss_per_lot_all_in": 2380.0}}
    for path, value in over.items():
        node = card
        *head, last = path.split("__")
        for key in head:
            node = node[key]
        node[last] = value
    return card


def test_take_only_when_every_check_passes_with_why_take_and_risk_for_one_lot():
    out = desk_action.verdict(take_card(), "items")
    assert out["desk_action"] == "TAKE"
    assert "Risk checks pass" in out["why_take"]   # D-013: the backtest is the card's chip, never a Ready step
    assert "Entry reached" in out["why_take"] and "Liquid (spread 0.33 %)" in out["why_take"]
    assert out["risk_1_lot"] == {"rupees": 2380.0, "text": "Risk 1 lot: ₹2,380 (costs and slippage in)"}


@pytest.mark.parametrize("over, lane, reason", [
    ({"liquidity__ask": 121.0, "liquidity__bid": 120.6}, "items", "Entry not triggered: wait for 121.68"),
    ({"liquidity__verdict": "THIN", "liquidity__spread_pct": 2.4}, "hard_to_exit", "Spread too wide: 2.4 % (max 2 %)"),
    ({"liquidity__verdict": "NO_QUOTE", "liquidity__reasons": ["option chain is stale (90s old)"]}, "items",
     "No live quote: option chain is stale (90s old)"),
    ({"risk_gate__verdict": "BLOCK", "risk_gate__reasons": ["premium chase 14% above 10%"]}, "blocked",
     "Risk check fails: premium chase 14% above 10%"),
    ({"risk_gate__checks": [{"name": "last_entry_time", "status": "FAIL", "reason": "no new entry after 15:00"}]},
     "items", "Entry window closed: no new entry after 15:00"),
    ({"risk_gate__checks": [{"name": "market_session", "status": "FAIL", "reason": "the F&O session is closed"}]},
     "items", "Market closed: the F&O session is closed"),
    ({"liquidity__ask": 99.0, "liquidity__bid": 98.6}, "items", "Price is through the stop 100.00: the setup failed"),
    ({"status": "LAPSED"}, "items", "Status lapsed: not open"),
    ({"test": True}, "items", "Test data: never a trade"),
    ({"already_approved": {"approved_at": "2026-10-28T04:40:00+00:00"}}, "items",
     "Already approved at 10:10: this is its update, not a second trade"),
    ({}, "watch", "Plan levels only: no entry yet"),
])
def test_watch_carries_the_one_blocking_reason(over, lane, reason):
    out = desk_action.verdict(take_card(**over), lane)
    out.pop("backtest_advisory", None)   # D-013: every row carries its backtest chip (test_t2261)
    # T-2690: a watch card is marked visibly non-actionable for the Desk
    marker = {"not_actionable": "Watch card - no entry yet"} if lane == "watch" else {}
    assert out == {"desk_action": "WATCH", "watch_reason": reason, **marker}


def test_a_held_by_backtest_card_is_watch_with_the_backtest_loss_never_take():
    card = take_card(status="HELD_BACKTEST")
    card["payload"]["backtest_hold"] = {"code": "NEGATIVE_EXPECTANCY_AFTER_COSTS", "figures": {"expectancy": -322.4}}
    assert desk_action.verdict(card, "held") == {"desk_action": "WATCH",
                                                 "watch_reason": "Backtest loses: −₹322/lot after costs"}


def test_a_short_is_judged_with_reversed_signs():
    card = take_card(payload__side="SELL", payload__price=120.0, payload__detail={"stop": 140.0, "targets": [90.0]})
    # a short sells at the bid: 122.0 is above its 120.00 entry, so the breakdown has not triggered
    assert desk_action.verdict(card, "items")["watch_reason"] == "Entry not triggered: wait for 120.00"
    card["liquidity"].update(bid=119.0, ask=119.4)
    assert desk_action.verdict(card, "items")["desk_action"] == "TAKE"


def test_paper_result_if_bought_at_the_trigger_and_distances_t2112():
    card = take_card(payload__backtest_gate={"verdict": "HOLD", "expectancy": -380.0})
    paper = desk_action.paper_block(card)
    # exit at the bid 122.0 vs the 121.68 entry x 100 = +32; distances from the 122.4 ask
    assert paper.startswith("If bought at the trigger: +₹32 / lot (paper)")
    assert "entry 0.6 % passed" in paper and "stop 18.3 % away" in paper and "T1 22.6 % away" in paper
    waiting = desk_action.paper_block(take_card(liquidity__ask=110.0, liquidity__bid=109.6))
    assert waiting.startswith("Not triggered yet (paper) · entry 10.6 % away")
    cash = take_card(category="STOCK_IDEA", payload__kind="EQUITY", payload__side="SELL", payload__price=500.0,
                     payload__detail={"stop": 520.0, "targets": [470.0]})
    cash["equity_quote"] = {"ltp": 490.0}
    assert desk_action.paper_block(cash).startswith("If sold at the trigger: +₹10 / share (paper)")
    assert desk_action.paper_block(take_card(payload__kind="SPREAD", category="X")) == \
        "Paper result not modelled for spread (paper)"


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


def _lanes(*cards):
    return {"items": list(cards), "blocked": [], "hard_to_exit": [], "held": [], "notices": [], "watch": []}


def test_the_take_transition_sounds_once_and_ready_since_is_its_first_firing(store):
    lanes = _lanes(take_card())
    monitor_cards._desk_actions(store, lanes, T0, writes=False)   # a GET build: nothing written, ready_since unknown
    assert lanes["items"][0]["desk_action"] == "TAKE" and lanes["items"][0]["ready_since"] is None
    with store.connect() as conn:
        assert service.ready_alerts(conn, "2026-10-28") == {}
    monitor_cards._desk_actions(store, lanes, T0, writes=True)   # T-3549: the first passing pass only starts confirming
    assert lanes["items"][0]["ready_since"] is None and lanes["items"][0]["lifecycle"]["state"] == "CONFIRMING"
    confirmed = T0 + timedelta(seconds=15)
    lanes = _lanes(take_card())
    monitor_cards._desk_actions(store, lanes, confirmed, writes=True)   # the second, 15 s later: confirmed, it sounds
    first = lanes["items"][0]
    assert first["ready_since"] == confirmed.isoformat() and first["ready_alert_key"]
    later = T0.replace(minute=7)
    monitor_cards._desk_actions(store, _lanes(take_card()), later, writes=True)   # a repeat pass: the same alert
    with store.connect() as conn:
        fired = conn.execute("SELECT COUNT(*) FROM alert_events WHERE alert_id=? AND action IN ('FIRED','REFIRED','ESCALATED')",
                             (first["ready_alert_key"],)).fetchone()[0]
        row = service.get(conn, first["ready_alert_key"])
    assert fired == 1 and row["fire_no"] == 1 and row["kind"] == "READY_TO_TAKE"
    again = _lanes(take_card())
    monitor_cards._desk_actions(store, again, later, writes=False)
    assert again["items"][0]["ready_since"] == confirmed.isoformat()


def test_a_watch_card_never_reports_an_alert(store):
    lanes = _lanes(take_card(liquidity__ask=110.0, liquidity__bid=109.6))
    monitor_cards._desk_actions(store, lanes, T0, writes=True)
    assert lanes["items"][0]["desk_action"] == "WATCH" and "paper" in lanes["items"][0]
    with store.connect() as conn:
        assert service.ready_alerts(conn, "2026-10-28") == {}


def test_restamping_clears_stale_fields():
    card = take_card()
    lanes = _lanes(card)
    desk_action.stamp(lanes, {})
    assert card["desk_action"] == "TAKE"
    card["liquidity"].update(ask=110.0, bid=109.6)
    desk_action.stamp(lanes, {})
    assert card["desk_action"] == "WATCH" and "why_take" not in card and "risk_1_lot" not in card
    assert copy.deepcopy(card)["watch_reason"] == "Entry not triggered: wait for 121.68"
