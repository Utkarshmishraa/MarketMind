"""T-4070 (owner 17 Nov 2026): the Strategy idea card explains itself, top to bottom: name in market words, one sentence on
what it earns and loses on, why it was proposed now, the payoff picture at expiry, the legs, the money (an uncapped loss
said in words), what could go wrong, the exit plan, the evidence, and nothing cut with an ellipsis. Fixed clock and
fixture chain of test_t3612 (SIMULATED). Old behaviour: lines only, cut with an ellipsis, no sections."""
from __future__ import annotations

import pytest

from ideas.ideas.strategy_ideas import card as card_mod
from ideas.tests import test_t3612_multileg_alert as t3612
from shared.contracts import strategy_math as sm

KEYS = ["name", "expiry", "label", "structure", "what_it_is", "earns_loses", "why_now", "payoff", "legs", "money", "risks",
        "exit_plan", "evidence", "never_an_order"]


def _idea(name="IRON_CONDOR", **extra):
    return {**t3612._attached(name), "trend": 1, **extra}


def test_every_section_of_the_card_is_present_in_the_order_the_owner_asked():
    sec = card_mod.card(_idea())["sections"]
    assert list(sec) == KEYS
    assert sec["name"] == "NIFTY iron condor" and sec["label"] == "Strategy idea, not certified"
    assert sec["earns_loses"].startswith("Earns if NIFTY stays between ") and "loses outside them" in sec["earns_loses"]
    assert "today's trend up" in sec["why_now"] and "at-the-money volatility" in sec["why_now"] and "IST" in sec["why_now"]
    assert [l["side"] for l in sec["legs"]] == ["Buy", "Sell", "Sell", "Buy"] or len(sec["legs"]) == 4
    assert all(l["strike"] and l["price"] and l["quantity"] == l["lots"] * 75 for l in sec["legs"])
    assert all(l["quoted_at"] for l in sec["legs"])                          # each price says when it was quoted
    assert sec["money"]["max_loss"] > 0 and sec["money"]["loss_capped"] and sec["money"]["margin"] == 110000.0
    assert sec["money"]["share_of_room_pct"] == round(sec["money"]["max_loss"] / 20000.0 * 100)
    assert any(x.startswith("Stop:") for x in sec["exit_plan"]) and any("Last day to hold" in x or "Time limit" in x for x in sec["exit_plan"])
    assert sec["evidence"]["words"].startswith("Not tested") and "never places an order" in sec["never_an_order"]


def test_the_payoff_picture_is_the_exact_payoff_with_its_breakevens_and_the_price_now():
    idea = _idea()
    pay = card_mod.card(idea)["sections"]["payoff"]
    assert pay["spot"] == idea["spot"] and pay["breakevens"] == idea["breakevens"]
    pnl = {p["spot"]: p["pnl"] for p in pay["points"]}
    for be in idea["breakevens"]:
        assert abs(pnl[round(be, 2)]) < 0.01                                  # the curve crosses zero at each break-even
    assert max(pnl.values()) == pytest.approx(idea["max_profit"], abs=0.01)
    assert min(pnl.values()) == pytest.approx(-idea["max_loss"], abs=0.01)


def test_an_uncapped_loss_is_said_in_words_not_left_blank():
    idea = _idea()
    idea = {**idea, "template": "LONG_STRADDLE", "max_loss": sm.UNLIMITED}
    sec = card_mod.card(idea)["sections"]
    assert sec["money"]["max_loss"] == "not capped" and sec["money"]["loss_capped"] is False
    assert sec["money"]["share_of_room_pct"] is None
    assert any("not capped" in line for line in card_mod.card(idea)["lines"])
    short = {**idea, "template": "SHORT_STRANGLE", "max_loss": sm.UNLIMITED}
    assert "not capped" in card_mod.shape_risk(short)
    assert card_mod.card(short)["sections"]["earns_loses"].endswith("The loss is not capped.")


def test_no_line_is_cut_with_an_ellipsis_a_long_one_wraps_at_a_word():
    long = "Event before expiry: " + " ".join(f"word{i}" for i in range(40))
    wrapped = card_mod._wrap(long)
    assert len(wrapped) > 1 and all(len(x) <= card_mod.LINE_MAX for x in wrapped) and " ".join(wrapped) == long
    c = card_mod.card({**_idea(), "events": {"state": "EVENT_IN_WINDOW", "events": [
        {"kind": "X", "date": "2026-11-20", "label": "A very long scheduled event name " * 5}]}})
    every = c["lines"] + c["risks"] + c["sections"]["risks"] + c["sections"]["exit_plan"]
    assert not any("…" in x for x in every) and all(len(x) <= card_mod.LINE_MAX for x in every)
    assert "very long scheduled event name" in " ".join(c["risks"])


def test_a_new_structure_card_names_itself_and_says_its_view():
    for name, words in (("LONG_STRANGLE", "long strangle"), ("IRON_BUTTERFLY", "iron butterfly"),
                        ("LONG_CALL_BUTTERFLY", "long call butterfly")):
        c = card_mod.card({**_idea(), "template": name})
        assert c["label"] == f"Strategy idea · NIFTY {words}" and c["sections"]["structure"] == name
        assert c["sections"]["what_it_is"]
