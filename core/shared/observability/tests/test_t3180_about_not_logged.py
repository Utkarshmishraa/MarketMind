"""T-3180: the News page asks for its stories with the owner's holdings in the query (about=INFY,360ONE). The request log carries
the path only, and uvicorn's access line (which prints the query) stays below the level the services log."""
import asyncio
import logging

from shared.observability import client as observability


class Sink:
    def __init__(self):
        self.events, self.dropped = [], 0

    def emit(self, event, **fields):
        self.events.append((event, fields))


def test_the_request_log_has_the_path_and_never_the_query():
    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 500, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(_message):
        return None

    sink = Sink()
    scope = {"type": "http", "method": "GET", "path": "/api/news", "query_string": b"about=INFY,360ONE", "headers": []}
    asyncio.run(observability.RequestTelemetry(app, sink)(scope, receive, send))
    requests = [fields for event, fields in sink.events if event == "http_request"]
    assert requests and requests[0]["path"] == "/api/news"
    assert "INFY" not in repr(sink.events) and "360ONE" not in repr(sink.events)


def test_the_access_line_with_the_query_is_silenced_by_the_one_logging_setup():
    access = logging.getLogger("uvicorn.access")
    before, root_before = access.level, list(logging.getLogger().handlers)
    try:
        access.setLevel(logging.INFO)
        observability.configure("t3180-test", sink=lambda *_: None)
        assert not access.isEnabledFor(logging.INFO)
    finally:
        access.setLevel(before)
        for handler in list(logging.getLogger().handlers):
            logging.getLogger().removeHandler(handler)
        for handler in root_before:
            logging.getLogger().addHandler(handler)
