"""T-2509 F1: the margin one lot needs (Kite's order-margin calculation, through market-data) in the sizing facts, for
option selling, futures and shorts; option buying keeps cash per lot. The app never suggests a size.

Old code: idea_sizing had no ``margin`` input, every non-option-buy card read "margin: outside the read-only
allowlist", POST /risk-budget/size served no margin_per_lot / margin_as_of / margin_source, and it served kelly_full /
kelly_fractional / alternatives. T-2518: the calculation is asked of market-data (the one Kite caller), no longer of the
server's /broker/kite/order-margin. Mocked market-data (httpx.MockTransport), no Kite, no network, no orders."""
from __future__ import annotations

import asyncio

import httpx
import pytest

from ideas import risk_budget as rb
from ideas import risk_budget_router as rbr

CFG = {"allowance": {"include_costs": True, "include_slippage": True}, "expectancy": {"wilson_z": 1.96},
       "equity": {"source_url": "http://127.0.0.1:8000/broker/kite/margins", "timeout_seconds": 3}}
CAP = {"base": 500000.0, "source": "KITE_MARGINS", "live_cash": 400000.0, "unavailable": {}, "notes": []}
MARGIN = {"per_lot": 119000.5, "as_of": "2026-10-30T10:00:00+05:30", "source": "KITE_ORDER_MARGINS"}


def budget(cap=CAP):
    return rb.build_budget(CFG, cap)


def test_option_sell_with_the_kite_margin_states_the_lots_the_cash_covers():
    s = rb.idea_sizing(budget(), CFG, entry=120.0, stop=150.0, lot_size=75, kind="OPTION", side="SELL", margin=MARGIN)
    assert s["margin_per_lot"] == 119000.5 and s["margin_as_of"] == MARGIN["as_of"]
    assert s["margin_source"] == "KITE_ORDER_MARGINS"
    assert s["lots_that_fit_by_margin"] == 3 and s["lots_that_fit"] == 3 and s["fit"] == "FITS"   # 400,000 // 119,000.5
    assert "margin" not in s["unavailable"] and s["cash_per_lot"] is None


def test_futures_and_cash_short_use_the_same_margin_fact():
    fut = rb.idea_sizing(budget(), CFG, entry=24000.0, stop=23900.0, lot_size=75, kind="FUTURE", side="BUY",
                         margin={**MARGIN, "per_lot": 160000.0})
    assert fut["lots_that_fit_by_margin"] == 2 and fut["margin_per_lot"] == 160000.0
    short = rb.idea_sizing(budget(), CFG, entry=1300.0, stop=1320.0, lot_size=1, kind="EQUITY", side="SELL",
                           margin={**MARGIN, "per_lot": 260.0})
    assert short["lots_that_fit_by_margin"] == 1538


@pytest.mark.parametrize("margin, why", [
    (None, "selected idea"),
    ({"per_lot": None, "reason": "Kite session not valid on this machine today"}, "Kite session not valid"),
    ({"per_lot": 0}, "selected idea"),
])
def test_without_a_kite_margin_the_lots_stay_unavailable_with_the_reason(margin, why):
    s = rb.idea_sizing(budget(), CFG, entry=120.0, stop=150.0, lot_size=75, kind="OPTION", side="SELL", margin=margin)
    assert s["margin_per_lot"] is None and s["lots_that_fit_by_margin"] is None and s["fit"] == "UNAVAILABLE"
    assert why in s["unavailable"]["margin"] and "allowlist" not in s["unavailable"]["margin"]


def test_known_margin_but_unknown_cash_is_unavailable_never_guessed():
    cap = {**CAP, "live_cash": None, "unavailable": {"live_cash": "Kite live cash unknown"}}
    s = rb.idea_sizing(budget(cap), CFG, entry=120.0, stop=150.0, lot_size=75, kind="OPTION", side="SELL", margin=MARGIN)
    assert s["margin_per_lot"] == 119000.5 and s["lots_that_fit_by_margin"] is None and s["fit"] == "UNAVAILABLE"


def test_option_buy_reads_cash_and_serves_no_size_suggestion():
    s = rb.idea_sizing(budget(), CFG, entry=120.0, stop=96.0, lot_size=65, targets=[150.0], hit_rate_lb=0.6)
    assert s["cash_per_lot"] is not None and s["margin_per_lot"] is None and s["margin_source"] is None
    assert not [k for k in s if k.startswith("kelly") or k == "alternatives"]
    poor = rb.idea_sizing(budget({**CAP, "live_cash": 100.0}), CFG, entry=120.0, stop=96.0, lot_size=65)
    assert poor["fit"] == "DOES_NOT_FIT" and "alternatives" not in poor and poor["loss_per_lot_at_stop"] == 1560.0


# -- the market-data read (T-2518) -----------------------------------------------------------------------------------

MARKET_DATA = "http://market-data:8004"

def _server(monkeypatch, status=200, body=None, calls=None):
    def respond(request):
        if calls is not None:
            calls.append(request)
        if status != 200:
            return httpx.Response(status, json=body or {"detail": "SESSION_INVALID"})
        return httpx.Response(200, json=body if body is not None else {"total": 119000.5, "span": 98000.5,
                                                                      "fetched_at": MARGIN["as_of"],
                                                                      "source": "KITE_ORDER_MARGINS"})
    monkeypatch.setattr(rbr, "service_client", lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(respond)))
    monkeypatch.setitem(rbr._state, "market_data_url", MARKET_DATA)


def _fetch(**kw):
    args = {"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "side": "SELL", "quantity": 75, "kind": "OPTION",
            "price": 120.0, **kw}
    return asyncio.run(rbr.fetch_order_margin(CFG, **args))


def test_fetch_asks_market_data_for_one_lot_with_the_segment_product(monkeypatch):
    calls = []
    _server(monkeypatch, calls=calls)
    got = _fetch()
    assert got == {"per_lot": 119000.5, "as_of": MARGIN["as_of"], "source": "KITE_ORDER_MARGINS", "product": "NRML"}
    # T-2518 (old code: the server's http://127.0.0.1:8000/broker/kite/order-margin): market-data, caller-tagged
    assert len(calls) == 1 and calls[0].method == "GET"
    assert str(calls[0].url).startswith(MARKET_DATA + "/api/kite/order-margin?")
    assert calls[0].headers.get("x-marketmind-caller") == "orchestrator"
    assert dict(calls[0].url.params) == {"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "side": "SELL",
                                         "quantity": "75", "product": "NRML", "price": "120.0"}
    assert rbr.order_product("NSE", "EQUITY", "SELL") == "MIS" and rbr.order_product("NSE", "EQUITY", "BUY") == "CNC"
    assert rbr.order_product("NFO", "FUTURE", "BUY") == "NRML"


@pytest.mark.parametrize("code, words", [("SESSION_INVALID", "session not valid"),
                                         ("KITE_NOT_CONFIGURED", "development PC"),
                                         ("KITE_ORDER_MARGIN_UNAVAILABLE", "did not return the margin")])
def test_fetch_turns_a_market_data_refusal_into_null_with_the_reason(monkeypatch, code, words):
    _server(monkeypatch, status=503, body={"detail": code})
    got = _fetch()
    assert got["per_lot"] is None and words in got["reason"]


def test_fetch_without_the_contract_never_calls(monkeypatch):
    calls = []
    _server(monkeypatch, calls=calls)
    assert _fetch(tradingsymbol=None)["per_lot"] is None and _fetch(exchange=None)["per_lot"] is None
    assert calls == []


def test_the_router_takes_the_validated_market_data_url(monkeypatch):
    """T-2518: build_router keeps the decisions service's market-data URL (ideas.config, loopback / compose checked);
    without one the margin is unavailable with the reason and nothing is called (never the server)."""
    monkeypatch.setitem(rbr._state, "market_data_url", None)
    rbr.build_router(market_data_url=MARKET_DATA)
    assert rbr._state["market_data_url"] == MARKET_DATA
    calls = []
    monkeypatch.setattr(rbr, "service_client", lambda timeout: calls.append(timeout))
    rbr.build_router()
    got = _fetch()
    assert got["per_lot"] is None and "market-data URL" in got["reason"] and calls == []


def test_size_route_reads_the_margin_only_for_a_non_option_buy(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    asked = []

    async def fake_budget(now=None):
        return CFG, budget()

    async def fake_margin(cfg, **kw):
        asked.append(kw)
        return dict(MARGIN)
    monkeypatch.setattr(rbr, "current_budget", fake_budget)
    monkeypatch.setattr(rbr, "fetch_order_margin", fake_margin)
    app = FastAPI()
    app.include_router(rbr.build_router())
    c = TestClient(app)
    sell = c.post("/api/ideas/risk-budget/size",
                  json={"entry": 120, "stop": 150, "lot_size": 75, "kind": "OPTION", "side": "SELL", "exchange": "NFO",
                        "tradingsymbol": "NIFTY26NOV24000PE"}).json()
    assert sell["margin_per_lot"] == 119000.5 and sell["lots_that_fit_by_margin"] == 3
    assert asked == [{"exchange": "NFO", "tradingsymbol": "NIFTY26NOV24000PE", "side": "SELL", "quantity": 75,
                      "kind": "OPTION", "price": 120.0}]
    buy = c.post("/api/ideas/risk-budget/size", json={"entry": 120, "stop": 96, "lot_size": 65}).json()
    assert len(asked) == 1 and buy["margin_per_lot"] is None and buy["cash_per_lot"] is not None
    assert not [k for k in {**sell, **buy} if k.startswith("kelly") or k == "alternatives"]
