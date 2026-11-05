"""T-2996 (6 Nov audit F9: broker grew ~60 MB/h in session). Old code: market_data_service._CACHE and
holding_analysis_service._FUND_CACHE were plain dicts that kept every symbol ever asked for the life of the process,
and dashboard_market._fetch / live_prices_service._orchestrator_quote built a new httpx client for every read.
SIMULATED upstream answers only (httpx.MockTransport); no network, no Kite, no orders."""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI

from src.core import http_clients
from src.core.bounded_cache import BoundedCache
from src.services import holding_analysis_service as has
from src.services import live_prices_service as lp
from src.services import market_data_service as mds
from src.services.market_data import dashboard_market as market

_REAL_CLIENT = httpx.Client


class _Clock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def test_bounded_cache_drops_the_least_recently_used_and_aged_entries():
    clock = _Clock()
    cache: BoundedCache[int] = BoundedCache(3, 100, clock=clock)
    for key in "abc":
        cache.put(key, ord(key))
    assert cache.get("a") == (clock.now, ord("a"))     # a read makes "a" the newest
    cache.put("d", 4)
    assert len(cache) == 3 and cache.get("b") is None  # "b" was the least recently used
    clock.now += 101
    assert cache.get("a") is None                      # past the age limit on read
    cache.put("e", 5)
    assert len(cache) == 1                             # a write drops every aged entry


def test_analysis_cache_keeps_at_most_its_bound_of_symbols(monkeypatch):
    """Old code: 1,005 symbols analysed -> 1,005 results held forever."""
    monkeypatch.setattr(mds, "_CACHE", BoundedCache(mds._CACHE_MAX_KEYS, mds._CACHE_MAX_AGE_S))
    for index in range(mds._CACHE_MAX_KEYS + 5):
        mds._cache_set(f"SYM{index}", {"i": index})
    assert len(mds._CACHE) == mds._CACHE_MAX_KEYS
    assert mds._cache_get("SYM0") is None and mds._cache_get(f"SYM{mds._CACHE_MAX_KEYS + 4}") == {
        "i": mds._CACHE_MAX_KEYS + 4}


def test_fundamentals_cache_is_bounded_and_still_saves_the_repeat_read(monkeypatch):
    calls = []

    class _Ticker:
        def __init__(self, symbol):
            calls.append(symbol)
            self.symbol = symbol

    monkeypatch.setitem(sys.modules, "yfinance", SimpleNamespace(Ticker=_Ticker))
    monkeypatch.setattr(has, "yahoo_symbol_candidates", lambda symbol, hint: [f"{symbol}.NS"])
    monkeypatch.setattr(has, "quiet_info", lambda ticker: {"trailingPE": 10.0, "for": ticker.symbol})
    clock = _Clock()
    monkeypatch.setattr(has, "_FUND_CACHE", BoundedCache(has._FUND_CACHE_MAX_KEYS, has._FUND_CACHE_MAX_AGE_S, clock))
    assert has._load_fundamentals("INFY", "NSE")["for"] == "INFY.NS"
    assert has._load_fundamentals("INFY", "NSE")["for"] == "INFY.NS" and calls == ["INFY.NS"]   # served from memory
    for index in range(has._FUND_CACHE_MAX_KEYS + 10):
        has._load_fundamentals(f"S{index}", "NSE")
    assert len(has._FUND_CACHE) == has._FUND_CACHE_MAX_KEYS
    clock.now += has._FUND_CACHE_MAX_AGE_S + 1
    has._load_fundamentals("S300", "NSE")
    assert calls.count("S300.NS") == 1 and len(has._FUND_CACHE) == 1   # every aged entry dropped on that write
    has._load_fundamentals("S300", "NSE")
    assert calls.count("S300.NS") == 1


def _factory(made, handler):
    def make(**kw):
        made.append(kw)
        return _REAL_CLIENT(transport=httpx.MockTransport(handler), **kw)
    return make


def test_dashboard_quote_reads_share_one_client(monkeypatch):
    """Old code: one httpx.Client (CA bundle + connection) per market-data read."""
    stamp = datetime.now(timezone.utc).isoformat()

    def source(request):
        return httpx.Response(200, json={"provider": "KITE", "mode": "MONITOR_ONLY", "quotes": {
            "NSE:A": {"last_price": 101, "ohlc": {"close": 100}, "timestamp": stamp}}})

    made = []
    monkeypatch.setattr(market, "_marketdata_base_url", lambda: "http://127.0.0.1:8004")
    monkeypatch.setattr(market.httpx, "Client", _factory(made, source))
    for _ in range(3):
        market.clear_quote_batches()           # each read goes to market-data
        assert market.quotes(["NSE:A"])["quotes"][0]["last_price"] == 101
    assert len(made) == 1


def test_ideas_quote_reads_share_one_client(monkeypatch):
    """Old code: httpx.get per 50-symbol batch (a client per call)."""
    seen = []

    def source(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"quotes": []})

    made = []
    monkeypatch.setattr(lp.httpx, "Client", _factory(made, source))
    for _ in range(2):
        _, errors = lp._orchestrator_quote([f"NSE:S{i}" for i in range(51)])
        assert errors == []
    assert len(seen) == 4 and len(made) == 1


def test_app_shutdown_closes_the_shared_clients(monkeypatch):
    made = []
    monkeypatch.setattr(httpx, "Client", _factory(made, lambda r: httpx.Response(200)))
    client = http_clients.shared("probe", 1.0)
    assert http_clients.shared("probe", 1.0) is client

    from src.app_factory import lifespan

    async def run():
        async with lifespan(FastAPI()):
            assert not client.is_closed
    asyncio.run(run())
    assert client.is_closed
    assert http_clients.shared("probe", 1.0) is not client and len(made) == 2


@pytest.mark.parametrize("bad", [(0, 10), (5, 0)])
def test_bounded_cache_refuses_a_meaningless_bound(bad):
    with pytest.raises(ValueError):
        BoundedCache(*bad)
