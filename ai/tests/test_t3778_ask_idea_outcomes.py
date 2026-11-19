"""T-3778 (slice 2): Ask how the app's IDEAS turned out, by idea type. The figures are the paper record core pushes in the card
(paper_scores.type_records); the model only words them, every figure is checked against the card, a type under the reporting
minimum carries no average, and when the model gives nothing usable MarketMind's own sentences are built here from the same
figures, labelled as written by code. Fails on the old code: a card with only ``idea_record`` had no evidence, no rules and
no code sentences. SIMULATED figures; the model call is faked (no Ollama)."""
from __future__ import annotations

import pytest

from aiad.intelligence import ask, ask_own, trade_desk
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.storage.db import connect, migrate

QUESTION = "how have my ideas turned out by type"
ENOUGH = {"words": "Staged breakout (option bought)", "ideas": 64, "days": 21, "enough": True, "mean_net_rupees": 412.5,
          "mean_net_r": 0.18}
FEW = {"words": "Gap fade (option bought)", "ideas": 9, "days": 4, "enough": False,
       "note": "Not enough ideas yet to read an average (9 of 30 ideas)."}


def idea_facts(rows=(ENOUGH, FEW)):
    part = {"available": True, "source": "MarketMind paper record", "label": "PAPER RECORD (not your trades)", "min_n": 30,
            "types": len(rows), "rows": list(rows)}
    return {"symbol": None, "subject": "record", "market_symbol": None, "session": "2026-11-19",
            "as_of": "2026-11-19T10:00:05+00:00", "data_mode": "LAST GOOD values", "ai": False, "items": {"idea_record": part}}


def model(text):
    def run(req):
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok",
                                  result={"text": text}, provider="local",
                                  model_path=[ModelExecution(model_id="qwen3:8b", mode="fast", outcome="pass")])
    return run


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_the_idea_record_card_has_its_own_subject_and_rules():
    evidence = ask.evidence_for(QUESTION, None, idea_facts(), [], [])
    assert evidence["own_question"] is True and evidence["idea_record_question"] is True
    assert "record_question" not in evidence and set(evidence["facts"]) == {"idea_record"}
    assert evidence["subject"] == ask_own.IDEA_RECORD_SUBJECT
    prompt = trade_desk.build_prompt(trade_desk.DeskContext(question=QUESTION, evidence=evidence))
    assert prompt.startswith(trade_desk.ASK_SYSTEM + trade_desk.ASK_IDEA_RECORD_RULES)
    assert "PAPER record" in prompt and "never state or estimate one" in prompt


def test_a_checked_model_answer_is_kept_and_labelled_ai(conn):
    text = ("This is the app's paper record, not your own trades. Staged breakout (option bought) has 64 ideas over 21 days, "
            "averaging Rs 412.50 per lot after costs. Gap fade (option bought) has 9 ideas, which is not enough to read an average yet.")
    out = ask.answer(conn, "mia", QUESTION, idea_facts(), run=model(text))
    assert out["available"] and out["provider"]["label"].startswith("Local AI") and out["withheld"] is None
    assert len(out["sentences"]) == 3


def test_an_average_the_record_does_not_hold_is_never_shown_the_code_sentences_say_not_enough(conn):
    invented = "Your gap fade ideas average Rs 777 per lot, a strong edge."      # no such figure in the card
    out = ask.answer(conn, "mia", QUESTION, idea_facts(), run=model(invented))
    assert out["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS) and out["withheld"] is None
    assert out["sentences"] == [
        "Staged breakout (option bought): 64 ideas, over 21 days, on average Rs 412.50 per lot (+0.18 R) after costs.",
        "Gap fade (option bought): 9 ideas, over 4 days, Not enough ideas yet to read an average (9 of 30 ideas)."]
    assert not any("777" in s or "edge" in s for s in out["sentences"])


def test_no_model_answer_still_gives_the_figures_by_code(conn):
    out = ask.answer(conn, "mia", QUESTION, idea_facts(), run=model(""))
    assert out["provider"] == ask_own.code_provider(ask_own.NO_ANSWER)
    assert out["sentences"][0].startswith("Staged breakout (option bought): 64 ideas")


def test_an_idea_record_that_could_not_be_read_has_no_sentences_of_its_own():
    assert ask_own.template_sentences({"idea_record": {"available": False, "reason": "not available: ledger not built"}}) == []
