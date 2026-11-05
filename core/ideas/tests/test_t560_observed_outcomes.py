"""T-560 (post-session review 9 Oct, F9): observe-mode signals get outcomes. All 20 observed signals of 9 Oct ended
EXPIRED / SESSION_OVER_NO_SAMPLES because the board only had in-memory LTP samples. After the time exit, each signal is
now walked over 1-minute bars of its underlying (T-300 rules), stored once, and counted in an "observed hit rate (n)".
SIMULATED bars only (no engine, no Kite, no network). Nothing here is approvable."""
import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from ideas import observed_signals as ob
from ideas.ideas.series import Bar as IdeaBar
from ideas.ideas.store import IdeaStore
from ideas.observed_signals import IST, Bar, ObservedSignals
from ideas.observed_signals_router import build_router
from ideas.signal_router import _SCHEMA
from ideas.tests.test_t333_observed_signals import EXIT_AT, Feed, add, run_app

DAY = "2026-10-06"
T0 = datetime(2026, 10, 6, 10, 25, tzinfo=IST)            # the 10:20 5m signal bar closed at 10:25
AFTER = EXIT_AT + timedelta(minutes=5)


@pytest.fixture(autouse=True)
def no_memo(monkeypatch):
    monkeypatch.setattr(ob, "MEMO_SECONDS", 0)
    monkeypatch.setattr(ob, "SERVE_STALE_SECONDS", 0)   # T-2301: every read builds (no kept view served)


@pytest.fixture
def live(tmp_path):
    store = IdeaStore(tmp_path / "o.sqlite3", "LIVE")
    store.initialize()
    with store.connect() as conn:
        conn.executescript(_SCHEMA)
    return store


def flat(n=300, at=T0, price=100.0):
    return [Bar(at + timedelta(minutes=m), price, price + 0.1, price - 0.1, price) for m in range(n)]


class Bars:
    def __init__(self, series=None, error=None):
        self.series, self.error, self.calls = series or {}, error, []

    async def fetch(self, token, start, end):
        self.calls.append((token, start, end))
        if self.error:
            raise self.error
        return self.series.get(token, [])


def svc(live, now, bars):
    feed = Feed(now)
    return ObservedSignals(live, clock=lambda: feed.now, ltp_fetch=feed.fetch, bars_fetch=bars.fetch,
                           window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None)), feed


def one(view, sid):
    return next(s for s in view["signals"] if s["id"] == sid)


def test_after_the_close_an_observed_signal_without_samples_gets_a_bar_outcome_and_a_hit_rate(live):
    add(live, "r1000001")                                         # CE 100 / stop 99 -> 1R = 101
    add(live, "st000002", side="PE", entry=100.0, stop=101.0, symbol="BANKNIFTY")
    win = flat(5) + [Bar(T0 + timedelta(minutes=5), 100.0, 101.2, 99.9, 101.1)] + flat(260, T0 + timedelta(minutes=6), 100.5)
    bars = Bars({256265: win})
    service, _ = svc(live, AFTER, bars)
    # the PE signal shares the token in the fixture; give it its own series through a second token
    with live.connect() as conn:
        conn.execute("UPDATE engine_signals SET payload_json=replace(payload_json, '256265', '260105') WHERE signal_id='st000002'")
    bars.series[260105] = [Bar(T0, 100.0, 101.3, 99.9, 101.2)] + flat(260, T0 + timedelta(minutes=1))
    v = asyncio.run(service.view())
    r1, st = one(v, "r1000001"), one(v, "st000002")
    # old code: EXPIRED with tracking_reason SESSION_OVER_NO_SAMPLES and no outcome
    assert r1["status"] == "R1_HIT" and r1["closed"] is True and r1["tracking_reason"] is None
    assert r1["outcome"]["first_event"] == "R1" and r1["outcome"]["hit_1r"] == 1 and r1["outcome"]["source"] == "KITE_1M_BARS"
    assert st["status"] == "STOP" and st["outcome"]["first_event"] == "STOP" and st["outcome"]["r_at_1r"] == -1.0
    rate = v["observed_hit_rate"]
    assert rate["session"]["n"] == 2 and rate["session"]["hit_1r"] == 1 and rate["session"]["rate"] == 0.5
    assert rate["all_sessions"]["n"] == 2 and "too few to judge (n=2" in rate["all_sessions"]["note"]
    assert "UNPROVEN" in rate["basis"] and "no costs" in rate["basis"]
    assert all(s["approvable"] is False for s in v["signals"]) and v["approvable"] is False
    # computed once: a later read does not fetch again and keeps the same row
    calls = len(bars.calls)
    again = asyncio.run(service.view())
    assert len(bars.calls) == calls and one(again, "r1000001")["outcome"] == r1["outcome"]
    # T-953: the read stored nothing (old code wrote both rows here); the worker pass stores them, once
    ob.initialize(live)
    with live.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM observed_signal_outcomes").fetchone()[0] == 0
    assert asyncio.run(service.record_outcomes()) == 2 and len(bars.calls) == calls
    with live.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM observed_signal_outcomes WHERE session=?", (DAY,)).fetchone()[0] == 2
    assert asyncio.run(service.record_outcomes()) == 0
    assert one(asyncio.run(service.view()), "r1000001")["outcome"] == r1["outcome"]


def test_the_worker_pass_records_a_closed_session_without_any_read(live):
    """T-953: the outcome worker finds the session with unrecorded observed signals and stores them; no GET needed."""
    add(live, "wk000001")
    ob.initialize(live)
    bars = Bars({256265: flat()})
    service, _ = svc(live, AFTER, bars)
    assert asyncio.run(service.record_outcomes()) == 1
    with live.connect() as conn:
        row = conn.execute("SELECT session, status, first_event FROM observed_signal_outcomes").fetchone()
    assert tuple(row) == (DAY, "COMPLETE", "TIME")
    before = ObservedSignals(live, clock=lambda: EXIT_AT - timedelta(minutes=10), bars_fetch=bars.fetch,
                             window_end=lambda: EXIT_AT.timetz().replace(tzinfo=None))
    add(live, "wk000002")
    calls = len(bars.calls)
    assert asyncio.run(before.record_outcomes()) == 0 and len(bars.calls) == calls   # before the exit: no fetch, no row


def test_no_outcome_before_the_time_exit_and_no_bar_fetch(live):
    add(live, "ru000001")
    bars = Bars({256265: flat()})
    service, _ = svc(live, EXIT_AT - timedelta(minutes=10), bars)
    s = one(asyncio.run(service.view()), "ru000001")
    assert s["outcome"] is None and s["outcome_reason"] == "SESSION_NOT_OVER" and bars.calls == []


def test_bars_unavailable_is_said_and_retried_never_guessed(live):
    add(live, "un000001")
    bars = Bars(error=RuntimeError("kite down"))
    service, _ = svc(live, AFTER, bars)
    mono = [1000.0]
    service.monotonic = lambda: mono[0]
    s = one(asyncio.run(service.view()), "un000001")
    assert s["outcome"] is None and s["outcome_reason"] == "BARS_UNAVAILABLE" and s["status"] == "EXPIRED"
    bars.error, bars.series = None, {256265: flat()}
    mono[0] += ob.BARS_RETRY_SECONDS   # T-2941: a read asks again after the retry window (the worker always asks)
    s = one(asyncio.run(service.view()), "un000001")
    assert s["outcome"]["first_event"] == "TIME" and s["status"] == "TIME_EXIT"


def test_incomplete_bars_are_not_stored(live):
    add(live, "in000001")
    ob.initialize(live)   # T-948: Orchestrator startup makes the table; a read no longer creates it
    bars = Bars({256265: flat(30)})                               # bars stop at 10:55, long before the 14:30 exit
    service, _ = svc(live, AFTER, bars)
    s = one(asyncio.run(service.view()), "in000001")
    assert s["outcome"] is None and s["outcome_reason"] == "BARS_OPEN"
    with live.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM observed_signal_outcomes").fetchone()[0] == 0


def test_hit_rate_counts_every_session_with_n():
    rows = [{"status": "COMPLETE", "hit_1r": 1, "first_event": "R1", "r_at_1r": 1.0}] * 5 + \
           [{"status": "COMPLETE", "hit_1r": 0, "first_event": "STOP", "r_at_1r": -1.0}] * 15 + \
           [{"status": "INVALID_RISK", "hit_1r": None}]
    rate = ob.hit_rate(rows)
    assert rate["n"] == 20 and rate["hit_1r"] == 5 and rate["rate"] == 0.25 and rate["stops"] == 15
    assert rate["mean_r_at_1r"] == -0.5 and rate["note"] is None
    assert ob.hit_rate([])["rate"] is None


def test_endpoint_uses_the_apps_ideas_service_bars(live):
    add(live, "ep000001")
    calls = []

    class Cache:
        def bars(self, token, interval, start):
            return []

    async def history(token, interval, start, end, urgent=True, deadline=None):
        calls.append((token, interval, urgent))
        return [IdeaBar(T0 + timedelta(minutes=m), 100.0, 100.1, 99.9, 100.0, 0) for m in range(250)]

    app = FastAPI()
    app.state.ideas_service = SimpleNamespace(cache=Cache(), _history=history)
    feed = Feed(AFTER)
    app.include_router(build_router(live, clock=lambda: feed.now, ltp_fetch=feed.fetch))
    body = run_app(app, "GET", "/api/ideas/observed-signals").json()
    assert calls == [(256265, "1m", False)]
    assert body["signals"][0]["outcome"]["first_event"] == "TIME" and body["observed_hit_rate"]["session"]["n"] == 1
