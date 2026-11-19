#!/usr/bin/env python3
"""T-3888 (17 Nov 2026 ~12:50 IST: an agent's test loop lost its path variable on the way through wsl.exe and pytest
started the whole core suite in market hours, about 3 minutes on the VM the live stack runs in; 11:08 the same day: two
guard runs and a 7-minute ideas run side by side, load average 21 on 12 CPUs, "Ideas refresh took 4.0-4.3 s").

`scripts\\mm.ps1` refuses its heavy commands in the session hold; a bare `pytest` had no such rule. This is it, asked
once per test process before anything is collected (tests/ops/conftest.py and the core suites' test set-up import it):
inside the session hold (the one rule, scripts/market_hours_guard.py: deploy/ops.conf FREEZE_START-FREEZE_END on a
session day) a pytest run is refused when it would run a whole suite:

* no test path on the command line (everything under the current folder), or a folder path, holding more than
  MAX_FILES test files in all;
* unless the run holds a heavy-run slot (scripts/heavy-run.sh exports MM_HEAVY_SLOT_HELD=1: `mm guards`, `mm impact`,
  the change-impact gate and the other runners that wait their turn and run at low priority).

Named test files (the targeted tests of a change) always run. Outside the hold nothing is refused. No override.
An unreadable hold rule refuses nothing here (the runners above have their own guard; this one must never stop a
targeted test because a file is missing in a partial copy).

    python3 scripts/session_run_guard.py [pytest arguments...]   # prints the refusal and exits 4, else exits 0
"""
from __future__ import annotations

import importlib.util
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# UNCALIBRATED (19 Nov 2026, first value): the targeted tests of one change are a handful of files; the smallest whole
# service suite a slip has started (core/trades/tests) holds over a hundred
MAX_FILES = 40
# pytest options whose value is the next argument (so that value is never read as a test path)
VALUE_OPTIONS = frozenset({"-c", "-k", "-m", "-p", "-o", "-n", "-W", "-r", "--rootdir", "--junitxml", "--basetemp",
                           "--confcutdir", "--durations", "--maxfail", "--tb", "--ignore", "--ignore-glob",
                           "--deselect", "--cov", "--timeout", "--capture", "--override-ini", "--import-mode"})


def test_paths(args: list[str], cwd: Path) -> list[Path]:
    """The test files and folders named on a pytest command line (a node id counts as its file)."""
    found, skip = [], False
    for arg in args:
        if skip:
            skip = False
            continue
        if arg.startswith("-"):
            skip = arg in VALUE_OPTIONS
            continue
        path = (cwd / arg.split("::", 1)[0])
        if path.exists():
            found.append(path)
    return found


def count_test_files(paths: list[Path], limit: int) -> int:
    """How many test files (test_*.py, *_test.py) the paths hold, counted up to ``limit`` + 1."""
    seen = 0
    for path in paths:
        if path.is_file():
            seen += 1
        else:
            for _root, dirs, files in os.walk(path):
                dirs[:] = [d for d in dirs if d not in ("node_modules", ".git", "__pycache__", ".next", ".venv", ".venv-win")]
                seen += sum(1 for f in files if f.endswith(".py") and (f.startswith("test_") or f.endswith("_test.py")))
                if seen > limit:
                    return seen
        if seen > limit:
            return seen
    return seen


def session_hold(now: datetime | None = None) -> dict | None:
    """The one hold rule's answer now ({"held", "start", "end", "day", ...}); None when it cannot be read."""
    try:
        spec = importlib.util.spec_from_file_location("marketmind_hours_guard", REPO / "scripts" / "market_hours_guard.py")
        guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(guard)
        held, _why, answer = guard.hold(now or guard._now())
        return {**answer, "held": bool(held)}
    except Exception:   # noqa: BLE001 - see the module text: an unreadable rule refuses nothing here
        return None


def refusal(args: list[str], cwd: Path, env, hold: dict | None, max_files: int = MAX_FILES) -> str:
    """'' when this pytest run may start, else the one plain line that refuses it. Pure but for the file count."""
    if not hold or not hold.get("held"):
        return ""
    if env.get("MM_HEAVY_SLOT_HELD") == "1" or env.get("PYTEST_XDIST_WORKER"):
        return ""   # a runner that waited for its slot; a worker of a run that was already asked
    named = test_paths(args, cwd)
    count = count_test_files(named or [cwd], max_files)
    if count <= max_files:
        return ""
    what = ("no test path was given, so every test under this folder would run" if not named
            else "the folders named hold a whole suite")
    return (f"refused: {what} (more than {max_files} test files) inside the session hold "
            f"({hold.get('start')}-{hold.get('end')} IST on {hold.get('day')}): the live stack runs on this machine. "
            "Name the test files of your change, or use scripts\\mm.ps1 guards / impact (they wait for a heavy-run "
            "slot and run at low priority). No override.")


def check(argv: list[str] | None = None, cwd: Path | None = None, env=None) -> None:
    """Called once when a test process starts: prints the refusal and ends the process (exit 4, pytest's usage error)."""
    env = os.environ if env is None else env
    if env.get("MM_HEAVY_SLOT_HELD") == "1" or env.get("PYTEST_XDIST_WORKER"):
        return   # never even asks the clock
    args = list(sys.argv[1:] if argv is None else argv)
    why = refusal(args, cwd or Path.cwd(), env, session_hold())
    if why:
        sys.stderr.write(why + "\n")
        raise SystemExit(4)


if __name__ == "__main__":
    check(sys.argv[1:])
    sys.exit(0)
