"""T-3497 (review 13 Nov 2026): market-data served the Kite holdings, orders, trades, profile, margins, auctions and
alerts (GET /api/account/<name>, /api/account/alerts/<uuid>/history) and the Kite permission probe
(GET /api/diagnostics/kite) to anyone on its networks with no service token: any container on the backend network
(ai included) and the dev web on production's market mirror could read the owner's book.

Now each needs the machine's service token (X-MarketMind-Service-Token), also on GET; no token, a wrong one, or a
machine with no token configured is 401 before Kite is asked (the broker's gateway client sends it:
core/broker/tests/test_t3497_gateway_sends_token.py). SIMULATED Kite and
a SIMULATED token in a temp file; nothing is ordered."""
from __future__ import annotations

from fastapi.testclient import TestClient

from market_data.tests.test_t1554_account_reads import HOLDINGS, app_with  # noqa: F401  (the SIMULATED-Kite fixture)
from shared.observability import service_token

UUID = "0b8f4e0e-6a39-4f0e-9a9b-2f2b1c0d1e2f"
GUARDED = ("/api/account/holdings", "/api/account/orders", "/api/account/trades", "/api/account/profile",
           "/api/account/margins", "/api/account/holdings?account=primary", f"/api/account/alerts/{UUID}/history",
           "/api/diagnostics/kite")


def test_no_token_is_401_and_kite_is_never_asked(app_with):  # noqa: F811
    http, kite, _ = app_with({"/portfolio/holdings": (200, {"status": "success", "data": HOLDINGS})})
    bare = TestClient(http.app)   # a container on the network with no token (old: 200 with the holdings)
    for url in GUARDED:
        r = bare.get(url)
        assert r.status_code == 401, url
        assert "SIMINFY" not in r.text
    assert bare.get("/api/account/holdings", headers={service_token.HEADER: "wrong"}).status_code == 401
    assert kite.paths == []


def test_with_the_token_the_read_is_served(app_with):  # noqa: F811
    http, kite, _ = app_with({"/portfolio/holdings": (200, {"status": "success", "data": HOLDINGS})})
    r = http.get("/api/account/holdings")
    assert r.status_code == 200 and r.json()["data"] == HOLDINGS and kite.paths == ["/portfolio/holdings"]
    assert http.get("/api/diagnostics/kite").status_code == 200


def test_a_machine_with_no_token_configured_fails_closed(app_with, monkeypatch):  # noqa: F811
    http, kite, _ = app_with({})
    monkeypatch.delenv(service_token.ENV)
    assert http.get("/api/account/holdings").status_code == 401 and kite.paths == []

