"""T-4254 (owner 20 Nov 2026): 'what to do here sl and target' on six open positions. The AI's answer about your own trades was
accepted only up to four sentences, so with six positions its answer was thrown away for MarketMind's code sentences. One short
sentence per open position (up to the display cap) is now an answer the AI may give. Old code: five sentences for five positions
were replaced by code. SIMULATED rows; the model call is faked."""
from __future__ import annotations

import pytest

from aiad.intelligence import ask, ask_own, trade_desk
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.storage.db import connect, migrate

QUESTION = "what to do here sl and target"


def row(n: int) -> dict:
    strike = 25000 + n * 100
    return {"name": f"NIFTY NOV {strike} PE", "symbol": f"NIFTY26NOV{strike}PE", "underlying": "NIFTY",
            "entry": 100.0 + n, "stop": 80.0 + n, "target": 140.0 + n, "word": "hold", "now": {"price": 110.0 + n},
            "to_stop": {"rupees": 30.0, "pct": 27.3}, "to_target": {"rupees": 30.0 + n, "pct": 27.3}}


def facts(n: int) -> dict:
    return {"symbol": None, "subject": "own", "market_symbol": None, "session": "2026-11-19", "as_of": "2026-11-19T10:00:05+00:00",
            "data_mode": "LIVE session", "ai": False,
            "items": {"positions": {"available": True, "source": "Trades service", "rows": [row(k) for k in range(1, n + 1)]}}}


def model(text):
    def run(req):
        return IntelligenceResult(request_id=req.request_id, domain=req.domain, task=req.task, status="ok", result={"text": text},
                                  provider="local", model_path=[ModelExecution(model_id="qwen3:8b", mode="fast", outcome="pass")])
    return run


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_one_sentence_per_open_position_is_the_ais_answer_not_code(conn):
    text = " ".join(f"Position {k} has its stop at {80.0 + k:.2f} and its next target at {140.0 + k:.2f}." for k in range(1, 7))
    out = ask.answer(conn, "mia", QUESTION, facts(6), run=model(text))
    assert len(out["sentences"]) == 6 and out["provider"]["label"].startswith("Local AI (qwen3:8b)")
    assert out["provider"] != ask_own.code_provider(ask_own.FAILED_CHECKS)


def test_more_sentences_than_open_positions_still_fall_back_to_code(conn):
    text = " ".join(f"Position {k} has its stop at {80.0 + k:.2f}." for k in range(1, 7))
    out = ask.answer(conn, "mia", QUESTION, facts(2), run=model(text))
    assert out["provider"]["location"] == "code" and len(out["sentences"]) == 2


def test_the_prompt_says_how_to_word_distances_and_a_hedge():
    evidence = ask.evidence_for(QUESTION, None, facts(2), [], [])
    prompt = trade_desk.build_prompt(trade_desk.DeskContext(question=QUESTION, evidence=evidence))
    assert "to_stop" in prompt and "protection" in prompt and "two to four plain sentences" in prompt
