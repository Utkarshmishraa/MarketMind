"""T-4014 (live 17 Nov 2026: MIDCPNIFTY legs on Trades said "no underlying price" while market-data served NIFTY MID
SELECT live; the data collector answered HTTP 404 "not in its universe"). The underlying is read from the collector
first where it answers; an index it cannot answer comes from market-data's own index list (GET /api/market/indices,
the index strip's read; no Kite call), labelled MARKET_DATA with its price time and age; a stale or missing value is a
reason, never a price; a stock keeps the collector's answer. Fails on the old code (MIDCPNIFTY: ltp None, the 404
reason). Mocked services, fixed clock; no network, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

import httpx
import pytest

from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.portfolio_risk import spot_of
from trades.storage import TradeRepository

NOW = datetime(2026, 11, 17, 14, 5, 3, tzinfo=IST)


class Services:
    """The collector (knows NIFTY 50 and a stock only) and market-data's index list."""

    def __init__(self, midcap_at: datetime | None = NOW - timedelta(seconds=2), midcap: float | None = 14283.25):
        self.calls: list[str] = []
        self.midcap_at, self.midcap = midcap_at, midcap
        self.known = {"NIFTY 50": 25453.25, "APLAPOLLO": 2144.25}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = unquote(request.url.path)
        self.calls.append(path)
        if path.startswith("/indicators/"):
            symbol = path[len("/indicators/"):]
            if symbol not in self.known:
                return httpx.Response(404, json={"error": "UNKNOWN_SYMBOL", "symbol": symbol})
            return httpx.Response(200, json={"symbol": symbol, "as_of": NOW.isoformat(), "price": {"ltp": self.known[symbol]},
                                             "tf": {"5m": {"atr14": 12.0}}})
        if path == "/api/market/indices":
            rows = [{"symbol": "NIFTY", "last": 25453.25, "timestamp": NOW.isoformat(), "source": "KITE_LIVE"}]
            if self.midcap is not None:
                rows.append({"symbol": "MIDCPNIFTY", "name": "NIFTY MIDCAP SELECT", "last": self.midcap,
                             "timestamp": self.midcap_at.isoformat() if self.midcap_at else None, "source": "KITE_LIVE"})
            return httpx.Response(200, json={"source": "KITE_LIVE", "provider": "KITE", "indices": rows})
        return httpx.Response(404)


def tracker(tmp_path, services):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(services.handler))


def read(t, symbol):
    async def go():
        async with t._client() as client:
            return await t._underlying(client, symbol, NOW)
    return asyncio.run(go())


def test_index_the_collector_lacks_comes_from_market_data_with_source_and_age(tmp_path):
    services = Services()
    got = read(tracker(tmp_path, services), "MIDCPNIFTY")
    assert got["ltp"] == 14283.25 and got["source"] == "MARKET_DATA" and got["reason"] is None
    assert got["price_at"] == (NOW - timedelta(seconds=2)).isoformat() and got["age_seconds"] == 2.0
    assert services.calls == ["/indicators/NIFTY MID SELECT", "/api/market/indices"]   # the collector first
    quote, kind, words = spot_of([{"kind": "OPTION", "underlying_quote": got}])
    assert quote.price == 14283.25 and kind == "SPOT"
    assert words == "the underlying's live quote (market-data's index list, 2 s old)"


def test_the_collector_stays_first_where_it_answers(tmp_path):
    services = Services()
    got = read(tracker(tmp_path, services), "NIFTY")
    assert got["source"] == "SIGNAL_ENGINE" and got["ltp"] == 25453.25 and got["atr"] == {"5m": 12.0}
    assert "/api/market/indices" not in services.calls


def test_a_stock_is_never_read_from_the_index_list(tmp_path):
    services = Services()
    got = read(tracker(tmp_path, services), "SHIPWAVES")
    assert got["ltp"] is None and got["reason"] == "data collector returned HTTP 404: SHIPWAVES is not in its universe"
    assert "/api/market/indices" not in services.calls


@pytest.mark.parametrize("services,why", [
    (Services(midcap_at=NOW - timedelta(minutes=10)), "market-data MIDCPNIFTY value is stale (600.0s old)"),
    (Services(midcap_at=None), "market-data MIDCPNIFTY value has no time"),
    (Services(midcap=None), "market-data index list has no MIDCPNIFTY"),
])
def test_an_old_or_missing_market_data_value_is_a_reason_never_a_price(tmp_path, services, why):
    got = read(tracker(tmp_path, services), "MIDCPNIFTY")
    assert got["ltp"] is None and got["source"] is None
    assert got["reason"] == f"data collector returned HTTP 404: NIFTY MID SELECT is not in its universe; {why}"


def test_one_index_list_read_serves_every_leg_of_a_pass(tmp_path):
    services = Services()
    t = tracker(tmp_path, services)
    read(t, "MIDCPNIFTY")
    read(t, "MIDCPNIFTY")
    assert services.calls.count("/api/market/indices") == 1

    async def next_pass():
        async with t._client() as client:
            return await t._underlying(client, "MIDCPNIFTY", NOW + timedelta(seconds=1))
    asyncio.run(next_pass())
    assert services.calls.count("/api/market/indices") == 2   # the next pass reads it again


def test_the_tracker_may_reach_market_data_inside_the_stack(monkeypatch):
    from trades.personal_config import _local
    monkeypatch.setenv("MARKETMIND_DOCKER_NETWORK", "1")
    _local("http://market-data:8004")   # no error: market-data is one of the stack's own services
    with pytest.raises(ValueError):
        _local("http://market-data.example.com:8004")
