"""The options alert lane never blocks the ideas event loop on a store or file read (live 11 Nov 2026 16:36Z:
``event_loop_blocked`` 2.1 s, culprit option_lane/record.py decided_ids, a SQLite read on the loop thread; 6 Nov 04:58Z:
a ``pathlib.stat`` in shared.session.load reached on the loop). Fixed instants, mocked bars and quotes, a real ideas
store in a temporary folder; every price is SIMULATED. No timing asserts: each test records WHICH thread ran the call.

Fails on the code before this change: the recorder's reads and writes, the evening-list and day-candle reads, the
config reads, the contract choice's calendar reads, the per-session schedule loads and the fast pass stop watch's
schedule and quote-age reads all ran on the loop thread.
"""
from __future__ import annotations

import asyncio
import itertools
import threading
from datetime import date, datetime, timedelta

import pytest

import shared.session
from ideas.ideas import my_strategies
from ideas.ideas.option_lane import live, record, runner
from ideas.ideas.option_lane.types import LaneDeps
from shared.contracts.option_contract import Contract
from shared.contracts.ideas_params import load_params
from shared.contracts.bar import Bar
from ideas.ideas.store import IdeaStore
from ideas.tests.lane_baseline import baseline_only

DAY = date(2026, 11, 6)
OPENED = shared.session.session_open_at(DAY)
EXPIRY = date(2026, 11, 24)
NIFTY = [Contract(f"NIFTY26N24{k}CE", 2000 + k, "NIFTY", EXPIRY, float(k), "CE", 75, 0.05, "NFO")
         for k in range(25000, 25400, 50)]


class Threads:
    """Which thread ran each named call."""

    def __init__(self):
        self.seen: dict[str, set[int]] = {}

    def mark(self, name: str) -> None:
        self.seen.setdefault(name, set()).add(threading.get_ident())

    def on(self, thread: int) -> list[str]:
        return sorted(name for name, ids in self.seen.items() if thread in ids)


class WatchedRecorder:
    def __init__(self, inner, threads: Threads):
        self.inner, self.threads = inner, threads

    def __getattr__(self, name):
        method = getattr(self.inner, name)

        def call(*args, **kwargs):
            self.threads.mark(f"recorder.{name}")
            return method(*args, **kwargs)
        return call


@pytest.fixture
def store(tmp_path):
    s = IdeaStore(tmp_path / "orchestrator.sqlite3", "LIVE")
    s.initialize()
    return s


@pytest.fixture
def threads(monkeypatch):
    t = Threads()
    real = shared.session.load

    def load(*args, **kwargs):
        t.mark("shared.session.load")
        return real(*args, **kwargs)
    monkeypatch.setattr(shared.session, "load", load)
    return t


def _bars(at):
    minutes = int((at - OPENED).total_seconds() // 60)
    closes = [25090.0] * 4 + [25120.0] * 120
    return [Bar(OPENED + timedelta(minutes=i), c, c + 5, c - 5, c, 0) for i, c in enumerate(closes[:minutes])]


def _deps(store, threads, at, schedule, params):
    ticks = itertools.count()

    async def bars(token, interval, since):
        return _bars(at) if interval == "1m" else []

    async def quotes(contracts):
        now = at + timedelta(seconds=1)
        return {c["tradingsymbol"]: ({"source": "KITE_WS_LIVE", "timestamp": now.isoformat(),
                                      "leg": {"bidprice": 61.0, "askPrice": 61.5, "openInterest": 750000, "bidQty": 100000, "askQty": 100000, "totalTradedVolume": 600000}}, None)
                for c in contracts}

    async def signals(_at):
        return []

    def watchlist(day):
        threads.mark("watchlist")
        return None

    def prev_levels(day, roots):
        threads.mark("prev_levels")
        return {"NIFTY": (25100.0, 24900.0)}
    return LaneDeps(params=params, tokens={}, contracts={"NIFTY": NIFTY}, index_tokens={"NIFTY": 256265},
                    bars=bars, quote_reader=quotes, watchlist=watchlist, prev_levels=prev_levels, signals=signals,
                    clock=lambda: at + timedelta(seconds=3), monotonic=lambda: next(ticks) * 0.01,
                    recorder=WatchedRecorder(record.StoreRecorder(store), threads), schedule=schedule,
                    mine=my_strategies.Settings())


def _four_checks() -> dict:
    """The qualification step switched off, so the close reaches the quote, the checks, the levels and the write."""
    params = baseline_only(load_params())
    return {**params, "option_lane": {**params["option_lane"], "qualification": {"enabled": False}}}


@pytest.mark.parametrize("params, state", [(baseline_only(load_params()), "REFUSED"), (_four_checks(), "ALERTED")],
                         ids=["qualified by the regime router (no 5-minute bars: refused)", "the four checks: alerted"])
def test_a_close_reads_and_writes_the_store_and_files_off_the_loop_thread(store, threads, params, state):
    schedule = shared.session.load()
    threads.seen.clear()
    at = OPENED + timedelta(minutes=5, seconds=2)

    async def close():
        loop_thread = threading.get_ident()
        results = await runner.run_bar_close(at, _deps(store, threads, at, schedule, params))
        return loop_thread, results
    loop_thread, results = asyncio.run(close())
    assert [r.state for r in results] == [state]
    assert {"recorder.decided", "recorder.retrying", "recorder.record", "watchlist", "prev_levels"} <= set(threads.seen)
    assert threads.on(loop_thread) == []   # no recorder call, file read or schedule load on the event loop


def test_my_strategies_time_helpers_use_the_schedule_they_are_given(threads):
    schedule = shared.session.load()
    threads.seen.clear()
    at = OPENED + timedelta(minutes=31)
    warm = [Bar(shared.session.session_open_at(DAY - timedelta(days=1)) + timedelta(minutes=15 * k), 1, 1, 1, 1, 1)
            for k in range(4)]
    assert my_strategies.latest_close(15, at, schedule) == my_strategies.latest_close(15, at)
    assert my_strategies.series_of(warm, [], DAY, schedule) == my_strategies.series_of(warm, [], DAY)
    threads.seen.clear()
    my_strategies.latest_close(15, at, schedule)
    my_strategies.series_of(warm, [], DAY, schedule)
    my_strategies.due(my_strategies.Settings(), at, schedule)
    assert threads.seen == {}


class FakeService:
    def __init__(self, store, threads):
        self.store, self.state, self.threads = store, {}, threads
        self.sessions = type("Sessions", (), {"schedule": shared.session.load()})()
        self.clock = lambda: OPENED

    async def catalogue(self):
        return {}, {"NIFTY": NIFTY}

    def params(self):
        self.threads.mark("params")
        return load_params()


def test_the_live_lane_reads_its_config_files_off_the_loop_thread(store, threads, monkeypatch):
    real = my_strategies.load

    def load(*args, **kwargs):
        threads.mark("my_strategies.load")
        return real(*args, **kwargs)
    monkeypatch.setattr(my_strategies, "load", load)
    service = FakeService(store, threads)
    threads.seen.clear()

    async def build():
        return threading.get_ident(), await live.LiveLane(service).deps()
    loop_thread, deps = asyncio.run(build())
    assert {"params", "my_strategies.load"} <= set(threads.seen) and threads.on(loop_thread) == []
    assert deps.mine is not None and deps.schedule is service.sessions.schedule
    lane = live.LiveLane(service)
    threads.seen.clear()
    lane.prev_levels(DAY, ("NIFTY",))   # the stored day candles count the previous session on the loaded schedule
    assert "shared.session.load" not in threads.seen


def test_the_fast_pass_stop_watch_reads_its_schedule_and_quote_age_off_the_loop_thread(threads, monkeypatch):
    """The stop watch of every fast pass: the schedule's open (shared.session.load stats two files) and the quote age
    limit (ideas.yaml, stat'ed) are read on a worker thread; the verdict is the same."""
    from ideas import clock as clk
    from ideas.ideas import stop_watch
    from ideas.ideas.pacing import PassTuning
    from ideas.ideas.service import IdeasService
    real_age = stop_watch.quote_max_age_seconds

    def age(*args):
        threads.mark("quote_max_age_seconds")
        return real_age(*args)
    monkeypatch.setattr(stop_watch, "quote_max_age_seconds", age)
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state, service._stop_crossed = PassTuning(), {}, {}
    service._stop_watch_incidents = stop_watch.stop_watch_incidents()
    service._stop_watch_clean_since = None
    opened = datetime(2026, 10, 16, 9, 15, tzinfo=clk.IST)
    now = opened + timedelta(seconds=2)
    idea = {"idea_id": "I1", "symbol": "AAA", "status": "ACTIVE", "family": "STAGED_BREAKOUT", "stop": 10.0,
            "contract": {"tradingsymbol": "AAA26OCT100CE"}}

    async def quotes(contracts):
        leg = {"tradingsymbol": "AAA26OCT100CE", "lastPrice": 9.5, "bidprice": 9.45, "askPrice": 9.55, "bidQty": 100000, "askQty": 100000,
               "lastTradeTime": (now - timedelta(seconds=1)).isoformat()}
        return {"AAA26OCT100CE": ({"tradingsymbol": "AAA26OCT100CE", "source": "KITE_LIVE",
                                   "timestamp": (now - timedelta(seconds=1)).isoformat(), "leg": leg}, None)}
    service._option_quotes = quotes
    threads.seen.clear()

    async def watch():
        return threading.get_ident(), await service._stop_watch([idea], now)
    loop_thread, crossed = asyncio.run(watch())
    assert crossed == frozenset({"AAA"})
    assert {"quote_max_age_seconds", "shared.session.load"} <= set(threads.seen) and threads.on(loop_thread) == []
