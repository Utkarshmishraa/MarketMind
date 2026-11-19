"""T-3778 (slice): Ask about your own RECORD by kind. The figures are the trades service's record read (core pushes them in
the card, as it does the open positions); the model only words them, every figure of its answer is checked against the card
(grounding), a kind under the reporting minimum carries no rate, and when the model gives nothing usable MarketMind's own
sentences are built here from the same figures, labelled as written by code. Fails on the old code: a card of subject
"record" had no evidence, no rules and no code sentences. SIMULATED figures; the model call is faked."""
from __future__ import annotations

import pytest

from aiad.intelligence import ask, ask_own, trade_desk
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.storage.db import connect, migrate

QUESTION = "what is my win rate on index calls"
ALL = {"words": "All your closed trades", "trades": 41, "wins": 19, "losses": 22, "net_total": -4210.5, "avg_net": -102.7,
       "worst_loss": 3100.0, "enough": True, "win_rate": 0.4634}
CALLS = {"words": "Index calls bought", "trades": 12, "wins": 7, "losses": 5, "net_total": 1830.25, "enough": False,
         "note": "Not enough trades yet to read a rate (12 of 30 trades)."}


def record_facts(rows=(ALL, CALLS), accounts=None):
    part = {"available": True, "source": "Trades service: your own closed trades by kind", "as_of": "2026-11-19T10:00:00+00:00",
            "label": "Your own record: what your closed trades did, after charges.", "min_n": 30,
            "accounts": accounts or [{"trades": 41, "rows": list(rows)}]}
    return {"symbol": None, "subject": "record", "market_symbol": None, "session": "2026-11-19",
            "as_of": "2026-11-19T10:00:05+00:00", "data_mode": "LAST GOOD values", "ai": False, "items": {"record": part}}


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


def test_the_record_card_is_its_own_evidence_with_the_record_rules():
    evidence = ask.evidence_for(QUESTION, None, record_facts(), [], [])
    assert evidence["own_question"] is True and evidence["record_question"] is True
    assert evidence["subject"] == ask_own.RECORD_SUBJECT and set(evidence["facts"]) == {"record"}
    prompt = trade_desk.build_prompt(trade_desk.DeskContext(question=QUESTION, evidence=evidence))
    assert prompt.startswith(trade_desk.ASK_SYSTEM + trade_desk.ASK_RECORD_RULES)
    assert "never state or estimate one" in prompt and "positions" not in evidence["facts"]


def test_a_checked_model_answer_is_kept_and_labelled(conn):
    text = ("Across all 41 closed trades you won 19 and lost 22, 46% won, and the net after charges is -Rs 4,210.50. "
            "Index calls bought have 12 trades with 7 won, but there are not enough trades yet to read a rate.")
    out = ask.answer(conn, "mia", QUESTION, record_facts(), run=model(text))
    assert out["available"] and out["provider"]["label"].startswith("Local AI") and out["withheld"] is None
    assert out["retrieval"]["used"] is False


def test_a_rate_the_record_does_not_hold_is_never_shown_the_code_sentences_say_not_enough(conn):
    invented = "Your index calls won 58% of 12 trades, which is a good edge."      # no such figure in the card
    out = ask.answer(conn, "mia", QUESTION, record_facts(), run=model(invented))
    assert out["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS) and out["withheld"] is None
    assert out["sentences"] == [
        "All your closed trades: 41 trades, 19 won and 22 lost, -Rs 4,210.50 net after charges, win rate 46%.",
        "Index calls bought: 12 trades, 7 won and 5 lost, Rs 1,830.25 net after charges, "
        "Not enough trades yet to read a rate (12 of 30 trades)."]
    assert not any("58" in s or "edge" in s for s in out["sentences"])


def test_no_model_answer_still_gives_the_figures_by_code_and_two_accounts_are_named(conn):
    accounts = [{"account": "Account A", "trades": 41, "rows": [ALL]}, {"account": "Account B", "trades": 12, "rows": [CALLS]}]
    out = ask.answer(conn, "mia", QUESTION, record_facts(accounts=accounts), run=model(""))
    assert out["provider"] == ask_own.code_provider(ask_own.NO_ANSWER)
    assert out["sentences"][0].startswith("Account A, All your closed trades: 41 trades")
    assert out["sentences"][1].startswith("Account B, Index calls bought: 12 trades")


def test_a_record_that_could_not_be_read_has_no_sentences_of_its_own():
    """core sends no card to the model then (ideas.ask_evidence_router.needs_ai); here the code path stays empty too."""
    assert ask_own.template_sentences({"record": {"available": False, "reason": "not available: trades service failed"}}) == []
    assert ask_own.template_sentences({"record": {"available": True, "accounts": []}}) == []
