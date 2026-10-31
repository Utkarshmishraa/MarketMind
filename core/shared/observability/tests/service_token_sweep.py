"""T-1190: the router sweep every write service runs (decisions, trades, server). Imported by each service's test."""
from __future__ import annotations

import re

from starlette.routing import Route
from starlette.testclient import TestClient

from shared.observability.service_token import HEADER, REFUSAL, read_token

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
PROBE = "/__t1190_probe"


def _walk(routes, prefix=""):
    """Every HTTP route, including routers FastAPI keeps as lazily included branches (0.137: `_IncludedRouter`)."""
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _walk(inner.routes, prefix + route.include_context.prefix)
        elif isinstance(route, Route):
            yield route.methods or set(), prefix + route.path


def mutating_routes(app) -> list[tuple[str, str]]:
    found = set()
    for methods, path in _walk(app.routes):
        for method in set(methods) & set(WRITE_METHODS):
            found.add((method, re.sub(r"\{[^}]+\}", "x", path)))
    return sorted(found)


def assert_every_write_needs_the_token(app, minimum: int) -> None:
    """No token or a wrong token: every write route answers 401 before its code runs; with the token the guard
    lets a write through (a probe route added here, so no real handler runs); reads need no token."""
    routes = mutating_routes(app)
    assert len(routes) >= minimum, f"router sweep found only {len(routes)} write routes"

    @app.post(PROBE)
    def _probe_write():
        return {"ok": True}

    @app.get(PROBE)
    def _probe_read():
        return {"ok": True}

    client = TestClient(app, raise_server_exceptions=False)
    client.headers.pop(HEADER, None)
    for method, path in routes:
        for headers in ({}, {HEADER: "wrong-token"}):
            response = client.request(method, path, headers=headers, json={})
            assert response.status_code == 401 and response.json() == REFUSAL, (method, path, response.status_code)
    assert client.post(PROBE).status_code == 401
    assert client.get(PROBE).status_code == 200
    token = read_token()   # the test token file core/conftest.py sets up
    assert token
    assert client.post(PROBE, headers={HEADER: token}).json() == {"ok": True}
