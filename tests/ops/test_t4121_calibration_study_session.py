"""T-4121: the T-1023 calibration study reads its session bounds from the session owner (shared.session), not a copied
9 * 60 + 15 / 15 * 60 + 25 / (9, 30); the frozen pre-registered values are unchanged. Fixed dates, no wall clock."""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IST = timezone(timedelta(hours=5, minutes=30))


def _study():
    spec = importlib.util.spec_from_file_location("t1023_study", ROOT / "scripts" / "t1023_calibration_study.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_session_minutes_are_the_regular_session_of_the_date():
    study = _study()
    assert study.session_minutes("2024-03-12") == (555, 930)
    assert study.session_minutes("2026-11-19") == (555, 930)
    assert study.session_minutes("2026-12-08") == (555, 930)


def test_study_a_samples_start_fifteen_minutes_after_the_open():
    study = _study()
    day = datetime(2026, 11, 19, 9, 20, tzinfo=IST)
    series = [(day + timedelta(minutes=i), 100.0 + i, 1.0) for i in range(0, 40)]
    times = [t.strftime("%H:%M") for t, _pcr, _move in study.a_samples(series, 5)]
    assert times[0] == "09:30"                     # as the old (t.hour, t.minute) < (9, 30) rule
    assert all(t.endswith(("0", "5")) for t in times)
