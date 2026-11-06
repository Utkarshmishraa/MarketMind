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


def _sets(n=15, per=6):
    return [[f"S{i}26NOV{100 + k * 5}{'CE' if k % 2 else 'PE'}" for k in range(per)] for i in range(n)]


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


def _simulate(clock, minutes=5.0, revisit=75.0):
    """The live shape: one fast pass about every ``revisit`` s works 15 symbols' candidate strikes, one chunk a second
    (a burst), each chunk's probe followed by its lane's second look once the batches landed; the keep-warm loop ticks
    every WARM_TICK_S in between. Returns the answers each second look judged."""
    sets = _sets()
    judged = []

    async def run():
        start = clock["t"]
        while clock["t"] - start < minutes * 60:
            into = (clock["t"] - start) % revisit
            if into < len(sets):
                symbols = sets[int(into)]
                await liquidity.prefetch_contract_quotes(symbols, background=True)
                await _settle()
                await liquidity.second_look_wait(symbols, 3.5)   # the lane's second look (service.run_lane)
                judged.append((clock["t"], await liquidity.prefetch_contract_quotes(symbols, background=True)))
                await _settle()
            if int(clock["t"] - start) % 5 == 0:
                _tick()
                await _settle()
            clock["t"] += 1.0
    asyncio.run(run())
    return judged


def test_a_probe_revisit_every_75s_is_answered_from_what_market_data_holds(market):
    """Old code: every revisit re-asked contracts market-data had forgotten (asked > 60 s ago), so every one of the 60
    probe asks of 5 minutes waited on a Kite fetch of its own (60 waits, 60 Kite calls). Now the refreshes ride a shared
    fetch, and since T-2893 no ask of this reader waits at all, its first sights included (15 waits before)."""
    clock, md = market
    judged = _simulate(clock)
    print(f"requests={md.requests} waits={md.waits} kite_calls={md.kite_calls}")
    assert md.waits == 0, md.waits                           # old: 60 (one per probe ask); T-2919: 15
    assert md.requests <= 66, md.requests                     # old: 60 (now 63: the first sights' second asks)
    assert md.kite_calls <= 36, md.kite_calls                 # old: 60 (now 33)
    gaps = [b - a for asks in md.asks.values() for a, b in zip(asks, asks[1:])]
    assert max(gaps) < SERVE_STALE, max(gaps)                 # old: 75 s; every re-ask inside market-data's window
    # answer quality: every second look judges a quote for every contract (never 'pending'), fetched at most
    # REASK_S + WARM_TICK_S + market-data's TTL ago; the gate still judges each by its own exchange time (60 s)
    ages = [at - quote["fetched_at"] for at, answers in judged for quote, _why in answers.values() if quote]
    assert all(quote is not None for _at, answers in judged for quote, _why in answers.values())
    assert max(ages) <= liquidity.REASK_S + liquidity.WARM_TICK_S + TTL, max(ages)
    print(f"max_age={max(ages)} judged={len(judged)}")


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


def test_a_first_sight_beside_a_held_contract_is_collected_by_the_second_ask(market):
    """T-2893: this reader's batch asks with NO_WAIT_MS, so a first sight next to a held contract no longer needs a batch
    of its own: it comes back 'pending', and the lane's second ask collects it (T-2402)."""
    clock, md = market

    async def run():
        await liquidity.prefetch_contract_quotes(["A26NOV100CE"], background=True)
        await _settle()
        clock["t"] += 12.0   # A's cached answer expired at the ideas side, still held at market-data
        await liquidity.prefetch_contract_quotes(["A26NOV100CE", "NEW26NOV100CE"], background=True)
        await _settle()
        await liquidity.second_look_wait(["NEW26NOV100CE"], 3.5)
        return await liquidity.prefetch_contract_quotes(["A26NOV100CE", "NEW26NOV100CE"], background=True)
    answers = asyncio.run(run())
    assert md.requests == 3 and md.waits == 0, (md.requests, md.waits)   # A; A + NEW in one batch; the re-ask. T-2919: 1 wait
    assert answers["A26NOV100CE"][0] is not None, answers
    assert answers["NEW26NOV100CE"][0] is not None, answers              # judged on a real quote in the same pass


def test_the_mirrored_window_is_market_datas():
    """Read as text: decisions never imports the market-data service (no Kite client in this process)."""
    source = (Path(__file__).resolve().parents[2] / "market_data" / "chain.py").read_text(encoding="utf-8")
    window = re.search(r"^OPTION_QUOTE_SERVE_STALE = ([0-9.]+)", source, re.M)
    assert window and liquidity.MARKET_DATA_SERVE_WINDOW_S == float(window.group(1))
    assert liquidity.REASK_S < liquidity.HELD_ASK_S < liquidity.MARKET_DATA_SERVE_WINDOW_S
