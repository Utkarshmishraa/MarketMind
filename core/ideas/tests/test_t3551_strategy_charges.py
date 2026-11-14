"""T-3551 (owner 14 Nov 2026: use Kite's calculations for every strategy margin and cost): the strategy engine's charges
read (shared.contracts.strategy_math.read_charges) and the single-leg margin read.

Fails on the old code: there was no ``read_charges`` (a strategy's costs could not come from Kite's virtual contract note
through market-data) and ``margin_legs`` refused a single leg ("2 to 4 legs"). SIMULATED market-data (httpx
MockTransport), no Kite, no network. A failure is not_read with its reason, a leg nothing could price leaves the total
unstated (None), never 0; Kite's numbers lead and the modelled ones are labelled MODELLED when Kite did not answer."""
from __future__ import annotations

from datetime import date

import httpx

from shared.contracts import market_data_client
from shared.contracts import strategy_math as sm
from shared.contracts.strategy_math import Leg
from shared.observability import service_token

EXPIRY = date(2026, 11, 17)


def _legs(*rows):
    return [Leg(kind, side, price, lot_size=75, strike=strike, expiry=EXPIRY, exchange="NFO",
                tradingsymbol=f"NIFTY26N17{strike}{kind}") for kind, side, price, strike in rows]


SPREAD = _legs(("CE", "BUY", 150.0, 25000), ("CE", "SELL", 70.0, 25200))


def _client(body, status=200, seen=None):
    def answer(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.update(path=request.url.path, legs=request.url.params.get_list("leg"),
                        caller=request.headers.get("X-MarketMind-Caller"),
                        auth=request.headers.get(service_token.HEADER))
        return httpx.Response(status, json=body)
    return httpx.Client(transport=httpx.MockTransport(answer))


def test_kites_contract_note_leads_and_the_request_carries_each_legs_price_and_the_token():
    seen: dict = {}
    body = {"kite_state": "OK", "source": "KITE_CHARGES_CALCULATION", "basis": "b", "fetched_at": "x",
            "orders": [{"tradingsymbol": "A", "status": "OK"}, {"tradingsymbol": "B", "status": "OK"}],
            "summary": {"kite_total": 55.2, "model_total": 54.0, "diff": -1.2}}
    with _client(body, seen=seen) as client:
        got = sm.read_charges(client, SPREAD)
    assert seen["path"] == market_data_client.CHARGES_LEGS_PATH
    assert seen["legs"] == ["NFO:NIFTY26N1725000CE:BUY:75:NRML:150", "NFO:NIFTY26N1725200CE:SELL:75:NRML:70"]
    assert seen["caller"] == "strategy-math" and seen["auth"]
    assert got["state"] == "ok" and got["total"] == 55.2 and got["source"] == "KITE" and got["model_total"] == 54.0


def test_kite_not_answering_gives_the_modelled_total_labelled():
    body = {"kite_state": "SESSION_INVALID", "source": "MODELLED_CHARGES", "basis": "MODELLED ...",
            "orders": [{"tradingsymbol": "A", "status": "MODELLED"}, {"tradingsymbol": "B", "status": "MODELLED"}],
            "summary": {"kite_total": None, "model_total": 54.0}}
    with _client(body) as client:
        got = sm.read_charges(client, SPREAD)
    assert got["state"] == "ok" and got["total"] == 54.0 and got["source"] == "MODELLED"
    assert got["kite_state"] == "SESSION_INVALID"


def test_a_leg_nothing_priced_leaves_the_total_unstated_never_zero():
    body = {"kite_state": "KITE_CHARGES_UNAVAILABLE", "orders": [{"tradingsymbol": "A", "status": "MODELLED"},
                                                                 {"tradingsymbol": "B", "status": "UNMODELLED"}],
            "summary": {"kite_total": None, "model_total": 20.0}}
    with _client(body) as client:
        got = sm.read_charges(client, SPREAD)
    assert got["total"] is None and got["unpriced"] == ["B"]


def test_failures_are_not_read_with_the_reason():
    with _client({"detail": "x"}, status=500) as client:
        assert sm.read_charges(client, SPREAD) == {"state": "not_read", "reason": "market-data answered 500 (x)"}
    no_price = _legs(("CE", "BUY", 0.0, 25000))
    with _client({}) as client:
        got = sm.read_charges(client, no_price)
    assert got["state"] == "not_read" and "entry price" in got["reason"]


def test_a_single_leg_is_a_kite_basket_now():
    specs, reason, _ = sm.margin_legs(SPREAD[:1])
    assert reason is None and specs == ["NFO:NIFTY26N1725000CE:BUY:75:NRML:150"]   # old code: "2 to 4 legs"
