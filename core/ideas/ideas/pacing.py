"""Pass pacing of the live ideas worker: the one Kite history rate limiter, the bar-close pass grid and
the pass timing knobs (T-1499: moved from ideas/service.py unchanged)."""
from __future__ import annotations

import asyncio
import contextvars
from dataclasses import dataclass
from datetime import datetime, timedelta

from ideas import clock as clk
from ideas.ideas.series import IST
from shared.contracts.kite_history import known_grid_open


class LimiterDeadline(Exception):
    """A non-urgent history request was not granted before its pass deadline (not an error: retried next pass)."""


# T-2029 fix 2: True inside RateLimiter.first() (the slow pass's open intraday option lane); tasks created there inherit it
_FIRST = contextvars.ContextVar("ideas_limiter_first", default=False)


class RateLimiter:
    """The one authority on Kite history request spacing: every request, from any task, waits here, so concurrency
    in the passes can only overlap round trips, never exceed ``per_second``. Non-urgent callers (the slow pass) yield
    to urgent ones (the fast pass), so a slow sweep cannot delay an entry trigger."""

    def __init__(self, per_second: float) -> None:
        self.interval, self.next_at, self.lock = 1 / per_second, 0.0, asyncio.Lock()
        self.urgent = 0
        self.granted = 0
        self.first_count = 0      # open first() lanes
        self.first_until = 0.0    # monotonic end of the bounded yield the other callers give them

    async def wait(self, urgent: bool = True, deadline: float | None = None) -> None:
        """``deadline`` (monotonic): a non-urgent caller still yielding when it passes gives up with
        ``LimiterDeadline`` (T-267: a slow-pass request used to wait for the fast lane without bound, past its pass
        budget, so the slow pass could run for many minutes and its 15-minute entries came hours late).
        T-2029 fix 2: until the bound ``first_until``, a caller inside ``first()`` counts as urgent and every other
        caller (the fast pass included) waits while a first() lane is open; after it everyone has their own priority
        again (the first lane's slow-pass requests yield to the fast pass as before)."""
        if _FIRST.get():
            urgent = urgent or clk.monotonic() < self.first_until
        else:
            while self.first_count and clk.monotonic() < self.first_until:
                if not urgent and deadline is not None and clk.monotonic() > deadline:
                    raise LimiterDeadline()
                await clk.sleep(self.interval / 2)
        if urgent:
            self.urgent += 1
        else:
            while self.urgent:
                if deadline is not None and clk.monotonic() > deadline:
                    raise LimiterDeadline()
                await clk.sleep(self.interval / 2)
        try:
            async with self.lock:
                now = clk.monotonic()
                if now < self.next_at:
                    await clk.sleep(self.next_at - now)
                    now = clk.monotonic()
                # spacing counts from the actual grant: a stalled event loop can never cause a catch-up burst
                self.next_at = now + self.interval
                self.granted += 1
        finally:
            if urgent:
                self.urgent -= 1

    def hold(self):
        """T-267: for the whole armed lane of a fast pass (including the simulation between its fetches), non-urgent
        callers wait; without it the slow pass took every slot freed while the fast pass computed."""
        limiter = self

        class _Hold:
            def __enter__(self):
                limiter.urgent += 1

            def __exit__(self, *exc):
                limiter.urgent -= 1
        return _Hold()

    def first(self, max_yield_s: float):
        """T-2029 fix 2 (alert timeliness review 26 Oct, cause C1: intraday option exits 84-150 s after their 5-minute
        close because the fast pass's armed lane held this queue): the requests made inside this block (and by tasks
        created in it) go ahead of every other caller, the fast pass's hold included, for at most ``max_yield_s``
        seconds from entry. After the bound every caller has its own priority again, exactly as before (no
        starvation of the fast lane or of the slow pass's equity sweep)."""
        limiter = self

        class _First:
            def __enter__(self):
                self.token = _FIRST.set(True)
                limiter.first_count += 1
                limiter.first_until = max(limiter.first_until, clk.monotonic() + max(0.0, max_yield_s))

            def __exit__(self, *exc):
                limiter.first_count -= 1
                _FIRST.reset(self.token)
        return _First()


def next_bar_close(now: datetime, minutes: int) -> datetime:
    """The first bar close of a ``minutes`` bar strictly after ``now``, on the day's bar grid (T-3149: the day's real open,
    shared.session.grid_open; 09:15 on a regular day is a multiple of 1, 5 and 15 minutes after midnight, so those closes
    sit on the clock multiples; Muhurat 8 Nov 2026 opens 14:20: 15-minute closes 14:35, 14:50). A day of unknown times has
    no bar grid: the loops keep the clock multiples, and nothing is decided on such a day (calendar_verified)."""
    local = now.astimezone(IST)
    opened = known_grid_open(local.date())
    anchor = local.replace(hour=opened.hour if opened else 0, minute=opened.minute if opened else 0, second=0,
                           microsecond=0)
    elapsed = (local - anchor).total_seconds()
    step = 60 * max(1, int(minutes))
    return anchor + timedelta(seconds=(elapsed // step + 1) * step)


def seconds_to_next_pass(now: datetime, minutes: int, settle_s: float) -> float:
    """T-267: how long a loop that just finished waits so its next pass starts ``settle_s`` after a bar close. A pass
    that ended inside the settle window of the close just gone waits only for the rest of it; a pass that overran a
    close starts at once on the next close's settle point, never a fixed pause after the pass."""
    upcoming = next_bar_close(now, minutes)
    previous = upcoming - timedelta(minutes=max(1, int(minutes)))
    target = previous + timedelta(seconds=settle_s)
    if target <= now:
        target = upcoming + timedelta(seconds=settle_s)
    return max(0.0, (target - now).total_seconds())


@dataclass(frozen=True)
class PassTuning:
    """Timing knobs of the live passes (environment variables, documented defaults; none changes a level, target,
    stop or threshold). The history rate itself stays IDEAS_KITE_HISTORY_RPS (default 2.0/s, the Kite-safe value)."""
    concurrency: int = 4              # overlapping history requests (the limiter still spaces every one of them)
    fast_budget_s: float = 75.0       # a fast pass stops starting new symbols after this long
    slow_budget_s: float = 150.0
    option_budget_share: float = 0.4  # T-1249: the last share of slow_budget_s reserved for the option lane. The urgent
                                      # equity sweep stops starting requests at (1 - share) of the budget, so option
                                      # underlyings always get at least share x budget of the same bounded pass (live
                                      # 21 Oct: the equity sweep used the whole 150 s and option ideas came hours late)
    cycle_sleep_s: float = 15.0       # pause after a FAILED fast pass (at least 30 s); T-267: a normal pass now waits
                                      # for the next 1-minute bar close + bar_settle_s instead of a fixed pause
    slow_interval_s: float = 300.0    # slow loop cadence, rounded to whole minutes: it starts bar_settle_s after each
                                      # bar close on that grid (300 s -> every 5-minute close, which includes the 15m)
    bar_settle_s: float = 5.0         # T-267: seconds after a bar close before its pass starts. An engineering margin
                                      # for Kite to publish the closed candle; NOT from a Kite document (unverified).
                                      # T-2166: kept below the history complete margin (10 s) on purpose: +5 s on the
                                      # fast pass put 15 of 1,069 live 26-28 Oct cards past latency_target_s, and on the
                                      # slow pass the T-267 harness staged-entry p90 went 62 -> 102.5 s (limiter overlap)
    latency_target_s: float = 90.0    # entry trigger recorded within this long after its bar CLOSED (T-267: stored
                                      # bar_time = event.at IS that close for every family, see _note_latency)
    hot_atr: float = 0.25             # a symbol this near (or beyond) the previous-day level gets 1-minute bars each pass
    cold_refresh_s: float = 600.0     # a cold symbol is still re-checked at least this often (safety net). T-3007: was
                                      # 900 s (live 6 Nov the oldest read 900-960 s with 0 skipped). Measured on the T-568
                                      # harness, worst equity entry after its close: 900 s and 600 s 70.6 s; 450 s 85.7 s;
                                      # 300 s 98.5 s, past the 90 s rule: re-checks crowd the entries, so entries win
    quote_screen: bool = True         # one batch quote per fast pass decides which symbols are hot
    first_yield_s: float = 20.0       # T-2029 fix 2: longest the fast pass yields the history queue to the slow pass's
                                      # open intraday option lane (exits, then near-trigger entries) after a 5m close.
                                      # 20 s = 40 requests at 2/s; the fast budget is 75 s. Engineering margin, not
                                      # from a document (UNCALIBRATED)
    stop_watch: bool = True           # T-939: one batch quote of the ACTIVE staged contracts per fast pass puts an
                                      # underlying whose fresh quote is at / through its stop first in the armed lane
    # P4 (23 Oct 13:27-14:06 incident): health only, never a trading value. The ideas worker reports DEGRADED after
    # this many fast passes in a row ended in an exception, or when no fast pass completed for stall_s in session.
    # UNCALIBRATED (settings_registry ops.ideas_fast_pass_degraded_after / ops.ideas_fast_pass_stall_seconds).
    degraded_after: int = 3
    stall_s: float = 180.0
    # T-2686 (user review 2 Nov 2026): the scanner shortlist (stage 1, ideas/scanner_shortlist.py) ranks the universe on
    # the fast pass's batch quote each minute; its top scanner_top_n go first in the screen lane every cycle. ORDER
    # only, never a gate. UNCALIBRATED (settings registry ops.ideas_scanner_*).
    scanner_top_n: int = 20
    scanner_gap_pct: float = 1.0
    scanner_volume_x: float = 1.5
    scanner_rs_pct: float = 1.0

    @classmethod
    def from_env(cls, environ=None) -> "PassTuning":
        import os
        env = environ if environ is not None else os.environ

        def number(name: str, default: float, minimum: float) -> float:
            try:
                return max(minimum, float(env.get(name, default)))
            except (TypeError, ValueError):
                return default
        return cls(concurrency=int(number("IDEAS_FETCH_CONCURRENCY", cls.concurrency, 1)),
                   fast_budget_s=number("IDEAS_FAST_BUDGET_SECONDS", cls.fast_budget_s, 5),
                   slow_budget_s=number("IDEAS_SLOW_BUDGET_SECONDS", cls.slow_budget_s, 10),
                   option_budget_share=min(0.9, number("IDEAS_OPTION_BUDGET_SHARE", cls.option_budget_share, 0.0)),
                   cycle_sleep_s=number("IDEAS_CYCLE_SLEEP_SECONDS", cls.cycle_sleep_s, 1),
                   slow_interval_s=number("IDEAS_SLOW_INTERVAL_SECONDS", cls.slow_interval_s, 30),
                   bar_settle_s=number("IDEAS_BAR_SETTLE_SECONDS", cls.bar_settle_s, 0),
                   latency_target_s=number("IDEAS_LATENCY_TARGET_SECONDS", cls.latency_target_s, 10),
                   hot_atr=number("IDEAS_HOT_ATR", cls.hot_atr, 0.1),
                   cold_refresh_s=number("IDEAS_COLD_REFRESH_SECONDS", cls.cold_refresh_s, 60),
                   quote_screen=str(env.get("IDEAS_QUOTE_SCREEN", "true")).lower() in {"1", "true", "yes"},
                   first_yield_s=number("IDEAS_OPTION_FIRST_YIELD_SECONDS", cls.first_yield_s, 0),
                   stop_watch=str(env.get("IDEAS_STOP_WATCH", "true")).lower() in {"1", "true", "yes"},
                   degraded_after=int(number("IDEAS_FAST_PASS_DEGRADED_AFTER", cls.degraded_after, 1)),
                   stall_s=number("IDEAS_FAST_PASS_STALL_SECONDS", cls.stall_s, 60),
                   scanner_top_n=int(number("IDEAS_SCANNER_TOP_N", cls.scanner_top_n, 0)),
                   scanner_gap_pct=number("IDEAS_SCANNER_GAP_PCT", cls.scanner_gap_pct, 0.1),
                   scanner_volume_x=number("IDEAS_SCANNER_VOLUME_X", cls.scanner_volume_x, 0.5),
                   scanner_rs_pct=number("IDEAS_SCANNER_RS_PCT", cls.scanner_rs_pct, 0.1))
