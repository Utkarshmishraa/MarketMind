"""T-2493 item 6: the real-question evaluation of the AI library (aiad/docs/evaluation/T-2493-library-eval.md).

20 questions of the kinds the AIAD request log holds (why is X moving, latest news, results, index direction, history)
over a 28-document SIMULATED library with the faults measured live on 29 Oct (another company with the same first word,
a wrong tag, the same story twice under two names, stale and future-dated stories, the retired engine's records). Each
question runs through the production path (library.find_documents over store.search_knowledge, as the Desk and Ask
do) and is scored on STORIES (two copies of one story: the second one counts as a wrong source):
  precision@3   relevant stories among the sources returned (a question with no right answer scores 1 when it
                returns nothing)
  recall@3      expected stories returned, over the questions that have any
  false sources the share of no-answer questions that still got a source
The test fails below the floors. Measured 31 Oct with this harness: before T-2493 (develop 990adf97d) precision 0.558,
recall 0.941, false sources 0.333; after: 0.967 / 1.0 / 0.0 (the one miss is q14: retrieval searches the symbol, not
the question's words, research J-7)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from aiad.intelligence import library
from aiad.knowledge import store

FIXTURE = Path(__file__).parent / "fixtures" / "t2493_library_eval.json"
FLOORS = {"precision_at_3": 0.85, "recall_at_3": 0.85, "false_source_rate": 0.0}
K = 3


def load_library(data: dict, monkeypatch) -> datetime:
    now = datetime.fromisoformat(data["now"])
    for doc in data["documents"]:
        published = now - timedelta(days=doc["age_days"])
        with pytest.MonkeyPatch.context() as legacy:
            if doc["type"] == "market_news":   # stored under the old name, as the server wrote it 12-21 Oct
                legacy.setattr(store, "SOURCE_TYPE_ALIASES", {})
            monkeypatch.setattr(store, "_now_iso", lambda: (now - timedelta(minutes=10)).isoformat())
            store.ingest_document(source_type=doc["type"], source_key=doc["key"], title=doc["title"], body=doc["body"],
                                  symbol=doc["symbol"], source_name="SIMULATED wire", url=doc["url"],
                                  published_at=published.isoformat())
    return now


def evaluate(data: dict, find) -> dict:
    """find(symbol, now, question) -> retrieved documents. Scores stories (see the module docstring)."""
    story = {f"{d['type']}:{d['key']}": d["story"] for d in data["documents"]}
    story.update({f"news:{d['key']}": d["story"] for d in data["documents"]})   # an old-name copy filed as news
    now = datetime.fromisoformat(data["now"])
    rows, precisions, recalls, negatives = [], [], [], []
    for q in data["questions"]:
        got = [story.get(d.get("documentId"), d.get("documentId")) for d in find(q["symbol"], now, q["question"])[:K]]
        expected = set(q["expected"])
        right, seen = 0, set()
        for s in got:
            right += s in expected and s not in seen
            seen.add(s)
        precisions.append(right / len(got) if got else (1.0 if not expected else 0.0))
        if expected:
            recalls.append(len(expected & set(got)) / min(K, len(expected)))
        else:
            negatives.append(1.0 if got else 0.0)
        rows.append({"id": q["id"], "got": got, "expected": sorted(expected)})
    return {"precision_at_3": round(sum(precisions) / len(precisions), 3),
            "recall_at_3": round(sum(recalls) / len(recalls), 3),
            "false_source_rate": round(sum(negatives) / len(negatives), 3) if negatives else 0.0,
            "questions": len(rows), "rows": rows}


def production_find(symbol: str, now: datetime, question: str) -> list[dict]:
    return library.find_documents(store.search_knowledge, symbol, now, K,
                                  history=library.asks_for_history(question))


def test_the_library_meets_the_floors_on_the_real_question_set(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("AIAD_KNOWLEDGE_DB", str(tmp_path / "eval.sqlite3"))
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert 15 <= len(data["questions"]) <= 30
    load_library(data, monkeypatch)
    result = evaluate(data, production_find)
    with capsys.disabled():
        print("\nT-2493 library eval: " + json.dumps({k: v for k, v in result.items() if k != "rows"}))
    misses = [r for r in result["rows"] if set(r["got"]) != set(r["expected"]) or len(r["got"]) != len(set(r["got"]))]
    assert result["precision_at_3"] >= FLOORS["precision_at_3"], (result, misses)
    assert result["recall_at_3"] >= FLOORS["recall_at_3"], (result, misses)
    assert result["false_source_rate"] <= FLOORS["false_source_rate"], (result, misses)


def test_the_scoring_counts_a_repeated_story_as_a_wrong_source():
    data = {"now": "2026-10-30T06:00:00+00:00", "documents": [
        {"key": "a", "type": "news", "story": "s1"}, {"key": "b", "type": "market_news", "story": "s1"}],
        "questions": [{"id": "q", "symbol": "X", "question": "?", "expected": ["s1"]},
                      {"id": "n", "symbol": "Y", "question": "?", "expected": []}]}
    twice = evaluate(data, lambda s, n, q: [{"documentId": "news:a"}, {"documentId": "market_news:b"}] if s == "X" else [])
    assert twice["precision_at_3"] == 0.75 and twice["recall_at_3"] == 1.0 and twice["false_source_rate"] == 0.0
    noisy = evaluate(data, lambda s, n, q: [{"documentId": "news:a"}])
    assert noisy["false_source_rate"] == 1.0 and noisy["precision_at_3"] == 0.5
