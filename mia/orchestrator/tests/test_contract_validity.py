"""T-229 §2.5: contract validity from the cached Kite instrument list only (no Kite call in any test)."""
from __future__ import annotations

from datetime import date, datetime, time

from orchestrator.contract_validity import (EXPIRED, INVALID_CONTRACT, UNVERIFIED, VALID, contract_check,
                                            contract_state)
from orchestrator.ideas.lifecycle import Idea
from orchestrator.ideas.series import IST
from orchestrator.ideas.store import IdeaStore

TODAY = date(2026, 10, 5)
CONTRACT = {"tradingsymbol": "IDFCFIRSTB26OCT82CE", "instrument_token": 20866306, "expiry": "2026-10-27",
            "exchange": "NFO", "label": "IDFCFIRSTB OCT 82 CE", "expiry_display": "27 Oct 2026", "strike_display": "82",
            "option_type": "CE", "lot_size": 7500, "strike": 82.0, "underlying": "IDFCFIRSTB"}
ROWS = [{"instrument_token": 20866306, "symbol": "IDFCFIRSTB26OCT82CE", "exchange": "NFO"},
        {"instrument_token": 7, "symbol": "IDFCFIRSTB", "exchange": "NSE"}]


def test_states():
    assert contract_state(CONTRACT, ROWS, TODAY) == VALID
    assert contract_state({**CONTRACT, "expiry": "2026-10-01"}, ROWS, TODAY) == EXPIRED      # by date, no list needed
    assert contract_state({**CONTRACT, "expiry": "2026-10-01"}, None, TODAY) == EXPIRED
    assert contract_state({**CONTRACT, "instrument_token": 1}, ROWS, TODAY) == INVALID_CONTRACT   # token missing
    assert contract_state({**CONTRACT, "tradingsymbol": "IDFCFIRSTB26OCT83CE"}, ROWS, TODAY) == INVALID_CONTRACT
    assert contract_state(CONTRACT, None, TODAY) == UNVERIFIED       # no catalogue: never treated as valid
    assert contract_state(CONTRACT, [], TODAY) == UNVERIFIED
    assert contract_state(None, ROWS, TODAY) is None                 # cash equity: no contract state invented
    assert "not verified" in contract_check(CONTRACT, None, TODAY)["reason"]


def _idea(idea_id: str, contract: dict, session: date = TODAY) -> Idea:
    at = datetime.combine(session, time(10, 30), IST)
    idea = Idea(idea_id=idea_id, kind="OPTION", symbol="IDFCFIRSTB", side="BUY", family="STAGED_BREAKOUT",
                horizon="OPTION", entry=1.2, entry_at=at, stop=0.9, targets=[1.4, 1.6, 1.8], reasons=["r"],
                opened_session=session, contract=contract, status="PENDING")
    idea.emit("IDEA", at, 1.2, horizon="OPTION", stop=0.9, targets=[1.4, 1.6, 1.8], reasons=["r"],
              underlying_invalidation=None, score=None, condition="above", cycle=1)
    return idea


def test_no_new_idea_on_an_expired_or_invalid_contract(tmp_path, monkeypatch):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    store.catalogue_source = lambda: (ROWS, "2026-10-05T09:00:00+05:30")
    import orchestrator.ideas.store as store_module

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 10, 5, 10, 31, tzinfo=IST)
    monkeypatch.setattr(store_module, "datetime", Clock)
    expired = _idea("expired", {**CONTRACT, "expiry": "2026-09-30"})
    invalid = _idea("invalid", {**CONTRACT, "instrument_token": 1})
    good = _idea("good", CONTRACT)
    created = store.save_ideas([expired, invalid, good])
    assert {i["idea_id"] for i in store.ideas()} == {"good"}
    assert [c["payload"]["idea_id"] for c in created] == ["good"]
    # alert-flow audit 9 Oct: the refused entries are counted with their reason (GET /monitor silenced), not only logged
    summary = store.notify_summary(TODAY)
    assert summary["by_reason"].get("contract_expired") == 1 and summary["by_reason"].get("contract_invalid_contract") == 1
    # without a catalogue an unexpired contract is UNVERIFIED: the idea is kept (shown as not verified elsewhere)
    store.catalogue_source = lambda: (None, None)
    store.save_ideas([_idea("unverified", {**CONTRACT, "instrument_token": 1})])
    assert "unverified" in {i["idea_id"] for i in store.ideas()}


def test_replay_of_a_past_session_is_judged_on_that_session(tmp_path):
    store = IdeaStore(tmp_path / "r.sqlite3", "REPLAY")
    store.initialize()
    past = _idea("past", {**CONTRACT, "expiry": "2026-09-30"}, session=date(2026, 9, 29))
    store.save_ideas([past])
    assert [i["idea_id"] for i in store.ideas()] == ["past"]
