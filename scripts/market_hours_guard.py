#!/usr/bin/env python3
"""T-1494 / T-1521: the change-freeze guard of every way into the full gate (scripts/release-gate.sh runs it at its top,
so run-gate.sh, precheck.sh, the pre-push hook and the collaboration release all pass through it). G9 (24 Oct 2026): also the PowerShell holds' one answer (deploy/docker/MarketHoursHold.ps1
runs `--json`), so Windows and WSL ask the same rule.

The rule is scripts/mm_policy.py day_window: deploy/ops.conf FREEZE_START / FREEZE_END (schedule anchors, resolved for
the day: 08:15-15:45 on a regular day, Muhurat Sun 8 Nov 2026 13:20-15:50) on a day the session schedule
(core/shared/session.py over ops.conf CALENDAR_FILE) says is or may be a session. Fail safe, hold more never less: an
ops.conf without a valid window, an unknown or pending day's missing timings, or a missing reader hold the whole day.

    python3 scripts/market_hours_guard.py "release gate"     # exit 0 = go on, 2 = refused (message on stderr)
    python3 scripts/market_hours_guard.py --held             # exit 0 = inside the freeze now, 1 = not (no output)
    python3 scripts/market_hours_guard.py --json [--start S --end E] [--now ISO | --day YYYY-MM-DD] [--calendar F]
                                         [--ops-conf F] [--collector-deploy]
        one JSON line (held, session, verified, state, day, clock, clock_ist, start, end, note); exit 0. --start/--end
        ask the same rule for another window (the nightly-maintenance hold, the safety copy); --day answers for that
        day's 00:00 IST (scheduled-task times); --calendar / --ops-conf replace the repository's files (tests).
        --collector-deploy answers the collector's refusal instead (mm_policy.collector_deploy_at: the freeze with its
        one dated exception, ``exception`` = the text to print and log).

T-1773: no environment override. T-3802 (owner 17 Nov 2026): a change goes live inside the session hold through the
change-impact gate and `scripts/mm.ps1 deploy <sha>` (it restarts only the services the change reaches), which never
runs the full gate. MM_NOW (ISO time with offset) fixes the clock for tests, only with MM_TEST_CLOCK=1 (T-2123). A targeted single-file pytest never comes here, so
it stays allowed.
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


def test_clock(env=os.environ) -> str:
    """T-2123 (review 26 Oct #7: the test clock was read by the real freeze check, so an MM_NOW left in a caller's
    environment let a full deploy recreate capture in session): MM_NOW is honoured only under tests, which say so with
    MM_TEST_CLOCK=1 (and Run-Docker.ps1 refuses every production change while that marker is set). Otherwise it is
    ignored, with one line on stderr."""
    raw = str(env.get("MM_NOW", "")).strip()
    # T-3802 review B1: MM_NOW_FILE (tests only) is a clock that moves while a run waits (one ISO time in the file, read
    # at every call), so a test can cross the session start during a deploy's lock wait
    clock_file = str(env.get("MM_NOW_FILE", "")).strip()
    if clock_file and str(env.get("MM_TEST_CLOCK", "")).strip() == "1":
        try:
            raw = Path(clock_file).read_text(encoding="utf-8-sig").strip() or raw
        except OSError:
            pass
    if raw and str(env.get("MM_TEST_CLOCK", "")).strip() != "1":
        print("market_hours_guard: MM_NOW is ignored outside tests (MM_TEST_CLOCK=1); the real clock decides",
              file=sys.stderr)
        return ""
    return raw


def _now(given: str | None = None) -> datetime:
    # T-3802 review S1: --now moves the clock every hold reads (a collector deploy could lift its own refusal with it), so
    # it is a test clock like MM_NOW: honoured only with MM_TEST_CLOCK=1, else ignored with one line on stderr
    if given and str(os.environ.get("MM_TEST_CLOCK", "")).strip() != "1":
        print("market_hours_guard: --now is ignored outside tests (MM_TEST_CLOCK=1); the real clock decides", file=sys.stderr)
        given = None
    raw = (given or test_clock()).strip()
    if raw.endswith(("Z", "z")):   # Python 3.10 fromisoformat does not read the UTC 'Z' the PowerShell callers write
        raw = raw[:-1] + "+00:00"
    now = datetime.fromisoformat(raw) if raw else datetime.now(timezone.utc)
    if now.tzinfo is None:   # a naive test clock is IST, the reader's zone
        now = now.replace(tzinfo=policy.session_module(REPO).IST)
    return now


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="market_hours_guard", add_help=True)
    ap.add_argument("what", nargs="?", default="this job")
    ap.add_argument("--held", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--day")
    ap.add_argument("--now", help="ISO time with offset, tests only (MM_TEST_CLOCK=1; else MM_NOW, else now)")
    ap.add_argument("--calendar")
    ap.add_argument("--ops-conf")
    ap.add_argument("--collector-deploy", action="store_true")
    a = ap.parse_args(argv[1:])
    conf = policy.load_conf(Path(a.ops_conf) if a.ops_conf else None, root=REPO)
    if a.day:
        now = datetime.fromisoformat(a.day).replace(tzinfo=policy.session_module(REPO).IST)
    else:
        now = _now(a.now)
    if a.collector_deploy:
        if a.calendar:
            conf["CALENDAR_FILE"] = str(Path(a.calendar).resolve())
        print(json.dumps(policy.collector_deploy_at(now, conf, root=REPO), sort_keys=True))
        return 0
    held, why, answer = hold(now, a.calendar, conf, a.start, a.end)
    if a.json:
        print(json.dumps(answer, sort_keys=True))
        return 0
    if a.held:
        return 0 if held else 1
    if not held:
        return 0
    what, start, end = a.what, answer["start"], answer["end"]

    print(f"REFUSED: no {what} {start}-{end} IST on trading days ({why}). It shares the WSL VM with the live stack. "
          f"Run a targeted test file instead; a change goes live through the change-impact gate and scripts/mm.ps1 deploy <sha> (mm gate, then mm deploy).",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
