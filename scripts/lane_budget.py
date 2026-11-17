#!/usr/bin/env python3
"""T-4049 (17 Nov 2026: `git push` was blocked three times by "DEV GATE FAILED: architecture lane budget", and the code
index timing guard failed several times, while a backtest rebuild loaded the machine; each passed when run alone): the
one rule for a time budget that must catch code that got slower, not a busy machine.

A fixed calibration workload (``procs`` fresh Python processes, each the same fixed loop; ~0.3 s at rest) is timed in
the same moment as the measured work. Its fastest time ever recorded on this machine (a per-machine cache) is the "at
rest" speed, so ``slowdown`` = calibration now / at rest (at least 1). The work is judged on its wall time at rest:
``wall / slowdown`` against the budget.

Why a real slowdown is still caught: the calibration is the same fixed code on every run, so a change to the measured
code (more work, a sleep, a wait) never changes the slowdown; only the machine's state does. On a quiet machine the
slowdown is ~1 and the rule is the old wall-time rule exactly. ``slowdown`` is capped at MAX_SLOWDOWN, so work more than
MAX_SLOWDOWN x the budget fails however busy the machine is. With no record yet (a new machine) the first calibration
is the record: slowdown 1, the strict old rule.

  python3 scripts/lane_budget.py calibrate --procs 6            -> seconds of one calibration
  python3 scripts/lane_budget.py judge --name "architecture lane" --wall 75 --budget 60 --procs 6 \\
          --calibration 0.61 [--calibration 0.58]                 -> one [PASS] / [FAIL] line; exit 0 / 1
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_SLOWDOWN = 4.0
CAL_LOOPS = 4_000_000   # ~0.3 s of one core at rest on the owner's PC (17 Nov 2026)
_CAL_CODE = f"x = 0\nfor i in range({CAL_LOOPS}):\n    x += i * i\n"


def default_cache() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(os.environ.get("MM_LANE_CALIBRATION", os.path.join(base, "marketmind-gate", "lane-calibration.json")))


def calibrate(procs: int, code: str = _CAL_CODE) -> float:
    """Wall seconds for ``procs`` fresh interpreters each running the same fixed loop (start-up included, like a lane)."""
    started = time.perf_counter()
    runs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(max(1, procs))]
    for run in runs:
        run.wait()
    return time.perf_counter() - started


def slowdown(measured: float, key: str, cache: Path | None = None) -> tuple[float, float]:
    """(slowdown, at-rest seconds) for one calibration ``measured`` now; the fastest one is kept as the at-rest record."""
    cache = cache or default_cache()
    try:
        record = json.loads(cache.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    rest = min(float(record.get(key, measured)), measured)
    if rest != record.get(key):
        record[key] = rest
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=cache.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(record, fh)
            os.replace(tmp, cache)
        except OSError:
            pass   # no record kept: the next run is judged as strictly as this one
    return (max(1.0, measured / rest) if rest > 0 else 1.0), rest


def judge(name: str, wall: float, budget: float, factor: float) -> tuple[bool, str]:
    """The verdict on ``wall`` seconds of work with the machine ``factor`` x slower than at rest."""
    capped = min(max(factor, 1.0), MAX_SLOWDOWN)
    at_rest = wall / capped
    ok = at_rest <= budget
    if capped <= 1.05:
        why = f"{wall:.0f} s of {budget:.0f} s (the machine at rest)"
    else:
        why = (f"{wall:.0f} s wall while the machine was {capped:.1f}x slower than at rest"
               f"{' (capped)' if factor > MAX_SLOWDOWN else ''}: {at_rest:.0f} s at rest of {budget:.0f} s")
    if ok:
        return True, f"[PASS] {name} budget — {why}"
    return False, f"[FAIL] {name} took longer than its budget: {why}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("calibrate")
    c.add_argument("--procs", type=int, default=1)
    j = sub.add_parser("judge")
    j.add_argument("--name", required=True)
    j.add_argument("--wall", type=float, required=True)
    j.add_argument("--budget", type=float, required=True)
    j.add_argument("--procs", type=int, default=1)
    j.add_argument("--calibration", type=float, action="append", default=[])
    j.add_argument("--cache")
    a = ap.parse_args(argv)
    if a.cmd == "calibrate":
        print(f"{calibrate(a.procs):.3f}")
        return 0
    cals = [x for x in a.calibration if x > 0]
    factor = 1.0
    if cals:
        factor, _ = slowdown(sum(cals) / len(cals), f"procs-{a.procs}", Path(a.cache) if a.cache else None)
    ok, line = judge(a.name, a.wall, a.budget, factor)
    print(line)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
