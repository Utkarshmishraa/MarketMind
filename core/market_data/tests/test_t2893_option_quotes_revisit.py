"""T-2893 / T-2678 (live 5 Nov: /api/market/option-quotes p95 1.4-2.0 s for decisions' liquidity check, budget 500 ms):
the strike probe revisits a symbol's contracts about every 75 s, just past OPTION_QUOTE_SERVE_STALE (60 s). market-data
then held nothing "recent" for the set and the reader waited (up to OPTION_QUOTE_WAIT, 2 s) on a Kite fetch although
every contract had a body seconds past the window. Now a set whose every contract has a body up to
REST_SERVE_STALE_MAX old is answered at once: the contracts are `pending` (the one background fetch refreshes them,
single-flight) and their last bodies are in `stale_quotes`, labelled KITE_STALE with their age, never as a live quote.
A first sight (a contract never held) still waits as before. SIMULATED Kite held by the test, fixed IST clock, no
network, no orders."""
import asyncio
from datetime import datetime

from market_data import chain as chain_mod
from market_data.chain import InsightData
from market_data.tests.test_t1967_single_flight import NOW, HeldKite, _settle, _stock


def _data(monkeypatch):
    monkeypatch.setattr(chain_mod, "datetime", type("D", (datetime,), {"now": staticmethod(lambda tz=None: NOW)}))
    for rule in ("quiet_since", "options_quiet_since"):   # in session (T-3263: option reads use the options rule)
        monkeypatch.setattr(chain_mod.shared.session, rule, lambda now, schedule=None: None)
    kite = HeldKite()
    data = InsightData(kite, ttl=3.0)
    data.engine_ticks = None                                   # REST path only
    return kite, data


def _age(data, symbols, seconds):
    for s in symbols:
        at, body = data._cache[f"optquote:{s}"]
        data._cache[f"optquote:{s}"] = (at - seconds, body)


async def _first_read(kite, data, wanted):
    task = asyncio.create_task(data.option_quotes(wanted, wait=5.0))
    await _settle()
    for gate in kite.release:
        gate.set()
    got = await task
    assert sorted(got["quotes"]) == sorted(wanted) and len(kite.calls) == 1


def test_a_revisit_75_s_later_is_answered_at_once_while_one_refresh_runs(monkeypatch):
    """Old code: the revisit waited the full OPTION_QUOTE_WAIT (2.0 s) on Kite and answered both contracts pending."""
    kite, data = _data(monkeypatch)
    wanted = [_stock(1), _stock(2)]

    async def run():
        await _first_read(kite, data, wanted)
        _age(data, wanted, 75.0)                               # the probe's next visit, past the 60 s window
        task = asyncio.create_task(data.option_quotes(wanted))   # Kite now holds every call: a waiting read blocks
        await _settle()
        answered_at_once = task.done()                         # before: still waiting (up to OPTION_QUOTE_WAIT, 2 s)
        revisit = await task
        assert len(kite.calls) == 2 and sorted(kite.calls[1]) == sorted(f"NFO:{s}" for s in wanted)   # ONE refresh
        again = await data.option_quotes(wanted)               # a second reader joins it: no new Kite call
        await _settle()
        assert len(kite.calls) == 2
        kite.release[-1].set()
        await _settle()
        fresh = await data.option_quotes(wanted)
        return answered_at_once, revisit, again, fresh

    answered_at_once, revisit, again, fresh = asyncio.run(run())
    assert answered_at_once                                    # before: it waited 2.01 s on the held Kite call
    assert revisit["quotes"] == {} and sorted(revisit["pending"]) == sorted(wanted)
    for s in wanted:
        old = revisit["stale_quotes"][s]
        assert old["source"] == chain_mod.SOURCE_STALE and old["stale"] is True   # never shown as live
        assert 75.0 <= old["cache_age_seconds"] < 76.0 and old["timestamp"] and old["tradingsymbol"] == s
    assert sorted(again["pending"]) == sorted(wanted)
    assert sorted(fresh["quotes"]) == sorted(wanted) and fresh["pending"] == [] and fresh["stale_quotes"] == {}


def test_a_first_sight_still_waits_for_its_fetch(monkeypatch):
    """A contract never held has nothing to show: the reader waits for its fetch as before (bounded)."""
    kite, data = _data(monkeypatch)

    async def run():
        await _first_read(kite, data, [_stock(1)])
        _age(data, [_stock(1)], 75.0)
        task = asyncio.create_task(data.option_quotes([_stock(1), _stock(3)], wait=5.0))
        await _settle()
        assert not task.done()                                 # STOCK3 was never quoted: the read waits
        kite.release[-1].set()
        return await task

    got = asyncio.run(run())
    assert sorted(got["quotes"]) == [_stock(1), _stock(3)] and got["pending"] == []


def test_a_body_past_the_stale_bound_is_not_shown_and_the_read_waits(monkeypatch):
    kite, data = _data(monkeypatch)

    async def run():
        await _first_read(kite, data, [_stock(1)])
        _age(data, [_stock(1)], chain_mod.REST_SERVE_STALE_MAX + 1)
        task = asyncio.create_task(data.option_quotes([_stock(1)], wait=0.05))
        await _settle()
        assert not task.done()
        got = await task                                       # nothing held: bounded wait, then pending
        kite.release[-1].set()
        return got

    got = asyncio.run(run())
    assert got["pending"] == [_stock(1)] and got["stale_quotes"] == {} and got["quotes"] == {}
