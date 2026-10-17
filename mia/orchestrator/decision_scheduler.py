"""Server-side clock for the NIFTY decision pipeline (ADR-1, review F13/D6/V3, T-250 WS-A).

Before this, the cycle (provider refresh -> analysis -> decision -> evidence) ran only when a browser tab POSTed
/refresh: no tab, no evidence; two tabs, two interleaved cycles. The scheduler runs it on the server, aligned to the
existing market calendar (`MarketSessionEngine`), and `CycleRunner` guarantees at most one cycle in flight.

Environment (documented defaults):
  DECISION_SCHEDULER_ENABLED=true
  DECISION_SCHEDULER_INTERVAL_SECONDS=30            in market sessions (opening .. closing)
  DECISION_SCHEDULER_PREOPEN_INTERVAL_SECONDS=60    09:00-09:14 IST
  DECISION_SCHEDULER_IDLE_POLL_SECONDS=15           how often it re-checks the calendar outside sessions
  REFRESH_MIN_INTERVAL_SECONDS=10                   manual "Refresh now" is answered from the last cycle inside this window
  DECISION_SCHEDULER_GAP_TOLERANCE_SECONDS=5        T-260: a gap between two in-session cycle starts longer than
                                                    interval + tolerance is recorded as a fault (never a restart)
Outside market sessions (and on holidays / unverified calendar days) nothing runs and the reason is exposed.
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

from orchestrator.session import MarketSession, MarketSessionEngine

_log = logging.getLogger(__name__)
_LIVE = {MarketSession.OPENING, MarketSession.ACTIVE, MarketSession.LATE_SESSION, MarketSession.CLOSING}


def _env_float(name: str, default: float) -> float:
    try:
        value = float(os.getenv(name, "") or default)
    except ValueError:
        return default
    return value if value > 0 else default


def scheduler_enabled() -> bool:
    return os.getenv("DECISION_SCHEDULER_ENABLED", "true").strip().lower() in {"1", "true", "yes"}


class CycleRunner:
    """Single-flight wrapper: overlapping callers join the running cycle instead of starting another."""

    def __init__(self, do_cycle: Callable[[str], Awaitable[dict[str, Any]]], min_manual_interval: float | None = None):
        self._do_cycle = do_cycle
        self.min_manual_interval = (_env_float("REFRESH_MIN_INTERVAL_SECONDS", 10.0)
                                    if min_manual_interval is None else min_manual_interval)
        self._inflight: asyncio.Future | None = None
        self.last_result: dict[str, Any] | None = None
        self.last_finished: float | None = None      # monotonic
        self.state: dict[str, Any] = {"runs": 0, "last_run_at": None, "last_trigger": None, "last_error": None,
                                      "last_duration_ms": None, "consecutive_errors": 0}

    @property
    def running(self) -> bool:
        return self._inflight is not None and not self._inflight.done()

    async def run(self, trigger: str) -> dict[str, Any]:
        if self.running:
            return {**await asyncio.shield(self._inflight), "joined_running_cycle": True}
        if (trigger == "manual" and self.last_result is not None and self.last_finished is not None
                and time.monotonic() - self.last_finished < self.min_manual_interval):
            return {**self.last_result, "rate_limited": True,
                    "retry_after_seconds": round(self.min_manual_interval - (time.monotonic() - self.last_finished), 1)}
        self._inflight = asyncio.ensure_future(self._cycle(trigger))
        return await asyncio.shield(self._inflight)

    async def _cycle(self, trigger: str) -> dict[str, Any]:
        started = time.monotonic()
        try:
            result = await self._do_cycle(trigger)
        except Exception as exc:
            self.state.update(last_error=f"{type(exc).__name__}: {exc}"[:300],
                              consecutive_errors=self.state["consecutive_errors"] + 1, last_trigger=trigger,
                              last_run_at=datetime.now(timezone.utc).isoformat())
            raise
        finally:
            self.last_finished = time.monotonic()
            self.state["last_duration_ms"] = round((self.last_finished - started) * 1000)
        self.last_result = result
        self.state.update(runs=self.state["runs"] + 1, last_run_at=datetime.now(timezone.utc).isoformat(),
                          last_trigger=trigger, last_error=None, consecutive_errors=0)
        return result


class DecisionScheduler:
    def __init__(self, runner: CycleRunner, beat: Callable[[], None] | None = None,
                 sessions: MarketSessionEngine | None = None, clock: Callable[[], datetime] | None = None,
                 sleep: Callable[[float], Awaitable[None]] | None = None,
                 record_fault: Callable[[dict[str, Any]], None] | None = None,
                 monotonic: Callable[[], float] | None = None,
                 report: Callable[[BaseException | None], None] | None = None):
        self.runner, self.beat = runner, beat or (lambda: None)
        self.report = report or (lambda error=None: None)   # T-1002: the supervisor's cycle-outcome report
        self.record_fault = record_fault
        self.sessions = sessions or MarketSessionEngine()
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        # T-412 (b): the gap between two cycle starts is measured on a monotonic clock, so an NTP step or a WSL clock
        # resync after host sleep never invents (or hides) a gap. The wall clock only stamps the fault's times. An
        # injected (simulated) wall clock with no monotonic source of its own measures on that clock, as before.
        self.monotonic = monotonic or (time.monotonic if clock is None else (lambda: self.clock().timestamp()))
        self.sleep = sleep or asyncio.sleep
        self.enabled = scheduler_enabled()
        self.interval = _env_float("DECISION_SCHEDULER_INTERVAL_SECONDS", 30.0)
        self.preopen_interval = _env_float("DECISION_SCHEDULER_PREOPEN_INTERVAL_SECONDS", 60.0)
        self.idle_poll = _env_float("DECISION_SCHEDULER_IDLE_POLL_SECONDS", 15.0)
        self.gap_tolerance = _env_float("DECISION_SCHEDULER_GAP_TOLERANCE_SECONDS", 5.0)
        # T-260: cadence faults. `_last_live_start` is (monotonic seconds, wall time) of the previous cycle start inside
        # a live session; it is cleared whenever the session is not live so the first cycle of a session never counts.
        self._last_live_start: tuple[float, datetime] | None = None
        self.gap_faults = 0
        self.last_gap_fault: dict[str, Any] | None = None
        self.next_run_at: str | None = None
        self.session: str | None = None
        self.idle_reason: str | None = None

    def interval_for(self, session: MarketSession) -> float | None:
        if session in _LIVE:
            return self.interval
        if session == MarketSession.PRE_MARKET:
            return self.preopen_interval
        return None

    def status(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "interval_seconds": self.interval,
                "preopen_interval_seconds": self.preopen_interval, "session": self.session,
                "idle_reason": self.idle_reason, "running": self.runner.running,
                "next_run_at": self.next_run_at, "gap_tolerance_seconds": self.gap_tolerance,
                "gap_faults": self.gap_faults, "last_gap_fault": self.last_gap_fault, **self.runner.state}

    def _check_gap(self, now: datetime, session: MarketSession, interval: float) -> None:
        """T-260: record a fault when two consecutive in-session cycle starts are further apart than
        interval + tolerance. Only live sessions count (pre-open has its own slower cadence; idle periods reset)."""
        if session not in _LIVE:
            self._last_live_start = None
            return
        mark = self.monotonic()
        last, self._last_live_start = self._last_live_start, (mark, now)
        if last is None:
            return
        previous_mark, previous = last
        gap = mark - previous_mark
        if gap <= interval + self.gap_tolerance:
            return
        self.gap_faults += 1
        fault = {"gap_seconds": round(gap, 1), "interval_seconds": interval, "tolerance_seconds": self.gap_tolerance,
                 "previous_cycle_at": previous.isoformat(), "cycle_at": now.isoformat(), "session": session.value,
                 "gap_faults": self.gap_faults}
        self.last_gap_fault = fault
        _log.warning("decision_scheduler_gap gap_seconds=%.1f interval=%s tolerance=%s", gap, interval,
                     self.gap_tolerance)
        if self.record_fault:
            try:
                self.record_fault(dict(fault))
            except Exception:   # a fault sink must never stop the scheduler
                _log.warning("decision_scheduler_gap sink failed", exc_info=True)

    async def loop(self) -> None:
        if not self.enabled:
            self.idle_reason = "disabled (DECISION_SCHEDULER_ENABLED=false)"
            while True:                       # stay alive and beating so the supervisor sees a healthy worker
                self.beat()
                await self.sleep(60)
        while True:
            self.beat()
            now = self.clock()
            session = self.sessions.current_session(now)
            self.session = session.value
            interval = self.interval_for(session)
            if interval is None:
                self.idle_reason = f"market session {session.value}: no cycles outside market hours"
                self.next_run_at = None
                self._last_live_start = None
                await self.sleep(self.idle_poll)
                continue
            self.idle_reason = None
            self._check_gap(now, session, interval)
            started = time.monotonic()
            try:
                await self.runner.run("scheduler")
                self.report(None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:          # a failed cycle is recorded and retried next tick, never fatal
                _log.warning("decision_cycle_failed error=%s", type(exc).__name__, exc_info=True,
                             extra={"error_class": type(exc).__name__})
                self.report(exc)
            wait = max(1.0, interval - (time.monotonic() - started))
            self.next_run_at = datetime.fromtimestamp(time.time() + wait, timezone.utc).isoformat()
            await self.sleep(wait)
