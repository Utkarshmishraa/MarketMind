"""T-1388 (Test a day 3/8): the engine path reads time only through ideas.clock.

Live parity: with nothing installed the clock is the real one, so every engine read gives what ``datetime.now`` /
``time.monotonic`` gave before. Seam: with a ManualClock installed the same reads (inbox, alert service, monitor,
store stamps, session state, liquidity TTLs and quote ages, the rate limiter) follow the installed time, which is what
the Test-a-day sandbox (T-1390) relies on. The static guard is tests/ops/architecture/test_engine_clock_seam.py."""
from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timedelta, timezone

import pytest

import shared.session
from ideas import clock as clk
from ideas import inbox, storage
from ideas.alerts import service as alert_service
from ideas.ideas import liquidity, monitor
from ideas.ideas.service import IdeasService
from ideas.ideas.pacing import RateLimiter
from ideas.session import MarketSession, MarketSessionEngine

pytestmark = pytest.mark.timing   # T-1709: asserts wall-clock time; the release gate runs it in the serial phase

IST = clk.IST
AT = datetime(2026, 10, 22, 10, 0, tzinfo=IST)   # a Thursday session, 10:00 IST


@pytest.fixture
def manual(monkeypatch):
    clock = clk.ManualClock(AT)
    monkeypatch.setattr(clk, "_current", clock)
    return clock


def test_clock_seam_default_is_the_real_clock():
    assert clk.current() is shared.session.SYSTEM_CLOCK and clk.current().label == "LIVE"
    before_wall, before_mono, before_epoch = datetime.now(timezone.utc), time.monotonic(), time.time()
    at, mono, epoch, ist, today = clk.now(), clk.monotonic(), clk.epoch(), clk.now(IST), clk.today()
    after_wall, after_mono, after_epoch = datetime.now(timezone.utc), time.monotonic(), time.time()
    assert before_wall <= at <= after_wall and at.tzinfo is timezone.utc
    assert before_mono <= mono <= after_mono and before_epoch <= epoch <= after_epoch
    assert ist.utcoffset() == timedelta(hours=5, minutes=30) and before_wall <= ist <= after_wall
    assert today in {before_wall.astimezone(IST).date(), after_wall.astimezone(IST).date()}


def test_clock_seam_live_parity_of_engine_reads():
    """Default clock: the engine helpers read real time exactly as their old datetime.now calls did."""
    before = datetime.now(timezone.utc)
    stamps = [datetime.fromisoformat(inbox._now()), alert_service._now(), monitor.clock(),
              datetime.fromisoformat(storage.utc_iso())]
    after = datetime.now(timezone.utc)
    for stamp in stamps:
        assert before <= stamp <= after and stamp.utcoffset() == timedelta(0)
    assert clk.current() is shared.session.SYSTEM_CLOCK


def test_clock_seam_manual_clock_moves_only_forward():
    clock = clk.ManualClock(AT)
    assert clock.now() == AT and clock.now().tzinfo is timezone.utc and clock.monotonic() == 0.0
    assert clock.advance(90) == AT + timedelta(seconds=90) and clock.monotonic() == 90.0
    assert clock.set(AT + timedelta(minutes=5)) == AT + timedelta(minutes=5) and clock.monotonic() == 300.0
    assert clock.epoch() == (AT + timedelta(minutes=5)).timestamp()
    with pytest.raises(ValueError):
        clock.advance(-1)
    with pytest.raises(ValueError):
        clock.set(AT)
    with pytest.raises(ValueError):
        clk.ManualClock(datetime(2026, 10, 22, 10, 0))   # naive
    asyncio.run(clock.sleep(3600))                        # a wait only yields: the driver owns time
    assert clock.monotonic() == 300.0


def test_clock_seam_use_restores_the_previous_clock_on_error():
    clock = clk.ManualClock(AT)
    with pytest.raises(RuntimeError):
        with clk.use(clock):
            assert clk.current() is clock and clk.now() == AT and clk.today() == date(2026, 10, 22)
            raise RuntimeError("boom")
    assert clk.current() is shared.session.SYSTEM_CLOCK


def test_clock_seam_engine_reads_follow_the_installed_clock(manual):
    assert datetime.fromisoformat(inbox._now()) == AT
    assert alert_service._now() == AT and monitor.clock() == AT
    assert storage.utc_iso() == AT.astimezone(timezone.utc).isoformat()
    assert clk.today() == date(2026, 10, 22)
    engine = MarketSessionEngine()
    assert engine.current_session() == engine.current_session(AT)
    manual.set(datetime(2026, 10, 22, 16, 30, tzinfo=IST))
    assert engine.current_session() == engine.current_session(datetime(2026, 10, 22, 16, 30, tzinfo=IST))
    assert engine.current_session() != MarketSession.ACTIVE


def test_clock_seam_last_completed_session_reads_the_clock(manual):
    service = IdeasService.__new__(IdeasService)
    service.sessions = MarketSessionEngine()
    during = service.last_completed_session()
    assert during == service.last_completed_session(AT) and during < date(2026, 10, 22)
    manual.set(datetime(2026, 10, 22, 17, 0, tzinfo=IST))
    assert service.last_completed_session() == date(2026, 10, 22)


def test_clock_seam_liquidity_ttl_and_quote_age_follow_the_clock(manual):
    symbol = "T1388TEST26OCT100CE"
    quote = {"source": "KITE_LIVE", "timestamp": AT.isoformat(), "leg": {"lastPrice": 12.5}}
    try:
        liquidity._store(symbol, clk.monotonic(), (quote, None))
        assert liquidity._fresh_quote(symbol) == (quote, None)
        assert liquidity._last_live(symbol)["leg"]["lastPrice"] == 12.5
        manual.advance(liquidity._ttl() + 1)          # simulated time passes the cache TTL: no longer fresh
        assert liquidity._fresh_quote(symbol) is None
        manual.advance(120)                            # its own timestamp is now older than the gate's age limit
        assert liquidity._last_live(symbol) is None
    finally:
        liquidity.CACHE.pop(liquidity._quote_key(symbol), None)
        liquidity.CACHE.pop(liquidity._live_key(symbol), None)


def test_clock_seam_rate_limiter_runs_at_speed_on_a_manual_clock(manual):
    """Live the limiter spaces requests in real seconds; on the sandbox clock its waits only yield (no real sleep)."""
    async def grants(limiter, n):
        for _ in range(n):
            await limiter.wait()
        return limiter.granted
    started = time.monotonic()
    assert asyncio.run(grants(RateLimiter(2.0), 40)) == 40   # 20 s of spacing live
    assert time.monotonic() - started < 2.0


def test_clock_seam_rate_limiter_live_spacing_unchanged():
    async def grants(limiter, n):
        for _ in range(n):
            await limiter.wait()
    started = time.monotonic()
    asyncio.run(grants(RateLimiter(20.0), 3))                # 2 waits of 0.05 s on the real clock
    assert time.monotonic() - started >= 0.09
