"""T-3502 (review 13 Nov 2026): the correlation id of a request reaches the services it calls.

Old code: RequestTelemetry read x-request-id / x-correlation-id, but service_token.service_headers() (what every
service-to-service caller attaches) never carried either, so web -> ideas -> market-data rows could not be joined.
Now a call made while answering a request carries that request's correlation id (its own request id when the caller
sent none); outside a request nothing is added. No network: an in-process ASGI app and a fake telemetry sink."""
import asyncio

from shared.observability import client as observability
from shared.observability import service_token as st


class Sink:
    def __init__(self):
        self.events, self.dropped = [], 0

    def emit(self, event, **fields):
        self.events.append((event, fields))


def _headers_seen_inside(request_headers, monkeypatch, tmp_path):
    token = tmp_path / "service-token"
    token.write_text("t3502-SIMULATED", encoding="utf-8")
    monkeypatch.setenv(st.ENV, str(token))
    seen = {}

    async def app(scope, receive, send):
        seen.update(st.service_headers())   # what an outgoing service call made by this handler attaches
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/api/ideas/list", "query_string": b"", "headers": request_headers}
    asyncio.run(observability.RequestTelemetry(app, Sink())(scope, receive, send))
    answered = dict(sent[0]["headers"])
    return seen, answered


def test_outgoing_service_headers_carry_the_callers_correlation_id(monkeypatch, tmp_path):
    seen, _answered = _headers_seen_inside([(b"x-correlation-id", b"abc"), (b"x-request-id", b"r1")],
                                           monkeypatch, tmp_path)
    assert seen["x-correlation-id"] == "abc"
    assert seen[st.HEADER] == "t3502-SIMULATED"          # the token is still attached


def test_without_a_caller_correlation_id_the_request_id_becomes_it(monkeypatch, tmp_path):
    seen, answered = _headers_seen_inside([(b"x-request-id", b"req-7")], monkeypatch, tmp_path)
    assert seen["x-correlation-id"] == "req-7" == answered[b"x-correlation-id"].decode()


def test_outside_a_request_and_after_it_no_id_is_added(monkeypatch, tmp_path):
    _headers_seen_inside([(b"x-correlation-id", b"abc")], monkeypatch, tmp_path)
    assert "x-correlation-id" not in st.service_headers()   # the request's id is reset when it ends
    monkeypatch.delenv(st.ENV)
    assert st.service_headers() == {}
