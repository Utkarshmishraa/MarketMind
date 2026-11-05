"""T-1955: decisions' market-context read of one underlying is ONE market-data request built from ONE served chain.

Live 26-30 Oct: /api/oi/analytics p95 1.2-3.8 s in session. decisions read the analytics, the option chain, the
confluence and the whole index list of a symbol as four concurrent requests; each served the chain again, and the
analytics read also summed the day's OI timeline and the previous session from the snapshot store (figures the market
context never uses). SIMULATED Kite, recorded fixture snapshots, fixed clock; no network, no orders."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from market_data import chain as chain_mod
from market_data import signals as sg
from market_data import signals_api
from market_data.api import create_app
from market_data.chain import InsightData
from market_data.tests.test_insight_data import NOW, FakeKite
from market_data.tests.test_signals import LATE, build_store


class CountingKite(FakeKite):
    def __init__(self):
        self.chain_quotes = 0

    async def quote(self, names):
        if any(n.startswith("NFO:") for n in names):
            self.chain_quotes += 1
        return await super().quote(names)


def _client(tmp_path, monkeypatch, kite):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    monkeypatch.setattr(signals_api, "market_session", lambda now=None: {"is_market_open": False})
    monkeypatch.setattr(sg.shared.session, "quiet_since", lambda now, schedule=None: LATE - timedelta(hours=7))
    store = build_store(tmp_path, 150)
    return TestClient(create_app(data=InsightData(kite, ttl=0), store=store, record=False)), store


def test_one_request_answers_chain_analytics_confluence_and_index_from_one_chain(tmp_path, monkeypatch):
    """Old code: the route does not exist (404); decisions made four requests and the chain was served for three."""
    kite = CountingKite()
    client, store = _client(tmp_path, monkeypatch, kite)

    def no_store_read(*_a, **_k):
        raise AssertionError("the market context needs no OI timeline / previous-session read")
    monkeypatch.setattr(store, "timeline", no_store_read)
    monkeypatch.setattr(store, "previous_chain_oi", no_store_read)

    response = client.get("/api/market/option-context/NIFTY")
    assert response.status_code == 200, response.text
    body = response.json()
    assert kite.chain_quotes == 1                                       # one chain build for the whole answer
    assert body["symbol"] == "NIFTY" and body["provider"] == "KITE"
    chain, analytics = body["chain"], body["analytics"]
    assert chain["symbol"] == "NIFTY" and chain["strikes"] and not any(k.startswith("_") for k in chain)
    assert analytics["spot_price"] == chain["spot_price"] == 22421.95 and analytics["provider"] == "KITE"
    assert analytics["timestamp"] == chain["timestamp"]                 # the analytics are that same chain's
    assert body["confluence"] == client.get("/api/confluence/NIFTY?range=2").json()   # the confluence route's answer
    assert body["confluence_error"] is None
    assert body["index"]["symbol"] == "NIFTY" and body["index_error"] is None


def test_an_unserved_symbol_is_refused_like_the_chain_route(tmp_path, monkeypatch):
    """chain_symbols (decisions) remembers the 400 "Unknown symbol" exactly as for the three old reads."""
    client, _ = _client(tmp_path, monkeypatch, CountingKite())
    response = client.get("/api/market/option-context/RELIANCE")
    assert response.status_code == 400 and "Unknown symbol" in response.json()["detail"]


def test_a_confluence_that_cannot_be_computed_is_null_with_its_reason(tmp_path, monkeypatch):
    """The separate confluence read failing was a missing block; here it is null with the reason, the rest answers."""
    client, _ = _client(tmp_path, monkeypatch, CountingKite())

    async def broken(symbol, show, version=None):
        raise ValueError("SIMULATED compute failure")
    client.app.state.signal_model = broken
    body = client.get("/api/market/option-context/NIFTY").json()
    assert body["confluence"] is None and body["confluence_error"] == "ValueError: SIMULATED compute failure"
    assert body["analytics"]["spot_price"] == 22421.95


def test_the_confluence_and_the_index_list_are_read_together_not_one_after_another(tmp_path, monkeypatch):
    """T-2915 (perf probe 5 Nov: option-context over its 500 ms budget): the chain, the confluence and the index list
    were awaited one after another, so the answer took their sum. Here the confluence model can finish only once the
    index list was asked for, and vice versa: old code (sequential) times the confluence out and answers it null."""
    import asyncio
    client, _ = _client(tmp_path, monkeypatch, CountingKite())
    model, indices_read = client.app.state.signal_model, client.app.state.sources.indices
    asked: dict[str, asyncio.Event] = {}

    def event(name):
        return asked.setdefault(name, asyncio.Event())

    async def signal_model(symbol, show, version=None):
        event("confluence").set()
        await asyncio.wait_for(event("index").wait(), 0.5)    # sequential code: the index list is not asked yet
        return await model(symbol, show)

    async def indices():
        event("index").set()
        await asyncio.wait_for(event("confluence").wait(), 0.5)
        return await indices_read()

    client.app.state.signal_model = signal_model
    monkeypatch.setattr(client.app.state.sources, "indices", indices)
    body = client.get("/api/market/option-context/NIFTY").json()
    assert body["confluence_error"] is None and body["confluence"] is not None
    assert body["index_error"] is None and body["index"]["symbol"] == "NIFTY"


def test_t2956_a_deep_itm_call_below_the_spot_floor_gets_an_iv_from_the_parity_spot():
    """5 Nov: 9 of 41 NIFTY calls (23550-23950) had no IV: priced ~596 below 'spot - discounted strike' (~600) because
    the index spot carries no dividends / futures basis. Old code: chain_iv(...) (was implied_volatility) -> None for that call."""
    from market_data.options import RISK_FREE_RATE, chain_iv, parity_spot
    from shared.contracts.option_facts import bs_price
    years, true_spot, vol, spot = 18 / 365, 24380.0, 0.14, 24536.6      # the prices imply a lower spot than the index
    k_itm = 23950.0
    call_itm = bs_price(true_spot, k_itm, years, vol, RISK_FREE_RATE, "CE")
    assert chain_iv(call_itm, spot, k_itm, years, True) is None          # below the floor at the index spot
    pairs = [(k, bs_price(true_spot, k, years, vol, RISK_FREE_RATE, "CE"), bs_price(true_spot, k, years, vol, RISK_FREE_RATE, "PE"))
             for k in (24350.0, 24400.0, 24450.0)]
    implied = parity_spot(pairs, years, spot)
    assert abs(implied - true_spot) < 0.5
    assert abs(chain_iv(call_itm, implied, k_itm, years, True) - vol * 100) < 0.5
    assert parity_spot([(24500.0, None, 10.0)], years, spot) is None and parity_spot([], years, spot) is None
