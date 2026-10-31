"""T-961: every (method, path) is registered exactly once across the server.

holdings_controller and prices_controller both declared /zerodha/live-prices, /refresh-snapshot and
/market-state; both routers are included, so the first registered silently won and the other copy was dead
code that could drift. prices_controller is the owner.
"""
from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.routing import iter_route_contexts  # FastAPI >= 0.137 keeps included routers as a tree

from src.app_factory import create_app


def _route_table(app):
    table: list[tuple[str, str, str]] = []
    for route in iter_route_contexts(app.routes):
        methods = getattr(route, "methods", None) or ()
        endpoint = getattr(route, "endpoint", None)
        module = getattr(endpoint, "__module__", "") if endpoint is not None else ""
        for method in methods:
            if method == "HEAD":
                continue
            table.append((method, route.path, module))
    return table


def test_every_method_and_path_is_registered_once():
    table = _route_table(create_app())
    counts = Counter((method, path) for method, path, _ in table)
    duplicates = {key: n for key, n in counts.items() if n > 1}
    assert duplicates == {}, f"duplicate the server routes: {sorted(duplicates)}"


def test_price_routes_are_owned_by_prices_controller():
    table = _route_table(create_app())
    for key in (
        ("GET", "/zerodha/live-prices"),
        ("POST", "/zerodha/live-prices/refresh-snapshot"),
        ("GET", "/zerodha/market-state"),
    ):
        matches = [m for meth, path, m in table if meth == key[0] and path.endswith(key[1])]
        assert matches == ["src.controllers.prices_controller"], (key, matches)
