"""T-178 Trade desk answer checks: an answer about MarketMind's ideas is checked against the evidence it was sent
(figures, stops, the wording guard, no field names). T-2618: the evidence is built the way Ask builds it
(ask.evidence_for over MarketMind's facts) or as the ideas service's Desk sends it; AIAD no longer gathers its own.
SIMULATED data only."""
import json

from aiad.intelligence import ask, trade_desk
from aiad.intelligence.contracts import IntelligenceRequest
from aiad.intelligence.runner import run_intelligence
from aiad.storage.db import connect, migrate

DAY = "2026-10-05"
BLOCKED = {"decision_id": "blocked-1", "decision": "NO_TRADE", "instrument": "SIMULATED", "created_at": f"{DAY}T05:00:00+00:00",
           "risk": {"reasons": ["OPTION_SPREAD_UNAVAILABLE", "PROVIDER_DISAGREEMENT"]}}
IDEA = {"idea_id": "idea-1", "symbol": "SIMULATED", "kind": "EQUITY", "side": "SELL", "status": "ACTIVE",
        "opened_session": DAY, "entry_at": f"{DAY} 10:30:00+05:30", "entry": 544.8, "stop": 569.8, "targets": [531.2],
        "reasons": ["SIMULATED breakdown"], "events": [{"type": "NEW_IDEA", "at": f"{DAY}T10:30:00+05:30", "price": 544.8}]}


def ask_evidence(question: str, items: dict, symbol: str = "SIMULATED") -> dict:
    """Ask's own evidence (ask.evidence_for) over MarketMind's facts."""
    facts = {"symbol": symbol, "as_of": f"{DAY}T05:00:00+00:00", "session": DAY, "items": items}
    return ask.evidence_for(question, ask.subject_of(symbol, facts), facts, [], [])


def desk_evidence(ideas: list[dict], focus: dict | None = None, decisions: list[dict] | None = None) -> dict:
    """The evidence the ideas service's Desk sends (core/ideas/desk_ai_router.py: its own compaction, done in core)."""
    return {"data_mode": trade_desk.LIVE_LABEL, "session": DAY, "is_today": True, "focus": focus,
            "ideas_sample": ideas, "entry_decisions_sample": decisions or []}


def _ctx(question: str, evidence: dict) -> trade_desk.DeskContext:
    return trade_desk.DeskContext(question=question, evidence=evidence)


def test_grounding_flags_figures_that_are_not_in_the_evidence():
    ctx = _ctx("What was the stop?", ask_evidence("What was the stop?", {"idea": IDEA}))
    ok, errors = trade_desk.grounding_check("The stop was 569.8 and the target 531.2.", ctx)
    assert ok.passed and not errors
    bad, errors = trade_desk.grounding_check("The stop was 612.4.", ctx)
    assert not bad.passed and "612.4" in errors[0]


# Review 8 Oct (S4): a STOP_TRAILED event's price is the bar close; the stop it set is detail.new_stop.
TRAILED = {"idea_id": "opt-1", "symbol": "SIMULATED", "kind": "OPTION", "side": "BUY", "status": "CLOSED",
           "entry": 15.2, "stop": 16.5, "initial_stop": 13.1, "targets": [17.7, 19.4],
           "events": [{"type": "NEW_IDEA", "price": 15.2, "detail": {}},
                      {"type": "STOP_TRAILED", "price": 18.9, "detail": {"new_stop": 16.5, "previous_stop": 15.2}},
                      {"type": "STOP_HIT", "price": 16.5, "detail": {}}]}


def test_the_figure_check_rejects_a_bar_close_stated_as_the_stop():
    question = "What happened to the stop?"
    ctx = _ctx(question, ask_evidence(question, {"idea": TRAILED}))
    bad, errors = trade_desk.grounding_check("Idea opt-1's stop was trailed to 18.9 at 11:05.", ctx)
    assert not bad.passed and "18.9" in bad.detail and "bar_close" in errors[-1]
    ok, errors = trade_desk.grounding_check(
        "Idea opt-1's stop was trailed from 15.2 to 16.5 when the candle closed at 18.9; the initial stop was 13.1.",
        ctx)
    assert ok.passed and not errors


def test_runner_rejects_invalid_or_credential_bearing_questions(tmp_path):
    conn = connect(tmp_path / "r.sqlite3")
    migrate(conn)
    short = run_intelligence(IntelligenceRequest(domain="market", task="answer_question",
                                                 context={"question": "?", "evidence": {}}), conn)
    assert short.status == "rejected"
    secret = run_intelligence(IntelligenceRequest(domain="market", task="answer_question",
                                                  context={"question": "What happened?", "evidence": {"api_key": "abc123"}}), conn)
    assert secret.status == "rejected" and "credentials" in " ".join(secret.warnings + [secret.model_dump_json()]).lower()


def test_evidence_with_block_codes_passes_the_credential_filter():
    """Live test 5 Oct: MARKET_SESSION_UNAVAILABLE as a key made the whole question 'contain credentials'."""
    from aiad.intelligence.safety import check_context
    codes = ["MARKET_SESSION_UNAVAILABLE", "OPTION_SPREAD_UNAVAILABLE", "DAILY_RISK_STATE_UNAVAILABLE",
             "MAX_DAILY_LOSS_REACHED", "PROVIDER_DISAGREEMENT"]
    every = {**BLOCKED, "risk": {"reasons": codes}}
    check_context({"question": "Why?", "evidence": ask_evidence("Why?", {"decision": every})})
    check_context({"question": "Why?", "evidence": desk_evidence([IDEA], decisions=[every])})


def test_an_answer_with_a_trade_instruction_is_withheld_with_a_reason(tmp_path):
    """Live 8 Oct (request 447): qwen3:14b wrote 'buy' twice; the UI showed only 'validation failure'."""
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "w.sqlite3")
    migrate(conn)
    bodies: list = []
    question = "Should I take idea-1?"
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question",
                            context={"question": question, "evidence": ask_evidence(question, {"idea": IDEA})}),
        conn, transport=ollama(capture_handler(["Buy idea-1 now.", "Buy it at the open."], bodies)), snap=snap(12),
        providers=["local"])
    assert r.status == "unavailable" and r.result is None
    assert r.withheld and r.withheld["phrase"] == "buy" and "MarketMind never gives trade advice" in r.withheld["reason"]
    assert "the instruction word 'buy'" in json.dumps(bodies[1])
    assert "Never tell the user to buy, sell, enter, exit, go long or go short" in json.dumps(bodies[0])


def test_raw_field_names_become_plain_words_and_figures_stay():
    """Rehearsal 9 Oct: the desk answer said 'no user trades in entry_decisions_sample' and named the key `focus`."""
    out = trade_desk.plain_field_names(
        "There are no user trades in entry_decisions_sample; the `focus` row is NIFTY 22200 CE at 93.6. "
        "Focus on the stop 58.6; r_multiple_now is -0.15 and some_other_key is listed. He said \"hello\".")
    assert "entry_decisions_sample" not in out and "`focus`" not in out and "r_multiple_now" not in out and "_" not in out
    assert "entry decisions sample" in out and "the row you have open is NIFTY" in out and "trade R now is -0.15" in out
    assert "Focus on the stop 58.6" in out and "some other key" in out and '"hello"' in out
    assert "never write the evidence's field names" in trade_desk.SYSTEM


def test_the_runner_returns_the_answer_without_field_names(tmp_path):
    from tests.test_agent import capture_handler
    from tests.test_phase2 import ollama, snap

    conn = connect(tmp_path / "f.sqlite3")
    migrate(conn)
    question = "What is open?"
    r = run_intelligence(
        IntelligenceRequest(domain="market", task="answer_question",
                            context={"question": question, "evidence": ask_evidence(question, {"idea": IDEA})}),
        conn, transport=ollama(capture_handler(["The `focus` row is idea-1; entry_decisions_sample lists blocked-1."], [])),
        snap=snap(12), providers=["local"])
    assert r.status == "ok", r.warnings
    assert r.result["text"] == "The row you have open is idea-1; entry decisions sample lists blocked-1."
