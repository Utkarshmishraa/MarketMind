"""T-2458 Ask MarketMind streamed: POST /api/ideas/ask/stream sends the facts card at once, then relays AIAD's checked
sentences event by event in order (each with its citation, the provider label at the end). When AIAD cannot stream
(busy with another answer, unreachable, an older AIAD) the JSON route answers as one event; a stream cut after it
started ends with a plain error event and keeps what was sent. Old code: the route was 404. SIMULATED data only; no
model, no Kite, no orders."""
from __future__ import annotations

import json

import httpx

from ideas import ask_evidence_router as router_mod
from ideas.tests.test_t2450_ask_evidence import client

SENTENCES = [
    {"type": "start", "conversation_id": "c" * 32, "subject": "SIMSTOCK", "sources": []},
    {"type": "sentence", "index": 0, "text": "SIMSTOCK last traded at 812.5.", "citation": {"sources": [], "facts": ["price"]}},
    {"type": "sentence", "index": 1, "text": "Support is 800.", "citation": {"sources": [], "facts": ["levels"]}},
    {"type": "done", "available": True, "withheld": None,
     "provider": {"name": "local", "model": "qwen3:8b", "label": "Local AI (qwen3:8b) · explanation only · not advice"}},
]


def events_of(resp) -> list[dict]:
    return [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]


def post(c, **body):
    return c.post("/api/ideas/ask/stream", json={"question": "How is SIMSTOCK doing?", "symbol": "simstock", **body})


def test_the_facts_come_first_then_each_checked_sentence_in_order():
    sent: list = []

    async def stream(request):
        sent.append(request)
        for event in SENTENCES:
            yield event

    async def never(request):
        raise AssertionError("the JSON route must not answer when the stream did")

    r = post(client(ask_stream_fn=stream, ask_fn=never))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert "no-transform" in r.headers["cache-control"]               # Next's compression would hold every event
    events = events_of(r)
    assert events[0]["type"] == "facts" and events[0]["facts"]["items"]["price"]["last"] == 812.5
    assert events[1:] == SENTENCES
    assert sent[0]["symbol"] == "SIMSTOCK" and sent[0]["facts"]["ai"] is False


def test_no_stream_from_the_ai_is_answered_by_the_json_route_as_one_event():
    async def busy(request):
        raise router_mod.NoStream("BUSY")
        yield  # pragma: no cover - makes this an async generator

    async def whole(request):
        return {"available": True, "sentences": ["SIMSTOCK last traded at 812.5."], "citations": [{"facts": ["price"]}]}

    events = events_of(post(client(ask_stream_fn=busy, ask_fn=whole)))
    assert [e["type"] for e in events] == ["facts", "answer"]
    assert events[1]["answer"]["sentences"] == ["SIMSTOCK last traded at 812.5."]


def test_a_stream_cut_part_way_keeps_what_was_sent_and_says_so():
    async def cut(request):
        yield SENTENCES[0]
        yield SENTENCES[1]
        raise httpx.ReadError("connection reset")

    async def never(request):
        raise AssertionError("a cut stream is not answered twice")

    events = events_of(post(client(ask_stream_fn=cut, ask_fn=never)))
    assert [e["type"] for e in events] == ["facts", "start", "sentence", "error"]
    assert events[-1] == {"type": "error", "code": "CUT", "message": router_mod.ASK_STREAM_CUT}


def test_the_relay_reads_aiad_and_treats_a_busy_first_event_as_no_stream(monkeypatch):
    monkeypatch.setattr(router_mod, "_aiad", lambda: ("http://aiad.test", "tok"))
    bodies = {"/v1/ask/stream": "".join("data: " + json.dumps(e) + "\n\n" for e in SENTENCES)}
    real = httpx.AsyncClient

    def handler(request):
        assert request.headers["authorization"] == "Bearer tok"
        return httpx.Response(200, text=bodies[request.url.path], headers={"content-type": "text/event-stream"})

    monkeypatch.setattr("ideas.loopback_url.service_client",
                        lambda timeout, **kw: real(transport=httpx.MockTransport(handler), timeout=timeout))

    async def collect():
        return [e async for e in router_mod.aiad_ask_stream({"question": "q"})]

    import asyncio
    assert asyncio.run(collect()) == SENTENCES
    bodies["/v1/ask/stream"] = 'data: {"type":"error","code":"BUSY","message":"busy"}\n\n'
    try:
        asyncio.run(collect())
        raise AssertionError("a busy AI must not be relayed as an answer")
    except router_mod.NoStream as exc:
        assert str(exc) == "BUSY"
