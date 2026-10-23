"""T-1338 (live 22 Oct 13:35-13:43): HDFCBANK26NOV690PE, TMPV26NOV270PE and RADICO26NOV4200PE were bought on the exact
contracts of alerted ideas; the Tracker asked for levels once, at the first sight of the leg (seconds after the fill),
got rule levels from the fill price (HDFCBANK stop 13.15 vs the idea's 13.40) and never asked again, so even after MIA
linked the leg to the idea it stayed on a second plan. A young leg on rule levels now asks again every
plan_recheck_seconds (30 s) within plan_link_window_seconds (5 min), with a cheap plan_check request, and switches to the idea's plan once the Orchestrator answers
with one. Every price is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from trade_tracker.personal_trades import PersonalConfig, PersonalTracker
from trade_tracker.storage import TradeRepository

UTC = timezone.utc
T0 = datetime(2026, 10, 22, 8, 5, tzinfo=UTC)   # 13:35 IST, SIMULATED
RULE = {"status": "AVAILABLE", "basis": "RULE_LEVELS", "stop": 13.15, "targets": [17.0, 19.0], "method": "rule"}
NO_PLAN = {"status": "NO_PLAN", "basis": None, "reasons": ["this position is not linked to an MIA idea"]}
PLAN = {"status": "AVAILABLE", "basis": "ALERTED_IDEA_PLAN", "stop": 13.40, "targets": [16.5, 18.5],
        "idea_id": "750ba83d", "link_id": "lk", "method": "plan of MIA idea 750ba83d (linked automatically: ...)"}


@pytest.fixture()
def tracker(tmp_path):
    repo = TradeRepository(tmp_path / "t.sqlite3")
    repo.initialize()
    t = PersonalTracker(repo, PersonalConfig())
    t.initialize()
    return t


def _leg() -> dict:
    return {"id": "p1", "position_key": "NFO|HDFCBANK26NOV690PE|NRML", "status": "OPEN", "side": "BUY",
            "kind": "OPTION", "tradingsymbol": "HDFCBANK26NOV690PE", "exchange": "NFO", "quantity": 550,
            "lot_size": 550, "avg_price": 15.6, "anchor_entry": 15.6, "first_seen": T0.isoformat(),
            "opened_at": T0.isoformat(), "levels": None, "levels_at_entry": None, "levels_requested_at": None,
            "events_seen": [], "targets_hit": 0}


def _answers(tracker, monkeypatch, *answers):
    calls = []

    async def levels(client, pos, trail_state=None, plan_check=False):
        calls.append(plan_check)
        return dict(answers[min(len(calls), len(answers)) - 1])
    monkeypatch.setattr(tracker, "_levels", levels)
    return calls


def test_idea_link_a_young_leg_on_rule_levels_switches_to_the_linked_ideas_plan(tracker, monkeypatch):
    calls = _answers(tracker, monkeypatch, RULE, NO_PLAN, PLAN)
    pos = _leg()
    asyncio.run(tracker._ensure_levels(None, pos, T0))
    assert pos["levels"]["basis"] == "RULE_LEVELS" and pos["current_stop"] == 13.15
    asyncio.run(tracker._ensure_levels(None, pos, T0 + timedelta(seconds=20)))   # inside plan_recheck_seconds (30)
    assert len(calls) == 1
    asyncio.run(tracker._ensure_levels(None, pos, T0 + timedelta(seconds=61)))   # not linked yet: NO_PLAN
    assert len(calls) == 2 and pos["levels"]["basis"] == "RULE_LEVELS" and pos["current_stop"] == 13.15
    asyncio.run(tracker._ensure_levels(None, pos, T0 + timedelta(seconds=125)))  # MIA linked it: the idea's plan
    assert calls == [False, True, True], "old code asked for levels once and never again"
    assert pos["levels"]["basis"] == "ALERTED_IDEA_PLAN" and pos["current_stop"] == 13.40
    assert pos["levels"]["idea_id"] == "750ba83d" and pos["levels_at_entry"]["stop"] == 13.40
    assert pos["levels_before_plan"]["stop"] == 13.15 and pos["levels_before_plan"]["basis"] == "RULE_LEVELS"
    asyncio.run(tracker._ensure_levels(None, pos, T0 + timedelta(seconds=200)))  # on a plan: never asks again
    assert len(calls) == 3


def test_idea_link_recheck_stops_after_the_window_or_once_the_rule_levels_were_used(tracker, monkeypatch):
    calls = _answers(tracker, monkeypatch, RULE, PLAN)
    old = _leg()
    asyncio.run(tracker._ensure_levels(None, old, T0))
    asyncio.run(tracker._ensure_levels(None, old, T0 + timedelta(seconds=301)))   # past plan_link_window_seconds
    assert len(calls) == 1 and old["levels"]["basis"] == "RULE_LEVELS"
    for touched in ({"targets_hit": 1}, {"events_seen": ["STOP_HIT"]}, {"current_stop": 14.0},
                    {"user_plan": {"stop": 12.0}}):
        calls.clear()
        pos = _leg()
        asyncio.run(tracker._ensure_levels(None, pos, T0))
        pos.update(touched)   # an alert, a trail or the user's own stop already acted on the rule levels
        asyncio.run(tracker._ensure_levels(None, pos, T0 + timedelta(seconds=120)))
        assert len(calls) == 1, f"a leg with {touched} must keep its levels"
