"""T-2453 (owner D5): the AI library for Ask reads more than one subject. A question naming several stocks or indices
gets library stories for each (each named one has a slot, one story once, LIBRARY_DOCS in all), and a question naming
none reads the market's own stories (the NIFTY 50's) instead of none. A symbol counts in lower case only when
it is also the company's name (itc); otherwise only written in capitals.
Old code: only the panel's one subject was searched and a market question had no library at all.
SIMULATED stories; fixed clock; the static name list (no universe file)."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from aiad.intelligence import ask, library
from tests.test_t2450_ask import FACTS, answer_with

NOW = datetime(2026, 10, 30, 6, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def static_names(monkeypatch):
    monkeypatch.delenv("AIAD_NEWS_UNIVERSE_FILE", raising=False)


def story(doc_id: str, title: str, hours_old: int) -> dict:
    return {"documentId": doc_id, "title": title, "publishedAt": (NOW - timedelta(hours=hours_old)).isoformat(),
            "sourceType": "news", "sourceName": "SIMULATED wire", "citations": [{"excerpt": title}]}


STORIES = {
    "TATAMOTORS": [story("t1", "Tata Motors September sales up 9 per cent", 2),
                   story("t2", "Tata Motors opens new plant", 5), story("t3", "Tata Motors cuts EV prices", 9)],
    "MARUTI": [story("m1", "Maruti output rises in October", 3), story("m2", "Maruti recalls 2,000 cars", 6)],
    "NIFTY50": [story("n1", "Nifty ends higher as banks gain", 1), story("n2", "Nifty slips on weak global cues", 4)],
}


def search(text, limit=8, symbol=None, **kw):
    key = symbol or text.upper().replace(" ", "")
    return {"results": list(STORIES.get(key, []))}


def test_a_question_names_its_stocks_and_indices_in_reading_order():
    assert library.named_symbols("Compare TATAMOTORS and Maruti; and how is the Nifty?") == ["TATAMOTORS", "MARUTI", "NIFTY"]
    assert library.named_symbols("How is ITC doing?") == ["ITC"]
    assert library.named_symbols("what is the itc of it") == ["ITC"]           # a company NAME counts in any case
    assert library.named_symbols("How is the market today?") == []
    assert library.named_symbols("how is tatamotors") == []                     # a bare symbol in lower case
    assert library.named_symbols("Nifty 50 and NIFTY") == ["NIFTY"]             # one index, one subject


def test_each_named_subject_gets_a_slot_and_a_story_is_sent_once():
    rows, sources, facts = library.retrieve_for(["TATAMOTORS", "MARUTI"], search, NOW)
    titles = [s["title"] for s in sources]
    assert len(titles) == library.LIBRARY_DOCS
    assert {"Tata Motors September sales up 9 per cent", "Maruti output rises in October"} <= set(titles)
    assert facts == {"used": True, "count": 3, "symbol": "TATAMOTORS", "symbols": ["TATAMOTORS", "MARUTI"]}
    assert [r["published"] for r in rows] == sorted((r["published"] for r in rows), reverse=True)   # newest first


def test_ask_subjects_start_with_the_panel_subject_and_a_question_naming_none_reads_the_market():
    assert library.ask_symbols("TATAMOTORS", "and Maruti?") == (["TATAMOTORS", "MARUTI"], False)
    assert library.ask_symbols(None, "How is the market today?") == ([library.MARKET_SYMBOL], True)
    many = "TATAMOTORS, Maruti, ITC, Titan and the Nifty"
    assert len(library.ask_symbols(None, many)[0]) == library.LIBRARY_SYMBOLS


def test_a_market_question_is_answered_with_the_market_stories(tmp_path):
    from aiad.storage.db import connect, migrate
    conn = connect(tmp_path / "a.sqlite3")
    migrate(conn)
    seen: list = []
    out = ask.answer(conn, "mia", "How is the market doing today?", {"items": FACTS["items"]},
                     run=lambda req: answer_with("The trend is not available.", seen)(req, conn), search=search, now=NOW)
    assert [s["title"] for s in out["sources"]] == ["Nifty ends higher as banks gain", "Nifty slips on weak global cues"]
    assert out["retrieval"]["scope"] == "market" and out["retrieval"]["symbol"] == "NIFTY"
    assert seen[0]["evidence"]["library"][0]["title"] == "Nifty ends higher as banks gain"
    both = ask.answer(conn, "mia", "Compare TATAMOTORS and Maruti", {}, search=search, now=NOW,
                      run=lambda req: answer_with("The trend is not available.")(req, conn))
    assert both["retrieval"]["symbols"] == ["TATAMOTORS", "MARUTI"]
    assert {"Tata Motors September sales up 9 per cent", "Maruti output rises in October"} <= {s["title"] for s in both["sources"]}
    conn.close()
