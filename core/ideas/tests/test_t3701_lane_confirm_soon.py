"""T-3701 (live 16 Nov 2026, PAGEIND NOV 31000 PE): the options lane decided ALERTED at 14:10:07, 7 s after the 14:10
candle closed, but its held alert sounded at 14:11:07: the Desk's confirmation step (T-3549: two passing Desk passes at
least confirm_seconds apart, each on a fresh live quote) only ran on the 30-second worker passes. The lane now runs those
two Desk passes itself (early_exit.run_once): one at its decision and one confirm_seconds (+ a margin) later, so a passing
alert sounds about 10-15 s after the decision. The rule itself is unchanged. Fixed clock, mocked passes; fails on the code
before T-3701 (LiveLane had no confirm_soon and the lane run never woke a Desk pass)."""
from __future__ import annotations

import asyncio
from datetime import datetime
from types import SimpleNamespace

import pytest

from ideas.alerts import service as alert_service
from ideas.clock import IST
from ideas.ideas import early_exit
from ideas.ideas.option_lane import live, record, runner

CFG = {"confirm_passes": 2, "confirm_seconds": 10.0, "confirm_lane": True, "error": None}


class Clock:
    """ideas.clock for the lane: monotonic moves only when slept (or when a pass takes its time)."""

    def __init__(self):
        self.t, self.slept = 0.0, []

    def monotonic(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.slept.append(round(seconds, 3))
        self.t += seconds


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(live.clk, "monotonic", c.monotonic)
    monkeypatch.setattr(live.clk, "sleep", c.sleep)
    monkeypatch.setattr(alert_service, "lifecycle_config", lambda: CFG)
    return c


def _service(mode: str = "LIVE"):
    return SimpleNamespace(store=SimpleNamespace(mode=mode), state={}, clock=None, sessions=None,
                           settings=SimpleNamespace(trade_tracker_url="http://tracker"))


def _passes(monkeypatch, clock: Clock, answers: list[dict], took_s: float = 2.0) -> list:
    calls = []

    async def run_once(store, tracker_url, now=None, build=None):
        calls.append((clock.t, store.mode, tracker_url))
        clock.t += took_s
        return answers.pop(0) if answers else {"positions": 0}
    monkeypatch.setattr(early_exit, "run_once", run_once)
    return calls


def _alerted():
    return [SimpleNamespace(state=record.ALERTED, delay_s=7.0)]


def test_an_alerted_decision_runs_two_desk_passes_confirm_seconds_apart(clock, monkeypatch):
    calls = _passes(monkeypatch, clock, [])

    async def scenario():
        lane = live.LiveLane(_service())
        task = lane.confirm_soon(_alerted())
        assert task is not None, "old code: the lane alert waited for the 30-second worker passes"
        await task
    asyncio.run(scenario())
    # one pass at the decision, the second confirm_seconds + 1 s after the first STARTED (its own 2 s are counted)
    assert [(t, mode, url) for t, mode, url in calls] == [(0.0, "LIVE", "http://tracker"), (11.0, "LIVE", "http://tracker")]
    assert clock.slept == [9.0]


def test_a_worker_pass_already_running_is_waited_out_then_the_confirmation_follows(clock, monkeypatch):
    calls = _passes(monkeypatch, clock, [{"skipped": "busy"}, {"positions": 0}], took_s=0.0)

    async def scenario():
        await live.LiveLane(_service()).confirm_soon(_alerted())
    asyncio.run(scenario())
    assert [t for t, _, _ in calls] == [0.0, live.CONFIRM_BUSY_S, 11.0]   # T-4012: polled every 0.5 s, not 2 s
    assert clock.slept == [live.CONFIRM_BUSY_S, 11.0 - live.CONFIRM_BUSY_S]


def test_a_pass_left_busy_is_left_to_the_regular_worker_passes(clock, monkeypatch):
    calls = _passes(monkeypatch, clock, [{"skipped": "busy"}] * live.CONFIRM_TRIES, took_s=0.0)

    async def scenario():
        await live.LiveLane(_service()).confirm_soon(_alerted())
    asyncio.run(scenario())
    assert len(calls) == live.CONFIRM_TRIES, "no second pass without a first: the regular passes confirm, as before"


def test_no_alert_or_no_live_store_wakes_nothing(clock, monkeypatch):
    calls = _passes(monkeypatch, clock, [])

    async def scenario():
        lane = live.LiveLane(_service())
        assert lane.confirm_soon([SimpleNamespace(state=record.REFUSED, delay_s=7.0)]) is None
        assert lane.confirm_soon([]) is None
        assert live.LiveLane(_service("REPLAY")).confirm_soon(_alerted()) is None
    asyncio.run(scenario())
    assert calls == []


def test_the_lane_run_wakes_the_confirmation_after_its_decisions(clock, monkeypatch):
    calls = _passes(monkeypatch, clock, [])

    async def run_bar_close(at, deps):
        results = _alerted()
        deps.alerted(results)   # T-4012: the runner wakes the confirmation the moment the baseline is written
        return results
    monkeypatch.setattr(runner, "run_bar_close", run_bar_close)

    async def scenario():
        lane = live.LiveLane(_service())

        async def deps():
            return SimpleNamespace(alerted=lane.confirm_soon)
        lane.deps = deps
        lane.strategy_ideas = SimpleNamespace(start=lambda at, deps: None)
        await lane.start(datetime(2026, 11, 16, 14, 10, 2, tzinfo=IST))
        assert lane.confirms, "the confirmation wake is held while it waits"
        await asyncio.gather(*lane.confirms)
        assert lane.service.state["option_lane"]["alerted"] == 1
    asyncio.run(scenario())
    assert len(calls) == 2
