"""Owner 20 Nov 2026 01:06, the Ask panel (T-4254, T-4255, T-4256). SIMULATED rows (no clock, Kite or orders).

* T-4254: 'what to do here sl and target' (no instrument named) was answered with the facts of 6 positions AND 16 live ideas; it
  now answers for the OPEN positions only (ideas only when the question is about ideas), and each position carries the stop
  and the next target with their distance from the price now (rupees and %), and where a moved stop started.
* T-4255: a BANKNIFTY Dec 62700 Call 'active' idea showed stop 1,446.05 equal to its entry 1,446.05 with no word why: the rule
  moves the stop to cost after a favourable run (lifecycle STOP_TO_COST), the status stays ACTIVE; the card and Ask said
  only the number. The stop pair now says why it moved and Ask carries the note.
* T-4256: a protection (hedge) leg's stop is the PAIR's, a level of the protected future (24,810), and its premium targets
  are no facts a trader needs: Ask now serves hedge facts (what it protects, cost, worth now, days to expiry)."""
from __future__ import annotations

from ideas import ask_subject
from ideas.ideas.level_check import stop_pair
from ideas.tests.test_t3808_ask_subject import IDEA, NIFTY_ROW, PAGE_ROW, card, client, view
from shared.contracts.stop_words import stop_note, stop_words

HEDGE_ROW = {"id": "p3", "name": "NIFTY JAN 25000 PE", "symbol": "NIFTY27JAN25000PE", "underlying": "NIFTY", "side": "BUY",
             "qty": 75, "lots": 1, "entry": 483.6, "now": {"price": 261.8, "at": "2026-11-17T04:12:00+00:00", "word": "live"},
             "stop": 24810.0, "target": 630.5, "word": "protection", "stop_of": "pair", "keep": None, "risk": None,
             "hedge": {"group": "hedge:NIFTY:LONG", "role": "PROTECTION", "label": "NIFTY protective put"},
             "file": {"targets": [{"n": 1, "price": 630.5, "hit_at": None}], "expiry": "2027-01-28",
                      "time": {"dte_trading": 28}}}
HEDGE_GROUP = {"id": "hedge:NIFTY:LONG", "label": "NIFTY protective put", "what": "long NIFTY FUT protected by NIFTY JAN 25000 PE",
               "premium_paid": 36270.0, "protection_now": 19635.0, "covered_at": 25000.0, "covered_side": "below"}


def test_a_question_naming_no_instrument_answers_for_the_open_positions_only_not_the_live_ideas():
    c, _ = client(ideas=(IDEA,))
    got = card(c, "what to do here sl and target")
    assert got["subject"] == "own" and set(got["items"]) == {"positions"}
    assert [r["symbol"] for r in got["items"]["positions"]["rows"]] == ["NIFTY26N1725200CE", "PAGEIND26NOV32000CE"]


def test_a_question_about_ideas_still_lists_them_beside_the_positions():
    c, _ = client(ideas=(IDEA,))
    assert set(card(c, "what are my ideas' stop and target")["items"]) == {"positions", "live_ideas"}


def test_with_no_open_position_the_live_ideas_are_the_answer():
    c, _ = client(rows=(), ideas=(IDEA,))
    assert set(card(c, "what to do here sl and target")["items"]) == {"live_ideas"}


def test_each_position_carries_the_distance_of_its_stop_and_next_target_and_where_a_moved_stop_started():
    moved = {**NIFTY_ROW, "stop_first": 80.0}
    rows, _ = ask_subject.position_rows(view(moved, PAGE_ROW))
    nifty, page = rows
    assert nifty["to_stop"] == {"rupees": 24.95, "pct": 16.6}          # now 150.20, stop 125.25 below it
    assert nifty["to_target"] == {"rupees": 18.4, "pct": 12.3}         # next target 168.60 above it
    assert nifty["stop_first"] == 80.0 and "stop_first" not in page
    assert page["to_stop"] == {"rupees": -4.6, "pct": -2.5}            # price 185.00 already under the stop 189.60: passed
    short = {**NIFTY_ROW, "side": "SELL", "stop": 160.0, "target": 120.0}
    row = ask_subject.position_rows(view(short))[0][0]
    assert row["to_stop"]["rupees"] == 9.8 and row["to_target"]["rupees"] == 30.2   # a short: the stop is above, the target below


def test_a_protection_leg_is_served_as_a_hedge_with_no_premium_stop_or_targets():
    served = view(NIFTY_ROW, HEDGE_ROW)
    served["parts"]["open"]["hedges"] = [HEDGE_GROUP]
    rows, _ = ask_subject.position_rows(served)
    hedge = rows[1]
    assert hedge["word"] == "protection" and hedge["targets"] == []
    assert not {"stop", "target", "risk", "keep", "to_stop", "to_target", "stop_first"} & set(hedge)
    assert hedge["protection"] == {"protects": "long NIFTY FUT protected by NIFTY JAN 25000 PE", "covered_at": 25000.0,
                                   "covered_side": "below", "cost": 36270.0, "worth_now": 19635.0, "days_to_expiry": 28,
                                   "expiry": "2027-01-28", "future_stop_level": 24810.0}
    assert "protection" not in rows[0] and rows[0]["stop"] == 125.25


# ---- T-4255 ------------------------------------------------------------------------------------------------------------
def _cost_idea(**over):
    """An ACTIVE option idea whose stop the rule moved to cost (the entry price) at 10:17, as the idea store holds it."""
    idea = {"idea_id": "b62700", "symbol": "BANKNIFTY", "status": "ACTIVE", "side": "BUY", "entry": 1446.05, "stop": 1446.05,
            "targets": [1699.15, 1825.7, 2035.75], "targets_hit": 0,
            "contract": {"tradingsymbol": "BANKNIFTY26DEC62700CE", "display_name": "BANKNIFTY DEC 62700 CE"},
            "exit_state": {"initial_stop": 1160.0},
            "events": [{"type": "NEW_IDEA", "at": "2026-11-19T10:00:00+05:30", "price": 1446.05, "detail": {"stop": 1160.0}},
                       {"type": "STOP_TRAILED", "at": "2026-11-19T10:17:00+05:30", "price": 1545.0,
                        "detail": {"previous_stop": 1160.0, "new_stop": 1446.05, "reason": "STOP_TO_COST"}}]}
    idea.update(over)
    return idea


def test_a_stop_equal_to_the_entry_says_it_was_moved_to_cost_and_from_where():
    pair = stop_pair(_cost_idea())
    assert pair["stop_now"] == 1446.05 and pair["stop_initial"] == 1160.0 and pair["stop_reason"] == "STOP_TO_COST"
    assert stop_note(pair) == "moved to cost (the entry price) from 1,160.00 at 10:17"
    assert stop_words(pair) == "1,446.05 (moved to cost (the entry price) from 1,160.00 at 10:17)"


def test_an_ordinary_trail_step_keeps_its_old_words():
    idea = _cost_idea(stop=1359.3)
    idea["events"][1]["detail"] = {"previous_stop": 1160.0, "new_stop": 1359.3, "reason": "TRAILING"}
    pair = stop_pair(idea)
    assert pair["stop_reason"] is None and stop_note(pair) == "trailed up from 1,160.00 at 10:17"


def test_ask_carries_the_note_beside_the_cost_stop_of_a_live_idea():
    row = ask_subject.idea_rows([_cost_idea()])[0]
    assert row["stop"] == 1446.05 == row["entry"] and row["stop_at_entry"] == 1160.0
    assert row["stop_note"] == "moved to cost (the entry price) from 1,160.00 at 10:17"
    assert row["stop_words"].startswith("1,446.05 (moved to cost")
