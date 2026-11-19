"""T-1292 / T-1355 (reopened live 29 Oct 10:37): the Desk AI explanation said "The data is live" for SWIGGY NOV 185 PE
with no live quote, and "The idea has entered" for TATAELXSI NOV 3850 CE which the Desk shows as "no entry yet"; its
evidence carried "LIVE (shadow: not traded by MarketMind)", which reached the screen. The evidence now carries the
card's real state in plain fields (card_state: entered, quote live / stale / missing with its age) and no internal
trading-mode phrase. SIMULATED ideas and a fake ai; no model, no Kite, no orders."""
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas.explain import card_state, idea_evidence, quote_state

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


# T-3920 (live 17 Nov 2026, Buy MIDCPNIFTY NOV 14375 CE): the AI note said "The entry level was reached, and the idea has
# entered" while the same idea's Trade levels card said "Not triggered yet (paper) · entry 8.7 % away".
ALERTED = {**WATCHING, "idea_id": "sim-a", "status": "ACTIVE", "entry": 127.95, "entry_at": "2026-11-17 10:15:00+05:30",
           "events": [{"type": "NEW_IDEA", "at": "2026-11-17T10:15:00+05:30", "price": 127.95}]}
UNDER = {"state": "LIVE", "bid": 117.5, "ask": 117.7, "ltp": 117.6, "age_s": 2, "as_of": "2026-11-17T11:35:00+05:30"}
AT = {**UNDER, "bid": 128.0, "ask": 128.2, "ltp": 128.1}


def _card(quote):
    """The same idea as the Desk's queue row, with the same quote (the card's Trade levels paper line)."""
    return {"category": "OPTION_IDEA", "liquidity": {"verdict": "OK", **quote},
            "payload": {"kind": "OPTION", "side": "BUY", "price": 127.95, "contract": {**CONTRACT, "lot_size": 120},
                        "detail": {"stop": 111.2, "targets": [158.4]}}}


def test_t3920_the_note_says_not_entered_when_the_card_says_not_triggered():
    from ideas.ideas.desk_action import paper_block
    card_line = paper_block(_card(UNDER))
    assert card_line.startswith("Not triggered yet (paper) · entry 8.7 % away")
    idea = idea_evidence(ALERTED, {"mode": "LIVE"}, UNDER)["idea"]
    state = idea["card_state"]
    assert state["entered"] is False and idea["entered"] is False      # old code: True ("the idea has entered")
    assert state["alert_fired"] is True and state["entry"].startswith("not entered: the alert fired at the entry level 127.95")
    assert "the entry 8.7 % away" in state["entry"] and "not triggered now" in state["entry"]   # the card's own figure
    assert idea["entry_at"].startswith("alert fired at 2026-11-17 10:15")


def test_t3920_the_note_says_entered_when_the_card_says_triggered_and_the_event_decides_without_a_price():
    from ideas.ideas.desk_action import paper_block
    assert paper_block(_card(AT)).startswith("If bought at the trigger")
    assert card_state(ALERTED, AT)["entered"] is True
    assert card_state(ALERTED, MISSING)["entered"] is True          # no price now: the stored entry event decides
    assert card_state(ALERTED, None)["entered"] is True
    assert card_state(WATCHING, AT)["entered"] is False             # a price past the level never enters a watched idea
    assert card_state({**ALERTED, "status": "CLOSED"}, UNDER)["entered"] is True   # a closed idea: what happened stands
    short = {**ALERTED, "side": "SELL"}                             # side-signed: a short is triggered at or below its entry
    assert card_state(short, UNDER)["entered"] is True and card_state(short, AT)["entered"] is False


def test_t3920_a_cached_note_is_written_again_when_the_entry_state_moves():
    from ideas.explain import explanation_outdated, quote_basis
    written = quote_basis(card_state(ALERTED, AT))
    assert written["entered"] is True
    assert explanation_outdated("The idea entered.", written, card_state(ALERTED, UNDER)) == \
        "the card's entry state changed to not entered"
    assert explanation_outdated("The idea entered.", written, card_state(ALERTED, AT)) is None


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

