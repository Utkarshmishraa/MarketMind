"""T-3305 (live 6-12 Nov 2026): the trades TickFeed streams from the collector and retried every 2 s all night while the
collector rested: personal_tick_stream_down about 1,790 times an hour, the stream state "down" all night. Now the
retry follows shared.session (personal_config.quiet_since on the Tracker's calendar): off market a slow back-off and
the state "resting" ("collector resting"); in session the 2 s retry and "down" as before. The log keeps the exception's
message. Fixed clocks, a mocked engine (SIMULATED, no live service). Fails on the old code: TickFeed had no session rule
(no ``resting``), marked every failure "down" and logged only the exception type."""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, time

import httpx

from trades import live_ticks
from trades.live_ticks import RESTING_BACKOFF_S, RESTING_REASON, TickFeed
from trades.personal_trades import IST, PersonalConfig

FRI, SAT = date(2026, 10, 23), date(2026, 10, 24)


def ist(day: date, hhmm: str) -> datetime:
    return datetime.combine(day, time.fromisoformat(hhmm), IST)


def tracker_rule(cfg: PersonalConfig):
    """The rule tick_worker passes: shared.session's quiet spell on the Tracker's calendar."""
    from trades.personal_config import quiet_since
    return lambda now: quiet_since(now, cfg) is not None


def test_the_session_rule_rests_the_feed_at_night_and_on_the_weekend_never_in_session():
    rule = tracker_rule(PersonalConfig())
    assert rule(ist(FRI, "22:00")) and rule(ist(SAT, "03:00")) and rule(ist(FRI, "16:30"))
    assert not rule(ist(FRI, "10:30")) and not rule(ist(FRI, "15:00"))


def test_off_market_a_failure_is_the_collector_resting_with_a_slow_back_off(caplog):
    feed = TickFeed("http://127.0.0.1:8005", resting=tracker_rule(PersonalConfig()), clock=lambda: ist(FRI, "22:00"))
    feed.set_tokens({1})
    with caplog.at_level(logging.INFO, logger=live_ticks.__name__):
        # an answer from the collector (T-3600: a refused connect, the collector starting, retries in seconds instead)
        delays = [feed.after_failure(RuntimeError("tick stream HTTP 503")) for _ in range(6)]
    assert delays == [30.0, 60.0, 120.0, 300.0, 300.0, 300.0] == list(RESTING_BACKOFF_S) + [300.0, 300.0]   # old: 2 s
    assert feed.state["stream"] == "resting" and feed.state["reason"] == RESTING_REASON and not feed.connected()
    assert feed.state["error"] == "RuntimeError"
    lines = [r for r in caplog.records if r.name == live_ticks.__name__]
    assert all(r.levelno == logging.INFO and "personal_tick_stream_resting" in r.getMessage() for r in lines)
    assert "tick stream HTTP 503" in lines[0].getMessage()                    # the message is kept
    assert not any("personal_tick_stream_down" in r.getMessage() for r in lines)
    # 300 s at the slowest: 12 tries an hour instead of ~1,790
    assert 3600 / delays[-1] <= 12


def test_in_session_the_retry_and_the_down_state_are_as_before(caplog):
    feed = TickFeed("http://127.0.0.1:8005", resting=tracker_rule(PersonalConfig()), clock=lambda: ist(FRI, "10:30"))
    with caplog.at_level(logging.INFO, logger=live_ticks.__name__):
        assert feed.after_failure(RuntimeError("tick stream HTTP 503")) == 2.0
    assert feed.state["stream"] == "down" and "reason" not in feed.state
    line = [r for r in caplog.records if r.name == live_ticks.__name__][-1]
    assert line.levelno == logging.WARNING and "personal_tick_stream_down error=RuntimeError" in line.getMessage()
    assert "tick stream HTTP 503" in line.getMessage()


def test_a_successful_read_resets_the_back_off_and_the_reason():
    feed = TickFeed("http://127.0.0.1:8005", resting=lambda now: True, clock=lambda: ist(FRI, "22:00"))
    feed.after_failure(None)
    feed.after_failure(None)
    feed.apply({"ws": {"state": "connected", "connected": True}, "ticks": {}})
    assert feed.state["stream"] == "open" and "reason" not in feed.state
    assert feed.after_failure(None) == RESTING_BACKOFF_S[0]


def _engine(calls: list):
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(503)
    return httpx.MockTransport(handler)


async def _run_for(feed: TickFeed, seconds: float) -> None:
    task = asyncio.create_task(feed.run(lambda fresh: asyncio.sleep(0)))
    await asyncio.sleep(seconds)
    feed.stop()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass


def test_the_run_loop_waits_off_market_and_retries_fast_in_session():
    resting_calls, session_calls = [], []
    resting = TickFeed("http://collector:8005", transport=_engine(resting_calls), retry_s=0.01,
                       resting=lambda now: True, clock=lambda: ist(SAT, "03:00"))
    resting.set_tokens({1})
    asyncio.run(_run_for(resting, 0.3))
    session = TickFeed("http://collector:8005", transport=_engine(session_calls), retry_s=0.01,
                       resting=lambda now: False, clock=lambda: ist(FRI, "10:30"))
    session.set_tokens({1})
    asyncio.run(_run_for(session, 0.3))
    assert len(resting_calls) == 1 and resting.state["stream"] == "resting"           # old: a try every retry_s
    assert len(session_calls) > 5 and session.state["stream"] == "down"


def test_the_back_off_ends_when_the_quiet_spell_ends():
    calls: list = []
    clock = {"now": ist(FRI, "08:59")}
    feed = TickFeed("http://collector:8005", transport=_engine(calls), retry_s=0.01,
                    resting=lambda now: now < ist(FRI, "09:00"), clock=lambda: clock["now"])
    feed.set_tokens({1})

    async def drive():
        task = asyncio.create_task(feed.run(lambda fresh: asyncio.sleep(0)))
        await asyncio.sleep(0.1)
        assert len(calls) == 1                                                          # resting: 30 s back-off
        clock["now"] = ist(FRI, "09:00")                                                # the pre-open
        await asyncio.sleep(0.2)
        feed.stop()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(drive())
    assert len(calls) > 2 and feed.state["stream"] == "down"


def test_the_readers_say_collector_resting_not_down():
    feed = TickFeed("http://127.0.0.1:8005", resting=lambda now: True, clock=lambda: ist(FRI, "22:00"))
    feed.after_failure(None)
    assert live_ticks._down_words(feed) == RESTING_REASON
    feed.resting = None
    feed.after_failure(None)
    assert live_ticks._down_words(feed) == "live stream down"


def test_the_tracker_builds_its_feed_with_the_session_rule(monkeypatch):
    from trades import personal_config
    seen = []
    monkeypatch.setattr(personal_config, "quiet_since", lambda now, cfg: seen.append(now) or ist(FRI, "15:40"))

    class Tracker(live_ticks.LivePriceMixin):
        cfg = PersonalConfig()

        def open_tokens(self):
            return set()

    tracker = Tracker()

    async def drive():
        task = asyncio.create_task(tracker.tick_worker())
        await asyncio.sleep(0.05)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(drive())
    assert tracker.feed.resting is not None and tracker.feed.resting(ist(FRI, "22:00")) is True
    assert seen == [ist(FRI, "22:00")]
