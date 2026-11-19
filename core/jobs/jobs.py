"""Job definitions, config loading and the exchange calendar used for sessions."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

import yaml

import shared.session
from shared.data_dirs import IDEAS_DATA_DIR   # T-2519: the one list of the data folders
from jobs import blackout
from config_cache import load_yaml

from shared.session import IST   # T-2838: the one IST constant
CORE_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = CORE_ROOT / "config" / "batches.yaml"


class ConfigError(ValueError):
    pass


def resolve(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else CORE_ROOT / path


def _hhmm(value: str, what: str) -> time:
    try:
        hours, minutes = str(value).split(":")
        return time(int(hours), int(minutes))
    except (ValueError, TypeError) as exc:
        raise ConfigError(f"{what}: expected HH:MM, got {value!r}") from exc


@dataclass(frozen=True)
class Job:
    name: str
    module: str
    args: tuple[str, ...] = ()
    after_close_minutes: int | None = None
    at_ist: time | None = None
    trading_days_only: bool = True
    catch_up: str = "latest"
    timeout_seconds: int = 1800
    max_retries: int = 0
    require_output: bool = False   # T-252: exit 0 with nothing produced is FAILED (see shared.contracts.batch_result)
    kite_heavy: bool = False       # R-095: Kite REST history job; DEFERRED while the live session is open
    # T-930: exit codes this job uses for "configuration / missing input" (a retry cannot fix them): stop at once.
    config_error_exit_codes: tuple[int, ...] = ()
    # T-978 / T-2063 (owner 26 Oct: one after-close chain): schedule {after_close_minutes: N, hold: night} = a heavy job
    # under the night hold (night_hold_reason): it never starts inside the market-day hold (Kite blackout, minutes before
    # the open) and is stopped when one begins. It runs in the after-close chain right after the evening jobs.
    night_hold: bool = False
    # T-1659: the internal services (Docker service names, e.g. market-data) the job calls; a connection failure to one
    # of them is DEPENDENCY_DOWN (jobs.retry_policy): waited for, not counted against the job.
    depends_on: tuple[str, ...] = ()
    # T-2063: a step of the chain that may not start before a later time of its session: NOT_BEFORE_DAY_BARS (the
    # session's day candles are final, shared.session.bars_final_at) or a schedule anchor / 'HH:MM'. Inside a pass the
    # runner waits for it (at most settings.chain_wait_max_minutes); the jobs after it wait too (the chain keeps its order).
    not_before: str | None = None
    # T-2098: the night rest (deploy/docker/rest_cycle.py) stops the stack only when every critical job of the session
    # is SUCCESS (the chain summary lists the ones that are not); otherwise the stack stays up and says why.
    critical: bool = False
    # T-2344: the job reads the collector's data of the session (config/batches.yaml `collector`); the collector rests
    # once every such job of the session is SUCCESS (deploy/docker/rest_cycle.py collector_rest_decision)
    collector: bool = False
    # T-3244: a ``catch_up: each`` job whose older due sessions (its backlog) run after every other job of the plan, so a long
    # backlog never holds the newest session's chain (jobs.eligibility.Planner.explain). Its newest session keeps its chain place.
    backlog_last: bool = False
    # T-3407 (12 Nov 2026: kite_archive killed with exit -9 four times beside a deploy's backtest rebuild, jobs container at
    # its memory cap): a job that loads a whole day into memory never starts while a backtest run computes in the same
    # container (jobs.runner.backtest_busy); it is DEFERRED and runs once that run ends (one heavy job at a time).
    memory_heavy: bool = False

    def due_at(self, session: date, market_close: time) -> datetime:
        if self.at_ist is not None:
            return datetime.combine(session, self.at_ist, IST)
        close = datetime.combine(session, market_close, IST)
        return close + timedelta(minutes=self.after_close_minutes or 0)

    def argv(self, session: date) -> list[str]:
        return [a.replace("{session}", session.isoformat()) for a in self.args]


@dataclass(frozen=True)
class LoopDay:
    """The loop's times resolved for one day (G8: each from its schedule anchor in that day's era, e.g. Muhurat)."""
    batch_slots: tuple[time, ...]          # a slot whose anchor has no era that day is dropped (no pass on a guess)
    day_hold_start: time                   # no era: 00:00, so the whole day is held (fail closed)
    retry_hold_start: time
    recorder: tuple[time, time] | None     # None: no era that day, no recorder
    aiad_window: tuple[time, time] | None = None   # T-1206: the intake's session cadence window (None: no era)
    combined_oi_slots: tuple[time, ...] = ()        # T-2284: a slot with no era that day is dropped (no fetch on a guess)


@dataclass(frozen=True)
class LoopSchedule:
    """T-1162 (owner 21 Oct: one scheduler, one schedule): when the Docker jobs container (jobs.loop) wakes.
    Read from the `loop:` section of config/batches.yaml, the only schedule; the loop has no clock literals. T-2063: the
    first batch slot starts the one after-close chain (evening jobs, then the heavy night-hold jobs, in one pass).
    G8 (time-awareness audit #20, item 3): the session-bound times are schedule anchors ("CM_NONCAS.close+30m",
    "CM_CAS.open-30m", "FO.close") resolved per day (``on``), so a special session (Muhurat) moves them with it."""
    batch_slots: tuple[str, ...]           # session days: one batch pass each (the runner decides what is due)
    day_hold_start: str                    # session-day hold of the loop, until the first batch slot (T-978)
    retry_hold_start: str                  # T-930: no retry pass from here until the first batch slot on a session day
    start_delay_minutes: int               # the on-start catch-up runs this long after the loop starts
    ban_slots: tuple[time, ...]            # session days: the F&O ban-list download (NSE publication times)
    recorder_start: str                    # trading days: the live-session recorder runs from here ...
    recorder_stop: str                     # ... until here (also its --stop)
    recorder_max_starts: int               # a crashing recorder is not restarted all day
    # T-1206: ai's knowledge intake (POST /v1/knowledge/intake): every aiad_session_minutes inside the session window
    # on a session day, every aiad_other_minutes otherwise
    aiad_session_from: str = "CM_CAS.open-30m"
    aiad_session_to: str = "FO.close+5m"
    # T-2284: session-day mornings, NSE Clearing's combined OI (MWPL) file of the previous session
    # (market_events.combined_oi --previous-session); schedule anchors only, before the day hold
    combined_oi_slots: tuple[str, ...] = ()
    aiad_session_minutes: int = 2
    aiad_other_minutes: int = 30
    # T-2764 (owner 5 Nov 2026: a few fixed reads, not every 5 minutes): the GIFT NIFTY reads as (slot name, HH:MM or
    # anchor): basis, night, morning, morning_retry (only while the morning read has not succeeded), preopen; a slot
    # starts inside gift_grace_minutes after its time; the start-up read is tried every gift_startup_retry_minutes until
    # it succeeds or the open. Empty = not configured (no reads).
    gift_slots: tuple[tuple[str, str], ...] = ()
    gift_grace_minutes: int = 10
    gift_startup_retry_minutes: int = 5
    # Owner 11 Nov 2026: the provisional next-session watchlist, built from provisional_build on a verified trading day and
    # tried again every provisional_retry_minutes until provisional_ready_by (schedule anchors). None = not configured.
    provisional_build: str | None = None
    provisional_ready_by: str | None = None
    provisional_retry_minutes: int = 1
    # Owner 17 Nov 2026 ("every deploy triggers the backtest ... pausing every development work"): a deploy's queued
    # rebuild waits for a quiet spell (no new deploy for rebuild_quiet_minutes) and then runs on rebuild_quiet_workers;
    # on a session day the request still waiting at rebuild_not_after (a schedule anchor: the morning cut-off) starts
    # with the normal pool. Set from loop.stale_rebuild (required).
    rebuild_quiet_minutes: int = 0
    rebuild_quiet_workers: int = 0
    rebuild_not_after: str | None = None
    # Owner 19 Nov 2026: false = a version change never starts a heavy rebuild by itself (loop.stale_rebuild.on_deploy)
    rebuild_on_deploy: bool = True

    def rebuild_cutoff_on(self, day: date) -> time | None:
        """Owner 17 Nov 2026: ``day``'s morning cut-off for a waiting rebuild in its era; None when no era covers it."""
        return shared.session.resolve_time(self.rebuild_not_after, day) if self.rebuild_not_after else None

    def provisional_on(self, day: date) -> tuple[time, time] | None:
        """Owner 11 Nov 2026: ``day``'s provisional-list window [build, ready_by) in its era; None when not configured or
        no era covers the day (no list on a guess)."""
        if not self.provisional_build or not self.provisional_ready_by:
            return None
        start = shared.session.resolve_time(self.provisional_build, day)
        end = shared.session.resolve_time(self.provisional_ready_by, day)
        return (start, end) if start is not None and end is not None and start < end else None

    def gift_on(self, day: date) -> tuple[tuple[str, time], ...]:
        """T-2764: ``day``'s GIFT NIFTY reads resolved in its era, by time; a read whose anchor has no era is dropped."""
        at = ((name, shared.session.resolve_time(spec, day)) for name, spec in self.gift_slots)
        return tuple(sorted(((n, t) for n, t in at if t is not None), key=lambda v: v[1]))

    def on(self, day: date) -> LoopDay:
        at = lambda spec: shared.session.resolve_time(spec, day)   # noqa: E731
        slots = tuple(sorted(t for t in (at(s) for s in self.batch_slots) if t is not None))
        start, stop = at(self.recorder_start), at(self.recorder_stop)
        a_from, a_to = at(self.aiad_session_from), at(self.aiad_session_to)
        return LoopDay(batch_slots=slots, day_hold_start=at(self.day_hold_start) or time.min,
                       retry_hold_start=at(self.retry_hold_start) or time.min,
                       recorder=(start, stop) if start is not None and stop is not None else None,
                       aiad_window=(a_from, a_to) if a_from is not None and a_to is not None else None,
                       combined_oi_slots=tuple(sorted(t for t in (at(s) for s in self.combined_oi_slots)
                                                      if t is not None)))


def _spec(value, what: str) -> str:
    """A loop time: 'HH:MM' (a policy time, e.g. the 20:00 office-hours pass) or a schedule anchor."""
    if shared.session.is_anchor(value):
        return str(value).strip()
    _hhmm(value, what)
    return str(value).strip()


def _slots(value, what: str) -> tuple[time, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"loop.{what}: a non-empty list of HH:MM")
    slots = tuple(_hhmm(v, f"loop.{what}") for v in value)
    if list(slots) != sorted(set(slots)):
        raise ConfigError(f"loop.{what}: times must be ascending and unique")
    return slots


def _spec_slots(value, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"loop.{what}: a non-empty list of HH:MM or schedule anchors")
    return tuple(_spec(v, f"loop.{what}") for v in value)


def _bounded(value, what: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"loop.{what}: whole number expected") from exc
    if not low <= number <= high:
        raise ConfigError(f"loop.{what}: {low}-{high}")
    return number


def _loop_schedule(raw) -> LoopSchedule | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("loop: a mapping")
    known = {"batch_slots_ist", "day_hold_start_ist", "retry_hold_start_ist", "start_delay_minutes",
             "ban_list_slots_ist", "recorder", "aiad_intake", "combined_oi_slots_ist", "stale_rebuild"}
    # T-2764: gift_nifty is optional (none = no GIFT recording); owner 11 Nov 2026: provisional_watchlist too (none = no list)
    unknown = set(raw) - known - {"gift_nifty", "provisional_watchlist"}
    if unknown:
        raise ConfigError(f"loop: unknown key(s) {sorted(unknown)}")
    missing = known - set(raw)
    if missing:
        raise ConfigError(f"loop: missing key(s) {sorted(missing)}")
    recorder = raw.get("recorder")
    if not isinstance(recorder, dict) or set(recorder) != {"start_ist", "stop_ist", "max_starts"}:
        raise ConfigError("loop.recorder: {start_ist, stop_ist, max_starts}")
    aiad = raw.get("aiad_intake")
    if not isinstance(aiad, dict) or set(aiad) != {"session_from_ist", "session_to_ist", "session_every_minutes",
                                                   "other_every_minutes"}:
        raise ConfigError("loop.aiad_intake: {session_from_ist, session_to_ist, session_every_minutes, "
                          "other_every_minutes}")
    combined = _spec_slots(raw["combined_oi_slots_ist"], "combined_oi_slots_ist")
    if not all(shared.session.is_anchor(v) for v in combined):
        raise ConfigError("loop.combined_oi_slots_ist: schedule anchors only (e.g. CM_CAS.open-65m), never a clock time")
    schedule = LoopSchedule(combined_oi_slots=combined, batch_slots=_spec_slots(raw["batch_slots_ist"], "batch_slots_ist"),
                            day_hold_start=_spec(raw["day_hold_start_ist"], "loop.day_hold_start_ist"),
                            retry_hold_start=_spec(raw["retry_hold_start_ist"], "loop.retry_hold_start_ist"),
                            start_delay_minutes=_bounded(raw["start_delay_minutes"], "start_delay_minutes", 0, 120),
                            ban_slots=_slots(raw["ban_list_slots_ist"], "ban_list_slots_ist"),
                            recorder_start=_spec(recorder["start_ist"], "loop.recorder.start_ist"),
                            recorder_stop=_spec(recorder["stop_ist"], "loop.recorder.stop_ist"),
                            recorder_max_starts=_bounded(recorder["max_starts"], "recorder.max_starts", 1, 50),
                            aiad_session_from=_spec(aiad["session_from_ist"], "loop.aiad_intake.session_from_ist"),
                            aiad_session_to=_spec(aiad["session_to_ist"], "loop.aiad_intake.session_to_ist"),
                            aiad_session_minutes=_bounded(aiad["session_every_minutes"],
                                                          "aiad_intake.session_every_minutes", 1, 60),
                            aiad_other_minutes=_bounded(aiad["other_every_minutes"],
                                                        "aiad_intake.other_every_minutes", 1, 240),
                            **_rebuild_schedule(raw["stale_rebuild"]),
                            **_gift_schedule(raw.get("gift_nifty")),
                            **_provisional_schedule(raw.get("provisional_watchlist")))
    # The order rules hold on every day the schedule covers; checked on today's era (as the anchors resolve today).
    day = datetime.now(IST).date()
    resolved = [shared.session.resolve_time(s, day) for s in schedule.batch_slots]
    if any(t is None for t in resolved) or resolved != sorted(set(resolved)):
        raise ConfigError("loop.batch_slots_ist: times must be ascending and unique (and resolve today)")
    today = schedule.on(day)
    batch = today.batch_slots
    if not today.retry_hold_start <= today.day_hold_start < batch[0]:
        raise ConfigError("loop: retry_hold_start_ist <= day_hold_start_ist < the first batch slot")
    if today.recorder is None or not today.recorder[0] < today.recorder[1]:
        raise ConfigError("loop.recorder: start_ist before stop_ist")
    if list(today.combined_oi_slots) != sorted(set(today.combined_oi_slots)) or             any(t >= today.day_hold_start for t in today.combined_oi_slots):
        raise ConfigError("loop.combined_oi_slots_ist: ascending, unique and before day_hold_start_ist")
    cutoff = schedule.rebuild_cutoff_on(day)
    if cutoff is None or not cutoff < today.day_hold_start:
        raise ConfigError("loop.stale_rebuild.not_after_ist: resolves today, before day_hold_start_ist")
    return schedule


_REBUILD_KEYS = ("on_deploy", "quiet_minutes", "quiet_workers", "not_after_ist")


def _rebuild_schedule(raw) -> dict:
    """Owner 17 Nov 2026: loop.stale_rebuild {on_deploy, quiet_minutes, quiet_workers, not_after_ist}: on_deploy (owner
    19 Nov 2026) is a true / false switch; the cut-off is a schedule
    anchor (resolved per day through shared.session, never a clock time), before the day hold on today's era."""
    if not isinstance(raw, dict) or set(raw) != set(_REBUILD_KEYS):
        raise ConfigError(f"loop.stale_rebuild: {{{', '.join(_REBUILD_KEYS)}}}")
    cutoff = _spec(raw["not_after_ist"], "loop.stale_rebuild.not_after_ist")
    if not shared.session.is_anchor(cutoff):
        raise ConfigError("loop.stale_rebuild.not_after_ist: a schedule anchor (e.g. CM_CAS.open-180m), never a clock time")
    if not isinstance(raw["on_deploy"], bool):
        raise ConfigError("loop.stale_rebuild.on_deploy: true or false")
    return {"rebuild_on_deploy": raw["on_deploy"],
            "rebuild_quiet_minutes": _bounded(raw["quiet_minutes"], "stale_rebuild.quiet_minutes", 0, 720),
            "rebuild_quiet_workers": _bounded(raw["quiet_workers"], "stale_rebuild.quiet_workers", 1, 32),
            "rebuild_not_after": cutoff}


_PROVISIONAL_KEYS = ("build_ist", "ready_by_ist", "retry_minutes")


def _provisional_schedule(raw) -> dict:
    """Owner 11 Nov 2026: loop.provisional_watchlist {build_ist, ready_by_ist, retry_minutes}: schedule anchors only (the
    close minus N minutes, never a clock time), the build before the ready-by time on today's era."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) != set(_PROVISIONAL_KEYS):
        raise ConfigError(f"loop.provisional_watchlist: {{{', '.join(_PROVISIONAL_KEYS)}}}")
    build, ready = (_spec(raw[k], f"loop.provisional_watchlist.{k}") for k in ("build_ist", "ready_by_ist"))
    if not (shared.session.is_anchor(build) and shared.session.is_anchor(ready)):
        raise ConfigError("loop.provisional_watchlist: schedule anchors only (e.g. CM_CAS.close-5m), never a clock time")
    day = datetime.now(IST).date()
    start, end = shared.session.resolve_time(build, day), shared.session.resolve_time(ready, day)
    if start is None or end is None or not start < end:
        raise ConfigError("loop.provisional_watchlist: build_ist before ready_by_ist (today)")
    return {"provisional_build": build, "provisional_ready_by": ready,
            "provisional_retry_minutes": _bounded(raw["retry_minutes"], "provisional_watchlist.retry_minutes", 1, 30)}


_GIFT_READS = ("basis_read_ist", "night_read_ist", "morning_read_ist", "preopen_read_ist")
_GIFT_KEYS = (*_GIFT_READS, "morning_retry_ist", "grace_minutes", "startup_retry_minutes")


def _gift_schedule(raw) -> dict:
    """T-2764: loop.gift_nifty {basis_read_ist, night_read_ist, morning_read_ist, morning_retry_ist (a list),
    preopen_read_ist, grace_minutes, startup_retry_minutes}. On today's era the morning read, its retries and the
    pre-open read must be ascending and before the continuous open, the basis read before the night read."""
    if raw is None:
        return {}
    if not isinstance(raw, dict) or set(raw) != set(_GIFT_KEYS):
        raise ConfigError(f"loop.gift_nifty: {{{', '.join(_GIFT_KEYS)}}}")
    one = {k: _spec(raw[k], f"loop.gift_nifty.{k}") for k in _GIFT_READS}
    retries = _spec_slots(raw["morning_retry_ist"], "gift_nifty.morning_retry_ist")
    slots = (("basis", one["basis_read_ist"]), ("night", one["night_read_ist"]),
             ("morning", one["morning_read_ist"]), *(("morning_retry", r) for r in retries),
             ("preopen", one["preopen_read_ist"]))
    day = datetime.now(IST).date()
    at = lambda spec: shared.session.resolve_time(spec, day)   # noqa: E731
    morning = [at(one["morning_read_ist"]), *(at(r) for r in retries), at(one["preopen_read_ist"]), at(OPEN_SPEC)]
    if any(t is None for t in morning) or morning != sorted(set(morning)):
        raise ConfigError("loop.gift_nifty: morning read < its retries < pre-open read < the open (ascending, today)")
    basis, night = at(one["basis_read_ist"]), at(one["night_read_ist"])
    if basis is None or night is None or not basis < night:
        raise ConfigError("loop.gift_nifty: basis_read_ist before night_read_ist (today)")
    return {"gift_slots": slots, "gift_grace_minutes": _bounded(raw["grace_minutes"], "gift_nifty.grace_minutes", 1, 60),
            "gift_startup_retry_minutes": _bounded(raw["startup_retry_minutes"], "gift_nifty.startup_retry_minutes",
                                                   1, 60)}


# T-360: defaults are schedule anchors (config/session_schedule.yaml), never clock literals: the cash-market close
# (15:30 in both eras so far) and the F&O close (15:40 since 3 Aug 2026, 15:30 before).
DEFAULT_CLOSE_SPEC = "CM_NONCAS.close"
DEFAULT_LIVE_END_SPEC = "FO.close"
# G8 (#9): the open the pre-open guard counts back from: the continuous-session open of the day's era (09:15 in every
# regular era, 14:20 on Muhurat 8 Nov 2026), never a fixed 09:15.
OPEN_SPEC = "CM_CAS.open"


@dataclass(frozen=True)
class Settings:
    state_file: Path
    calendar_file: Path
    market_close: time | None = None        # fixed HH:MM override; None = schedule anchor DEFAULT_CLOSE_SPEC (T-360)
    recovery_sessions: int = 20
    retry_delay_seconds: float = 60
    state_retention_days: int = 120
    # R-095 / G8 #9: Kite-heavy jobs are deferred while prices can move (shared.session.quiet_since: the earliest
    # pre-open to the F&O close of a trading day; an UNKNOWN day fails closed). live_end_on only words the reason and
    # bounds a DEPENDENCY_DOWN retry window.
    live_window_end: time | None = None     # fixed HH:MM override; None = schedule anchor DEFAULT_LIVE_END_SPEC (T-360)
    jobs: tuple[Job, ...] = field(default_factory=tuple)
    # T-360: a schedule anchor such as "FO.close" (config/session_schedule.yaml) resolved PER SESSION DATE, so an
    # exchange timing change moves the batch times with it; None = the fixed time above (tests, legacy HH:MM config).
    market_close_spec: str | None = None
    live_window_end_spec: str | None = None
    # T-930: a TRANSIENT failure is tried again by at most len() later passes, one attempt each, not before these
    # minutes after the previous failure; then the round stops until the next session (jobs.retry_policy).
    retry_backoff_minutes: tuple[float, ...] = (15.0, 60.0)
    # T-978: the night hold. Night-hold jobs (Job.night_hold) never START inside it and are stopped when it begins
    # (DEFERRED, not final; the next after-close chain runs them). Hold = the Kite history blackout
    # (config/backtest.yaml fetch.blackout_ist: the one source the fetch itself obeys, jobs.blackout) plus the
    # `night_hold_before_open_minutes` before the continuous open (OPEN_SPEC). G8 #9: both apply on any day that is or
    # may be a session (shared.session trading-day answer True or UNKNOWN): an unverified day keeps the holds on.
    night_blackout_start: str = "CM_CAS.open-30m"   # anchors or HH:MM, resolved per day (blackout_on)
    night_blackout_end: str = "FO.close+5m"
    night_hold_before_open_minutes: int = 30
    loop: LoopSchedule | None = None        # T-1162: the jobs container's wake-up schedule (the `loop:` section)
    # T-1659: a DEPENDENCY_DOWN failure: wait up to this long inside the pass for the service to come back (checked every
    # 30 s, never past the job's window), then try again later passes every `dependency_retry_minutes` while the
    # job's window is open, without using up the job's attempts.
    dependency_wait_minutes: float = 10.0
    dependency_retry_minutes: float = 15.0
    # T-2063: inside one pass the runner waits at most this long for a chain step's not_before time (a kept-later step);
    # a longer wait is DEFERRED to a later pass instead of holding the chain.
    chain_wait_max_minutes: float = 60.0

    def close_on(self, day: date) -> time:
        if self.market_close_spec is None and self.market_close is not None:
            return self.market_close
        return _resolve_on(self.market_close_spec or DEFAULT_CLOSE_SPEC, day, time(23, 59))

    def live_end_on(self, day: date) -> time:
        if self.live_window_end_spec is None and self.live_window_end is not None:
            return self.live_window_end
        return _resolve_on(self.live_window_end_spec or DEFAULT_LIVE_END_SPEC, day, time(23, 59))

    def blackout_on(self, day: date) -> tuple[time, time] | None:
        """The Kite blackout window of ``day``'s era; None when no era covers it (the whole day is then held)."""
        return blackout.window(day, self.night_blackout_start, self.night_blackout_end)

    def opens_on(self, day: date) -> datetime | None:
        opens = shared.session.resolve_time(OPEN_SPEC, day)
        return datetime.combine(day, opens, IST) if opens is not None else None


def night_hold_reason(settings: Settings, now: datetime, is_trading_day) -> str | None:
    """T-978: why a night job may not start at ``now``, or None. Pure (``is_trading_day(date) -> bool | None``, the
    tri-state shared.session answer: None = UNKNOWN keeps both holds on, G8 #9)."""
    local = now.astimezone(IST)
    day = local.date()
    answer = is_trading_day(day)
    if answer is False:
        return None
    unverified = " (trading day not verified: held)" if answer is None else ""
    if blackout.active(local, settings.night_blackout_start, settings.night_blackout_end, lambda _d: answer):
        window = settings.blackout_on(day)
        span = f"{window[0]:%H:%M}-{window[1]:%H:%M} IST" if window else "all-day (no session schedule row)"
        return f"inside the {span} market-hours Kite blackout{unverified}"
    opens = settings.opens_on(day)
    if opens is None:
        return f"no session schedule row for {day.isoformat()}: market-day hold{unverified}"
    if opens - timedelta(minutes=settings.night_hold_before_open_minutes) <= local < opens:
        return (f"within {settings.night_hold_before_open_minutes} min before the {opens:%H:%M} IST open"
                f"{unverified}")
    return None


def night_hold_starts(settings: Settings, start: datetime, end: datetime, is_trading_day) -> list[datetime]:
    """T-978: the moments in (start, end] at which a night hold begins (blackout start or pre-open guard start), on
    every day that is or may be a session (G8 #9: an UNKNOWN day too)."""
    day, last = start.astimezone(IST).date(), end.astimezone(IST).date()
    found = []
    while day <= last:
        moments = []
        if is_trading_day(day) is not False:
            window, opens = settings.blackout_on(day), settings.opens_on(day)
            moments.append(datetime.combine(day, window[0], IST) if window else datetime.combine(day, time.min, IST))
            if opens is not None:
                moments.append(opens - timedelta(minutes=settings.night_hold_before_open_minutes))
        found += [m for m in moments if start < m <= end]
        day += timedelta(days=1)
    return sorted(found)


# T-2063: Job.not_before value for "the session's day candles are final" (shared.session.bars_final_at, day_bars=True:
# the end of the CM post-close session plus BAR_SETTLE_SECONDS, 16:05 IST in the CAS era; Muhurat moves it).
NOT_BEFORE_DAY_BARS = "day_bars_final"


def not_before_at(settings: Settings, job: Job, session: date) -> tuple[datetime | None, str | None]:
    """T-2063: the earliest moment a kept-later chain step may start for ``session`` and why; (None, None) when it has no
    such time. Day-bar finality is asked of shared.session at the session's F&O close (the quiet spell's start); an
    answer the schedule cannot give is (datetime.max, why), so the step is never started on a guess (fail closed)."""
    if not job.not_before:
        return None, None
    if job.not_before == NOT_BEFORE_DAY_BARS:
        final = shared.session.bars_final_at(datetime.combine(session, settings.live_end_on(session), IST), day_bars=True)
        if final is None:
            return datetime.max.replace(tzinfo=IST), f"day bars of {session.isoformat()}: final time unknown (no schedule)"
        return final.astimezone(IST), f"the day bars of {session.isoformat()} are final"
    at = shared.session.resolve_time(job.not_before, session)
    if at is None:
        return datetime.max.replace(tzinfo=IST), f"{job.not_before} has no schedule on {session.isoformat()}"
    return datetime.combine(session, at, IST), f"{job.not_before} on {session.isoformat()}"


def _resolve_on(spec: str | None, day: date, fixed: time) -> time:
    if not spec:
        return fixed
    resolved = shared.session.resolve_time(spec, day)
    # No schedule row for that day: the latest time of the known eras' F&O close would be a guess; use end of day so
    # 'after close' jobs never run early and the Kite-heavy live window stays closed to them (fail closed).
    return resolved if resolved is not None else time(23, 59)


def _time_or_anchor(value, what: str) -> tuple[time, str | None]:
    """'HH:MM' -> (that time, None); a schedule anchor -> (today's resolution, the anchor)."""
    if shared.session.is_anchor(value):
        today = datetime.now(IST).date()
        return _resolve_on(str(value).strip(), today, time(23, 59)), str(value).strip()
    return _hhmm(value, what), None


def parse_config(raw: dict) -> Settings:
    settings = raw.get("settings") or {}
    jobs, names = [], set()
    for entry in raw.get("jobs") or []:
        name = str(entry.get("name") or "").strip()
        module = str(entry.get("module") or "").strip()
        if not name or not module:
            raise ConfigError(f"job needs name and module: {entry!r}")
        if name in names:
            raise ConfigError(f"duplicate job name {name}")
        names.add(name)
        schedule = entry.get("schedule") or {}
        if ("after_close_minutes" in schedule) == ("at_ist" in schedule):
            raise ConfigError(f"{name}: schedule needs exactly one of after_close_minutes / at_ist")
        unknown = set(schedule) - {"after_close_minutes", "at_ist", "hold"}
        if unknown:   # T-2063: {at_ist, for: previous_session} (the 01:30 / 02:00 night jobs) is retired
            raise ConfigError(f"{name}: unknown schedule key(s) {sorted(unknown)}")
        hold = schedule.get("hold")
        if hold is not None and hold != "night":
            raise ConfigError(f"{name}: schedule 'hold' must be 'night'")
        not_before = entry.get("not_before")
        if not_before is not None and not_before != NOT_BEFORE_DAY_BARS:
            _spec(not_before, f"{name}.not_before")
        catch_up = str(entry.get("catch_up") or "latest")
        if catch_up not in ("each", "latest"):
            raise ConfigError(f"{name}: catch_up must be 'each' or 'latest'")
        jobs.append(Job(name=name, module=module, args=tuple(str(a) for a in entry.get("args") or []),
                        after_close_minutes=int(schedule["after_close_minutes"]) if "after_close_minutes" in schedule else None,
                        at_ist=_hhmm(schedule["at_ist"], name) if "at_ist" in schedule else None,
                        trading_days_only=bool(entry.get("trading_days_only", True)), catch_up=catch_up,
                        timeout_seconds=int(entry.get("timeout_seconds", 1800)),
                        max_retries=max(0, int(entry.get("max_retries", 0))),
                        require_output=bool(entry.get("require_output", False)),
                        kite_heavy=bool(entry.get("kite_heavy", False)),
                        config_error_exit_codes=_exit_codes(entry.get("config_error_exit_codes"), name),
                        night_hold=hold == "night",
                        depends_on=_names(entry.get("depends_on"), name),
                        not_before=str(not_before).strip() if not_before is not None else None,
                        critical=bool(entry.get("critical", False)),
                        collector=bool(entry.get("collector", False)),
                        backlog_last=bool(entry.get("backlog_last", False)),
                        memory_heavy=bool(entry.get("memory_heavy", False))))
    state = (os.getenv("BATCH_SCHEDULER_STATE") or settings.get("state_file")
             or IDEAS_DATA_DIR / "batch_scheduler" / "state.json")
    market_close, market_close_spec = _time_or_anchor(settings.get("market_close_ist", DEFAULT_CLOSE_SPEC),
                                                      "market_close_ist")
    live_end, live_end_spec = _time_or_anchor(settings.get("live_window_end_ist", DEFAULT_LIVE_END_SPEC), "live_window_end_ist")
    return Settings(state_file=resolve(state),
                    calendar_file=resolve(settings.get("calendar_file") or "config/market_calendar.json"),
                    market_close=market_close, market_close_spec=market_close_spec,
                    live_window_end=live_end, live_window_end_spec=live_end_spec,
                    recovery_sessions=max(1, int(settings.get("recovery_sessions", 20))),
                    retry_delay_seconds=float(settings.get("retry_delay_seconds", 60)),
                    state_retention_days=int(settings.get("state_retention_days", 120)),
                    retry_backoff_minutes=_backoff(settings.get("retry_backoff_minutes", [15, 60])),
                    night_hold_before_open_minutes=_minutes(settings.get("night_hold_before_open_minutes", 30)),
                    dependency_wait_minutes=_bounded_minutes(settings.get("dependency_wait_minutes", 10),
                                                             "dependency_wait_minutes"),
                    dependency_retry_minutes=_bounded_minutes(settings.get("dependency_retry_minutes", 15),
                                                              "dependency_retry_minutes"),
                    chain_wait_max_minutes=_bounded_minutes(settings.get("chain_wait_max_minutes", 60),
                                                            "chain_wait_max_minutes"),
                    **_night_blackout(settings.get("night_blackout_ist")),
                    loop=_loop_schedule(raw.get("loop")),
                    jobs=tuple(jobs))


def _minutes(value) -> int:
    try:
        minutes = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError("night_hold_before_open_minutes must be whole minutes") from exc
    if not 0 <= minutes <= 180:
        raise ConfigError("night_hold_before_open_minutes: 0-180")
    return minutes


def _night_blackout(value) -> dict:
    """T-978: the night hold's blackout. A file path (default "config/backtest.yaml") = that file's fetch.blackout_ist,
    the window the history fetch already obeys (one source, one rule: jobs.blackout); a mapping {start, end} =
    explicit (tests). Bounds are 'HH:MM' or schedule anchors. An unreadable source is a config error, never a guessed
    window."""
    value = value if value is not None else "config/backtest.yaml"
    if isinstance(value, str):
        try:   # T-2598: parsed once per file content (config_cache), as load_settings: batch-health reads it per request
            fetch = (load_yaml(resolve(value)) or {}).get("fetch") or {}
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ConfigError(f"night_blackout_ist: {value} unreadable ({type(exc).__name__})") from exc
        window = dict(fetch.get("blackout_ist") or {})
    elif isinstance(value, dict):
        window = value
    else:
        raise ConfigError("night_blackout_ist must be a file path or {start, end}")
    if set(window) != {"start", "end"}:
        raise ConfigError("night_blackout_ist needs exactly start and end (the trading-day answer replaces weekdays)")
    start, end = _spec(window["start"], "night_blackout_ist.start"), _spec(window["end"], "night_blackout_ist.end")
    today = blackout.window(datetime.now(IST).date(), start, end)
    if today is None or not today[0] < today[1]:
        raise ConfigError("night_blackout_ist: start before end")
    return {"night_blackout_start": start, "night_blackout_end": end}


def _names(value, job: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ConfigError(f"{job}: depends_on must be a list of service names")
    return tuple(v.strip() for v in value)


def _bounded_minutes(value, what: str) -> float:
    try:
        minutes = float(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{what} must be a number of minutes") from exc
    if not 0 <= minutes <= 240:
        raise ConfigError(f"{what}: 0-240 minutes")
    return minutes


def _exit_codes(value, name: str) -> tuple[int, ...]:
    try:
        codes = tuple(int(v) for v in (value or []))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{name}: config_error_exit_codes must be a list of integers") from exc
    if any(c == 0 for c in codes):
        raise ConfigError(f"{name}: config_error_exit_codes cannot contain 0")
    return codes


def _backoff(value) -> tuple[float, ...]:
    try:
        minutes = tuple(float(v) for v in (value or []))
    except (TypeError, ValueError) as exc:
        raise ConfigError("retry_backoff_minutes must be a list of minutes") from exc
    if any(m <= 0 for m in minutes) or len(minutes) > 10:
        raise ConfigError("retry_backoff_minutes: 0-10 positive values")
    return minutes


def load_settings(path: Path | str | None = None) -> Settings:
    try:   # T-1660: parsed once per file content (config_cache); batch-health reads it on every request
        return parse_config(load_yaml(path or os.getenv("BATCH_SCHEDULER_CONFIG") or CONFIG_PATH) or {})
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise ConfigError(str(exc)) from exc


def load_loop_schedule(path: Path | str | None = None) -> LoopSchedule:
    """T-1162: the jobs container's schedule; a missing or invalid `loop:` section refuses startup (ConfigError)."""
    schedule = load_settings(path).loop
    if schedule is None:
        raise ConfigError("config/batches.yaml has no loop: section (the jobs container's schedule)")
    return schedule


class ExchangeCalendar:
    """Trading days from the NSE holiday calendar, through shared.session's one tri-state answer (T-956, F2 24 Oct).

    ``is_trading_day(day)``: True (verified session), False (weekend / holiday / special session with pending times),
    None (UNKNOWN: a year without a verified holiday list). Callers fail closed both ways:
      * work FOR a session (a session's jobs, the session list): only ``is True`` (nothing runs on guessed dates);
      * a HOLD or GUARD (night blackout, pre-open guard, Kite-heavy deferral): holds unless the answer ``is False``.
    It was a bool that turned UNKNOWN into "closed", so every hold failed OPEN on an unverified weekday."""

    def __init__(self, calendar_file: Path):
        self.schedule = shared.session.load(calendar_path=calendar_file)

    def is_trading_day(self, day: date) -> bool | None:
        return self.schedule.is_trading_day(day)

    def verified(self, day: date) -> bool:
        return self.schedule.status(day).verified

    def recent_days(self, today: date, count: int, trading_only: bool, lookback_days: int = 30) -> list[date]:
        """Up to `count` days ending at `today` (inclusive), oldest first."""
        days, cursor = [], today
        while len(days) < count and (today - cursor).days <= lookback_days + count * 2:
            if not trading_only or self.is_trading_day(cursor) is True:
                days.append(cursor)
            cursor -= timedelta(days=1)
        return sorted(days)
