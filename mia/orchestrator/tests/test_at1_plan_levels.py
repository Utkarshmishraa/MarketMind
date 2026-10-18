"""AT-1 (T-1036, approve-to-track): a trade the trader approved and bought is tracked on the approved plan's levels.
Before, the Tracker asked POST /api/orchestrator/levels for generic rule levels recomputed from the fill, so one linked
trade was alerted on two different stops (the Tracker's rule stop and the idea's stop; T-1005 / R-109)."""
from __future__ import annotations

import asyncio

from orchestrator.ideas import levels

REQ = {"kind": "OPTION", "tradingsymbol": "NIFTY26O2025200CE", "underlying": "NIFTY", "side": "BUY", "entry_price": 120.0,
       "quantity": 65, "lot_size": 65, "opened_at": "2026-10-19T05:12:00+00:00", "expiry": "2026-10-20",
       "strike": 25200, "option_type": "CE", "instrument_token": 1234, "position_id": "pos-1"}


class Store:
    def __init__(self, links, ideas):
        self._links, self._ideas = links, ideas

    def links(self, states=None, session=None, idea_ids=None):
        return [ln for ln in self._links if not states or ln["state"] in states]

    def idea(self, idea_id, events="full"):
        return self._ideas.get(idea_id)


IDEA = {"idea_id": "idea-9", "stop": 96.0, "targets": [140.0, 160.0], "underlying_invalidation": 25110.0}


def link(state="ENTERED", position_id="pos-1"):
    return {"link_id": "lk-1", "idea_id": "idea-9", "state": state, "position_id": position_id}


def test_an_entered_linked_trade_returns_the_approved_plan():
    assert levels.approved_plan(Store([link()], {"idea-9": IDEA}), "pos-1") == {
        "stop": 96.0, "targets": [140.0, 160.0], "idea_id": "idea-9", "link_id": "lk-1", "underlying_invalidation": 25110.0}


def test_unlinked_waiting_or_levelless_trades_get_no_plan():
    assert levels.approved_plan(Store([link()], {"idea-9": IDEA}), "pos-2") is None                 # another position
    assert levels.approved_plan(Store([link("WAITING_ENTRY")], {"idea-9": IDEA}), "pos-1") is None  # approved, not bought
    assert levels.approved_plan(Store([link()], {"idea-9": {**IDEA, "stop": None}}), "pos-1") is None
    assert levels.approved_plan(Store([link()], {"idea-9": IDEA}), None) is None


def test_levels_for_tracks_the_linked_trade_on_the_plan_and_others_on_rule_levels(monkeypatch):
    async def gather(service, req, now=None):
        return None, None, None, ["fixture: no daily context"]
    monkeypatch.setattr(levels, "gather", gather)

    class Service:
        store = Store([link()], {"idea-9": IDEA})
    out = asyncio.run(levels.levels_for(Service(), dict(REQ)))
    assert out["basis"] == "APPROVED_PLAN" and out["stop"] == 96.0 and out["targets"] == [140.0, 160.0]
    assert out["status"] == "AVAILABLE" and out["idea_id"] == "idea-9" and out["risk"] is not None
    other = asyncio.run(levels.levels_for(Service(), {**REQ, "position_id": "pos-2"}))
    assert other["basis"] == "RULE_LEVELS" and other["stop"] is None and other["status"] == "UNAVAILABLE"


def test_a_failed_plan_lookup_keeps_the_rule_levels(monkeypatch):
    async def gather(service, req, now=None):
        return None, None, None, []
    monkeypatch.setattr(levels, "gather", gather)

    class Broken:
        def links(self, **_):
            raise OSError("db")

    class Service:
        store = Broken()
    out = asyncio.run(levels.levels_for(Service(), dict(REQ)))
    assert out["basis"] == "RULE_LEVELS"
