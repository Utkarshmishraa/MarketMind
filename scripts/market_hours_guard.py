#!/usr/bin/env python3
"""T-1494 / T-1521: the change-freeze guard of every way into the full gate (scripts/release-gate.sh runs it at its top,
so run-gate.sh, precheck.sh, the pre-push hook and the collaboration release all pass through it) and of
deploy/docker/run-docker.sh. G9 (24 Oct 2026): also the PowerShell holds' one answer (deploy/docker/MarketHoursHold.ps1
runs `--json`), so Windows and WSL ask the same rule.

The rule is scripts/mm_policy.py day_window: deploy/ops.conf FREEZE_START / FREEZE_END (schedule anchors, resolved for
the day: 08:15-15:45 on a regular day, Muhurat Sun 8 Nov 2026 13:20-15:50) on a day the session schedule
(mia/market_schedule.py over ops.conf CALENDAR_FILE) says is or may be a session. Fail safe, hold more never less: an
ops.conf without a valid window, an unknown or pending day's missing timings, or a missing reader hold the whole day.

    python3 scripts/market_hours_guard.py "release gate"     # exit 0 = go on, 2 = refused (message on stderr)
    python3 scripts/market_hours_guard.py --held             # exit 0 = inside the freeze now, 1 = not (no output)
    python3 scripts/market_hours_guard.py --json [--start S --end E] [--now ISO | --day YYYY-MM-DD] [--calendar F]
                                         [--ops-conf F]
        one JSON line (held, session, verified, state, day, clock, clock_ist, start, end, note); exit 0. --start/--end
        ask the same rule for another window (the nightly-maintenance hold, the safety copy); --day answers for that
        day's 00:00 IST (scheduled-task times); --calendar / --ops-conf replace the repository's files (tests).

GATE_IN_SESSION=1 with GATE_IN_SESSION_REASON="..." lets it run anyway; the override is printed and appended to
local-data/gate-logs/in-session.tsv. MM_NOW (ISO time with offset) fixes the clock for tests. A targeted single-file
pytest never comes here, so it stays allowed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _policy():
    """scripts/mm_policy.py by path (this script also runs from a copy of the repo, never from the mia package)."""
    spec = importlib.util.spec_from_file_location("_mm_policy_guard", Path(__file__).resolve().with_name("mm_policy.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


policy = _policy()


def _why(h: dict) -> str:
    if h["day"] is None:
        return h["note"]
    what = "a session day" if h["session"] else "not a trading day"
    window = f", hold {h['start']}-{h['end']}" if h["session"] and h["start"] else ""
    return f"{h['day']} {h['clock']} IST, {what} ({h['state']}){window}" + (f", {h['note']}" if h["note"] else "")


def hold(now: datetime, calendar_file: Path | None = None, conf: dict | None = None,
         start: str | None = None, end: str | None = None) -> tuple[bool, str, dict]:
    """(held, why, answer) at ``now`` under the one rule; the window defaults to the ops.conf freeze, the calendar to
    ops.conf CALENDAR_FILE."""
    conf = dict(conf or policy.load_conf(root=REPO))
    if calendar_file is not None:
        conf["CALENDAR_FILE"] = str(Path(calendar_file).resolve())   # absolute: REPO / it is the file itself
    if start is None and end is None:
        h = policy.freeze_at(now, conf, root=REPO)
    else:
        h = policy.hold_at(now, start, end, conf, root=REPO)
    return h["held"], _why(h), h


def _now(given: str | None = None) -> datetime:
    raw = (given or os.environ.get("MM_NOW", "")).strip()
    if raw.endswith(("Z", "z")):   # Python 3.10 fromisoformat does not read the UTC 'Z' the PowerShell callers write
        raw = raw[:-1] + "+00:00"
    now = datetime.fromisoformat(raw) if raw else datetime.now(timezone.utc)
    if now.tzinfo is None:   # a naive test clock is IST, the reader's zone
        now = now.replace(tzinfo=policy.market_schedule(REPO).IST)
    return now


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="market_hours_guard", add_help=True)
    ap.add_argument("what", nargs="?", default="this job")
    ap.add_argument("--held", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--day")
    ap.add_argument("--now", help="ISO time with offset (else MM_NOW, else now)")
    ap.add_argument("--calendar")
    ap.add_argument("--ops-conf")
    a = ap.parse_args(argv[1:])
    conf = policy.load_conf(Path(a.ops_conf) if a.ops_conf else None, root=REPO)
    if a.day:
        now = datetime.fromisoformat(a.day).replace(tzinfo=policy.market_schedule(REPO).IST)
    else:
        now = _now(a.now)
    held, why, answer = hold(now, a.calendar, conf, a.start, a.end)
    if a.json:
        print(json.dumps(answer, sort_keys=True))
        return 0
    if a.held:
        return 0 if held else 1
    if not held:
        return 0
    what, start, end = a.what, answer["start"], answer["end"]
    reason = os.environ.get("GATE_IN_SESSION_REASON", "").strip()
    if os.environ.get("GATE_IN_SESSION") == "1" and reason:
        log = REPO / "local-data" / "gate-logs" / "in-session.tsv"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{answer['clock_ist'] or now.isoformat(timespec='seconds')}\t{what}\t{reason}\n")
        print(f"IN-SESSION OVERRIDE: {what} runs inside the {start}-{end} IST freeze ({why}); reason: {reason}; "
              f"logged in local-data/gate-logs/in-session.tsv", file=sys.stderr)
        return 0
    print(f"REFUSED: no {what} {start}-{end} IST on trading days ({why}). It shares the WSL VM with the live stack. "
          f"Run a targeted test file instead, or override with GATE_IN_SESSION=1 GATE_IN_SESSION_REASON=\"why\".",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
