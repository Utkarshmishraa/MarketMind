"""T-3460 (13 Nov 2026: NEW_IDEA RADICO 4650 CE; the owner bought RADICO26NOV4750CE, budget): the idea's taken status
and the paper vs real comparison credit a trade on a nearby strike of the idea's option, labelled as another strike,
and never price that other strike's fill against the idea. SIMULATED ideas and positions; fixed times; no network."""
from __future__ import annotations

from datetime import date, datetime

from ideas import alert_review
from ideas.ideas import personal_match
from shared.session import IST

DAY = date(2026, 11, 13)
RULE = {"max_steps": 2, "fallback_step_pct": 1.0, "steps": {}}
LABEL = "from the RADICO 4650 CE idea, other strike (4750)"


def _at(hhmm: str) -> str:
    return datetime.combine(DAY, datetime.strptime(hhmm, "%H:%M").time(), IST).isoformat()


def _idea(idea_id="radico", symbol="RADICO26NOV4650CE") -> dict:
    return {"idea_id": idea_id, "kind": "OPTION", "side": "BUY", "contract": {"tradingsymbol": symbol},
            "events": [{"type": "NEW_IDEA", "at": _at("09:50")}]}


def _pos(pid="p1", symbol="RADICO26NOV4750CE", opened="09:54") -> dict:
    return {"id": pid, "tradingsymbol": symbol, "side": "BUY", "opened_at": _at(opened), "entry_price": 82.0}


def test_a_nearby_strike_trade_marks_the_idea_taken_with_its_label():
    m = personal_match.match([_idea()], [_pos()], DAY, RULE)["radico"]
    assert (m["state"], m["position_id"], m["nearby_label"]) == ("MATCHED", "p1", LABEL)
    assert personal_match.taken(None, m) is True
    assert personal_match.match([_idea()], [_pos()], DAY)["radico"]["state"] == "NONE"   # old behaviour, no rule
    far = personal_match.match([_idea()], [_pos(symbol="RADICO26NOV4900CE")], DAY, RULE)["radico"]
    assert far["state"] == "NONE"


def test_a_position_held_by_an_idea_on_its_own_contract_is_never_credited_twice():
    ideas = [_idea("near"), _idea("exact", "RADICO26NOV4750CE")]
    m = personal_match.match(ideas, [_pos()], DAY, RULE)
    assert m["exact"]["state"] == "MATCHED" and "nearby_label" not in m["exact"]
    assert m["near"]["state"] == "NONE"


def test_paper_vs_real_never_prices_the_other_strike_against_the_idea():
    row = {"idea_id": "radico", "kind": "OPTION", "symbol": "RADICO", "side": "BUY", "tradingsymbol": "RADICO26NOV4650CE"}
    found = {"links": {}, "events": {"radico": [{"event_id": "e1", "type": "NEW_IDEA", "at": _at("09:50")}]},
             "notify": {"e1": 1}}
    trades = [{"id": "p1", "tradingsymbol": "RADICO26NOV4750CE", "side": "BUY", "entry_at": _at("09:54"),
               "entry_price": 82.0}]
    m = alert_review.trade_matches([row], found, DAY, trades)["radico"]
    assert m["state"] == "MATCHED" and m["nearby_label"] == LABEL and m["entry_price"] is None


def test_the_day_review_card_carries_a_derived_nearby_take_with_its_label():
    from ideas import day_review
    m = personal_match.match([_idea()], [_pos()], DAY, RULE)["radico"]
    own = day_review.own_trade({"journal": {"link": None, "personal_match": m, "taken": personal_match.taken(None, m)}})
    assert own is not None and own["taken"] is True and own["match"]["nearby_label"] == LABEL
    none = personal_match.match([_idea()], [], DAY, RULE)["radico"]
    assert day_review.own_trade({"journal": {"link": None, "personal_match": none, "taken": False}}) is None
