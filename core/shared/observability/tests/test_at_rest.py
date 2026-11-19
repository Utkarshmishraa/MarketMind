"""T-4049 / T-4115 (19 Nov 2026): a test's wall-clock bound judged with the machine at rest (at_rest.py). A fake
calibration with fixed seconds: no process is started, no clock is read. Old code had no such rule: three timing tests
failed the 05:41 release gate beside the nightly snapshot and passed alone ten minutes later."""
from __future__ import annotations

from pathlib import Path

from shared.observability.tests import at_rest as ar


class FakeLane:
    """scripts/lane_budget.py with fixed calibration times: ``now`` seconds per calibration, ``record`` at rest."""
    MAX_SLOWDOWN = 4.0

    def __init__(self, now: float, record: float):
        self.now, self.record, self.calls, self.keys = now, record, 0, []

    def calibrate(self, procs: int) -> float:
        self.calls += 1
        return self.now

    def slowdown(self, measured: float, key: str, cache=None):
        self.keys.append(key)
        rest = min(self.record, measured)
        return max(1.0, measured / rest), rest


def judged(seconds: float, lane) -> float:
    with ar.at_rest(lane_budget=lane) as rest:
        pass
    return rest(seconds)


def test_a_busy_machine_does_not_fail_a_bound_and_a_quiet_one_keeps_it_exact():
    busy = FakeLane(now=0.6, record=0.3)                  # the calibration takes twice its at-rest time
    assert judged(0.40, busy) == 0.20 and busy.calls == 2, "one calibration before the work, one after"
    assert busy.keys == [ar.KEY]
    quiet = FakeLane(now=0.3, record=0.3)
    assert judged(0.40, quiet) == 0.40                    # at rest: the old wall-clock rule, to the digit


def test_code_that_got_slower_still_fails_and_a_machine_past_the_cap_too():
    quiet = FakeLane(now=0.3, record=0.3)
    assert not judged(0.75, quiet) < 0.25                 # three times the work on a quiet machine
    swamped = FakeLane(now=3.0, record=0.3)               # 10x slower: counted as 4x at most
    assert judged(2.0, swamped) == 0.5 and not judged(2.0, swamped) < 0.25


def test_a_first_run_or_a_copy_without_the_scripts_folder_is_the_strict_old_rule(tmp_path):
    first = FakeLane(now=0.9, record=9.9)                 # no faster record yet: this calibration is the record
    assert judged(0.40, first) == 0.40
    assert ar._lane_budget(tmp_path / "scripts" / "lane_budget.py") is None
    assert ar.LANE_BUDGET == Path(__file__).resolve().parents[4] / "scripts" / "lane_budget.py"
    real = ar._lane_budget()
    assert real is None or (hasattr(real, "calibrate") and real.MAX_SLOWDOWN == 4.0)
