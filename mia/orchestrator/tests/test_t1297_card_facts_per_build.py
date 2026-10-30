"""T-1297 (live 22 Oct 10:48, ~50 pending option cards): "Desk refresh took 3.4-8.8 s; slowest part: checking each idea".
The raw monitor_build_slow lines (Operations events, read-only) named the stage: annotate.row.card_facts summed 13-26 s
per build (annotate.rows 2.3-3.9 s wall at ANNOTATE_CONCURRENCY 8), against backtest 0.1-0.9, option_quote 0.1-2.0 and
risk_gate 0.2-0.7.

Root cause: card_risk.card_facts read, for EVERY card, what is per underlying or per build: one signal-engine
/indicators HTTP call (up to 3 s), one stored daily-bar SQLite read + daily-context pass for the underlying, one more
per open position's underlying, and the India VIX daily bars. 50 cards on ~10 underlyings meant ~50 HTTP calls and
~100+ SQLite reads per refresh. Now one memo per annotate_gate call (card_risk._once) reads each once and every card
shares it; the facts are the same (display only, D-006; no verdict reads them).

Counting, not timing, decides: 60 cards on 3 underlyings + 2 open positions -> 3 indicator calls and 3 + 2 + 1 (VIX)
store reads per build (old: 60 and 60 + 120 + 60). One budget check with a simulated 0.2 s engine answer shows the
wall-time effect. Every row is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

from orchestrator.ideas import card_risk
from orchestrator.ideas.router.card_annotation import ANNOTATE_CONCURRENCY
from orchestrator.ideas.series import IST

UNDERLYINGS = ("NIFTY", "BANKNIFTY", "RELIANCE")
CARDS = 60
NOW = datetime(2026, 10, 22, 10, 48, tzinfo=IST)
POSITIONS = [{"id": "p1", "status": "OPEN", "underlying": "INFY", "quantity": 25},
             {"id": "p2", "status": "OPEN", "underlying": "TCS", "quantity": 50}]


class Store:
    def __init__(self):
        self.reads: list[str] = []

    def daily_bars(self, key):
        self.reads.append(key)
        return []


def _cards():
    return [{"kind": "OPTION", "entry": 100.0 + i, "stop": 80.0,
             "contract": {"underlying": UNDERLYINGS[i % len(UNDERLYINGS)], "expiry": "2026-10-28",
                          "option_type": "CE", "strike": 25000 + i, "lot_size": 75}} for i in range(CARDS)]


def _engine(monkeypatch, latency: float = 0.0) -> list[str]:
    calls: list[str] = []

    async def indicators(symbol, timeout=3.0):
        calls.append(symbol)
        if latency:
            await asyncio.sleep(latency)   # a simulated engine answer time (fake), not a wait in the code under test
        return {"ltp": 25000.0, "as_of": "2026-10-22T10:47:00+05:30", "atr": {"5minute": 40.0}}
    monkeypatch.setattr(card_risk, "indicators", indicators)
    return calls


async def _annotate(store, cards, shared_for_call):
    """The annotate_gate shape: cards concurrently, at most ANNOTATE_CONCURRENCY at a time, one shared dict per call."""
    bound = asyncio.Semaphore(ANNOTATE_CONCURRENCY)

    async def one(subject):
        async with bound:
            return await card_risk.card_facts(
                SimpleNamespace(store=store), subject=subject, idea={"horizon": "OPTION"}, budget={"one_r": 1000},
                cfg={}, og_cfg=None, day=None, positions=POSITIONS, positions_reason=None, sizing=None, now=NOW,
                shared=shared_for_call())
    return await asyncio.gather(*(one(s) for s in cards))


def test_card_facts_read_each_underlying_once_per_build_not_per_card(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))
    calls = _engine(monkeypatch)
    store = Store()
    memo_call = {"memo": {}}
    new = asyncio.run(_annotate(store, _cards(), lambda: memo_call))
    assert sorted(calls) == sorted(UNDERLYINGS), calls                   # old: one engine call per card (60)
    per_key = {k: store.reads.count(k) for k in set(store.reads)}
    assert all(n == 1 for n in per_key.values()), per_key                # old: 60 VIX reads, 20 per underlying, 60 per position
    assert len(store.reads) == len(UNDERLYINGS) + len(POSITIONS) + 1, store.reads

    # the old path (no memo: every card reads for itself) gives the same facts
    calls.clear()
    store_old = Store()
    old = asyncio.run(_annotate(store_old, _cards(), lambda: {}))
    assert len(calls) == CARDS and len(store_old.reads) == CARDS * (1 + len(POSITIONS) + 1)
    assert [json.dumps(f, sort_keys=True, default=str) for f in new] == \
        [json.dumps(f, sort_keys=True, default=str) for f in old]


def test_sixty_cards_fit_the_desk_budget_when_the_engine_is_slow(monkeypatch, tmp_path):
    """The wall-time effect, counted instead of timed (22 Oct: the 0.7 s wall-clock margin failed three times under gate
    load, because the CPU part of 60 cards inflates both paths alike): the engine wait a build pays is the number of
    sequential WAVES of engine calls x the engine's answer time. Shared memo: the 3 underlyings are asked once, all in
    flight together = 1 wave. Old path: 60 calls, at most ANNOTATE_CONCURRENCY in flight = ceil(60 / 8) = 8 waves
    (1.6 s at a 0.2 s engine). The fake engine's sleep is a simulated answer time, not a wait in the code under test."""
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))
    state = {"inflight": 0, "max": 0, "calls": 0}

    async def indicators(symbol, timeout=3.0):
        state["calls"] += 1
        state["inflight"] += 1
        state["max"] = max(state["max"], state["inflight"])
        await asyncio.sleep(0.01)
        state["inflight"] -= 1
        return {"ltp": 25000.0, "as_of": "2026-10-22T10:47:00+05:30", "atr": {"5minute": 40.0}}
    monkeypatch.setattr(card_risk, "indicators", indicators)

    def waves() -> int:
        return -(-state["calls"] // max(1, state["max"]))

    asyncio.run(_annotate(Store(), _cards(), lambda memo={"memo": {}}: memo))
    assert state["calls"] == len(UNDERLYINGS) and state["max"] == len(UNDERLYINGS) and waves() == 1, state
    state.update(inflight=0, max=0, calls=0)
    asyncio.run(_annotate(Store(), _cards(), lambda: {}))   # the old path: every card asks the engine itself
    assert state["calls"] == CARDS and state["max"] == ANNOTATE_CONCURRENCY, state
    assert waves() == -(-CARDS // ANNOTATE_CONCURRENCY) == 8, state


def test_a_failed_shared_read_is_the_same_unavailable_answer_for_every_card(monkeypatch, tmp_path):
    monkeypatch.setenv("MARKET_EVENTS_DIR", str(tmp_path))
    _engine(monkeypatch)

    class Broken(Store):
        def daily_bars(self, key):
            super().daily_bars(key)
            raise OSError("database is locked")
    store = Broken()
    facts = asyncio.run(_annotate(store, _cards()[:9], lambda memo={"memo": {}}: memo))
    assert all(f["vix"]["state"] == "UNAVAILABLE" for f in facts)
    assert all(store.reads.count(k) == 1 for k in set(store.reads)), store.reads   # the failure is shared, not retried per card
