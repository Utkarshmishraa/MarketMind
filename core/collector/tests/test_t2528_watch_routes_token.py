"""T-2528: every collector route that changes the Kite WebSocket subscriptions needs the machine's service token.

The price-watch reads (/ticks/latest, /ticks/stream) lease up to 200 tokens each onto the one Kite connection, so they
are POSTs behind install_service_token_guard like POST /leases (T-2502): the ai container shares the private network
and has no token. A GET that subscribes anything is a defect. Fakes only: no Kite, no network, no order API."""
import inspect
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from collector.service import create_app
from shared.observability.service_token import HEADER, REFUSAL

WATCH_ROUTES = ("/ticks/latest", "/ticks/stream")
SUBSCRIBING_CALLS = (".want(", ".lease_contracts(", ".lease_bars(")


class Col:
    """SIMULATED collector: records every subscription request."""

    def __init__(self):
        self.wanted = []

    def want(self, tokens, tier="D"):
        self.wanted.append((list(tokens), tier))
        return []

    def watch_view(self, tokens):
        return {"ws": {"state": "connected", "connected": True}, "ticks": {}, "subscribed": list(tokens)}

    async def wait_watch(self, after, timeout):
        return 1


def client_for(col, headers=None):
    client = TestClient(create_app(SimpleNamespace(collector=col, disabled=False)))
    if headers is not None:
        client.headers.pop(HEADER)
        client.headers.update(headers)
    return client


@pytest.mark.parametrize("path", WATCH_ROUTES)
def test_a_get_of_a_watch_route_subscribes_nothing(path):
    col = Col()
    reply = client_for(col).get(path, params={"tokens": "7,8", "once": "true"})
    assert reply.status_code == 405 and col.wanted == []


@pytest.mark.parametrize("path", WATCH_ROUTES)
@pytest.mark.parametrize("headers", [{}, {HEADER: "wrong-token"}])
def test_a_watch_post_without_the_service_token_is_refused_and_subscribes_nothing(path, headers):
    col = Col()
    reply = client_for(col, headers).post(path, params={"tokens": "7,8", "once": "true"})
    assert reply.status_code == 401 and reply.json() == REFUSAL and col.wanted == []


def test_a_watch_post_with_the_service_token_leases_the_tokens():
    col = Col()
    client = client_for(col)
    assert client.post("/ticks/latest", params={"tokens": "7,8", "tier": "C"}).status_code == 200
    with client.stream("POST", "/ticks/stream", params={"tokens": "9", "once": "true"}) as reply:
        assert reply.status_code == 200 and any(line.startswith("data:") for line in reply.iter_lines())
    assert col.wanted == [([7, 8], "C"), ([9], "D")]


def test_no_read_route_of_the_collector_changes_its_subscriptions():
    """The sweep: a route whose handler leases or subscribes is never a GET (the guard lets reads through)."""
    app = create_app(SimpleNamespace(collector=Col(), disabled=False))
    assert app.state.service_token_guard is True
    subscribing = {}
    for route in app.routes:
        if isinstance(route, APIRoute):
            source = inspect.getsource(route.endpoint)
            if any(call in source for call in SUBSCRIBING_CALLS):
                subscribing[route.path] = sorted(route.methods)
    assert subscribing == {"/leases": ["POST"], "/ticks/latest": ["POST"], "/ticks/stream": ["POST"]}
