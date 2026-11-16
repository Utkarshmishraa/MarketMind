"""T-3600 (owner log 14 Nov 2026, Saturday, after a WSL restart): trades started before broker and the collector. The
positions read failed with ConnectError and the next try came 900 s later (recovered 08:11 and 15:15); the personal
tick stream backed off 30 -> 300 s while the collector was down, so prices were up to 5 min stale after it returned.
Now a refused connection (the peer is starting) retries along account_reads.PEER_STARTING_BACKOFF_S (2 .. 30 s), never
later than the normal wait; an answer from the peer (HTTP 503, logged out) keeps the slow back-off. Fixed clocks, a
mocked server (SIMULATED, no live service). Fails on the old code: no peer_starting_wait, a refused read waited 900 s
and the tick stream 30, 60, 120, 300 s."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time, timedelta

import httpx

from trades import account_reads, live_ticks
from trades.live_ticks import RESTING_BACKOFF_S, TickFeed
from trades.personal_trades import IST, PersonalConfig, PersonalTracker
from trades.storage import TradeRepository

SAT = date(2026, 11, 14)


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


class Broker:
    """The server: refuses connections while ``up`` is False (starting), then answers the account reads."""

    def __init__(self):
        self.up, self.calls, self.clock = False, [], None

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request.url.path)
        if not self.up:
            raise httpx.ConnectError("All connection attempts failed", request=request)
        if request.url.path == "/kite/positions":
            return httpx.Response(200, json={"status": "AVAILABLE", "as_of": self.clock.isoformat(),
                                             "open": [], "net": [], "day": []})
        if request.url.path in ("/kite/gtts", "/kite/trade-journal"):
            return httpx.Response(200, json={"status": "AVAILABLE", "items": [], "as_of": self.clock.isoformat()})
        return httpx.Response(404)


def _tracker(tmp_path, broker):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    return PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(broker.handler))


def test_the_fast_steps_are_seconds_and_bounded():
    assert account_reads.peer_refused(httpx.ConnectError("refused"))
    assert account_reads.peer_refused(httpx.ConnectTimeout("timeout"))
    assert not account_reads.peer_refused(RuntimeError("MarketMind server positions HTTP 503"))
    assert not account_reads.peer_refused(None)
    assert [account_reads.peer_starting_wait(n) for n in range(1, 8)] == [2.0, 5.0, 10.0, 20.0, 30.0, 30.0, 30.0]


def test_a_refused_positions_read_retries_in_seconds_and_recovers_soon_after_the_broker_starts(tmp_path):
    broker = Broker()
    tr = _tracker(tmp_path, broker)
    start = ist(SAT, "08:03")

    async def go():
        for i in range(0, 180, 1):            # the worker passes every 3 s; one pass a second is finer still
            at = start + timedelta(seconds=i)
            broker.clock = at
            broker.up = i >= 60               # the broker listens 60 s after trades started
            await tr.offhours_pass(at)
            if tr.state.get("last_sync_status") == "OK":
                return at
        return None

    ok_at = asyncio.run(go())
    assert ok_at is not None, "old code: next try 900 s after the refused read"
    assert (ok_at - start).total_seconds() <= 60 + 30           # within one bounded step of the broker starting
    assert tr._refused_failures == 0 and tr._offhours_failures == 0
    assert tr.state["last_ok_sync_at"]                           # the read, not a guess


def test_while_refused_the_state_says_the_peer_is_starting_and_the_wait_never_exceeds_30_s(tmp_path):
    broker = Broker()
    tr = _tracker(tmp_path, broker)
    at = ist(SAT, "14:59")
    broker.clock = at
    asyncio.run(tr.offhours_pass(at))
    assert tr._refused_failures == 1 and tr._offhours_wait(at) == 2.0
    for n in range(2, 12):
        tr._refused_failures = n
        assert tr._offhours_wait(at) <= 30.0
    due, why = tr.offhours_due(at + timedelta(seconds=1))
    assert not due and account_reads.PEER_STARTING_REASON in why


def test_an_answer_from_the_broker_keeps_the_slow_back_off(tmp_path):
    """Logged out (HTTP 503 from a running broker, tagged as a Kite-login answer as the broker's _personal_error
    sends it): Kite would be called, so the 900 s back-off stays."""
    from shared.contracts.kite_session import kite_login_headers

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"detail": "Kite session not valid"}, headers=kite_login_headers())
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tr = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(handler))
    at = ist(SAT, "11:00")
    asyncio.run(tr.offhours_pass(at))
    assert tr._refused_failures == 0 and tr._offhours_wait(at) == 900.0


MON = date(2026, 11, 16)


def test_a_not_ready_503_at_start_up_retries_in_seconds(tmp_path):
    """16 Nov 2026 06:35 IST: trades started, the broker's /kite/positions answered a plain 503 (not a Kite-login
    answer), a RuntimeError, so the next try waited 900 s (read again 06:50). Now it is the start-up fast lane."""
    broker = Broker()
    broker.up = True
    ready_at = ist(MON, "06:35") + timedelta(seconds=40)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/kite/positions" and broker.clock < ready_at:
            return httpx.Response(503, json={"detail": "Broker positions unavailable (starting)"})
        return broker.handler(request)
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tr = PersonalTracker(repo, PersonalConfig(), transport=httpx.MockTransport(handler))
    start = ist(MON, "06:35")

    async def go():
        for i in range(0, 120):
            at = start + timedelta(seconds=i)
            broker.clock = at
            await tr.offhours_pass(at)
            if tr.state.get("last_sync_status") == "OK":
                return at
        return None

    ok_at = asyncio.run(go())
    assert ok_at is not None, "old code: next try 900 s after the 503"
    assert (ok_at - start).total_seconds() <= 40 + 30


def test_the_start_up_503_lane_is_bounded_and_ends_after_the_first_good_read():
    not_ready = account_reads.PeerNotReady("MarketMind server positions HTTP 503: unavailable")
    steps = len(account_reads.PEER_STARTING_BACKOFF_S)
    assert [account_reads.peer_starting(not_ready, True, n) for n in range(steps + 2)] == [True] * steps + [False] * 2
    assert not account_reads.peer_starting(not_ready, False, 0)                 # after a good read: normal waits
    assert not account_reads.peer_starting(RuntimeError("body incomplete"), True, 0)
    assert account_reads.peer_starting(httpx.ConnectError("refused"), False, 99)  # a refused connect: any time


def test_tick_stream_refused_while_the_collector_starts_retries_in_seconds(caplog):
    feed = TickFeed("http://127.0.0.1:8005", resting=lambda now: True, clock=lambda: ist(SAT, "15:00"))
    feed.set_tokens({1})
    with caplog.at_level(logging.DEBUG, logger=live_ticks.__name__):
        delays = [feed.after_failure(httpx.ConnectError("All connection attempts failed")) for _ in range(7)]
    assert delays == [2.0, 5.0, 10.0, 20.0, 30.0, 30.0, 30.0]          # old: 30, 60, 120, 300, 300, ...
    assert feed.state["reason"] == account_reads.PEER_STARTING_REASON and feed.state["stream"] == "resting"
    lines = [r for r in caplog.records if r.name == live_ticks.__name__]
    assert [r.levelno for r in lines].count(logging.INFO) == 1       # one line per outage, repeats at DEBUG
    # an answer that is not a refused connect keeps the slow ladder
    feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}})
    assert feed.after_failure(RuntimeError("tick stream HTTP 503")) == RESTING_BACKOFF_S[0]
