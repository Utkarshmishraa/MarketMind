#!/usr/bin/env python3
"""MarketMind operations policy (T-255): change freeze, trading-day calendar, machine role. Standard library only.

Used by `marketmind update` (WSL side), `marketmind go-no-go`, `marketmind status` and the tests. The Windows tools
implement the same rules natively in PowerShell from the SAME two files (deploy/ops.conf and the exchange
calendar), so the window is configured in one place.

  python3 scripts/mm_policy.py state                       # FROZEN | WARN | RELEASE | OPEN + message
  python3 scripts/mm_policy.py check-freeze --action update [--force-reason-b64 B64]
        exit 0 allowed, 3 refused (frozen), 4 forced but no usable reason
  python3 scripts/mm_policy.py role                        # live | dev
  python3 scripts/mm_policy.py fo-window [--date D]        # "0915 1540" from the session schedule, else UNKNOWN (exit 2)
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import socket
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
DEFAULTS = {
    "FREEZE_TZ": "Asia/Kolkata", "FREEZE_START": "08:30", "FREEZE_END": "15:45", "EVE_WARN_START": "20:00",
    "OUTSIDE_FREEZE_WARN": "true",
    "CALENDAR_FILE": "mia/config/market_calendar.json", "LIVE_MACHINES_FILE": "deploy/live-machines.txt",
    "DISK_WARN_GB": "20", "DISK_FAIL_GB": "10", "CLOCK_WARN_SECONDS": "10", "CLOCK_FAIL_SECONDS": "60",
    "CLOCK_REFERENCE_URL": "https://github.com", "BATCH_MAX_AGE_SESSIONS": "1",
    "READY_FAIL_LIMIT": "3", "RESTART_BUDGET": "3", "RESTART_BACKOFF_SECONDS": "0 120 600",
    "WIN_WATCHDOG_INTERVAL_MINUTES": "2", "WIN_WATCHDOG_START_WAIT_SECONDS": "150",
}
MIN_REASON_CHARS = 10
INCIDENT_DIR = Path(os.environ.get("MARKETMIND_INCIDENT_DIR", "/var/log/marketmind/incidents"))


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


def special_session_span(day: date, root: Path = ROOT) -> tuple[time, time] | None:
    """T-1613: [start, end) of a served special session on ``day`` from mia/config/session_schedule.yaml (Muhurat
    Sun 8 Nov 2026: 14:05-15:50), else None (also when the schedule reader is missing)."""
    mod = market_schedule(root)
    if mod is None:
        return None
    return mod.load(root / "mia" / "config" / "session_schedule.yaml").session_span(day)


def is_trading_day(day: date, conf: dict[str, str], root: Path = ROOT) -> bool:
    if special_session_span(day, root) is not None:      # T-1613: a special session on an otherwise closed day
        return True
    return day.weekday() < 5 and day.isoformat() not in holidays(conf, root)


def previous_trading_day(day: date, conf: dict[str, str], root: Path = ROOT) -> date:
    cursor = day - timedelta(days=1)
    for _ in range(14):
        if is_trading_day(cursor, conf, root):
            return cursor
        cursor -= timedelta(days=1)
    return cursor


def freeze_state(now: datetime, conf: dict[str, str] | None = None, root: Path = ROOT) -> dict:
    """FROZEN: trading day, inside [start, end] -> refuse. WARN: before the start of a trading day or after the
    evening-warning time before one -> allowed with a warning. RELEASE: the normal evening release window.
    OPEN: no trading day today or tomorrow in question."""
    conf = conf or load_conf(root=root)
    local = now.astimezone(ZoneInfo(conf["FREEZE_TZ"]))
    today, t = local.date(), local.time().replace(second=0, microsecond=0)
    start, end, eve = hm(conf["FREEZE_START"]), hm(conf["FREEZE_END"]), hm(conf["EVE_WARN_START"])
    trading = is_trading_day(today, conf, root)
    span = special_session_span(today, root)
    if span is not None:      # T-1613: a special session freezes its own span (Muhurat 8 Nov 2026: 14:05-15:50)
        start, end = span
        conf = {**conf, "FREEZE_START": start.strftime("%H:%M"), "FREEZE_END": end.strftime("%H:%M")}
    stamp = local.strftime("%a %d %b %H:%M IST")
    warn = str(conf.get("OUTSIDE_FREEZE_WARN", "true")).strip().lower() not in ("false", "0", "no", "off")
    if trading and start <= t <= end:
        return {"state": "FROZEN", "now": stamp, "trading_day": True,
                "message": f"CHANGE FREEZE: {conf['FREEZE_START']}-{conf['FREEZE_END']} IST on a trading day "
                           f"(now {stamp}). Deploys and restarts wait until {conf['FREEZE_END']}; "
                           f"a real incident needs --force with a reason."}
    if not warn:   # user 8 Oct 2026: outside the freeze a release is simply allowed (no night / early-morning warning)
        if trading:
            return {"state": "RELEASE", "now": stamp, "trading_day": trading,
                    "message": f"Release allowed (outside the {conf['FREEZE_START']}-{conf['FREEZE_END']} IST freeze)."}
        return {"state": "OPEN", "now": stamp, "trading_day": trading, "message": "No freeze applies now."}
    if trading and t < start:
        return {"state": "WARN", "now": stamp, "trading_day": True,
                "message": f"Trading day, before the open freeze ({stamp}): a release now cannot be accepted by the user "
                           f"before the session. Use it only for a rollback."}
    if t >= eve and is_trading_day(today + timedelta(days=1), conf, root):
        return {"state": "WARN", "now": stamp, "trading_day": trading,
                "message": f"After {conf['EVE_WARN_START']} on the evening before a trading day ({stamp}): "
                           f"release only if the user can accept it in the next session."}
    if trading and end < t < eve:
        return {"state": "RELEASE", "now": stamp, "trading_day": True,
                "message": f"Release window ({conf['FREEZE_END']}-{conf['EVE_WARN_START']} IST)."}
    return {"state": "OPEN", "now": stamp, "trading_day": trading, "message": "No freeze applies now."}


def decode_reason(b64: str | None) -> str:
    if not b64:
        return ""
    try:
        return base64.b64decode(b64.encode(), validate=True).decode("utf-8").strip()
    except (ValueError, UnicodeDecodeError):
        return ""


def record_forced(action: str, reason: str, state: dict, who: str | None = None, now: datetime | None = None,
                  incident_dir: Path | None = None) -> Path | None:
    """A forced change inside the freeze is an incident: write it where the watchdog's incidents live."""
    now = now or datetime.now().astimezone()
    directory = incident_dir or INCIDENT_DIR
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{now.strftime('%Y%m%d-%H%M%S')}-freeze-force-{re.sub(r'[^a-z0-9]+', '-', action.lower())}.md"
        path.write_text("\n".join([
            f"# Incident: change freeze overridden - {action}", "",
            f"- When: {state.get('now') or now.isoformat()} (freeze state {state.get('state')})",
            f"- Who: {who or os.environ.get('SUDO_USER') or os.environ.get('USERNAME') or os.environ.get('USER') or 'unknown'}",
            f"- Action: {action}",
            f"- Reason typed by the operator: {reason}", "",
            "Rule: no deploy, restart or config change inside the freeze except a declared incident, rollback first "
            "(docs/PROCESS.md). Review this entry in the evening study.", ""]), encoding="utf-8")
        return path
    except OSError:
        return None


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


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="mm_policy")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("state", "role"):
        sub.add_parser(name).add_argument("--now")
    c = sub.add_parser("check-freeze")
    c.add_argument("--action", default="update")
    c.add_argument("--force-reason-b64", default=os.environ.get("MARKETMIND_FORCE_REASON_B64"))
    c.add_argument("--now")
    f = sub.add_parser("fo-window", help="T-906: 'HHMM HHMM' F&O continuous session of --date (IST) from the schedule")
    f.add_argument("--date")
    a = p.parse_args(argv)
    if a.cmd == "fo-window":
        day = date.fromisoformat(a.date) if a.date else datetime.now(ZoneInfo("Asia/Kolkata")).date()
        w = fo_window(day)
        if w is None:
            print("UNKNOWN")
            return 2
        print(f"{w[0].strftime('%H%M')} {w[1].strftime('%H%M')}")
        return 0
    now = datetime.fromisoformat(a.now) if getattr(a, "now", None) else datetime.now().astimezone()
    if now.tzinfo is None:
        now = now.astimezone()
    if a.cmd == "role":
        print(machine_role())
        return 0
    st = freeze_state(now)
    if a.cmd == "state":
        print(f"{st['state']}: {st['message']}")
        return 0
    if st["state"] != "FROZEN":
        if st["state"] == "WARN":
            print("WARNING: " + st["message"])
        return 0
    reason = decode_reason(a.force_reason_b64)
    if a.force_reason_b64 is None:
        print("REFUSED: " + st["message"])
        return 3
    if len(reason) < MIN_REASON_CHARS:
        print(f"REFUSED: a forced change needs a typed reason of at least {MIN_REASON_CHARS} characters.")
        return 4
    path = record_forced(a.action, reason, st)
    print(f"FORCED inside the freeze (incident recorded{f': {path}' if path else ' - could not write the file'}). Reason: {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
