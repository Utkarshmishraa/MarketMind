"""T-2893 (live 6 Nov 09:35-10:10: market-data option-quotes p95 1.3-2.0 s, p50 20 ms, budget 500 ms, caller
orchestrator-liquidity). Root cause: one request already carries 59-66 contracts in ONE Kite /quote call of 60-90 ms; the
slow ones are first-sight batches of the strike probe, which waited for their Kite fetch while it queued for the 0.8/s
quote budget behind the minute's other calls (queue_wait_ms 1.15-1.19 s = one slot). Nothing waits on that reader.

Now a reader nothing waits on asks with NO_WAIT_MS and the lane's second look collects the landed quote; waiting reads
(approval, card annotation) keep their full wait in batches of their own. Fails on the old code: no request carried
max_wait_ms and liquidity.second_look_wait did not exist. SIMULATED quotes; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
from urllib.parse import parse_qs, urlparse

import pytest

from ideas import clock as clk
from ideas.ideas import liquidity

PREFETCH = liquidity.prefetch_contract_quotes   # the real read (conftest stubs it for other tests)
BUDGET_MS = 500


def _quote(symbol: str) -> dict:
    return {"tradingsymbol": symbol, "source": "KITE_LIVE", "leg": {"lastPrice": 10.0}}


@pytest.fixture
def market(monkeypatch):
    """market-data as this reader sees it: a contract in ``landed`` is answered, any other is ``pending``."""
    state = {"t": 1000.0, "urls": [], "landed": set(), "land_after": None}
    monkeypatch.setattr(clk, "monotonic", lambda: state["t"])
    monkeypatch.setattr(liquidity, "prefetch_contract_quotes", PREFETCH)
    monkeypatch.setattr(liquidity, "_start_warm_loop", lambda client_factory=None: None)
    liquidity.CACHE.clear()
    liquidity._QSTATE.update(backoff_until=0.0, backoff_reason=None, pending={})
    liquidity._ASKED.clear()
    liquidity._PROBED.clear()

    async def get_json(factory, timeout, url, lenient=False, error_detail=False):
        state["urls"].append(url)
        if state["land_after"] is not None and len(state["urls"]) > state["land_after"]:
            state["landed"] |= {"X26NOV100CE", "Y26NOV100CE"}
        names = parse_qs(urlparse(url).query)["ts"][0].split(",")
        return 200, {"quotes": {s: _quote(s) for s in names if s in state["landed"]}, "invalid": [],
                     "pending": [s for s in names if s not in state["landed"]]}
    monkeypatch.setattr(liquidity, "_get_json", get_json)
    return state


def _limit(url: str) -> str | None:
    return parse_qs(urlparse(url).query).get("max_wait_ms", [None])[0]


async def _settle():
    for _ in range(5):
        tasks = [f.task for f in liquidity._running_flights()]
        if not tasks:
            return
        await asyncio.wait(set(tasks))


def test_the_bound_stays_under_the_route_budget():
    assert 0 < liquidity.NO_WAIT_MS < BUDGET_MS


def test_the_strike_probe_asks_without_waiting_and_a_waiting_read_keeps_its_wait(market):
    async def run():
        await liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True)
        await _settle()
        await liquidity.prefetch_contract_quotes(["Y26NOV100CE"])    # the waiting read (approval, card annotation)
    asyncio.run(run())
    probe, waiting = market["urls"]
    assert _limit(probe) == str(liquidity.NO_WAIT_MS)                # old: no limit, the request waited up to 2 s
    assert _limit(waiting) is None


def test_a_waiting_read_never_joins_the_no_wait_batch(market):
    """A waiting read that joined a no-wait batch would get 'pending' and read NO_QUOTE: it sends its own request (and
    market-data folds both into its one Kite fetch)."""
    async def run():
        probe = asyncio.create_task(liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True))
        await asyncio.sleep(0)
        await liquidity.prefetch_contract_quotes(["X26NOV100CE"])
        await probe
        await _settle()
    asyncio.run(run())
    assert sorted(str(_limit(u)) for u in market["urls"]) == sorted([str(liquidity.NO_WAIT_MS), "None"])


def test_the_second_look_collects_a_quote_that_landed_after_the_no_wait_answer(market):
    market["land_after"] = 1     # the first ask is answered pending; the fetch has landed by the second

    async def run():
        first = await liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True)
        assert liquidity.quote_coming(first["X26NOV100CE"])
        await liquidity.second_look_wait(["x26nov100ce"], 3.5)
        return await liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True)
    answers = asyncio.run(run())
    assert answers["X26NOV100CE"][0]["tradingsymbol"] == "X26NOV100CE"   # judged on a real quote in the same pass
    assert all(_limit(u) == str(liquidity.NO_WAIT_MS) for u in market["urls"])
    assert len(market["urls"]) == 2                                      # stopped as soon as it landed


def test_the_second_look_is_bounded_when_the_quote_never_lands(market):
    async def run():
        await liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True)
        await _settle()
        await liquidity.second_look_wait(["X26NOV100CE"], 3.5)
    asyncio.run(run())
    assert len(market["urls"]) == 1 + liquidity.SECOND_LOOK_ASKS


def test_the_second_look_sends_nothing_when_nothing_is_pending_or_the_backoff_holds(market):
    async def run():
        assert await liquidity.second_look_wait(["X26NOV100CE"], 3.5) == 0   # never asked: not pending, no request
        await liquidity.prefetch_contract_quotes(["X26NOV100CE"], background=True)
        await _settle()
        asked = len(market["urls"])
        liquidity._QSTATE["backoff_until"] = market["t"] + 30.0
        await liquidity.second_look_wait(["X26NOV100CE"], 3.5)
        assert len(market["urls"]) == asked
    asyncio.run(run())
