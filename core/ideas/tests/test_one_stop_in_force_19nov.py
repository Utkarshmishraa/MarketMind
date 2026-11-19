"""Owner 19 Nov 2026 (live check 11:xx, BANKNIFTY DEC 62400 CE): Ask said the stop was 1,359.30 (trailed) while the Ideas card
said 1,167.30 and "No longer takeable". An idea stores two stops (the stop at entry, exit_state.initial_stop, and the stop in
force, idea.stop, moved by each STOP_TRAILED / target hit). ONE function (ideas/level_check.stop_pair) reads them and every
surface says the stop in force once, with where it started: the Ideas card (numbers, case levels, facts, Charts link), the
alert rail card, Ask and the AI note's evidence.

Fails on the old code: the card read the event's own stop (the stop at entry) and Ask the stored stop. SIMULATED values
(no clock, Kite or orders)."""
from __future__ import annotations

import copy

from ideas import ask_evidence_router, ask_subject, desk_view, desk_view_kinds, desk_view_words, explain
from ideas.ideas import desk_action, monitor_cards
from ideas.ideas.level_check import stop_pair
from shared.contracts.stop_words import stop_note, stop_words
from ideas.tests.test_owner_16nov_ideas_by_kind import option

INITIAL, TRAILED = 1167.30, 1359.30


def _idea(**over) -> dict:
    """The BANKNIFTY DEC 62400 CE idea as the store holds it at 11:xx: entry 10:00, the stop trailed at 10:17."""
    idea = {"idea_id": "c32b5f25f3db02e2", "symbol": "BANKNIFTY", "status": "ACTIVE", "side": "BUY", "entry": 1414.95,
            "stop": TRAILED, "targets": [1662.6, 1786.45, 1991.95], "targets_hit": 0, "family": "STAGED_BREAKOUT",
            "contract": {"tradingsymbol": "BANKNIFTY26DEC62400CE", "display_name": "BANKNIFTY DEC 62400 CE"},
            "exit_state": {"initial_stop": INITIAL, "peak": 1545.05},
            "events": [{"type": "NEW_IDEA", "at": "2026-11-19T10:00:00+05:30", "price": 1414.95, "detail": {"stop": INITIAL}},
                       {"type": "STOP_TRAILED", "at": "2026-11-19T10:17:00+05:30", "price": 1545.05,
                        "detail": {"previous_stop": INITIAL, "new_stop": TRAILED}}]}
    idea.update(over)
    return idea


def _card(**over) -> dict:
    """The Ideas card's row: the NEW_IDEA event's payload carries the stop at entry (the old card read it as THE stop)."""
    item = option("E1", "BANKNIFTY")
    item["payload"]["idea_id"] = "c32b5f25f3db02e2"
    item["payload"]["detail"]["stop"] = INITIAL
    item["payload"]["detail"]["targets"] = [1662.6, 1786.45, 1991.95]
    item["payload"]["price"] = 1414.95
    item.update(over)
    return item


# ---------------------------------------------------------------------------------------------------- the one function
def test_the_two_stops_of_the_banknifty_idea():
    pair = stop_pair(_idea())
    assert (pair["stop_now"], pair["stop_initial"], pair["stop_trailed"]) == (TRAILED, INITIAL, True)
    assert pair["stop_moved_at"] == "2026-11-19T10:17:00+05:30" and pair["ended_at"] is None
    assert stop_words(pair) == "1,359.30 (trailed up from 1,167.30 at 10:17)"
    assert stop_note(pair) == "trailed up from 1,167.30 at 10:17"


def test_an_idea_that_never_trailed_shows_only_its_stop():
    pair = stop_pair(_idea(stop=INITIAL, events=_idea()["events"][:1]))
    assert (pair["stop_now"], pair["stop_initial"], pair["stop_trailed"], pair["stop_moved_at"]) == (INITIAL, INITIAL, False, None)
    assert stop_words(pair) == "1,167.30" and stop_note(pair) == ""


def test_an_ended_idea_shows_its_final_stop_and_when_it_ended():
    events = [*_idea()["events"],
              {"type": "TARGET_2_HIT", "at": "2026-11-19T13:49:00+05:30", "detail": {"new_stop": 1662.6}},
              {"type": "TIME_EXIT", "at": "2026-11-19T15:40:00+05:30", "detail": {"reason": "PLAN_EXIT"}}]
    pair = stop_pair(_idea(status="CLOSED", stop=1759.95, events=events))
    assert (pair["stop_now"], pair["stop_initial"]) == (1759.95, INITIAL)
    assert pair["stop_moved_at"] == "2026-11-19T13:49:00+05:30" and pair["ended_at"] == "2026-11-19T15:40:00+05:30"
    assert stop_words(pair) == "final stop 1,759.95 (trailed up from 1,167.30 at 13:49 · ended at 15:40)"


def test_a_voided_event_never_moves_the_stop_and_the_first_trail_names_the_stop_at_entry_when_nothing_else_does():
    voided = {"type": "STOP_TRAILED", "at": "2026-11-19T10:30:00+05:30", "void_reason": "premature", "detail": {}}
    idea = _idea(exit_state={}, events=[{"type": "STOP_TRAILED", "at": "2026-11-19T10:17:00+05:30",
                                         "detail": {"previous_stop": INITIAL, "new_stop": TRAILED}}, voided])
    pair = stop_pair(idea)
    assert pair["stop_initial"] == INITIAL and pair["stop_moved_at"] == "2026-11-19T10:17:00+05:30"


# ------------------------------------------------------------------------------------------------------- the Ideas card
def _stamped(item: dict, idea: dict) -> dict:
    """The monitor build's stamp (monitor_cards._stamp_stops) from a store that holds the idea."""
    class Store:
        def ideas_by_id(self, ids):
            return {i: copy.deepcopy(idea) for i in ids if i == idea["idea_id"]}
    monitor_cards._stamp_stops(Store(), {"items": [item]})
    return item


def test_the_stamp_reads_the_idea_as_stored():
    item = _stamped(_card(), _idea())
    assert item["stop_pair"]["stop_now"] == TRAILED and item["stop_pair"]["stop_initial"] == INITIAL
    assert item["stop_pair"]["note"] == "trailed up from 1,167.30 at 10:17"


def test_an_unreadable_store_leaves_the_card_on_its_own_event_stop():
    class Broken:
        def ideas_by_id(self, ids):
            raise OSError("locked")
    item = _card()
    monitor_cards._stamp_stops(Broken(), {"items": [item]})
    assert "stop_pair" not in item
    assert desk_action.stop_shown(item) == (INITIAL, "1,167.30", "")


def test_the_card_headline_is_the_stop_in_force_with_where_it_started():
    item = _stamped(_card(), _idea())
    row = desk_view.idea_row(item, "items")
    assert {"name": "Stop", "value": "1,359.30"} in row["numbers"]
    stop_level = next(x for x in row["case"]["levels"] if x["key"] == "stop")
    assert stop_level["value"] == "1,359.30" and stop_level["sub"] == "trailed up from 1,167.30 at 10:17"
    facts = desk_view_kinds.option_facts(row, item, desk_view_words.plain)
    assert {"name": "Stop", "value": "1,359.30 (trailed up from 1,167.30 at 10:17)"} in facts
    assert row["case"]["chart"]["stop"] == TRAILED
    assert "1,167.30" not in [n["value"] for n in row["numbers"]]


def test_a_card_whose_idea_never_trailed_shows_only_its_stop():
    item = _stamped(_card(), _idea(stop=INITIAL, events=_idea()["events"][:1]))
    row = desk_view.idea_row(item, "items")
    assert {"name": "Stop", "value": "1,167.30"} in row["numbers"]
    assert {"name": "Stop", "value": "1,167.30"} in desk_view_kinds.option_facts(row, item, desk_view_words.plain)
    assert next(x for x in row["case"]["levels"] if x["key"] == "stop")["sub"] == "premium"


def test_the_risk_and_reward_stay_on_the_stop_at_entry():
    """R:R and the loss for one lot are the idea's risk at entry: the trailed stop never rewrites them."""
    lv = desk_action.levels_of(_stamped(_card(), _idea()))
    assert lv["stop"] == INITIAL


def test_an_ended_idea_on_its_card_says_final_stop_and_when_it_ended():
    events = [*_idea()["events"], {"type": "TIME_EXIT", "at": "2026-11-19T15:40:00+05:30", "detail": {}}]
    item = _stamped(_card(), _idea(status="CLOSED", stop=1759.95, events=events))
    assert desk_action.stop_shown(item)[1] == "final stop 1,759.95 (trailed up from 1,167.30 at 10:17 · ended at 15:40)"


def test_the_rail_card_reads_the_same_stop():
    item = _stamped(_card(), _idea())
    card = desk_action._alert_card(item)
    assert card["payload"]["detail"]["stop"] == TRAILED and card["stop_note"] == "trailed up from 1,167.30 at 10:17"


# -------------------------------------------------------------------------------------------------------------- Ask
def test_ask_says_the_same_stop_as_the_card():
    row = ask_subject.idea_rows([_idea(status="ACTIVE")])[0]
    assert row["stop"] == TRAILED and row["stop_at_entry"] == INITIAL
    assert row["stop_words"] == "1,359.30 (trailed up from 1,167.30 at 10:17)"
    part = ask_evidence_router.idea_part([_idea()], "BANKNIFTY")
    assert part["stop"] == TRAILED and part["stop_at_entry"] == INITIAL and part["stop_words"] == row["stop_words"]
    card = desk_action.stop_shown(_stamped(_card(), _idea()))
    assert (row["stop"], row["stop_words"]) == card[:2]


def test_ask_names_one_stop_for_an_idea_that_never_trailed():
    part = ask_evidence_router.idea_part([_idea(stop=INITIAL, events=_idea()["events"][:1])], "BANKNIFTY")
    assert part["stop"] == INITIAL and part["stop_at_entry"] is None and part["stop_words"] == "1,167.30"


# ---------------------------------------------------------------------------------------------- the AI note's evidence
def test_the_ai_note_evidence_is_built_from_the_same_pair():
    slim = explain.idea_evidence(_idea(), {})["idea"]
    assert (slim["initial_stop"], slim["current_stop"], slim["stop_moved_at"]) == (INITIAL, TRAILED, "2026-11-19T10:17:00+05:30")
    assert not hasattr(explain, "initial_stop")   # the second picker of the stop at entry is gone
