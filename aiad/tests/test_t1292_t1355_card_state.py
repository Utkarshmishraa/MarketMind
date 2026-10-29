"""T-1292 / T-1355 (reopened live 29 Oct 10:37): Desk explanations said "The data is live" for SWIGGY NOV 185 PE with no
live quote, and "The idea has entered" for TATAELXSI NOV 3850 CE which the Desk shows as "no entry yet". MIA's evidence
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
    """Shaped like MIA's orchestrator.explain.idea_evidence + card_state (SIMULATED values)."""
    return {"note": "One MIA trade idea. MarketMind never places orders.",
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
