"""T-267: entry alerts of contracts already at WATCHLIST / IDEA within about 90 s of the trigger bar's CLOSE.

Reference point (stated once, used everywhere here): the target (``PassTuning.latency_target_s`` = 90 s) is from
the trigger bar's CLOSE, and the stored ``bar_time`` (= event.at) already IS that close for every family (staged:
``bar.ts + 1 min``; equity / intraday options: ``bar.ts + bar length``). So ``detected_at - bar_time`` is the
from-close latency; the bar START is ``bar_time - bar length`` and is recorded alongside for comparison
(``*_from_bar_start_seconds``). The 8 Oct reading "p50 155 s from bar_time" is therefore already from the close.

The 8 Oct live failure (n=84, p50 155 s / p90 341 s from the close) had three causes these tests pin:
1. every entry of a fast pass was stamped and saved only when the whole pass ended (up to the 75 s budget), and the
   pass decided on bars closed by its START, then slept a fixed 15 s: a ~90 s cycle unrelated to bar closes;
2. armed symbols were ordered (rank, distance, symbol), so a pass that ran out of budget skipped the same tail
   every time (the P..S underlyings at 300-484 s);
3. the screen and slow work ran at the same priority as the armed contracts.

4. (found 8 Oct evening) a watched contract with no plan yet is stored as WATCH_ONLY, which was not "armed".
The end-to-end test at the bottom runs the real worker on a discrete-event (virtual) clock: Kite round trips, the
limiter and pauses cost production seconds, CPU and SQLite cost none (scaled real time had scaled those too).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from orchestrator import clock as clk
from orchestrator.ideas import service as service_module
from orchestrator.ideas import pacing as pacing_module
from orchestrator.ideas.pacing import PassTuning
from orchestrator.tests.fake_kite import SESSION, at_ist, build_service, lifecycle_only

UTC = timezone.utc


# ── the schedule: passes start a settle margin after each bar close ────────────────────────────────────────────

def test_the_next_pass_starts_a_settle_margin_after_the_next_bar_close():
    from orchestrator.ideas.pacing import next_bar_close, seconds_to_next_pass
    base = at_ist(SESSION, "10:00")
    assert next_bar_close(base, 1) == at_ist(SESSION, "10:01")
    assert next_bar_close(base + timedelta(seconds=59), 1) == at_ist(SESSION, "10:01")
    assert next_bar_close(base + timedelta(minutes=3), 5) == at_ist(SESSION, "10:05")
    assert next_bar_close(at_ist(SESSION, "10:14"), 15) == at_ist(SESSION, "10:15")
    # a pass that ends at 10:00:20 waits for 10:01:05, not a fixed 15 s (old: next pass 10:00:35, unaligned)
    assert seconds_to_next_pass(base + timedelta(seconds=20), 1, 5.0) == 45.0
    # ended inside the settle window of the close just gone: only the rest of the window
    assert seconds_to_next_pass(base + timedelta(seconds=2), 1, 5.0) == 3.0
    # overran a close: start on that close's settle point at once
    assert seconds_to_next_pass(base + timedelta(seconds=59, microseconds=500000), 1, 5.0) == 5.5
    # slow loop on the 5-minute grid (the 15-minute equity closes are on it too)
    assert seconds_to_next_pass(at_ist(SESSION, "10:12"), 5, 5.0) == 185.0


def test_the_settle_margin_is_tunable_and_never_negative():
    assert PassTuning.from_env({"IDEAS_BAR_SETTLE_SECONDS": "2"}).bar_settle_s == 2.0
    assert PassTuning.from_env({"IDEAS_BAR_SETTLE_SECONDS": "-4"}).bar_settle_s == 0.0
    assert PassTuning().bar_settle_s == 5.0


# ── armed symbols are never starved ────────────────────────────────────────────────────────────────────────────

def test_armed_symbols_rotate_when_a_pass_cannot_reach_them_all(tmp_path, monkeypatch):
    """40 armed underlyings, a budget that fits about five a pass: every one is checked within ten passes. The old
    fixed order (rank, distance, symbol) checked the same first ones every pass and never the tail. Virtual clock
    (T-1732): the 0.2 s budget and the 7 ms round trips are virtual seconds, so "about five a pass" is exact."""
    with VirtualPasses(monkeypatch) as virtual:
        service, kite, names = build_service(tmp_path, symbols=60, watch=5, scale=100.0, monkeypatch=monkeypatch)
        armed_tokens = set(range(1, 41))
        kite.breakout = armed_tokens
        kite.prices = {names[t - 1]: 101.5 for t in armed_tokens}
        service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0, concurrency=2)
        virtual.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))     # arms all 40 (full budget)
        stored = service.store.ideas(None, 5000, SESSION.isoformat(), False, 0, "none")
        assert {i["symbol"] for i in stored if i["status"] in service_module.ARMED_STATUSES} >= \
            {names[t - 1] for t in armed_tokens}
        service.tuning = PassTuning(fast_budget_s=0.2, slow_budget_s=30.0, cycle_sleep_s=1.0, concurrency=2)
        mark = kite.count
        for minute in ("11:01", "11:02", "11:03", "11:04", "11:05", "11:06", "11:07", "11:08", "11:09", "11:10"):
            virtual.run(service.fast_pass(at_ist(SESSION, minute).astimezone(UTC)))
            assert service.state["timeliness"]["fast_skipped"] > 0                  # the budget really binds
    checked = {r[0] for r in kite.requests[mark:] if r[1] == "1m" and r[0] in armed_tokens}
    assert checked == armed_tokens, sorted(armed_tokens - checked)


def test_armed_contracts_go_before_the_screen_lane(tmp_path, monkeypatch):
    service, kite, names = build_service(tmp_path, symbols=40, watch=5, scale=100.0, monkeypatch=monkeypatch)
    kite.breakout = {3}
    kite.prices = {names[2]: 101.5, **{n: 100.6 for n in names[10:30]}}       # S002 beyond; 20 near the level
    service.tuning = PassTuning(fast_budget_s=30.0, slow_budget_s=30.0, cycle_sleep_s=1.0)
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:00").astimezone(UTC)))       # S002 is now armed
    mark = kite.count
    asyncio.run(service.fast_pass(at_ist(SESSION, "11:01").astimezone(UTC)))
    later = [r[0] for r in kite.requests[mark:] if r[1] == "1m"]
    near = {t for t in range(11, 31)}
    first_near = min(i for i, token in enumerate(later) if token in near)
    assert later.index(256265) < first_near and later.index(3) < first_near
    assert service.state["timeliness"]["fast_armed"] == 2                           # NIFTY 50 + S002


def test_latency_is_kept_from_the_close_with_the_bar_start_alongside():
    from orchestrator.ideas.service import IdeasService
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
import statistics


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


def run_worker_virtually(tmp_path, monkeypatch, start: str, minutes: float, *, symbols=120, armed=25, near=60):
    """Runs ``IdeasService.worker`` (fast + slow loop) from ``start`` IST for ``minutes`` virtual minutes at the
    production rates; returns (service, kite, entry latencies in seconds from the trigger bar's close)."""
    service, kite, names = build_service(tmp_path, symbols=symbols, watch=12, scale=1.0, latency_s=0.7,
                                         monkeypatch=monkeypatch)
    lifecycle_only(monkeypatch)   # entry timing alone: the T-1006 loss filters have their own test
    short_daily_history(service, monkeypatch)
    virtual = VirtualPasses(monkeypatch)
    t0 = at_ist(SESSION, start).astimezone(UTC)
    clock = lambda: t0 + timedelta(seconds=virtual.time())  # noqa: E731
    service.clock = clock
    service.limiter = pacing_module.RateLimiter(2.0)           # IDEAS_KITE_HISTORY_RPS default, unscaled
    service.quote_limiter = pacing_module.RateLimiter(1.0)
    service.tuning = PassTuning()                               # production defaults
    service.last_completed_session = lambda now=None: SESSION - timedelta(days=1)   # the fake scan's as_of
    kite.clock, kite.publish_delay_s = clock, 3.0               # a closed bar is served 3 s after its close
    kite.stamp_clock = virtual.time
    breakout = set(range(1, armed + 1))
    kite.breakout = breakout
    kite.prices = {**{names[t - 1]: 101.5 for t in breakout},   # beyond the previous-day high: hot
                   **{n: 100.8 for n in names[armed:armed + near]}}   # 0.1 ATR from it: hot, never triggers

    with virtual:
        virtual.run_for(service.worker, minutes * 60)
    return service, kite, [x["seconds"] for x in service._latencies]


def test_entry_alerts_are_recorded_within_90_s_of_the_bar_close_end_to_end(tmp_path, monkeypatch):
    """200 F&O underlyings: 30 reach the WATCHLIST and then IDEA / ACTIVATED (10:55-11:10), 150 more sit near the
    level (the quote screen keeps them hot), so the fast pass is budget-bound as live on 8 Oct, and the slow loop
    competes for the same 2 requests/s. Every staged entry must be recorded within 90 s of its trigger bar's close.
    Measured on this harness: HEAD before T-267 p50 154 s / p90 156 s (live 8 Oct: p50 155 s); now p50 ~31 s /
    p90 ~41 s. Causes fixed: WATCH_ONLY (watched, no plan yet) was not armed; entries were stamped at the end of a
    75 s pass; passes ran on a fixed 15 s pause unaligned to bar closes."""
    service, kite, latencies = run_worker_virtually(tmp_path, monkeypatch, "10:45", 35, symbols=200, armed=30,
                                                    near=150)
    types = {x["type"] for x in service._latencies}
    assert len(latencies) >= 50 and {"IDEA", "ACTIVATED"} <= types, (len(latencies), types)
    ordered = sorted(latencies)
    p50, p90 = statistics.median(ordered), ordered[int(0.9 * (len(ordered) - 1))]
    view = service.state["timeliness"]
    assert p50 <= 90.0 and p90 <= 90.0, (p50, p90, ordered, view)
    assert ordered[0] >= 3.0                                    # never before Kite could have published the bar
    assert view["fast_skipped"] > 0                             # the budget really binds (the screen lane yields)
    stamps = sorted(kite.stamps)                                # the history limiter is never exceeded: any three
    assert min(b - a for a, b in zip(stamps, stamps[2:])) >= 1.0 - 1e-6   # requests span a full second at 2/s


def test_a_watched_contract_without_a_plan_is_armed_until_the_idea_cut_off():
    """WATCH_ONLY (on the WATCHLIST, no IDEA plan yet) goes in the armed lane before ACTIVE and before every screen
    symbol; after staged.idea_expiry it can post nothing and is screened like any other symbol."""
    from orchestrator.ideas.service import IdeasService
    service = IdeasService.__new__(IdeasService)
    service.tuning, service._staged_seen = PassTuning(), {}
    service._started_at = 0.0
    targets = [("NIFTY 50", 256265, "NIFTY"), ("AAA", 1, "AAA"), ("PQR", 2, "PQR"), ("ZZZ", 3, "ZZZ")]
    ideas = [{"symbol": "PQR", "status": "WATCH_ONLY"}, {"symbol": "AAA", "status": "ACTIVE"}]
    distance = {"AAA": 0.0, "PQR": 0.0, "ZZZ": 0.0}
    armed, screen = service._fast_lanes(targets, ideas, distance, True)
    assert [t[0] for t in armed] == ["NIFTY 50", "PQR", "AAA"] and [t[0] for t in screen] == ["ZZZ"]
    armed, screen = service._fast_lanes(targets, ideas, distance, True, watch_open=False)
    assert [t[0] for t in armed] == ["NIFTY 50", "AAA"] and [t[0] for t in screen] == ["PQR", "ZZZ"]


def test_a_slow_request_gives_up_at_its_pass_deadline_instead_of_waiting_for_the_fast_lane():
    from orchestrator.ideas.pacing import LimiterDeadline, RateLimiter

    async def main():
        limiter = RateLimiter(100.0)
        with limiter.hold():                                    # the fast lane holds the limiter
            try:
                await limiter.wait(urgent=False, deadline=clk.monotonic() + 0.05)
            except LimiterDeadline:
                return True
        return False
    assert asyncio.run(main()) is True
