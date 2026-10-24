"""Job definitions, config loading and the exchange calendar used for sessions."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

import market_schedule
from config_cache import load_yaml

IST = ZoneInfo("Asia/Kolkata")
MIA_ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = MIA_ROOT / "config" / "batches.yaml"


class ConfigError(ValueError):
    pass


def resolve(path: str | Path) -> Path:
    path = Path(path)
    return path if path.is_absolute() else MIA_ROOT / path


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
    require_output: bool = False   # T-252: exit 0 with nothing produced is FAILED (see batch_scheduler.result)
    kite_heavy: bool = False       # R-095: Kite REST history job; DEFERRED while the live session is open
    # T-930: exit codes this job uses for "configuration / missing input" (a retry cannot fix them): stop at once.
    config_error_exit_codes: tuple[int, ...] = ()
    # T-978 (owner 17 Oct): schedule {at_ist: "01:30", for: previous_session} = a NIGHT job: due at the first at_ist
    # after the session's close (01:30 = the next calendar morning), for that session. A weekend / holiday night has no
    # new session, so the last trading session is already done and nothing runs twice. Night jobs never start in the
    # night hold (night_hold_reason) and, once a hold has begun since the night window opened, wait for the next one.
    previous_session: bool = False
    # T-1659: the internal services (Docker service names, e.g. market-data) the job calls; a connection failure to one
    # of them is DEPENDENCY_DOWN (batch_scheduler.retry_policy): waited for, not counted against the job.
    depends_on: tuple[str, ...] = ()

    def due_at(self, session: date, market_close: time) -> datetime:
        if self.at_ist is not None:
            due = datetime.combine(session, self.at_ist, IST)
            if self.previous_session and due <= datetime.combine(session, market_close, IST):
                due += timedelta(days=1)
            return due
        close = datetime.combine(session, market_close, IST)
        return close + timedelta(minutes=self.after_close_minutes or 0)

    def argv(self, session: date) -> list[str]:
        return [a.replace("{session}", session.isoformat()) for a in self.args]


@dataclass(frozen=True)
class LoopSchedule:
    """T-1162 (owner 21 Oct: one scheduler, one schedule): when the Docker jobs container (batch_scheduler.loop) wakes.
    Read from the `loop:` section of config/batches.yaml, the only schedule; the loop has no clock literals. The night
    passes are the night jobs' own at_ist times (jobs with {at_ist, for: previous_session}), so they cannot drift apart."""
    batch_slots: tuple[time, ...]          # Mon-Fri: one batch pass each (the runner decides what is due)
    night_slots: tuple[time, ...]          # every day: the night jobs' at_ist times (T-978)
    day_hold_start: time                   # weekday hold of the loop, until the first batch slot (T-978)
    retry_hold_start: time                 # T-930: no retry pass from here until the first batch slot on a weekday
    start_delay_minutes: int               # the on-start catch-up runs this long after the loop starts
    ban_slots: tuple[time, ...]            # Mon-Fri: the F&O ban-list download
    recorder_start: time                   # Mon-Fri: the live-session recorder runs from here ...
    recorder_stop: time                    # ... until here (also its --stop)
    recorder_max_starts: int               # a crashing recorder is not restarted all day


def _slots(value, what: str) -> tuple[time, ...]:
    if not isinstance(value, list) or not value:
        raise ConfigError(f"loop.{what}: a non-empty list of HH:MM")
    slots = tuple(_hhmm(v, f"loop.{what}") for v in value)
    if list(slots) != sorted(set(slots)):
        raise ConfigError(f"loop.{what}: times must be ascending and unique")
    return slots


def _bounded(value, what: str, low: int, high: int) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"loop.{what}: whole number expected") from exc
    if not low <= number <= high:
        raise ConfigError(f"loop.{what}: {low}-{high}")
    return number


def _loop_schedule(raw, jobs: list[Job]) -> LoopSchedule | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError("loop: a mapping")
    known = {"batch_slots_ist", "day_hold_start_ist", "retry_hold_start_ist", "start_delay_minutes",
             "ban_list_slots_ist", "recorder"}
    unknown = set(raw) - known
    if unknown:
        raise ConfigError(f"loop: unknown key(s) {sorted(unknown)}")
    missing = known - set(raw)
    if missing:
        raise ConfigError(f"loop: missing key(s) {sorted(missing)}")
    recorder = raw.get("recorder")
    if not isinstance(recorder, dict) or set(recorder) != {"start_ist", "stop_ist", "max_starts"}:
        raise ConfigError("loop.recorder: {start_ist, stop_ist, max_starts}")
    batch = _slots(raw["batch_slots_ist"], "batch_slots_ist")
    night = tuple(sorted({j.at_ist for j in jobs if j.previous_session and j.at_ist is not None}))
    day_hold = _hhmm(raw["day_hold_start_ist"], "loop.day_hold_start_ist")
    retry_hold = _hhmm(raw["retry_hold_start_ist"], "loop.retry_hold_start_ist")
    start, stop = _hhmm(recorder["start_ist"], "loop.recorder.start_ist"), _hhmm(recorder["stop_ist"], "loop.recorder.stop_ist")
    if not retry_hold <= day_hold < batch[0]:
        raise ConfigError("loop: retry_hold_start_ist <= day_hold_start_ist < the first batch slot")
    if not start < stop:
        raise ConfigError("loop.recorder: start_ist before stop_ist")
    if any(day_hold <= slot < batch[0] for slot in night):
        raise ConfigError("loop: a night job's at_ist falls inside the weekday day hold")
    return LoopSchedule(batch_slots=batch, night_slots=night, day_hold_start=day_hold, retry_hold_start=retry_hold,
                        start_delay_minutes=_bounded(raw["start_delay_minutes"], "start_delay_minutes", 0, 120),
                        ban_slots=_slots(raw["ban_list_slots_ist"], "ban_list_slots_ist"),
                        recorder_start=start, recorder_stop=stop,
                        recorder_max_starts=_bounded(recorder["max_starts"], "recorder.max_starts", 1, 50))


# T-360: defaults are schedule anchors (config/session_schedule.yaml), never clock literals: the cash-market close
# (15:30 in both eras so far) and the F&O close (15:40 since 3 Aug 2026, 15:30 before).
DEFAULT_CLOSE_SPEC = "CM_NONCAS.close"
DEFAULT_LIVE_END_SPEC = "FO.close"


@dataclass(frozen=True)
class Settings:
    state_file: Path
    calendar_file: Path
    market_close: time | None = None        # fixed HH:MM override; None = schedule anchor DEFAULT_CLOSE_SPEC (T-360)
    recovery_sessions: int = 20
    retry_delay_seconds: float = 60
    state_retention_days: int = 120
    live_window_start: time = time(9, 15)   # R-095: Kite-heavy jobs are deferred inside [start, end) on trading days
    live_window_end: time | None = None     # fixed HH:MM override; None = schedule anchor DEFAULT_LIVE_END_SPEC (T-360)
    jobs: tuple[Job, ...] = field(default_factory=tuple)
    # T-360: a schedule anchor such as "FO.close" (config/session_schedule.yaml) resolved PER SESSION DATE, so an
    # exchange timing change moves the batch times with it; None = the fixed time above (tests, legacy HH:MM config).
    market_close_spec: str | None = None
    live_window_end_spec: str | None = None
    # T-930: a TRANSIENT failure is tried again by at most len() later passes, one attempt each, not before these
    # minutes after the previous failure; then the round stops until the next session (batch_scheduler.retry_policy).
    retry_backoff_minutes: tuple[float, ...] = (15.0, 60.0)
    # T-978: the night hold. Night jobs (Job.previous_session) never START inside it, and a catch-up waits for the next
    # night window once a hold began after the job's night window opened. Hold = the Kite history blackout
    # (config/backtest.yaml fetch.blackout_ist on fetch.blackout_weekdays: the one source the fetch itself obeys) plus
    # the `night_hold_before_open_minutes` before the live window opens on a trading day (no heavy backtest start just
    # before the open).
    night_blackout_start: time = time(8, 45)
    night_blackout_end: time = time(15, 45)
    night_blackout_weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)
    night_hold_before_open_minutes: int = 30
    loop: LoopSchedule | None = None        # T-1162: the jobs container's wake-up schedule (the `loop:` section)
    # T-1659: a DEPENDENCY_DOWN failure: wait up to this long inside the pass for the service to come back (checked every
    # 30 s, never past the job's window), then try again later passes every `dependency_retry_minutes` while the
    # job's window is open, without using up the job's attempts.
    dependency_wait_minutes: float = 10.0
    dependency_retry_minutes: float = 15.0

    def close_on(self, day: date) -> time:
        if self.market_close_spec is None and self.market_close is not None:
            return self.market_close
        return _resolve_on(self.market_close_spec or DEFAULT_CLOSE_SPEC, day, time(23, 59))

    def live_end_on(self, day: date) -> time:
        if self.live_window_end_spec is None and self.live_window_end is not None:
            return self.live_window_end
        return _resolve_on(self.live_window_end_spec or DEFAULT_LIVE_END_SPEC, day, time(23, 59))


def night_hold_reason(settings: Settings, now: datetime, is_trading_day) -> str | None:
    """T-978: why a night job may not start at ``now``, or None. Pure (``is_trading_day(date) -> bool``)."""
    local = now.astimezone(IST)
    clock, day = local.time().replace(tzinfo=None), local.date()
    # The blackout applies on any day the market may be open (market_schedule: a trading day, or UNKNOWN = fail safe);
    # one trading-day rule (T-956), no weekday arithmetic here.
    if (is_trading_day(day) is not False
            and settings.night_blackout_start <= clock < settings.night_blackout_end):
        return (f"inside the {settings.night_blackout_start:%H:%M}-{settings.night_blackout_end:%H:%M} IST "
                "market-hours Kite blackout")
    opens = datetime.combine(day, settings.live_window_start, IST)
    guard = opens - timedelta(minutes=settings.night_hold_before_open_minutes)
    if guard <= local < opens and is_trading_day(day):
        return f"within {settings.night_hold_before_open_minutes} min before the {settings.live_window_start:%H:%M} IST open"
    return None


def night_hold_starts(settings: Settings, start: datetime, end: datetime, is_trading_day) -> list[datetime]:
    """T-978: the moments in (start, end] at which a night hold begins (blackout start or pre-open guard start)."""
    day, last = start.astimezone(IST).date(), end.astimezone(IST).date()
    found = []
    while day <= last:
        moments = []
        open_day = is_trading_day(day)
        if open_day is not False:
            moments.append(datetime.combine(day, settings.night_blackout_start, IST))
        if open_day:
            moments.append(datetime.combine(day, settings.live_window_start, IST)
                           - timedelta(minutes=settings.night_hold_before_open_minutes))
        found += [m for m in moments if start < m <= end]
        day += timedelta(days=1)
    return sorted(found)


def night_start_decision(settings: Settings, job: Job, session: date, now: datetime, is_trading_day) -> str | None:
    """T-978 catch-up rule for a night job due for ``session``: None = it may start now; else why it waits.

    - never inside the night hold (weekday blackout / the minutes just before the open);
    - inside its night window (from its due time until the next hold begins) it starts at once, so a laptop that slept
      through 01:30 and wakes at 07:00 still catches up before the market;
    - once a hold has begun since the latest night-window opening (the most recent ``at_ist`` at or before now, not
      earlier than the job's due time), it waits for the next night window: a missed night is not made up at 16:00
      or in the 17:00-21:00 office hours."""
    if not job.previous_session or job.at_ist is None:
        return None
    held = night_hold_reason(settings, now, is_trading_day)
    if held:
        return held
    local = now.astimezone(IST)
    opened = datetime.combine(local.date(), job.at_ist, IST)
    if opened > local:
        opened -= timedelta(days=1)
    due = job.due_at(session, settings.close_on(session))
    if night_hold_starts(settings, max(opened, due), local, is_trading_day):
        return "its night window was missed and a market-day hold has begun since"
    return None


def night_resume_text(job: Job) -> str:
    return f"it runs in the next night window (from {job.at_ist:%H:%M} IST)" if job.at_ist else "it runs later"


def _resolve_on(spec: str | None, day: date, fixed: time) -> time:
    if not spec:
        return fixed
    resolved = market_schedule.resolve_time(spec, day)
    # No schedule row for that day: the latest time of the known eras' F&O close would be a guess; use end of day so
    # 'after close' jobs never run early and the Kite-heavy live window stays closed to them (fail closed).
    return resolved if resolved is not None else time(23, 59)


def _time_or_anchor(value, what: str) -> tuple[time, str | None]:
    """'HH:MM' -> (that time, None); a schedule anchor -> (today's resolution, the anchor)."""
    if market_schedule.is_anchor(value):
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
        unknown = set(schedule) - {"after_close_minutes", "at_ist", "for"}
        if unknown:
            raise ConfigError(f"{name}: unknown schedule key(s) {sorted(unknown)}")
        target = schedule.get("for")
        if target is not None and (target != "previous_session" or "at_ist" not in schedule):
            raise ConfigError(f"{name}: schedule 'for' must be 'previous_session' and needs at_ist")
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
                        previous_session=target == "previous_session",
                        depends_on=_names(entry.get("depends_on"), name)))
    state = os.getenv("BATCH_SCHEDULER_STATE") or settings.get("state_file") or "orchestrator/data/batch_scheduler/state.json"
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
                    live_window_start=_hhmm(settings.get("live_window_start_ist", "09:15"), "live_window_start_ist"),
                    retry_backoff_minutes=_backoff(settings.get("retry_backoff_minutes", [15, 60])),
                    night_hold_before_open_minutes=_minutes(settings.get("night_hold_before_open_minutes", 30)),
                    dependency_wait_minutes=_bounded_minutes(settings.get("dependency_wait_minutes", 10),
                                                             "dependency_wait_minutes"),
                    dependency_retry_minutes=_bounded_minutes(settings.get("dependency_retry_minutes", 15),
                                                              "dependency_retry_minutes"),
                    **_night_blackout(settings.get("night_blackout_ist")),
                    loop=_loop_schedule(raw.get("loop"), jobs),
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
    """T-978: the night hold's blackout. A file path (default "config/backtest.yaml") = that file's fetch.blackout_ist
    and fetch.blackout_weekdays, the window the history fetch already obeys (one source); a mapping {start, end,
    weekdays} = explicit (tests). An unreadable source is a config error, never a guessed window."""
    value = value if value is not None else "config/backtest.yaml"
    if isinstance(value, str):
        try:
            with open(resolve(value), encoding="utf-8") as handle:
                fetch = (yaml.safe_load(handle) or {}).get("fetch") or {}
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigError(f"night_blackout_ist: {value} unreadable ({type(exc).__name__})") from exc
        window = dict(fetch.get("blackout_ist") or {})
        window["weekdays"] = fetch.get("blackout_weekdays", [0, 1, 2, 3, 4])
    elif isinstance(value, dict):
        window = value
    else:
        raise ConfigError("night_blackout_ist must be a file path or {start, end, weekdays}")
    if "start" not in window or "end" not in window:
        raise ConfigError("night_blackout_ist needs start and end")
    try:
        weekdays = tuple(int(d) for d in window.get("weekdays", [0, 1, 2, 3, 4]))
    except (TypeError, ValueError) as exc:
        raise ConfigError("night_blackout_ist weekdays must be integers 0-6") from exc
    start, end = _hhmm(window["start"], "night_blackout_ist.start"), _hhmm(window["end"], "night_blackout_ist.end")
    if not start < end or any(not 0 <= d <= 6 for d in weekdays):
        raise ConfigError("night_blackout_ist: start before end, weekdays 0-6")
    return {"night_blackout_start": start, "night_blackout_end": end, "night_blackout_weekdays": weekdays}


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
    """Trading days from the NSE holiday calendar, through market_schedule's one tri-state answer (T-956, F2 24 Oct).

    ``is_trading_day(day)``: True (verified session), False (weekend / holiday / special session with pending times),
    None (UNKNOWN: a year without a verified holiday list). Callers fail closed both ways:
      * work FOR a session (a session's jobs, the session list): only ``is True`` (nothing runs on guessed dates);
      * a HOLD or GUARD (night blackout, pre-open guard, Kite-heavy deferral): holds unless the answer ``is False``.
    It was a bool that turned UNKNOWN into "closed", so every hold failed OPEN on an unverified weekday."""

    def __init__(self, calendar_file: Path):
        self.schedule = market_schedule.load(calendar_path=calendar_file)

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
