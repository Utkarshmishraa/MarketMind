"""T-1355 (live 22 Oct, DRREDDY NOV 1220 PE idea 3dfc16e5: WATCHLIST 12:16, IDEA 12:53, no entry): the AI note said
'Confirm the time since entry (12:16 IST)' for an idea that never entered. The evidence now says entered true/false and
gives no entry time unless an entry event (ACTIVATED / NEW_IDEA) fired. SIMULATED ideas; no network, no orders."""
from __future__ import annotations

from orchestrator.desk_ai_router import EXPLAIN_IDEA_Q, _entered
from orchestrator.explain import idea_entered, idea_evidence

CONTRACT = {"tradingsymbol": "DRREDDY26NOV1220PE", "option_type": "PE", "strike": 1220, "expiry": "2026-11-23"}
WAITING = {"idea_id": "sim-1", "symbol": "DRREDDY", "kind": "OPTION", "side": "BUY", "status": "PENDING",
           "entry": 40.5, "entry_at": "2026-10-22T12:16:00+05:30", "contract": CONTRACT,
           "events": [{"type": "WATCHLIST", "at": "2026-10-22T12:16:00+05:30"}, {"type": "IDEA", "at": "2026-10-22T12:53:00+05:30"}]}
ENTERED = {**WAITING, "idea_id": "sim-2", "status": "ACTIVE",
           "events": WAITING["events"] + [{"type": "ACTIVATED", "at": "2026-10-22T13:26:00+05:30"}]}


def test_an_idea_without_an_entry_event_has_no_entry_time_in_the_evidence():
    ev = idea_evidence(WAITING, {"mode": "LIVE"})["idea"]
    assert ev["entered"] is False
    assert ev["entry_at"] == "not entered: the entry level has not been reached"   # old: '2026-10-22T12:16:00+05:30'


def test_an_entered_idea_keeps_its_entry_time():
    ev = idea_evidence(ENTERED, {"mode": "LIVE"})["idea"]
    assert ev["entered"] is True and ev["entry_at"] == "2026-10-22T12:16:00+05:30"


def test_entry_events_are_activated_or_new_idea_only():
    assert not idea_entered(WAITING) and idea_entered(ENTERED)
    assert idea_entered({"events": [{"type": "NEW_IDEA"}]}) and _entered({"events": [{"type": "NEW_IDEA"}]})


def test_the_question_tells_the_ai_to_say_not_entered():
    assert "'entered' is true" in EXPLAIN_IDEA_Q
    assert "otherwise say it has not entered" in EXPLAIN_IDEA_Q
