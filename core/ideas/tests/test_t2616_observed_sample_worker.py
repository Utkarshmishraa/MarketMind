"""T-2616: observed-signal price samples are taken by a server worker on a session-aware cadence, never by a read.

Old code: GET /observed-signals sampled the engine's LTP on every read (one call per open symbol), so the Desk had to
poll it every 10 s to keep the samples coming, and the read waited on the engine. Now ``sample_worker`` / ``sample_pass``
sample every ideas.yaml monitoring.observed_sample_seconds while prices can move (shared.session; nothing off-market),
a read builds from the samples with no price call, and the decision events bus gets ``observed_changed`` only when a
signal or an outcome changed (never a price alone). Injected LTP and clock; SIMULATED signals; no engine, no Kite."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest

from ideas import observed_signals as ob
from ideas.observed_signals import SampleCache, track
from ideas.tests.test_t333_observed_signals import EXIT_AT, OPEN_AT, Feed, add, live, one, service  # noqa: F401


@pytest.fixture(autouse=True)
def no_memo(monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)


class Bus:
    def __init__(self):
        self.sent = []

    def change(self, type_, ids=(), **extra):
        self.sent.append((type_, list(ids)))


def test_samples_are_taken_on_the_worker_cadence_with_no_read(live, monkeypatch):
    add(live, "ce000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1), 100.2)
    svc = service(live, feed)
    monkeypatch.setattr(ob, "sample_seconds", lambda params=None: 10.0)
    naps = []

    class Stop(Exception):
        pass

    async def nap(seconds):
        naps.append(seconds)
        if len(naps) == 6:
            raise Stop
        feed.now += timedelta(seconds=seconds)
        feed.ltp += 0.05
    with pytest.raises(Stop):
        asyncio.run(svc.sample_worker(sleep=nap))
    assert naps == [10.0] * 6                                   # the configured cadence
    assert svc.cache.count("ce000001") == 6 and len(feed.calls) == 6   # old code: no worker, no sample without a read


def test_a_read_makes_no_price_call(live):
    add(live, "ce000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1), 100.3)
    svc = service(live, feed)
    view = asyncio.run(svc.view())
    s = one(view, "ce000001")
    assert feed.calls == []                                     # old code: ["NIFTY"] on every read
    assert s["tracking"] is None and s["tracking_reason"] == "NO_SAMPLES_YET" and view["engine"] == "NOT_SAMPLED_YET"
    asyncio.run(svc.sample_pass(feed.now))
    calls = len(feed.calls)
    s = one(asyncio.run(svc.view()), "ce000001")
    assert len(feed.calls) == calls and s["status"] == "RUNNING" and s["tracking"]["price_now"] == 100.3


def test_nothing_is_sampled_off_market(live):
    add(live, "ce000001")
    feed = Feed(datetime(2026, 10, 6, 20, 0, tzinfo=OPEN_AT.tzinfo), 100.3)   # after the close: prices cannot move
    svc = service(live, feed)
    asyncio.run(svc.sample_pass(feed.now))
    assert feed.calls == [] and svc.cache.count("ce000001") == 0


def test_the_event_fires_on_a_change_and_not_on_a_quiet_pass(live):
    add(live, "ce000001")
    feed = Feed(OPEN_AT + timedelta(minutes=1), 100.2)
    svc = service(live, feed)
    svc.events = bus = Bus()
    assert asyncio.run(svc.sample_pass(feed.now)) is True      # the first pass announces the board
    assert bus.sent == [("observed_changed", ["ce000001"])]
    for minute, price in ((2, 100.3), (3, 100.1), (4, 100.4)):  # prices move, the signal stays RUNNING
        feed.now, feed.ltp = OPEN_AT + timedelta(minutes=minute), price
        assert asyncio.run(svc.sample_pass(feed.now)) is False
    assert len(bus.sent) == 1                                   # a price alone is never an event
    feed.now, feed.ltp = OPEN_AT + timedelta(minutes=5), 101.1  # 1R reached: the signal's state changed
    assert asyncio.run(svc.sample_pass(feed.now)) is True and len(bus.sent) == 2
    add(live, "ce000002", bar_open="2026-10-06T10:25:00+05:30")  # a new signal on the board
    feed.now += timedelta(minutes=1)
    assert asyncio.run(svc.sample_pass(feed.now)) is True and bus.sent[-1][1] == ["ce000002", "ce000001"]


def test_the_outcomes_match_read_driven_sampling_on_a_recorded_tape(live):
    """The same tape sampled at the old read rate (one Desk read every 10 s) and by the worker every 10 s gives the
    same best / worst move, frozen flag, partial flag and status: the worker feeds the same SampleCache and track()."""
    add(live, "ce000001")
    tape = [(OPEN_AT + timedelta(seconds=40 + 10 * i), round(100.0 + 0.05 * ((i * 7) % 13 - 4), 2)) for i in range(60)]
    feed = Feed(tape[0][0], tape[0][1])
    svc = service(live, feed)
    for at, price in tape:
        feed.now, feed.ltp = at, price
        asyncio.run(svc.sample_pass(at))
    worker = one(asyncio.run(svc.view()), "ce000001")["tracking"]
    reads = SampleCache()                                       # what the read-driven board held at the same moments
    for at, price in tape:
        reads.add("ce000001", price, at, None, session="2026-10-06")
    now = tape[-1][0]
    old = track("CE", 100.0, 99.0, OPEN_AT, EXIT_AT, reads.bars("ce000001"), reads.last("ce000001"),
                reads.first_at("ce000001"), reads.count("ce000001"), now, price_since=reads.price_since("ce000001"),
                tick_age_s=reads.tick_age("ce000001"))
    for key in ("status", "mfe_r", "mae_r", "partial", "stale", "samples", "price_now", "r_so_far"):
        assert worker[key] == old[key], key


def test_the_cadence_is_a_validated_config_value():
    assert ob.sample_seconds() == 10.0                          # ideas.yaml monitoring.observed_sample_seconds
    for bad in (None, 0, -5, "10", True):
        with pytest.raises(ValueError):
            ob.sample_seconds({"monitoring": {"observed_sample_seconds": bad}})
