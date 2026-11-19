"""T-1292 / T-1355 (reopened live 29 Oct 10:37): Desk explanations said "The data is live" for SWIGGY NOV 185 PE with no
live quote, and "The idea has entered" for TATAELXSI NOV 3850 CE which the Desk shows as "no entry yet". core's evidence
carries the explained idea's card_state; an answer that contradicts it fails validation, the model is asked again with
the reason, and a contradicting answer is never returned. SIMULATED evidence, a fake local model (no real LLM)."""
from __future__ import annotations

import json

from aiad.intelligence import trade_desk
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.storage.db import connect, migrate

QUESTION = ("In three short parts with these exact headings - 'Why it fired:', 'What to check:', 'Data quality:' - "
            "describe this idea from the evidence only.")


def evidence(entered: bool, quote: str, quote_words: str) -> dict:
    """Shaped like core's ideas.explain.idea_evidence + card_state (SIMULATED values)."""
    return {"note": "One trade idea. MarketMind never places orders.",
            "idea": {"idea_id": "sim-1", "symbol": "SIMTATA", "kind": "OPTION", "status": "WATCHLIST",
                     "direction": "bullish view (a call option)", "data_mode": "LIVE session", "entered": entered,
                     "entry": 120.5, "card_state": {"entered": entered, "entry": "not entered: plan levels only, no "
                                                    "entry yet" if not entered else "entered", "quote": quote,
                                                    "quote_age_s": None, "quote_words": quote_words}},
            "review": {"mode": "LIVE"}}


NOT_ENTERED_MISSING = evidence(False, "missing", "no live quote for this option right now: no quote read")


def check(answer: str, ev: dict) -> list[str]:
    return trade_desk.card_state_check(answer, ev)[1]


def test_an_entry_claim_on_a_never_entered_idea_fails():
    live_answer = "Why it fired: The idea has entered, and the time since entry is not specified."   # live 29 Oct
    assert any("has NOT entered" in e for e in check(live_answer, NOT_ENTERED_MISSING))
    assert any("has NOT entered" in e for e in check("It is part of the active trade list. No live quote.",
                                                     NOT_ENTERED_MISSING))
    ok = "Why it fired: watch-listed; it has not entered, no entry yet. Data quality: no live quote for this option."
    assert check(ok, NOT_ENTERED_MISSING) == []
    entered = evidence(True, "live", "the option has a live quote (2 seconds old)")
    assert check("The idea has entered. The data is live.", entered) == []


def test_live_claim_without_a_quote_fails_and_the_gap_must_be_named():
    said_live = "Data quality: The data is live. It has not entered."                               # live 29 Oct
    errors = check(said_live, NOT_ENTERED_MISSING)
    assert any("do not call the data live" in e for e in errors)
    assert any("say so in the data quality part" in e for e in errors)          # the missing quote is not named
    assert any("nothing is missing" in e for e in check("Nothing is missing. The quote is missing.", NOT_ENTERED_MISSING))
    stale = evidence(False, "stale", "the option's last quote is stale (413 seconds old)")
    assert check("Data quality: the quote is stale (413 seconds old). Not entered.", stale) == []
    assert any("stale" in e for e in check("Data quality: it has not entered.", stale))
    assert check("Data quality: the price is 31.2.", evidence(False, "not an option", "a stock idea")) == []


def test_only_the_explained_idea_is_checked_not_a_day_question():
    day = {"focus": NOT_ENTERED_MISSING, "data_mode": "LIVE"}                  # an ask about the session
    assert check("RELIANCE has entered today; the data is live.", day) == []


def test_the_desk_runner_asks_again_with_the_reason_and_never_returns_a_contradicting_answer(tmp_path):
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "c.sqlite3")
    migrate(conn)
    req = IntelligenceRequest(domain="market", task="answer_question",
                              context={"question": QUESTION, "evidence": NOT_ENTERED_MISSING})
    wrong = "Why it fired: The idea has entered. Data quality: The data is live."
    bodies: list = []
    bad = run_intelligence(req, conn, transport=ollama(capture_handler([wrong] * 4, bodies)), snap=snap(12),
                           providers=["local"])
    assert bad.status == "unavailable" and bad.result is None
    assert "has NOT entered" in json.dumps(bodies[1]) and "card_state" in json.dumps(bodies[0])
    good = ("Why it fired: watch-listed. What to check: it has not entered, no entry yet. "
            "Data quality: no live quote for this option right now.")
    fixed = run_intelligence(req, conn, transport=ollama(capture_handler([wrong, good], [])), snap=snap(12),
                             providers=["local"])
    assert fixed.status == "ok", fixed.warnings
    assert fixed.result["text"] == good
    assert any(c.name == "matches_card_state" and c.passed for c in fixed.validation.checks)


def priced(prices: dict | None) -> dict:
    ev = evidence(False, "live", "the option has a live quote (1 seconds old)")
    if prices is not None:
        ev["idea"]["card_state"].update(quote_prices=prices, quote_as_of="13:35:00 IST")
    return ev


def test_t2671_a_premium_figure_other_than_the_cards_fails():
    """Live 2 Nov (MAZDOCK 1760 CE): 'the data is live with last price 40.95' while the card showed 49.8 passed."""
    card = priced({"bid": 49.7, "ask": 49.9, "ltp": 49.8})
    errors = check("Data quality: The data is live with last price 40.95.", card)
    assert errors and "ltp 49.8" in errors[0] and "13:35:00 IST" in errors[0]
    assert check("Data quality: live quote, LTP Rs 41 and bid 40.9.", card)
    assert check("Data quality: live quote, last price 49.8 (bid 49.7, ask 49.9) as of 13:35:00 IST.", card) == []
    assert check("What to check: entry 120.5, stop 100. Data quality: live quote.", card) == []   # plan levels


def test_t2671_no_premium_figure_may_be_stated_when_the_card_has_no_price():
    assert check("Data quality: live quote, last price 40.95.", priced(None))


def test_t4155_the_retry_reason_does_not_say_no_entry_yet_for_an_idea_whose_alert_fired():
    """T-4155: the retry said 'has no entry yet' even when the card's own state is 'the alert fired at the entry level, the
    entry is not triggered now', so a correct answer was pushed towards a statement the card does not make. The reason
    names the card's own words instead."""
    fired = evidence(False, "live", "the option has a live quote (1 seconds old)")
    fired["idea"]["card_state"]["entry"] = ("not entered: the alert fired at the entry level 120.50, the price now is "
                                            "118.00 (under it, the entry 2.1 % away), so the entry is not triggered now")
    errors = check("Why it fired: the idea has entered.", fired)
    assert errors and "has no entry yet" not in errors[0] and "card_state.entry" in errors[0]
    assert "the alert fired at the entry level" in errors[0]
