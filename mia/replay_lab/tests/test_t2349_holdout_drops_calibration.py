"""T-2349 (owner 30 Oct 2026, option A; docs/reviews/2026-10-30-strategy-research.md S2 / P4): the certification
holdout drops the calibration sessions from BOTH sets and is the latest 25 % of the other sessions. Fails on the old
rule (holdout strictly after the last calibration session), which left 12-15 sessions, never the 40 certification
needs. SIMULATED session lists, no data store."""
from __future__ import annotations

import math
from datetime import date, timedelta

from replay_lab.splits import embargoed_split, load_validation

CALIBRATION = ["2026-09-29", "2026-09-30", "2026-10-01"]


def _weekdays(start: date, end: date) -> list[str]:
    out, day = [], start
    while day <= end:
        if day.weekday() < 5:
            out.append(day.isoformat())
        day += timedelta(days=1)
    return out


def test_holdout_is_the_latest_quarter_without_the_calibration_sessions():
    sessions = _weekdays(date(2026, 2, 2), date(2026, 10, 28))     # calibration days sit inside the latest 25 %
    assert set(CALIBRATION) <= set(sessions)
    out = embargoed_split(sessions, 0.25, calibration=CALIBRATION, embargo=2)
    rest = [s for s in sessions if s not in CALIBRATION]
    k = math.ceil(len(rest) * 0.25)
    assert out["holdout"] == rest[-k:]
    assert out["embargo"] == rest[-k - 2:-k]
    assert out["development"] == rest[:-k - 2]
    for part in ("development", "embargo", "holdout"):
        assert not set(CALIBRATION) & set(out[part])
    assert out["holdout"][0] < CALIBRATION[0]                      # the holdout no longer has to follow 1 Oct


def test_the_40_session_holdout_minimum_can_be_met():
    minimum = int(load_validation()["minimum_sample"]["sessions"])   # 40
    sessions = _weekdays(date(2026, 2, 2), date(2026, 10, 28))
    out = embargoed_split(sessions, 0.25, calibration=CALIBRATION, embargo=2)
    assert len(out["holdout"]) >= minimum
    after_calibration = [s for s in sessions if s > CALIBRATION[-1]]
    assert len(after_calibration) < minimum     # what the old rule could ever give
