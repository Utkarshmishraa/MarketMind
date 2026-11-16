"""T-3623: the pullback read's verdict is by numbers; the language model only explains it. Old code: the verdict was Qwen's own
call (right 17 of 36, worse than saying FAILING every time), the prompt had no base rate, the record line counted the line's
history over ALL triggers rather than "fails every time" on the same reads, no hallucination was counted, and the answer form
held at most two reasons. A mocked model, fixed times, SIMULATED positions; nothing here reaches an order, a gate or a size."""
from __future__ import annotations

import json
import time

from aiad.api.operations_summary import pullback_view
from aiad.intelligence import pullback, pullback_model as pm, pullback_store as store, pullback_verdict as pv
from tests.test_pullback_read import BODY, FACTS, NOW, answer, api, conn, ctx, model, run  # noqa: F401  (fixtures)

MODEL = pm.load()
INDEX_FACTS = {"position": {"gains_when_underlying": "rises"},
               "clock_and_line": {"timeframe": "5m", "line": 25000.0, "atr": 20.0, "underlying_now": 25010.0},
               "time_left": {"session_minutes_left": 95},
               "proves_it_wrong": {"failure_level": 24990.0, "words": "A 5m close below 24,990.00"}}


def model_facts():
    return {"lane": "stock", "features": list(MODEL["features"]), "values": MODEL["checks"]["values"][1]}


def test_a_stock_verdict_is_the_numeric_model_and_the_ai_cannot_flip_it(conn):
    context = model(model_facts=model_facts(), lane="stock")
    v = pullback.verdict_of(context)
    p = MODEL["checks"]["probabilities"]["held_day"][1]
    assert v["source"] == "numeric model" and v["label"] == "MODEL" and v["probability"] == round(p, 4)
    assert v["read"] == ("HOLDING" if p >= 0.5 else "FAILING")
    other = "FAILING" if v["read"] == "HOLDING" else "HOLDING"
    out = pullback.outcome_of(run(conn, [answer(read=other)], model_facts=model_facts(), lane="stock"), context)
    assert out["state"] == "READY" and out["read"] == other           # the AI's own call, kept to score it
    assert pullback.verdict_of(context)["read"] == v["read"]         # the verdict does not move


def test_an_index_shows_the_plain_time_and_distance_measure_and_says_so():
    v = pullback.verdict_of(model(facts=INDEX_FACTS, lane="index"))
    assert v["source"] == "base rate" and v["probability"] is None and v["base_rate"] == pv.INDEX_BASE_HELD_DAY
    assert v["measure"] == {"minutes_left": 95, "atr_to_failure_level": 1.0}
    assert v["read"] == "FAILING" and v["words"].startswith("Index: no numeric model")
    assert "95 min left today, 1.00 ATR from the failure level" in v["words"] and "held 26 %" in v["words"]


def test_the_prompt_carries_the_lines_base_rate_and_asks_what_is_different():
    evidence = pullback.text_context(model(model_facts=model_facts(), lane="stock")).evidence
    assert evidence["base_rate"]["held_pct"] == round(MODEL["targets"]["held_day"]["base"] * 100)
    assert f"this line held {evidence['base_rate']['held_pct']} % of the time" in evidence["base_rate"]["words"]
    assert evidence["verdict"]["source"] == "numeric model" and "values" not in json.dumps(evidence)
    assert "different from the base rate" in pullback.INSTRUCTIONS and "you do not change it" in pullback.INSTRUCTIONS


def test_a_reason_citing_the_base_rate_passes_the_grounding_check(conn):
    pct = round(MODEL["targets"]["held_day"]["base"] * 100)
    why = [{"text": f"Past touches held {pct} % of the time.", "cites": ["base_rate"]},
           {"text": "The candle closed back over the line at 3240.", "cites": ["candle"]},
           {"text": "Volume on the dip was 0.6 times the candles before.", "cites": ["volume_on_dip"]}]
    out = pullback.outcome_of(run(conn, [answer(read="FAILING", why=why)], model_facts=model_facts(), lane="stock"),
                              model(model_facts=model_facts(), lane="stock"))
    assert out["state"] == "READY" and len(out["why"]) == 3


def test_four_reasons_break_the_fixed_form():
    line = {"text": "The candle closed back over the line.", "cites": ["candle"]}
    assert any("one to three" in e for e in pullback.check_answer(json.loads(answer(why=[line] * 4)), model()))


def test_news_is_a_fact_the_model_may_cite_and_none_held_cannot_be_cited(conn, monkeypatch):
    rows = [{"title": "SIMULATED wins an order", "published": "2026-11-08", "source": "test", "excerpt": "an order"}]
    monkeypatch.setattr(pv.library, "retrieve_for", lambda symbols, search, now, **kw: (rows, [], {"used": True}))
    why = [{"text": "Stored news says SIMULATED won an order.", "cites": ["news"]}]
    out = pullback.outcome_of(run(conn, [answer(why=why)], underlying="SIMULATED"), model(underlying="SIMULATED"))
    assert out["state"] == "READY"
    monkeypatch.setattr(pv.library, "retrieve_for", lambda symbols, search, now, **kw: ([], [], {"reason": "no stored news"}))
    out = pullback.outcome_of(run(conn, [answer(why=why)] * 3, underlying="SIMULATED"), model(underlying="SIMULATED"))
    assert out["state"] == "REJECTED" and "not available" in out["reason"]


def scored(conn, read_id, read, held, *, verdict=None, state="READY", reason=None):
    facts = {**FACTS, **({"verdict": {"read": verdict, "source": "numeric model"}} if verdict else {})}
    store.create(conn, read_id, {"position_id": "p1", "timeframe": "5m", "candle_at": "c", "trigger_at": "t", "facts": facts,
                                 "limit_seconds": 60}, NOW)
    store.finish(conn, read_id, {"state": state, "read": read, "confidence": "low", "provider": "local" if state == "READY" else None,
                                 "reason": reason}, NOW)
    if held is not None:
        store.set_outcome(conn, read_id, {"held_day": held}, NOW)


def test_every_read_is_scored_against_saying_fails_every_time_on_the_same_reads(conn):
    scored(conn, "read-0001", "HOLDING", False, verdict="FAILING")
    scored(conn, "read-0002", "HOLDING", False, verdict="FAILING")
    scored(conn, "read-0003", "HOLDING", True, verdict="FAILING")
    scored(conn, "read-0004", "FAILING", False, verdict="FAILING")
    scored(conn, "read-0005", "UNCLEAR", True, verdict="HOLDING")
    scored(conn, "read-0006", None, True, state="NOT_AVAILABLE")      # no AI call: not in the AI's M
    rec = store.record(conn)
    assert store.record_line(rec) == ("AI right 2 of 4; saying 'fails' every time: 3 of 4, same day (1 unclear not counted)")
    assert rec["verdict"]["numeric model"] == {"n": 5, "right": 4, "fails_right": 3, "unclear": 0}
    assert store.verdict_record_line(rec) == "Verdict record: Numeric model right 4 of 5; saying 'fails' every time: 3 of 5, same day"


def test_an_answer_with_an_invented_figure_or_fact_counts_as_a_hallucination(conn):
    scored(conn, "read-0001", "HOLDING", None)
    scored(conn, "read-0002", None, None, state="REJECTED",
           reason="AI read rejected: this line states figures its cited facts do not hold: 0.2")
    scored(conn, "read-0003", None, None, state="REJECTED", reason="AI read rejected: this line cites a fact that was not given: gift2")
    scored(conn, "read-0004", None, None, state="REJECTED", reason="AI read rejected: read must be one of HOLDING")
    rec = store.record(conn)
    assert rec["grounding"] == {"answers": 4, "hallucinations": 2, "rate": 0.5}
    assert store.hallucination_line(rec) == "Hallucinations: 2 of 4 AI answers stated a figure or fact not in the evidence"
    view = pullback_view(conn)   # the AI page's slice of the operations summary
    assert view["grounding"]["hallucinations"] == 2 and view["record_line"] == store.NO_RECORD


def test_the_route_returns_the_verdict_at_once_and_stores_it_with_the_read(api):  # noqa: F811
    client, auth = api
    body = {**BODY, "read_id": "read-v-0001", "context": ctx(model_facts=model_facts(), lane="stock")}
    first = client.post("/v1/pullback/reads", json=body, headers=auth).json()
    assert first["verdict"]["source"] == "numeric model" and first["verdict_record_line"] == store.NO_VERDICT_RECORD
    assert first["hallucination_line"] == "Hallucinations: no AI answer yet"
    for _ in range(100):
        rows = client.get("/v1/pullback/reads", params={"position_id": "p1"}, headers=auth).json()["reads"]
        if rows[0]["state"] != "PENDING":
            break
        time.sleep(0.05)
    assert rows[0]["verdict"] == first["verdict"] and rows[0]["facts"]["verdict"] == first["verdict"]
    client.post("/v1/pullback/outcomes", json={"outcomes": [{"read_id": "read-v-0001", "outcome": {"held_day": False}}]}, headers=auth)
    record = client.get("/v1/pullback/reads", params={"position_id": "p1"}, headers=auth).json()
    assert record["verdict_record_line"].startswith("Verdict record: Numeric model right ")
    assert record["record_line"] == "AI right 0 of 1; saying 'fails' every time: 1 of 1, same day"   # the mocked AI said HOLDING
