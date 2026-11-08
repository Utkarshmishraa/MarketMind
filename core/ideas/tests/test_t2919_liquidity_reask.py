"""T-2919 (live 5 Nov: option-quotes p95 1.8-2.0 s; the ideas liquidity check, caller orchestrator-liquidity, made 30 of
64 Kite quote calls in a 2.5-minute sample). Root cause pinned here: the strike probe revisits each symbol's candidate
strikes about every 75 s, past market-data's 60 s OPTION_QUOTE_SERVE_STALE window, so market-data had forgotten every
contract by the next ask and each ask waited on a Kite fetch of its own. Now a probed contract is re-asked in the
background within the window (keep_warm) and held contracts travel in their own batch, so a revisit is answered at once
and its refresh rides the shared fetch.

The market-data side here is a model of core/market_data/chain.py option_quotes (TTL 10 s, serve window 60 s, one fetch
refreshing every contract asked within the window, a request waits only when it has nothing held). Every quote is
SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import pytest

from ideas import clock as clk
from ideas.ideas import liquidity

PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
TTL, SERVE_STALE, FETCH_MAX = 10.0, 60.0, 200   # market_data.chain OPTION_QUOTE_TTL / _SERVE_STALE / _FETCH_MAX


class MarketData:
    """The option-quotes rules of market_data.chain, on the test clock."""

    def __init__(self, now):
        self.now, self.wanted, self.body = now, {}, {}
        self.requests = self.waits = self.kite_calls = 0
        self.asks: dict[str, list[float]] = {}

    def fresh(self, s, t):
        return s in self.body and t - self.body[s] < TTL

    def recent(self, s, t):
        return s in self.body and t - self.body[s] < SERVE_STALE

    def answer(self, symbols, max_wait_ms=None):
        t = self.now()
        self.requests += 1
        for s in symbols:
            self.wanted[s] = t
            self.asks.setdefault(s, []).append(t)
        self.wanted = {s: at for s, at in self.wanted.items() if t - at < SERVE_STALE}
        misses = [s for s in symbols if not self.fresh(s, t)]
        answerable = any(self.fresh(s, t) or self.recent(s, t) for s in symbols)
        held = {s: self.body[s] for s in symbols if self.recent(s, t)}
        if misses:   # ONE Kite fetch: the misses, then every other contract asked within the window that is not fresh
            self.kite_calls += 1
            others = [s for s in self.wanted if s not in misses and not self.fresh(s, t)]
            for s in (misses + others)[:FETCH_MAX]:
                self.body[s] = t
            if not answerable and max_wait_ms is None:   # nothing to answer with: the request waits for the fetch
                self.waits += 1
                held = {s: self.body[s] for s in symbols}
        quotes = {s: {"tradingsymbol": s, "source": "KITE_LIVE", "fetched_at": at, "leg": {"lastPrice": 10.0}}
                  for s, at in held.items()}
        return {"quotes": quotes, "invalid": [], "pending": [s for s in symbols if s not in quotes]}


@pytest.fixture
def market(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(clk, "monotonic", lambda: clock["t"])
    md = MarketData(lambda: clock["t"])

    async def get_json(factory, timeout, url, lenient=False, error_detail=False):
        query = parse_qs(urlparse(url).query)
        return 200, md.answer([unquote(s) for s in query["ts"][0].split(",")], query.get("max_wait_ms", [None])[0])
    monkeypatch.setattr(liquidity, "_get_json", get_json)
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    if hasattr(liquidity, "_start_warm_loop"):   # the test drives warm_tick on its own clock instead of the loop
        monkeypatch.setattr(liquidity, "_start_warm_loop", lambda client_factory=None: None)
    return clock, md


async def _settle():
    for _ in range(5):
        running = getattr(liquidity, "_running_flights", liquidity._FLIGHTS.running)   # the old code had one kind
        tasks = [f.task for f in running()]
        if not tasks:
            return
        await asyncio.wait(set(tasks))


def _tick():
    tick = getattr(liquidity, "warm_tick", None)   # the old code had no keep-warm
    return tick() if tick else []


def test_a_contract_no_longer_probed_is_let_go(market):
    clock, md = market

    async def run():
        await liquidity.prefetch_contract_quotes(["A26NOV100CE"], background=True)
        await _settle()
        for _ in range(60):   # the keep-warm loop ticks every 5 s for 300 s; A is never probed again
            clock["t"] += 5.0
            _tick()
            await _settle()
    asyncio.run(run())
    a = md.asks["A26NOV100CE"]
    assert a[-1] - a[0] < liquidity.WARM_HOLD_S, a            # re-asked only while within its hold
    assert 2 <= len(a) <= liquidity.WARM_HOLD_S // liquidity.REASK_S + 1, a   # old code: asked once, never again


def test_the_mirrored_window_is_market_datas():
    """Read as text: decisions never imports the market-data service (no Kite client in this process)."""
    source = (Path(__file__).resolve().parents[2] / "market_data" / "chain.py").read_text(encoding="utf-8")
    window = re.search(r"^OPTION_QUOTE_SERVE_STALE = ([0-9.]+)", source, re.M)
    assert window and liquidity.MARKET_DATA_SERVE_WINDOW_S == float(window.group(1))
    assert liquidity.REASK_S < liquidity.HELD_ASK_S < liquidity.MARKET_DATA_SERVE_WINDOW_S
