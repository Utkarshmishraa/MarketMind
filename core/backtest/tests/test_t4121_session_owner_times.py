"""T-4121: the replay, study and archive tools read their session times from the session owner (shared.session,
config/session_schedule.yaml), never a copied 09:15 / 15:15 / 15:30 / 15:45. Fixed dates, no wall clock: each value is
what the old literal gave today, and the era's own time from 7 Dec 2026 (SEBI CAS review) where the era changes it."""
from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd
import pytest

from backtest import replay_ideas
from backtest.sandbox import run_day
from backtest.tools import friction_table, kite_archive, pullback_model_bench, stage3_compare, target_exit_study
from shared.session import IST

TODAY = date(2026, 11, 19)        # era NSE-CAS-2026-09
CAS2 = date(2026, 12, 8)          # era NSE-CAS-2026-12 (CAS 2.0)
PRE_CAS = date(2024, 3, 12)       # era NSE-PRE-CAS


def test_the_replay_open_cut_off_is_the_sessions_open():
    for day in (PRE_CAS, TODAY, CAS2):
        assert replay_ideas._open_cutoff(day) == datetime(day.year, day.month, day.day, 9, 15, tzinfo=IST)


def test_run_day_window_defaults_resolve_per_era():
    assert run_day.ist_at(run_day.DEFAULT_START, TODAY) == datetime(2026, 11, 19, 9, 15, tzinfo=IST)
    assert run_day.ist_at(run_day.DEFAULT_END, TODAY) == datetime(2026, 11, 19, 15, 45, tzinfo=IST)   # as the old "15:45"
    assert run_day.ist_at(run_day.DEFAULT_END, CAS2) == datetime(2026, 12, 8, 15, 50, tzinfo=IST)     # F&O to 15:45
    assert run_day.ist_at("10:15", TODAY) == datetime(2026, 11, 19, 10, 15, tzinfo=IST)               # a typed time stays
    with pytest.raises(SystemExit):
        run_day.ist_at("FO.close", date(1990, 1, 2))                                                   # no era: refused


def test_run_day_and_stage3_defaults_are_session_anchors():
    assert (run_day.DEFAULT_START, run_day.DEFAULT_END) == ("CM_CAS.open", "FO.close+5m")
    source = open(stage3_compare.__file__, encoding="utf-8").read()
    assert "default=run_day.DEFAULT_START" in source and "default=run_day.DEFAULT_END" in source


def test_friction_bands_are_the_old_bands_on_the_sessions_open():
    old = [(555, 560), (560, 570), (570, 600), (600, 690), (690, 810), (810, 900), (900, 930)]
    for day in (TODAY, CAS2):
        bands = friction_table.time_bands(day)
        assert [(a, b) for a, b, _ in bands] == old
    assert friction_table.time_bands(TODAY)[0][2] == "09:15-09:20" and friction_table.time_bands(TODAY)[-1][2] == "15:00-15:30"


def test_kite_archive_keeps_each_dates_regular_session():
    rows = [("2026-11-19T09:14:00+0530", 1), ("2026-11-19T09:15:00+0530", 2), ("2026-11-19T15:30:00+0530", 3),
            ("2026-11-19T15:31:00+0530", 4), ("2026-12-08T09:15:00+0530", 5), ("2026-12-08T15:30:00+0530", 6),
            ("2026-12-08T15:35:00+0530", 7), ("1990-01-02T10:00:00+0530", 8)]
    frame = pd.DataFrame([{"symbol": "A", "ts": ts, "open": v, "high": v, "low": v, "close": v, "volume": 1, "oi": None}
                          for ts, v in rows])
    out = kite_archive.sanitize(frame)
    assert sorted(out["open"]) == [2, 3, 5, 6]     # 09:15-15:30 both ends kept; outside dropped; no era: dropped


def test_pullback_bench_reads_the_studied_eras_session():
    assert (pullback_model_bench.OPEN_MIN, pullback_model_bench.CLOSE_MIN) == (555, 930)
    assert (pullback_model_bench.FIRST_TOUCH_MIN, pullback_model_bench.LAST_TOUCH_MIN) == (585, 900)


def test_target_exit_study_last_exit_is_the_index_close_of_the_day():
    assert target_exit_study.session_exit(TODAY) == time(15, 15)       # as the old time(15, 15)
    assert target_exit_study.session_exit(CAS2) == time(15, 30)        # CAS 2.0: the index trades to 15:30
    assert target_exit_study.session_exit(PRE_CAS) == time(15, 30)
    assert not hasattr(target_exit_study, "SESSION_EXIT")
    assert target_exit_study.TIME_BUCKETS[0][1] == "00:00"
