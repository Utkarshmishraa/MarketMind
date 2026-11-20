"""T-3778 (slice 2): a question about how the app's IDEAS turned out ("how have my alerts done", "which idea types work") is
answered from the paper record by idea type (paper_scores.type_records), not from the model and not from the market card of
the symbol the panel carried; the ideas service builds the card, ai words it and checks every figure. A type under the
reporting minimum carries its own note and no average; the side is written bought/sold, never buy/sell (ai's output
guard). SIMULATED records, fixed clock; no model, no Kite, no orders."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ideas import ask_subject
from ideas import ask_evidence_router as router_mod
from ideas.tests.test_t3808_ask_subject import DAY, NOW, Ban, Ideas

RECORDS = {
    ("STAGED_BREAKOUT", "BUY", "OPTION"): {"n": 64, "mean_net_rupees": 412.5, "mean_net_r": 0.18,
                                           "sessions": {f"2026-10-{d:02d}": [1.0] for d in range(1, 22)}},
    ("GAP_FADE", "BUY", "OPTION"): {"n": 9, "mean_net_rupees": -120.0, "mean_net_r": -0.1, "sessions": {"2026-11-02": [1.0]}},
}


def client(records=RECORDS, fail=False, calls=None):
    calls = calls if calls is not None else []

    async def idea_records_fn():
        calls.append("ideas")
        if fail:
            raise RuntimeError("the ledger could not be read")
        return records, 30

    async def context_fn(symbol):
        calls.append(f"context:{symbol}")
        return {"available": True, "spot": 1090.5}

    async def ask_fn(request):
        calls.append(("ask", request))
        return {"available": True, "sentences": ["SIMULATED"], "provider": {"label": "Local AI (sim)"}}

    async def nothing(*a):
        return {"families": {}} if not a else {"results": []}
    app = FastAPI()
    app.include_router(router_mod.build_router(
        Ideas(), Ban(), context_fn=context_fn, family_fn=lambda: nothing(), news_fn=lambda s: nothing(s), nifty_fn=lambda: nothing(),
        today_fn=lambda: DAY, now_fn=lambda: NOW, idea_records_fn=idea_records_fn, ask_fn=ask_fn,
        known_root_fn=lambda root: root in ("SBIN",)))
    return TestClient(app), calls


def test_the_words_of_a_question_about_how_the_ideas_turned_out():
    for q in ("how have my ideas done", "what is the win rate of the alerts", "which idea types work",
              "show the outcome of each setup", "idea results by type", "how did the signals perform"):
        assert ask_subject.asks_about_idea_outcomes(q), q
    for q in ("tell me about target and sl", "how is SBIN", "what is my win rate on index calls", "my live ideas stop",
              "why did the alert fire"):
        assert not ask_subject.asks_about_idea_outcomes(q), q


def test_an_idea_outcome_question_gets_the_paper_record_not_the_carried_symbols_market_card():
    c, calls = client()
    got = c.get("/api/ideas/ask/evidence", params={"question": "how have the alerts done by type", "symbol": "SBIN"}).json()
    assert got["subject"] == "record" and got["symbol"] is None and set(got["items"]) == {"idea_record"}
    part = got["items"]["idea_record"]
    assert part["available"] and part["source"] == ask_subject.IDEA_RECORD_SOURCE and part["min_n"] == 30
    assert "not your trades" in part["label"]
    big, small = part["rows"]
    assert big == {"words": "Staged breakout (option bought)", "ideas": 64, "days": 21, "enough": True,
                   "mean_net_rupees": 412.5, "mean_net_r": 0.18}
    assert small["words"] == "Gap fade (option bought)" and small["enough"] is False
    assert "mean_net_rupees" not in small and "mean_net_r" not in small      # no average under the minimum
    assert small["note"] == "Not enough ideas yet to read an average (9 of 30 ideas)."
    assert calls == ["ideas"]                                                 # no market read at all


def test_the_edge_of_my_alerts_by_type_is_the_paper_record_not_a_position_picker():
    """T-4296 (live review 20 Nov 2026): it answered 'Which one do you mean?' with a list of positions."""
    assert ask_subject.asks_about_idea_outcomes("what is the edge of my alerts by type")
    c, _ = client()
    got = c.get("/api/ideas/ask/evidence", params={"question": "what is the edge of my alerts by type"}).json()
    assert got["subject"] == "record" and "clarify" not in got and set(got["items"]) == {"idea_record"}


def test_a_question_naming_a_share_keeps_its_own_card():
    c, calls = client()
    got = c.get("/api/ideas/ask/evidence", params={"question": "how did SBIN alerts perform"}).json()
    assert "idea_record" not in got["items"] and "ideas" not in calls


def test_a_record_that_cannot_be_read_is_said_once_and_the_ai_is_not_asked():
    c, calls = client(fail=True)
    got = c.get("/api/ideas/ask/evidence", params={"question": "how have the ideas done"}).json()
    assert got["items"]["idea_record"]["available"] is False and "The idea record could not be read" in got["not_answered"]
    assert router_mod.needs_ai(got) is False
    answer = c.post("/api/ideas/ask", json={"question": "how have the ideas done"}).json()
    assert answer["answer"]["clarify"] is True and not any(isinstance(x, tuple) for x in calls)


def test_an_empty_record_is_said_not_made_up():
    c, _ = client(records={})
    got = c.get("/api/ideas/ask/evidence", params={"question": "how have the ideas done"}).json()
    assert got["items"]["idea_record"]["available"] is False and "no idea has a priced paper outcome" in got["not_answered"]


def test_the_ai_gets_the_idea_record_card():
    c, calls = client()
    answer = c.post("/api/ideas/ask", json={"question": "how have the ideas done"}).json()
    [asked] = [x[1] for x in calls if isinstance(x, tuple)]
    assert asked["facts"]["subject"] == "record" and set(asked["facts"]["items"]) == {"idea_record"} and answer["answer"]["available"]
