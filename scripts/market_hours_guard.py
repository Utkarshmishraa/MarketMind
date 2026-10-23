#!/usr/bin/env python3
"""T-1494: the change-freeze guard inside scripts/run-gate.sh and scripts/precheck.sh themselves.

`mm gate` already refused 08:15-15:45 IST on trading days (deploy/docker/MarketHoursHold.ps1), but a direct
`bash scripts/run-gate.sh` or `bash scripts/precheck.sh client` from WSL did not, and loaded the VM the live Docker
stack runs in. This is the same rule in Python for the bash scripts: a trading day is a weekday that is not a holiday
in mia/config/market_calendar.json; a calendar that is missing, unreadable or for another year counts every weekday
(fail safe: hold more, never less); IST is UTC+05:30 all year. T-1613: a served special session of
mia/config/session_schedule.yaml (Muhurat Sun 8 Nov 2026) is a trading day whose freeze is the session's own span
(14:05-15:50), read through scripts/mm_policy.py and mia/market_schedule.py (the one schedule reader).

    python3 scripts/market_hours_guard.py "release gate"     # exit 0 = go on, 2 = refused (message on stderr)

GATE_IN_SESSION=1 with GATE_IN_SESSION_REASON="..." lets it run anyway; the override is printed and appended to
local-data/gate-logs/in-session.tsv. MM_NOW (ISO time with offset) fixes the clock for tests. A targeted single-file
pytest never comes here, so it stays allowed.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
IST = timezone(timedelta(hours=5, minutes=30))
START, END = "08:15", "15:45"      # the change freeze (CLAUDE.md, docs/PROCESS.md)


def special_span(day, root: Path):
    """T-1613: the special session span of ``day`` (mm_policy.special_session_span), None without the policy file."""
    path = Path(__file__).with_name("mm_policy.py")
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("_mh_guard_mm_policy", path)
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)
    return policy.special_session_span(day, root)


def hold(now: datetime, calendar_file: Path) -> tuple[bool, str]:
    """(held, why) for `now` under the freeze rule."""
    ist = now.astimezone(IST)
    day = ist.strftime("%Y-%m-%d")
    span = special_span(ist.date(), Path(calendar_file).resolve().parents[2])
    if span is not None:
        clock = ist.strftime("%H:%M")
        start, end = span[0].strftime("%H:%M"), span[1].strftime("%H:%M")
        return start <= clock < end, f"{day} {clock} IST, special session {start}-{end} (session_schedule.yaml)"
    note = "calendar verified"
    holiday = False
    try:
        cal = json.loads(calendar_file.read_text(encoding="utf-8"))
        if int(cal.get("year")) != ist.year:
            note = f"calendar is for {cal.get('year')}, not {ist.year}: every weekday counts"
        else:
            holiday = day in cal.get("holidays", [])
    except Exception as exc:   # noqa: BLE001 - any unreadable calendar holds every weekday (fail safe)
        note = f"calendar unreadable ({type(exc).__name__}): every weekday counts"
    trading_day = ist.weekday() < 5 and not holiday
    clock = ist.strftime("%H:%M")
    held = trading_day and START <= clock < END
    return held, f"{day} {clock} IST, {'trading day' if trading_day else 'not a trading day'}, {note}"


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "this job"
    raw = os.environ.get("MM_NOW", "").strip()
    now = datetime.fromisoformat(raw) if raw else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    held, why = hold(now, REPO / "mia" / "config" / "market_calendar.json")
    if not held:
        return 0
    reason = os.environ.get("GATE_IN_SESSION_REASON", "").strip()
    if os.environ.get("GATE_IN_SESSION") == "1" and reason:
        log = REPO / "local-data" / "gate-logs" / "in-session.tsv"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{now.astimezone(IST).isoformat(timespec='seconds')}\t{what}\t{reason}\n")
        print(f"IN-SESSION OVERRIDE: {what} runs inside the {START}-{END} IST freeze ({why}); reason: {reason}; "
              f"logged in local-data/gate-logs/in-session.tsv", file=sys.stderr)
        return 0
    print(f"REFUSED: no {what} {START}-{END} IST on trading days ({why}). It shares the WSL VM with the live stack. "
          f"Run a targeted test file instead, or override with GATE_IN_SESSION=1 GATE_IN_SESSION_REASON=\"why\".",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
