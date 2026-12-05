"""T-2458 Ask MarketMind v2, real streaming: the local model's reply is streamed and each sentence is sent once it is
complete and has passed its checks (the wording guard, the figure check and the desk answer checks), in order, with
its code-derived citation; the provider label comes with the stream. The streamed run goes through the one resource
gate and writes the same observation record as a whole run (core.local_run.run_task_stream); a sentence that fails
closes the model request, nothing after it is sent, and the run is recorded as a validation failure. Old code: no
streaming run (run_task_stream), no streamed Ask (answer_stream, POST /v1/ask/stream). A FAKE streaming model (an
httpx mock of Ollama) and SIMULATED facts."""
from __future__ import annotations

from datetime import UTC, datetime
import json
from functools import partial

import httpx
import pytest

from aiad.core.local_run import run_task_stream
from aiad.intelligence import ask, runner
from aiad.storage.db import connect, migrate
from aiad.storage.observations import recent
from tests.test_chat import ndjson, ollama
from tests.test_phase2 import snap
from tests.test_t2450_ask import DOC, FACTS, answer_with, auth, svc  # noqa: F401 - fixture

SAY = ("TATASTEEL last traded at 812.5 at 14:32 (Kite). Support is 801 and resistance is 826. "
       "September sales rose 9 per cent in the latest report. The trend is not available.")
FIXED_NOW = datetime(2026, 10, 30, 9, 2, tzinfo=UTC)


def pieces(text: str, size: int = 7) -> list[str]:
    """The reply cut into model-sized pieces that split words and sentences anywhere."""
    return [text[i:i + size] for i in range(0, len(text), size)]


def streaming_model(text: str, chats: list):
    def chat(request):
        body = json.loads(request.content)
        chats.append(body)
        assert body["stream"] is True
        return httpx.Response(200, content=ndjson(pieces(text)))
    return ollama(chat)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def library_search(q, limit=8, **kw):
    return {"results": [DOC]}


def stream_turn(conn, text, chats, question="How is TATASTEEL doing today?", **kw):
    transport = streaming_model(text, chats)
    stream = partial(runner.stream_desk, conn=conn, transport=transport, snap=snap(8))
    return list(ask.answer_stream(conn, "mia", question, FACTS, stream=lambda req: stream(req),
                                  run=lambda req: pytest.fail("the job path must not run when the stream answered"),
                                  search=library_search, now=kw.pop("now", FIXED_NOW), **kw))


# ---- the streaming local run: the same gate and observation record ------------------------------------------------

def test_streamed_run_yields_pieces_then_the_report_and_records_the_observation(conn):
    chats: list = []
    events = list(run_task_stream("Say hello.", conn, category="text", validator=lambda a: a == "Hello!",
                                  validator_name="exact", transport=ollama(lambda r: chats.append(1) or httpx.Response(
                                      200, content=ndjson(["Hel", "lo", "!"]))), snap=snap(8)))
    assert [k for k, _ in events] == ["token", "token", "token", "report"]
    report = events[-1][1]
    assert report.outcome == "pass" and report.observation_id is not None and report.plan.outcome != "reject"
    rows = recent(conn)
    assert len(rows) == 1 and rows[0]["outcome"] == "pass" and rows[0]["task_category"] == "text"
    assert rows[0]["validator"] == "exact" and chats == [1]


def test_the_gate_still_decides_before_any_model_call(conn):
    chats: list = []
    events = list(run_task_stream("Say hello.", conn, transport=ollama(lambda r: chats.append(1) or httpx.Response(
        200, content=ndjson(["x"]))), snap=snap(8, cpu=95)))      # a busy machine: the resource plan says no
    assert [k for k, _ in events] == ["report"] and events[0][1].outcome == "rejected"
    assert chats == []                                             # the model was never asked


def test_a_caller_that_stops_closes_the_request_and_the_run_is_recorded_as_failed(conn):
    run = run_task_stream("Say hello.", conn, category="text", validator=lambda a: True, validator_name="v",
                          transport=ollama(lambda r: httpx.Response(200, content=ndjson(["a", "b", "c"]))), snap=snap(8))
    assert next(run) == ("token", "a")
    run.close()
    rows = recent(conn)
    assert len(rows) == 1 and rows[0]["outcome"] == "fail" and rows[0]["failure_type"] == "VALIDATION_FAILURE"


# ---- the streamed Ask turn -----------------------------------------------------------------------------------------

def test_a_fake_streaming_model_gives_checked_sentences_in_order_with_citations(conn):
    chats: list = []
    events = stream_turn(conn, SAY, chats)
    kinds = [e["type"] for e in events]
    assert kinds[0] == "start" and kinds[-1] == "done" and set(kinds[1:-1]) == {"sentence"}
    sentences = [e for e in events if e["type"] == "sentence"]
    assert [s["text"] for s in sentences] == ["TATASTEEL last traded at 812.5 at 14:32 (Kite).",
                                              "Support is 801 and resistance is 826.",
                                              "September sales rose 9 per cent in the latest report.",
                                              "Not available right now: this share's trend."]   # T-3045: the one gaps line
    assert [s["index"] for s in sentences] == [0, 1, 2, 3]
    assert sentences[0]["citation"] == {"sources": [], "facts": ["price"]}
    assert sentences[1]["citation"] == {"sources": [], "facts": ["levels"]}
    assert sentences[2]["citation"]["sources"] == [1]
    done = events[-1]
    assert done["available"] is True and done["withheld"] is None
    assert done["provider"]["label"] == "Local AI (qwen3:8b) · explanation only · not advice"
    assert events[0]["sources"][0]["title"] == DOC["title"]
    # one model request, with Ask's own prompt, through the gate; its observation is recorded
    assert len(chats) == 1 and chats[0]["messages"][0]["content"].startswith(ask.trade_desk.ASK_SYSTEM)
    rows = recent(conn)
    assert len(rows) == 1 and rows[0]["outcome"] == "pass" and rows[0]["validator"] == "text-generate"
    stored = conn.execute("SELECT answer, withheld, provider, model FROM ask_messages").fetchall()
    assert stored == [(" ".join(s["text"] for s in sentences), None, "local", "qwen3:8b")]


def test_a_sentence_that_fails_its_check_stops_the_stream_and_nothing_after_it_is_sent(conn):
    chats: list = []
    bad = ("TATASTEEL last traded at 812.5 at 14:32 (Kite). It could reach 990 by Friday. "
           "Support is 801 and resistance is 826.")
    events = stream_turn(conn, bad, chats)
    sentences = [e["text"] for e in events if e["type"] == "sentence"]
    assert sentences == ["TATASTEEL last traded at 812.5 at 14:32 (Kite)."]
    done = events[-1]
    assert done["type"] == "done" and done["withheld"] == ask.WITHHELD_FIGURES and done["available"] is True
    rows = recent(conn)
    assert len(rows) == 1 and rows[0]["outcome"] == "fail" and rows[0]["failure_type"] == "VALIDATION_FAILURE"
    assert conn.execute("SELECT answer, withheld FROM ask_messages").fetchone() == (sentences[0], ask.WITHHELD_FIGURES)


def test_the_desk_answer_checks_run_on_each_sentence(conn, monkeypatch):
    calls: list = []
    real = runner.desk_problems

    def spy(answer, ctx, text_ctx, *, whole=True):
        calls.append((answer, whole))
        return real(answer, ctx, text_ctx, whole=whole)

    monkeypatch.setattr(runner, "desk_problems", spy)
    stream_turn(conn, SAY, [])
    per_sentence = [a for a, whole in calls if not whole]
    assert per_sentence == ["TATASTEEL last traded at 812.5 at 14:32 (Kite).", "Support is 801 and resistance is 826.",
                            "September sales rose 9 per cent in the latest report."]   # T-3045: a gap sentence is dropped first
    assert any(whole for _a, whole in calls)              # and the whole reply once, for the observation record


def test_an_advice_question_gets_the_fixed_line_first(conn):
    events = stream_turn(conn, SAY, [], question="Should I buy TATASTEEL now?")
    first = next(e for e in events if e["type"] == "sentence")
    assert first == {"type": "sentence", "index": 0, "text": ask.ADVICE_LINE, "citation": {"sources": [], "facts": []}}


def test_no_local_stream_uses_the_job_function(conn, monkeypatch):
    monkeypatch.setenv("AI_ANALYSIS_PROVIDERS", "claude,local")       # cloud first: nothing is streamed
    seen: list = []
    events = list(ask.answer_stream(conn, "mia", "How is TATASTEEL doing today?", FACTS,
                                    stream=lambda req: runner.stream_desk(req, conn), run=lambda req: answer_with(
                                        SAY, seen)(req, conn), search=library_search))
    assert len(seen) == 1 and [e["text"] for e in events if e["type"] == "sentence"][0].startswith("TATASTEEL")
    assert events[-1]["provider"]["name"] == "local"


# ---- the ai route ------------------------------------------------------------------------------------------------

def sse_events(resp) -> list[dict]:
    return [json.loads(line[6:]) for line in resp.iter_lines() if line.startswith("data: ")]


def test_the_stream_route_sends_events_and_logs_the_request(svc, monkeypatch):  # noqa: F811
    client, token, narrow, db = svc
    chats: list = []
    monkeypatch.setattr(runner, "stream_desk", partial(runner.stream_desk, transport=streaming_model(SAY, chats),
                                                       snap=snap(8)))
    with client.stream("POST", "/v1/ask/stream", json={"question": "How is TATASTEEL doing today?", "facts": FACTS},
                       headers=auth(token)) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        events = sse_events(r)
    assert [e["type"] for e in events] == ["start", "sentence", "sentence", "sentence", "sentence", "done"]
    assert events[1]["citation"]["facts"] == ["price"] and events[-1]["provider"]["model"] == "qwen3:8b"
    c = connect(db)
    try:
        logged = c.execute("SELECT capability, priority, status, model FROM intelligence_requests").fetchall()
        assert logged == [("market/answer_question", "high", "ok", "qwen3:8b")]
        assert [r["outcome"] for r in recent(c)] == ["pass"]
    finally:
        c.close()
    # the capability is required, as for POST /v1/ask
    denied = client.post("/v1/ask/stream", json={"question": "How is it?", "facts": FACTS}, headers=auth(narrow))
    assert denied.status_code == 403



def test_one_sentence_keeps_the_contradiction_checks_but_not_the_whole_answer_duty():
    """A streamed sentence must not contradict the card (no entry claim, no 'live' claim); 'name the missing quote' is a
    duty of the whole answer, so one sentence that does not name it is not withheld for that alone."""
    from tests.test_t1292_t1355_card_state import NOT_ENTERED_MISSING
    one = "Support is 801 and resistance is 826."
    assert ask.trade_desk.card_state_check(one, NOT_ENTERED_MISSING)[1]                 # the whole answer: must name it
    assert ask.trade_desk.card_state_check(one, NOT_ENTERED_MISSING, whole=False)[1] == []
    assert ask.trade_desk.card_state_check("The idea has entered.", NOT_ENTERED_MISSING, whole=False)[1]
