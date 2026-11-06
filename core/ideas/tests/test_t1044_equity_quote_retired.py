"""T-1044: /api/ideas/equity-quote served only the Tracker's equity quote monitor (poll_equity_once), retired with
approve-to-track AT-3; the route is deleted, the option monitor's /api/ideas/tracker-quote stays. Fails on the old
code: the router still had the equity route."""
from __future__ import annotations

from ideas.tracker_quotes import router


def test_the_equity_quote_route_is_gone():
    paths = {route.path for route in router(None, None).routes}
    assert "/api/ideas/equity-quote" not in paths
    assert paths == {"/api/ideas/tracker-quote"}
