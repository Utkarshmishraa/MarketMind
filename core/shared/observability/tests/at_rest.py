"""T-4049 / T-4115 (19 Nov 2026): a wall-clock bound in a test is judged with the machine AT REST.

Three timing-marked tests (the Desk endpoint budget, the Tracker read beside the sweep, the collector reads beside a
bar close) failed the release gate of 19 Nov 05:41 and passed ten minutes later, unchanged: the 04:30 nightly snapshot
(a restore of every volume, over two hours) was loading the same WSL VM. The timing phase keeps such a file alone in
its process, but nothing keeps the rest of the machine quiet.

The one rule for that is scripts/lane_budget.py (the dev gate's and the code index guard's): a fixed calibration
workload is timed right before and right after the measured work; its fastest time ever recorded on this machine is
the at-rest speed, so slowdown = calibration now / at rest (at least 1, at most lane_budget.MAX_SLOWDOWN). The measured
seconds are divided by it. Code that got slower still fails: the calibration is the same fixed code on every run, so a
change to the measured code never changes the slowdown; on a quiet machine the slowdown is 1 and the bound is the old
one exactly; a machine busier than the cap fails as before. No record yet, or no scripts/ folder beside core (a copy
of core alone): slowdown 1, the strict old rule.

    with at_rest() as rest:
        started = time.perf_counter()
        ...the work...
        took = time.perf_counter() - started
    assert rest(took) < 0.25

The bound itself is never changed here; the calibration costs about 0.3 s before and after.
"""
from __future__ import annotations

import contextlib
import importlib.util
from pathlib import Path

LANE_BUDGET = Path(__file__).resolve().parents[4] / "scripts" / "lane_budget.py"
KEY = "test-procs-1"


def _lane_budget(path: Path = LANE_BUDGET):
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location("lane_budget_at_rest", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Rest:
    """The verdict helper of one measured block: ``rest(seconds)`` -> those seconds with the machine at rest."""

    def __init__(self) -> None:
        self.slowdown = 1.0

    def __call__(self, seconds: float) -> float:
        return seconds / self.slowdown


@contextlib.contextmanager
def at_rest(*, lane_budget=None, cache: Path | None = None, key: str = KEY):
    lb = lane_budget if lane_budget is not None else _lane_budget()
    rest = Rest()
    before = lb.calibrate(1) if lb is not None else None
    try:
        yield rest
    finally:
        if lb is not None:
            after = lb.calibrate(1)
            factor, _ = lb.slowdown((before + after) / 2, key, cache)
            rest.slowdown = min(max(factor, 1.0), lb.MAX_SLOWDOWN)
