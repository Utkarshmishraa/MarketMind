"""T-267: passes start a settle margin after each bar close, an entry's latency is read from its trigger bar's CLOSE
(the stored ``bar_time`` = event.at already IS that close: ``bar.ts + bar length``), and a non-urgent request gives up
at its pass deadline. The discrete-event (virtual) clock harness below runs passes with production timings: Kite round
trips, the limiter and pauses cost production seconds, CPU and SQLite cost none (the equity latency test uses it).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from ideas import clock as clk
from ideas.ideas.pacing import PassTuning
from ideas.tests.fake_kite import SESSION, at_ist

UTC = timezone.utc


# ── the schedule: passes start a settle margin after each bar close ────────────────────────────────────────────

def test_the_next_pass_starts_a_settle_margin_after_the_next_bar_close():
    from ideas.ideas.pacing import next_bar_close
    base = at_ist(SESSION, "10:00")
    assert next_bar_close(base, 1) == at_ist(SESSION, "10:01")
    assert next_bar_close(base + timedelta(seconds=59), 1) == at_ist(SESSION, "10:01")
    assert next_bar_close(base + timedelta(minutes=3), 5) == at_ist(SESSION, "10:05")
    assert next_bar_close(at_ist(SESSION, "10:14"), 15) == at_ist(SESSION, "10:15")


def test_the_settle_margin_is_tunable_and_never_negative():
    assert PassTuning.from_env({"IDEAS_BAR_SETTLE_SECONDS": "2"}).bar_settle_s == 2.0
    assert PassTuning.from_env({"IDEAS_BAR_SETTLE_SECONDS": "-4"}).bar_settle_s == 0.0
    assert PassTuning().bar_settle_s == 5.0



def test_latency_is_kept_from_the_close_with_the_bar_start_alongside():
    from ideas.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service.state = PassTuning(), {}
    service._latencies, service._latency_day = [], None
    now = datetime(2026, 10, 8, 5, 0, tzinfo=UTC)
    report = {"latencies": [
        {"type": "ACTIVATED", "family": "STAGED_BREAKOUT", "kind": "OPTION", "seconds": 141.0},
        {"type": "NEW_IDEA", "family": "PULLBACK", "kind": "EQUITY", "seconds": 1000.0},
        {"type": "NEW_IDEA", "family": "OPTION_TREND", "kind": "OPTION", "seconds": 400.0},
        {"type": "WATCHLIST", "family": "STAGED_BREAKOUT", "kind": "OPTION", "seconds": 5.0}]}
    service._note_latency(report, now)
    view = service.state["timeliness"]
    assert view["events"] == 3                                     # WATCHLIST is not an entry event
    assert sorted(x["seconds_from_bar_start"] for x in service._latencies) == [201.0, 700.0, 1900.0]
    assert view["p50_seconds"] == 400.0 and view["p50_from_bar_start_seconds"] == 700.0
    assert view["within_target_pct"] == 0.0                         # from the close, exactly as before


# ── end to end: the real worker on a discrete-event (virtual) clock ───────────────────────────────────────────────
# The event loop's clock is virtual: when nothing is runnable it jumps to the next timer instead of sleeping, so the
# Kite round trips (0.7 s), the history limiter (2 requests/s), the publish delay and every loop pause cost their
# production seconds, while CPU and SQLite work (run inline, not in threads) cost none. This is the "discrete-event
# clock" the earlier scaled-time attempt lacked; it measures scheduling and request plumbing, not CPU speed.

import selectors


class _VirtualSelector:
    def __init__(self, loop_ref: list) -> None:
        self._real, self._loop = selectors.DefaultSelector(), loop_ref

    def select(self, timeout=None):
        ready = self._real.select(0)
        if ready or timeout == 0:
            return ready
        if timeout is None:
            raise RuntimeError("virtual loop idle with no timer (work pending on a thread?)")
        self._loop[0].virtual += timeout
        return []

    def __getattr__(self, name):
        return getattr(self._real, name)


class VirtualLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        ref: list = []
        super().__init__(_VirtualSelector(ref))
        ref.append(self)
        self.virtual = 0.0
        self._clock_resolution = 1e-9   # exact virtual time: a timer never fires early (real loops: ~1-16 ms)

    def time(self) -> float:
        return self.virtual


async def _inline(func, /, *args, **kwargs):                    # SQLite work costs no virtual time, deterministic
    return func(*args, **kwargs)


class VirtualPasses:
    """One VirtualLoop for a whole test (T-1732): ``clk.monotonic`` (T-1388, the engine's only time seam) reads its
    virtual time and ``asyncio.to_thread`` runs inline, so pass budgets, Kite round trips and the limiter cost virtual
    seconds and the test's wall time is CPU only (the T-267 / T-939 short-budget passes waited their real 0.2 s each).
    Use as a context manager; ``run`` runs one awaitable, ``run_for`` a background coroutine for virtual seconds."""

    def __init__(self, monkeypatch) -> None:
        self.loop = VirtualLoop()
        monkeypatch.setattr(clk, "monotonic", self.loop.time)
        monkeypatch.setattr(asyncio, "to_thread", _inline)

    def __enter__(self) -> "VirtualPasses":
        return self

    def __exit__(self, *exc) -> None:
        self.loop.close()

    def time(self) -> float:
        return self.loop.time()

    def run(self, awaitable):
        asyncio.set_event_loop(self.loop)
        try:
            return self.loop.run_until_complete(awaitable)
        finally:
            asyncio.set_event_loop(None)

    def run_for(self, factory, seconds: float) -> None:
        async def main():
            task = asyncio.ensure_future(factory())
            await asyncio.sleep(seconds)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.run(main())


def short_daily_history(service, monkeypatch, sessions: int = 80) -> None:
    """T-1732: fake_kite stores 300 identical daily bars per symbol and every pass rebuilds each symbol's daily contexts
    over all of them (equity.daily_contexts: CPU only, the virtual clock never sees it; ~12 s of the T-568 run). The
    last ``sessions`` bars give the same last context (breakout lookback 20, ATR 14, universe min_history_sessions
    60)."""
    real = service.store.daily_bars
    monkeypatch.setattr(service.store, "daily_bars", lambda symbol: real(symbol)[-sessions:])


def test_a_slow_request_gives_up_at_its_pass_deadline_instead_of_waiting_for_an_urgent_one():
    from ideas.ideas.pacing import LimiterDeadline, RateLimiter

    async def main():
        limiter = RateLimiter(100.0)
        limiter.urgent += 1                                     # an urgent request is waiting for its slot
        try:
            await limiter.wait(urgent=False, deadline=clk.monotonic() + 0.05)
        except LimiterDeadline:
            return True
        finally:
            limiter.urgent -= 1
        return False
    assert asyncio.run(main()) is True
