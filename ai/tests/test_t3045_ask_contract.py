"""T-3045 Ask MarketMind about a contract: the prompt gets the contract's facts and the two paths' rules, a gap is named in
one code-written line (old code: the answer repeated 'no X available' sentence by sentence) and advice wording never
passes. SIMULATED facts; no model."""
from __future__ import annotations

from aiad.intelligence import ask, trade_desk
from aiad.intelligence.safety import forbidden_content
from tests.test_t2450_ask import answer_with, auth, svc  # noqa: F401 - fixture
from aiad.api import app as api_app

CONTRACT = "SIMSTOCK26NOV77CE"
FACTS = {
    "symbol": "SIMSTOCK", "contract": CONTRACT, "contract_name": "SIMSTOCK NOV 77 CE", "as_of": "2026-11-06T04:40:00+00:00",
    "data_mode": "LIVE session", "session": "2026-11-06",
    "items": {
        "position": {"available": True, "held": True, "entry": 2.48, "last": 1.57, "pnl_rupees": -8440.25, "pnl_pct": -36.69,
                     "stop_in_force": 1.95, "stop_state": "traded through", "stop_touched_at": "2026-11-06T03:46:16+00:00"},
        "contract": {"available": True, "last": 1.57, "bid": 1.55, "ask": 1.6, "spread_pct": 3.17, "iv_pct": 41.2,
                     "not_read": ["change in open interest"], "quote_reason": "SIM"},
        "paths": {"available": True, "one_more_session": {"decay_rupees": -1113.0, "calendar_days": 3},
                  "closing_now": {"price": 1.55, "net_result_rupees": -8700.5}},
        "arithmetic": {"available": True, "break_even_at_expiry": 79.48, "stop_underlying_level": 76.8},
        "price": {"available": True, "last": 75.93},
        "levels": {"available": False, "reason": "not available: no option levels for this symbol"},
        "trend": {"available": False, "reason": "not available: no market trend read for this symbol"},
        "news": {"available": False, "reason": "no stored story about this yet", "stories": []},
    },
}
QUESTION = f"{CONTRACT} exit or hold for a day more to recover?"
GOOD = ("You entered at 2.48 and the last price is 1.57. The stop 1.95 was traded through. "
        "Holding one more session costs about 1113 rupees of decay. Closing today gives a result of -8700.5 rupees after charges. "
        "No option levels are available. Market trend is not available. There is no stored story available. News is not read yet.")


def test_a_gap_sentence_is_only_a_sentence_with_no_figure_of_its_own():
    assert ask.is_gap_sentence("Market trend is not available.")
    assert ask.is_gap_sentence("No option levels are available for this symbol.")
    assert ask.is_gap_sentence("The evidence does not contain a backtest.")
    assert not ask.is_gap_sentence("The bid is 1.55, and open interest change is not available.")
    assert not ask.is_gap_sentence("There is no result date before expiry.")
    assert not ask.is_gap_sentence("The last price is 1.57.")


def test_the_prompt_gets_the_contract_facts_the_two_paths_and_only_the_names_of_the_gaps():
    evidence = ask.evidence_for(QUESTION, "SIMSTOCK", FACTS, [], [])
    assert CONTRACT in evidence["subject"] and evidence["contract_question"] is True
    assert evidence["facts"]["position"]["entry"] == 2.48 and evidence["facts"]["paths"]["closing_now"]["price"] == 1.55
    assert set(evidence["facts"]) == {"position", "contract", "paths", "arithmetic", "price"}
    assert evidence["facts_not_available"] == ["change in open interest", "option levels", "this share's trend", "stored stories"]
    prompt = trade_desk.build_prompt(trade_desk.DeskContext(question=QUESTION, evidence=evidence))
    assert prompt.startswith(trade_desk.ASK_SYSTEM + trade_desk.ASK_CONTRACT_RULES)
    assert "holding one more session" in prompt and "choosing neither" in prompt and "never say which path to take" in prompt
    assert "no option levels for this symbol" not in prompt    # the reasons are for the card, not for the model to repeat
    plain = trade_desk.build_prompt(trade_desk.DeskContext(question="How is it?", evidence={"purpose": trade_desk.ASK_PURPOSE}))
    assert trade_desk.ASK_CONTRACT_RULES not in plain


def test_a_private_part_is_left_out_without_a_word():
    facts = {**FACTS, "items": {"position": {"available": False, "private": True, "reason": "private"}, "price": {"available": True, "last": 1}}}
    evidence = ask.evidence_for(QUESTION, "SIMSTOCK", facts, [], [])
    assert "position" not in evidence["facts"] and "facts_not_available" not in evidence


def test_the_answer_keeps_the_facts_drops_the_repeated_gaps_and_ends_with_one_line(svc):  # noqa: F811
    client, token, _, _db = svc
    import pytest
    with pytest.MonkeyPatch.context() as mp:
        seen: list = []
        mp.setattr(api_app, "run_intelligence", answer_with(GOOD, seen))
        body = client.post("/v1/ask", json={"question": QUESTION, "facts": FACTS, "symbol": "SIMSTOCK"}, headers=auth(token)).json()
    assert seen[0]["evidence"]["contract_question"] is True
    lines = body["sentences"]
    assert lines[0] == ask.ADVICE_LINE                        # 'exit or hold' asks for advice: the fixed line first
    assert "You entered at 2.48 and the last price is 1.57." in lines
    assert "Closing today gives a result of -8700.5 rupees after charges." in lines
    assert lines[-1] == "Not available right now: change in open interest, option levels, this share's trend, stored stories."
    assert sum("not available" in s.lower() or "not read" in s.lower() for s in lines) == 1
    assert len(body["citations"]) == len(lines) and body["provider"]["label"].endswith("explanation only · not advice")
    assert not any(forbidden_content(s) for s in lines)


def test_all_facts_missing_is_one_line_not_a_paragraph(svc):  # noqa: F811
    client, token, _, _db = svc
    import pytest
    facts = {"symbol": "SIMSTOCK", "items": {k: {"available": False, "reason": "not available: x"} for k in ("price", "levels", "trend", "news")}}
    text = "The price is not available. Levels are not available. No trend data is available. No stored story is available."
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(api_app, "run_intelligence", answer_with(text))
        body = client.post("/v1/ask", json={"question": "How is SIMSTOCK doing?", "facts": facts}, headers=auth(token)).json()
    assert body["sentences"] == ["Not available right now: the price, option levels, this share's trend, stored stories."]
    assert body["available"] is True


def test_advice_wording_never_reaches_the_reader(svc):  # noqa: F811
    client, token, _, _db = svc
    import pytest
    bad = "You entered at 2.48. You should exit now at 1.55. The stop 1.95 was traded through."
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(api_app, "run_intelligence", answer_with(bad))
        body = client.post("/v1/ask", json={"question": QUESTION, "facts": FACTS, "symbol": "SIMSTOCK"}, headers=auth(token)).json()
    assert body["withheld"] == ask.WITHHELD_WORDS
    assert not any("exit now" in s or "traded through" in s for s in body["sentences"])
