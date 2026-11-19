"""T-3716 (workstream C, smallest slice): every AI read leaves one row in the record and an outcome is written once for scoring.
Fails on the old code: there was no ``ai_reads`` table and an Ask turn left only its conversation row (deleted after 30 days,
and a withheld answer replaced by MarketMind's own sentences left no trace that the AI had failed its check). The model call is
faked (no Ollama); fixed clock."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest

from aiad.intelligence import ask, ask_own, read_ledger
from aiad.intelligence.contracts import IntelligenceResult, ModelExecution
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 11, 19, 10, 0, tzinfo=UTC)
CARD = {"symbol": "SBIN", "subject": "own", "market_symbol": None, "session": "2026-11-19", "as_of": "2026-11-19T10:00:00+00:00",
        "data_mode": "LAST GOOD values", "ai": False,
        "items": {"positions": {"available": True, "rows": [{"name": "SBIN NOV 800 CE", "entry": 12.5, "stop": 9.0, "target": 18.0,
                                                             "word": "hold"}]}}}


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


def rows(conn):
    return conn.execute("SELECT feature, provider, model, shown_by, status, sentences FROM ai_reads ORDER BY issued_at, rowid").fetchall()


def test_an_ask_answer_that_passed_its_checks_is_one_answered_ai_read(conn):
    out = ask.answer(conn, "mia", "tell me about target and sl", CARD,
                     run=model("Your SBIN NOV 800 CE entered at 12.50 with a stop at 9.00 and a next target of 18.00."))
    assert out["available"] and out["provider"]["label"].startswith("Local AI")
    assert rows(conn) == [("ask", "local", "qwen3:8b", "ai", "answered", 1)]
    summary = read_ledger.summary(conn)
    assert summary["line"] is None and summary["rows"][0]["checked_line"] == "answers checked exact 1 of 1"


def test_an_ai_answer_replaced_by_marketminds_sentences_still_counts_as_withheld_not_as_exact(conn):
    out = ask.answer(conn, "mia", "tell me about target and sl", CARD, run=model("Your stop is at 7.77 and the target is 99."))
    assert out["provider"] == ask_own.code_provider(ask_own.FAILED_CHECKS)                      # what the owner was shown: code, labelled so
    [(feature, provider, model_id, shown_by, status, sentences)] = rows(conn)
    assert (feature, provider, model_id, shown_by, status, sentences) == ("ask", "local", "qwen3:8b", "code", "withheld", 0)
    row = read_ledger.summary(conn)["rows"][0]
    assert (row["reads"], row["withheld"], row["shown_by_code"]) == (1, 1, 1)
    assert row["checked_line"] == "answers checked exact 0 of 1"          # a bad record shows exactly as a good one


def test_a_read_with_no_ai_answer_is_failed_and_counted(conn):
    ask.answer(conn, "mia", "tell me about target and sl", CARD, run=model(""))
    assert [r[4] for r in rows(conn)] == ["failed"]


def test_the_record_outlives_the_conversation_retention_window(conn):
    ask.answer(conn, "mia", "tell me about target and sl", CARD, run=model("Your SBIN NOV 800 CE has a stop at 9.00."), now=NOW)
    ask.prune(conn, datetime(2027, 3, 1, tzinfo=UTC))
    conn.commit()
    assert conn.execute("SELECT COUNT(*) FROM ask_messages").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM ai_reads").fetchone()[0] == 1


def test_a_claim_is_scored_once_and_never_changed(conn):
    rid = read_ledger.record(conn, "pullback", provider="local", model="qwen3:8b", subject="P1", sentences=2, reason=None,
                             now=NOW, claim={"read": "HOLDING", "horizon": "held_day"})
    conn.commit()
    assert [d["read_id"] for d in read_ledger.due(conn, "pullback")] == [rid]
    assert read_ledger.due(conn, "ask") == []
    assert read_ledger.set_outcome(conn, rid, {"held_day": True}, NOW) is True
    assert read_ledger.set_outcome(conn, rid, {"held_day": False}, NOW) is False       # written once
    assert read_ledger.due(conn, "pullback") == []
    row = read_ledger.summary(conn)["rows"][0]
    assert (row["claims"], row["scored"], row["not_scored_yet"]) == (1, 1, 0)
    assert read_ledger.set_outcome(conn, "no-such-read", {}, NOW) is False


def test_an_empty_record_says_so(conn):
    assert read_ledger.summary(conn) == {"label": read_ledger.LABEL, "rows": [], "line": read_ledger.NO_RECORD}
    assert read_ledger.checked_line(0, 0) == "no AI answers yet"
