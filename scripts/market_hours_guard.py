#!/usr/bin/env python3
"""T-1494 / T-1521: the change-freeze guard of every way into the full gate (scripts/release-gate.sh runs it at its top,
so run-gate.sh, precheck.sh, the pre-push hook and the collaboration release all pass through it) and of
deploy/docker/run-docker.sh.

The window is deploy/ops.conf FREEZE_START / FREEZE_END (scripts/mm_policy.py freeze_window, the one reading; the
PowerShell entries read the same file through deploy/docker/MarketHoursHold.ps1 Get-ChangeFreezeHold). A trading day is
a weekday that is not a holiday in ops.conf CALENDAR_FILE; a calendar that is missing, unreadable or for another year
counts every weekday, and an ops.conf without a valid window holds the whole trading day (fail safe: hold more, never
less); IST is UTC+05:30 all year. T-1613: a served special session of mia/config/session_schedule.yaml (Muhurat
Sun 8 Nov 2026) is held over its own span (14:05-15:50), read through mm_policy.special_session_span.

    python3 scripts/market_hours_guard.py "release gate"     # exit 0 = go on, 2 = refused (message on stderr)
    python3 scripts/market_hours_guard.py --held             # exit 0 = inside the freeze now, 1 = not (no output)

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


def _policy():
    """scripts/mm_policy.py by path (this script also runs from a copy of the repo, never from the mia package)."""
    spec = importlib.util.spec_from_file_location("_mm_policy_guard", Path(__file__).resolve().with_name("mm_policy.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


policy = _policy()


def window(root: Path = REPO) -> tuple[str, str]:
    """The freeze (start, end) from root/deploy/ops.conf."""
    return policy.freeze_window(policy.load_conf(root=root))


def hold(now: datetime, calendar_file: Path, freeze: tuple[str, str] | None = None) -> tuple[bool, str]:
    """(held, why) for `now` under the freeze rule; `freeze` defaults to this repository's ops.conf window."""
    start, end = freeze or window()
    ist = now.astimezone(IST)
    day = ist.strftime("%Y-%m-%d")
    # T-1613: a served special session (session_schedule.yaml, Muhurat Sun 8 Nov 2026) holds its own span instead
    span = policy.special_session_span(ist.date(), Path(calendar_file).resolve().parents[2])
    if span is not None:
        clock = ist.strftime("%H:%M")
        first, last = span[0].strftime("%H:%M"), span[1].strftime("%H:%M")
        return first <= clock < last, f"{day} {clock} IST, special session {first}-{last} (session_schedule.yaml)"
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
    if (start, end) == policy.FREEZE_FAIL_SAFE:
        note += "; deploy/ops.conf has no valid FREEZE_START/FREEZE_END: the whole trading day is held"
    trading_day = ist.weekday() < 5 and not holiday
    clock = ist.strftime("%H:%M")
    held = trading_day and start <= clock < end
    return held, f"{day} {clock} IST, {'trading day' if trading_day else 'not a trading day'}, {note}"


def main(argv: list[str]) -> int:
    held_only = len(argv) > 1 and argv[1] == "--held"
    what = argv[1] if len(argv) > 1 and not held_only else "this job"
    raw = os.environ.get("MM_NOW", "").strip()
    now = datetime.fromisoformat(raw) if raw else datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=IST)
    conf = policy.load_conf(root=REPO)
    start, end = policy.freeze_window(conf)
    held, why = hold(now, REPO / conf["CALENDAR_FILE"], (start, end))
    if held_only:
        return 0 if held else 1
    if not held:
        return 0
    reason = os.environ.get("GATE_IN_SESSION_REASON", "").strip()
    if os.environ.get("GATE_IN_SESSION") == "1" and reason:
        log = REPO / "local-data" / "gate-logs" / "in-session.tsv"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{now.astimezone(IST).isoformat(timespec='seconds')}\t{what}\t{reason}\n")
        print(f"IN-SESSION OVERRIDE: {what} runs inside the {start}-{end} IST freeze ({why}); reason: {reason}; "
              f"logged in local-data/gate-logs/in-session.tsv", file=sys.stderr)
        return 0
    print(f"REFUSED: no {what} {start}-{end} IST on trading days ({why}). It shares the WSL VM with the live stack. "
          f"Run a targeted test file instead, or override with GATE_IN_SESSION=1 GATE_IN_SESSION_REASON=\"why\".",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
