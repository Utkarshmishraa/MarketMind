#!/usr/bin/env python3
"""MarketMind operations policy (T-255): ops.conf, the one hold rule of the ops tools, machine role. Standard library only.

A library for the change-freeze guard (scripts/market_hours_guard.py, which the PowerShell holds call too), the morning
go/no-go (scripts/go_no_go.py) and the host watchdog (deploy/docker/watchdog.py).

T-1521: load_conf is the ONE ops.conf parser in Python (deploy/docker/MarketHoursHold.ps1 Read-MmOpsConf is its
PowerShell twin, same rules). G9 (time-awareness audit, 24 Oct 2026): day_window is the ONE hold rule. The day comes from
the session schedule (mia/market_schedule.py: weekends, holidays, special sessions, unknown days); a window is 'HH:MM'
or a schedule anchor resolved for the day (ops.conf FREEZE_START=CM_CAS.open-60m, FREEZE_END=FO.close+5m), widened to a
special session's whole span. No caller keeps its own weekday, holiday or IST rule.
"""
from __future__ import annotations

import os
import re
import socket
import sys
from datetime import date, datetime, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "FREEZE_TZ": "Asia/Kolkata",
    "CALENDAR_FILE": "mia/config/market_calendar.json", "LIVE_MACHINES_FILE": "deploy/live-machines.txt",
    "DISK_WARN_GB": "20", "DISK_FAIL_GB": "10", "CLOCK_WARN_SECONDS": "10", "CLOCK_FAIL_SECONDS": "60",
    "CLOCK_REFERENCE_URL": "https://github.com", "BATCH_MAX_AGE_SESSIONS": "1",
    "READY_FAIL_LIMIT": "3", "RESTART_BUDGET": "3", "RESTART_BACKOFF_SECONDS": "0 120 600",
    "WIN_WATCHDOG_INTERVAL_MINUTES": "2", "WIN_WATCHDOG_START_WAIT_SECONDS": "150",
}


# the whole trading day: what the freeze holds when ops.conf has no valid FREEZE_START / FREEZE_END (hold more, never less)
FREEZE_FAIL_SAFE = ("00:00", "23:59")
_CONF_LINE = re.compile(r'^\s*([A-Z][A-Z0-9_]*)=(.*)$')
_HHMM = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')
READ = object()   # hold_at / freeze_at default: read the schedule (session_reader); None = the caller's reader failed


def conf_value(raw: str) -> str:
    """One KEY=VALUE right-hand side as bash's `. file` reads it: a quoted value up to its closing quote, an unquoted
    one up to the first whitespace-started '#' comment."""
    raw = raw.strip()
    if raw[:1] in ('"', "'"):
        end = raw.find(raw[0], 1)
        return raw[1:end] if end > 0 else raw[1:]
    return re.split(r'\s+#', raw, 1)[0].strip()


def load_conf(path: Path | None = None, root: Path = ROOT) -> dict[str, str]:
    conf = dict(DEFAULTS)
    path = path or root / "deploy" / "ops.conf"
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = _CONF_LINE.match(line)
            if m:
                conf[m.group(1)] = conf_value(m.group(2))
    except OSError:
        pass
    return conf


def market_schedule(root: Path = ROOT):
    """mia/market_schedule.py (T-360 session schedule reader, standard library only) loaded by path: the scripts run
    outside the mia package path. None when the file is missing (callers fall back to their documented default)."""
    import importlib.util
    path = root / "mia" / "market_schedule.py"
    name = "_mm_market_schedule"
    if name in sys.modules and getattr(sys.modules[name], "__file__", None) == str(path):
        return sys.modules[name]
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def fo_window(day: date, root: Path = ROOT) -> tuple[time, time] | None:
    """T-906 (SSOT-07): [open, close) of F&O continuous trading on ``day`` from mia/config/session_schedule.yaml
    (09:15-15:40 since 3 Aug 2026, 09:15-15:30 before): the longest market session, the one the ops tools protect and
    report on. None when the schedule cannot say."""
    mod = market_schedule(root)
    if mod is None:
        return None
    return mod.load(root / "mia" / "config" / "session_schedule.yaml").window(day, "FO")


def fo_close(day: date, root: Path = ROOT) -> time | None:
    """F&O close of ``day`` from mia/config/session_schedule.yaml (15:40 since 3 Aug 2026, 15:30 before); None when
    the schedule cannot say."""
    w = fo_window(day, root)
    return w[1] if w else None


def session_reader(conf: dict[str, str], root: Path = ROOT):
    """The one session schedule (mia/market_schedule.py ``load``) over ops.conf CALENDAR_FILE, or None when the reader
    file is missing (a broken checkout). Every ops decision about the day goes through it (owner 24 Oct 2026: every
    process is time-aware): no weekday or holiday rule lives in the scripts."""
    mod = market_schedule(root)
    if mod is None:
        return None
    calendar = conf.get("CALENDAR_FILE") or DEFAULTS["CALENDAR_FILE"]
    return mod.load(root / "mia" / "config" / "session_schedule.yaml", root / calendar)


def _resolve(mod, value, day: date, schedule) -> time | None:
    """A window end from ops.conf or a caller: 'HH:MM' (a policy literal) or a schedule anchor ('CM_CAS.open-60m',
    'FO.close+5m', market_schedule.resolve_time). None when malformed or the day's era cannot resolve it."""
    text = str(value if value is not None else "").strip()
    if not (_HHMM.match(text) or mod.is_anchor(text)):
        return None
    try:
        return mod.resolve_time(text, day, schedule)
    except ValueError:      # ScheduleError is a ValueError
        return None


def day_window(day: date, start, end, schedule, root: Path = ROOT) -> dict:
    """THE hold rule of the ops tools (G9, owner 24 Oct 2026): the change freeze, the nightly-maintenance hold, the
    hourly safety copy and the watchdog's AI warm window all ask it. ``start`` / ``end``: 'HH:MM' or schedule anchors,
    resolved for ``day``'s era; ``schedule``: session_reader() (None = unreadable).

    {"state", "session", "verified", "start", "end", "note"}: ``session`` = the day is or may be a session (holds hold
    on it: OPEN, a SPECIAL_PENDING day, an UNKNOWN weekday that is not a known closed day); ``verified`` = an OPEN day of
    the verified calendar (warm-ups and loads run only then: an unknown day fails closed). On a served special session
    (Muhurat Sun 8 Nov 2026) the window is widened to cover its whole span (session_span 14:05-15:50). Fail safe, hold
    more never less: an unreadable reader holds every weekday whole; a malformed or unresolvable window, a start not
    before its end, or a special session whose timings are pending holds the whole day (FREEZE_FAIL_SAFE)."""
    mod = market_schedule(root)
    if schedule is None or mod is None:
        return {"state": "NO_READER", "session": day.weekday() < 5, "verified": False, "start": FREEZE_FAIL_SAFE[0],
                "end": FREEZE_FAIL_SAFE[1],
                "note": "session schedule unreadable (mia/market_schedule.py): every weekday is held whole"}
    state = schedule.day_state(day)
    out = {"state": state, "session": False, "verified": state == mod.OPEN, "start": None, "end": None, "note": ""}
    if state == mod.OPEN:
        out["session"] = True
    elif state == mod.SPECIAL_PENDING:
        out.update(session=True, start=FREEZE_FAIL_SAFE[0], end=FREEZE_FAIL_SAFE[1],
                   note="special session with timings pending: the whole day is held")
        return out
    elif state == mod.UNKNOWN:
        out["session"] = bool(schedule.may_be_session(day))
        out["note"] = "day not covered by the verified calendar (UNKNOWN): held as a session when it may be one"
    if not out["session"]:
        return out
    a, b = _resolve(mod, start, day, schedule), _resolve(mod, end, day, schedule)
    if a is None or b is None or a >= b:
        out.update(start=FREEZE_FAIL_SAFE[0], end=FREEZE_FAIL_SAFE[1],
                   note=(out["note"] + "; " if out["note"] else "")
                   + f"no valid window ({start!r}-{end!r}): the whole trading day is held")
        return out
    span = schedule.session_span(day)
    if span is not None:
        a, b = min(a, span[0]), max(b, span[1])
        name = getattr(schedule.special_session(day), "name", "") or "special session"
        out["note"] = f"special session {span[0]:%H:%M}-{span[1]:%H:%M} ({name}, session_schedule.yaml)"
    out.update(start=a.strftime("%H:%M"), end=b.strftime("%H:%M"))
    return out


def hold_at(now: datetime, start, end, conf: dict[str, str], root: Path = ROOT, schedule=READ) -> dict:
    """day_window at the instant ``now`` (aware), plus held / day / clock / clock_ist (IST from mia/market_schedule.py).
    No reader file at all: held (fail safe; the IST day cannot even be named without it)."""
    mod = market_schedule(root)
    if mod is None:
        return {"held": True, "state": "NO_READER", "session": True, "verified": False, "day": None, "clock": None,
                "clock_ist": None, "start": FREEZE_FAIL_SAFE[0], "end": FREEZE_FAIL_SAFE[1],
                "note": "mia/market_schedule.py missing: everything is held"}
    sched = session_reader(conf, root) if schedule is READ else schedule
    ist = now.astimezone(mod.IST)
    w = day_window(ist.date(), start, end, sched, root)
    clock = ist.strftime("%H:%M")
    held = bool(w["session"]) and w["start"] is not None and w["start"] <= clock < w["end"]
    return {**w, "held": held, "day": ist.date().isoformat(), "clock": clock, "clock_ist": ist.isoformat(timespec="seconds")}


def freeze_at(now: datetime, conf: dict[str, str], root: Path = ROOT, schedule=READ) -> dict:
    """The change freeze at ``now``: hold_at over ops.conf FREEZE_START / FREEZE_END (anchors: 60 min before the cash
    open to 5 min after the F&O close; a special session's whole span)."""
    return hold_at(now, conf.get("FREEZE_START"), conf.get("FREEZE_END"), conf, root, schedule)


def machine_role(root: Path = ROOT, conf: dict[str, str] | None = None, hostname: str | None = None,
                 env: dict | None = None, mia_conf: Path = Path("/etc/mia/mia.conf")) -> str:
    """live | dev. Order: MARKETMIND_ROLE env, MIA_ROLE in /etc/mia/mia.conf (ADR-12), hostname listed in
    deploy/live-machines.txt (WSL's hostname is the Windows computer name). Anything else is dev."""
    env = os.environ if env is None else env
    conf = conf or load_conf(root=root)
    explicit = (env.get("MARKETMIND_ROLE") or "").strip().lower()
    if explicit in ("live", "dev"):
        return explicit
    try:
        for line in mia_conf.read_text(encoding="utf-8").splitlines():
            m = re.match(r'^\s*MIA_ROLE=(\w+)', line)
            if m and m.group(1).lower() in ("live", "dev"):
                return m.group(1).lower()
    except OSError:
        pass
    host = (hostname or socket.gethostname()).strip().upper()
    try:
        listed = {l.strip().upper() for l in (root / conf["LIVE_MACHINES_FILE"]).read_text(encoding="utf-8").splitlines()
                  if l.strip() and not l.strip().startswith("#")}
    except OSError:
        listed = set()
    return "live" if host in listed else "dev"

