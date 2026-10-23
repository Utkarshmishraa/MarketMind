#!/usr/bin/env python3
"""MarketMind operations policy (T-255): trading-day calendar, F&O session window, machine role. Standard library only.

A library for the morning go/no-go (scripts/go_no_go.py) and the nightly session bundle (scripts/session_bundle.py),
read from deploy/ops.conf and the exchange calendar. The change freeze itself is checked by scripts/market_hours_guard.py
(T-1526: this file's own command line had no caller and is deleted).
"""
from __future__ import annotations

import json
import os
import re
import socket
import sys
from datetime import date, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "FREEZE_TZ": "Asia/Kolkata", "FREEZE_END": "15:45",
    "CALENDAR_FILE": "mia/config/market_calendar.json", "LIVE_MACHINES_FILE": "deploy/live-machines.txt",
    "DISK_WARN_GB": "20", "DISK_FAIL_GB": "10", "CLOCK_WARN_SECONDS": "10", "CLOCK_FAIL_SECONDS": "60",
    "CLOCK_REFERENCE_URL": "https://github.com", "BATCH_MAX_AGE_SESSIONS": "1",
    "READY_FAIL_LIMIT": "3", "RESTART_BUDGET": "3", "RESTART_BACKOFF_SECONDS": "0 120 600",
    "WIN_WATCHDOG_INTERVAL_MINUTES": "2", "WIN_WATCHDOG_START_WAIT_SECONDS": "150",
}


def load_conf(path: Path | None = None, root: Path = ROOT) -> dict[str, str]:
    conf = dict(DEFAULTS)
    path = path or root / "deploy" / "ops.conf"
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r'^\s*([A-Z][A-Z0-9_]*)=(.*?)\s*$', line)
            if m:
                conf[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    except OSError:
        pass
    return conf


def hm(value: str) -> time:
    h, m = value.split(":")
    return time(int(h), int(m))


def holidays(conf: dict[str, str], root: Path = ROOT) -> set[str]:
    try:
        data = json.loads((root / conf["CALENDAR_FILE"]).read_text(encoding="utf-8"))
        return set(data.get("holidays") or [])
    except (OSError, ValueError):
        return set()   # no calendar: weekdays only (the safe side for a freeze)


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


def is_trading_day(day: date, conf: dict[str, str], root: Path = ROOT) -> bool:
    return day.weekday() < 5 and day.isoformat() not in holidays(conf, root)


def previous_trading_day(day: date, conf: dict[str, str], root: Path = ROOT) -> date:
    cursor = day - timedelta(days=1)
    for _ in range(14):
        if is_trading_day(cursor, conf, root):
            return cursor
        cursor -= timedelta(days=1)
    return cursor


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

