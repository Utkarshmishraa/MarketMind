"""T-4199 (live 19 Nov 2026 22:14-22:32, every ideas restart): the owner's Kite switches are read from ideas inside the
request that finds them older than 15 s, so every Kite reader (basket margin, charges, account reads) waited for ideas'
answer or for its 1 s connect timeout: the basket-margin read that began at 22:32:45.6 answered in 1,074 ms, 60 ms after
``kite_switches_unreadable``. Now kept values younger than 45 s answer at once and ONE refresh runs behind them. SIMULATED
switch store (a gate that holds its answer), fixed clock, no network, no sleeps. Each test fails on the code before."""
from __future__ import annotations

import asyncio
import logging

import httpx
import pytest

from market_data import kite_switches


@pytest.fixture(autouse=True)
def _fresh():
    kite_switches.reset()
    yield
    kite_switches.reset()


class Store:
    """A switch store whose answer is held until ``release``; counts its reads."""

    def __init__(self, off: set[str]):
        self.off, self.reads, self.gate, self.down = frozenset(off), 0, None, False

    async def read(self, transport=None):
        self.reads += 1
        if self.gate is not None:
            await self.gate.wait()
        if self.down:
            raise httpx.ConnectTimeout("ideas restarting")
        return self.off


def _clock(start: float = 0.0):
    t = {"now": start}
    return t, (lambda: t["now"])


def test_kept_switches_answer_at_once_while_the_store_is_slow_and_one_refresh_runs_behind(monkeypatch):
    store = Store({"alerts"})
    monkeypatch.setattr(kite_switches, "_read", store.read)
    t, now = _clock()

    async def run():
        assert await kite_switches.off("alerts", now=now) is True               # the first read waits, as ever
        t["now"] = 20.0                                                         # past REFRESH_SECONDS, under 45 s
        store.gate, store.off = asyncio.Event(), frozenset({"charges"})
        for _ in range(3):                                                      # old: the first of these waited forever
            assert await asyncio.wait_for(kite_switches.off("alerts", now=now), 1) is True
        assert store.reads == 2                                                 # ONE refresh, not one per reader
        store.gate.set()
        await kite_switches._state["task"]
        assert await kite_switches.off("alerts", now=now) is False              # the flip applied to the next read
        assert await kite_switches.off("charges", now=now) is True
    asyncio.run(run())


def test_values_older_than_the_stale_bound_are_never_served_the_read_waits_for_a_fresh_one(monkeypatch):
    store = Store({"alerts"})
    monkeypatch.setattr(kite_switches, "_read", store.read)
    t, now = _clock()

    async def run():
        assert await kite_switches.off("alerts", now=now) is True
        t["now"] = kite_switches.STALE_AFTER_SECONDS + 1
        store.off = frozenset()                                                 # the owner switched it back on meanwhile
        assert await kite_switches.off("alerts", now=now) is False              # not the 46 s old value
    asyncio.run(run())


def test_an_unreadable_store_keeps_the_last_values_without_holding_a_read_and_is_said_once(monkeypatch, caplog):
    store = Store({"alerts"})
    monkeypatch.setattr(kite_switches, "_read", store.read)
    t, now = _clock()

    async def run():
        assert await kite_switches.off("alerts", now=now) is True
        t["now"], store.down = 20.0, True
        with caplog.at_level(logging.WARNING, logger="market_data.kite_switches"):
            assert await asyncio.wait_for(kite_switches.off("alerts", now=now), 1) is True
            await kite_switches._state["task"]
            assert await kite_switches.off("alerts", now=now) is True           # kept, not flipped back on
            assert store.reads == 2                                             # and not asked again inside 15 s
    asyncio.run(run())
    assert [r.getMessage().split(" error=")[0] for r in caplog.records] == ["kite_switches_unreadable"]
