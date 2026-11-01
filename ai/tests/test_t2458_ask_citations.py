"""T-2458 Ask MarketMind v2, per-sentence citations: every checked sentence names what it rests on, deterministically
(never the model's own claim): the numbers of the library sources it uses (the answer's ``sources`` list, same order)
and the names of MarketMind's facts (price, levels, ...). The fixed advice line rests on none; a fact marked not
available is never cited. Old code: sources only at answer level (no ``citations``). SIMULATED facts and documents."""
from __future__ import annotations

from aiad.intelligence import ask
from tests.test_t2450_ask import DOC, FACTS, answer_with, auth, svc  # noqa: F401 - fixture

from aiad.api import app as api_app


def test_each_sentence_cites_its_library_rows_and_facts(svc, monkeypatch):  # noqa: F811
    client, token, _, _db = svc
    monkeypatch.setattr(api_app, "run_intelligence", answer_with(
        "TATAMOTORS last traded at 812.5 (Kite). Support is 801 and resistance is 826. "
        "September sales rose 9 per cent in the latest report. The trend is not available."))
    body = client.post("/v1/ask", json={"question": "Should I buy TATAMOTORS now?", "facts": FACTS},
                       headers=auth(token)).json()
    assert body["sentences"][0] == ask.ADVICE_LINE and len(body["citations"]) == len(body["sentences"])
    lead, price, levels, sales, trend = body["citations"]
    assert lead == {"sources": [], "facts": []}                     # the fixed advice line rests on nothing
    assert price == {"sources": [], "facts": ["price"]}             # 812.5 is the price fact's figure
    assert levels == {"sources": [], "facts": ["levels"]}           # 801 / 826 are the levels
    assert sales["sources"] == [1] and sales["facts"] == []         # the library row: '9 per cent', 'sales', 'september'
    assert "trend" not in trend["facts"]                            # a fact marked not available is never cited


def test_citations_are_deterministic_and_need_more_than_one_common_word():
    rows = [{"title": "Tata Motors September sales up", "excerpt": "sales rose 9 per cent"},
            {"title": "Steel prices ease", "excerpt": "steel makers see lower input costs"}]
    facts = {"price": {"available": True, "last": 812.5}}
    out = ask.citations_for("Tata Motors sales rose in September.", facts, rows)
    assert out == {"sources": [1], "facts": []}
    assert ask.citations_for("Steel was mentioned once.", facts, rows) == {"sources": [], "facts": []}   # one word
    assert ask.citations_for("Tata Motors sales rose in September.", facts, rows) == out                 # same answer
