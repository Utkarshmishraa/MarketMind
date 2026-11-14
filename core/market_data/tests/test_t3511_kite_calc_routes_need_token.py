"""T-3511 (found by the T-3497 agent, 13 Nov 2026): market-data's other Kite GET routes, the owner's Kite API Test
button (GET /api/kite/test/<id>, which can read the account's auctions), today's charges check
(GET /api/kite/charges/today, the day's fills), and the basket / order margin calculations, answered anyone on its
networks with no service token. Now each needs the machine's service token (X-MarketMind-Service-Token), also on GET:
no token or a wrong one is 401 before Kite is asked. The legitimate callers attach it server-side: ideas' Kite API test
and order-margin reads (core/ideas/tests/test_t3511_market_data_reads_send_token.py), trades' charges and basket reads
(trades/kite_calcs.py, already service_headers()). SIMULATED Kite and a SIMULATED token in a temp file; no order."""
from __future__ import annotations

from fastapi.testclient import TestClient

from market_data.tests.test_t1554_account_reads import app_with  # noqa: F401  (the SIMULATED-Kite fixture)
from shared.observability import service_token

LEGS = "leg=NFO:NIFTY26NOVFUT:BUY:75:NRML&leg=NFO:NIFTY26DECFUT:SELL:75:NRML"
GUARDED = ("/api/kite/test/alerts", "/api/kite/test/auctions", "/api/kite/charges/today",
           f"/api/kite/basket-margin?{LEGS}",
           "/api/kite/order-margin?exchange=NFO&tradingsymbol=NIFTY26NOV24000PE&side=SELL&quantity=75&product=NRML")


def test_no_token_is_401_and_kite_is_never_asked(app_with):  # noqa: F811
    http, kite, _ = app_with({})
    bare = TestClient(http.app)
    bare.headers.pop(service_token.HEADER, None)   # a container on the network with no token (old: served)
    for url in GUARDED:
        assert bare.get(url).status_code == 401, url
        assert bare.get(url, headers={service_token.HEADER: "wrong"}).status_code == 401, url
    assert kite.paths == []


def test_with_the_token_the_route_answers(app_with):  # noqa: F811
    """The GET-only fake answers the probe and the charges read; the two margin calculations (Kite POSTs) are served
    with the token in their own suites (test_t2509_order_margin_route, test_t3393_basket_margin: the test client sends
    the token, service_token_setup)."""
    http, _, _ = app_with({})
    for url in GUARDED[:3]:
        assert http.get(url).status_code == 200, url


def test_a_machine_with_no_token_configured_fails_closed(app_with, monkeypatch):  # noqa: F811
    http, kite, _ = app_with({})
    monkeypatch.delenv(service_token.ENV)
    for url in GUARDED:
        assert http.get(url).status_code == 401, url
    assert kite.paths == []
