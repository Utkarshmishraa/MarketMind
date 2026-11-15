"""T-3434: a session the own 1-minute store recorded as asked but holds short (21 Oct 2026: 16 bars from 15:14) is found
and taken out of "asked", so the next fetch asks it again; 21 Oct 2026 is a regular session, not a special one (SIMULATED
store; the schedule is the committed one)."""
import json
from datetime import date

from backtest.core.data import write_partitioned
from backtest.tools import reask_session as rs
from backtest.tools.fetch_minute_history import NON_FNO, expected_minutes

DAY = date(2026, 10, 21)


def store(root, name, minutes):
    rows = [[f"2026-10-21T{9 + (15 + m) // 60:02d}:{(15 + m) % 60:02d}:00+0530", 1, 1, 1, 1, 0] for m in minutes]
    write_partitioned(root / name, rows, {"asked": [["2026-10-01", "2026-11-13"]]})


def test_21_oct_2026_is_a_full_regular_session():
    assert expected_minutes(DAY.isoformat(), NON_FNO) == 375          # 09:15-15:30: a 16-bar day is a gap, not Muhurat


def test_unask_splits_the_range_around_the_session():
    assert rs.unask([["2026-10-01", "2026-11-13"]], DAY) == [["2026-10-01", "2026-10-20"], ["2026-10-22", "2026-11-13"]]
    assert rs.unask([["2026-10-21", "2026-10-21"], ["2026-09-01", "2026-09-30"]], DAY) == [["2026-09-01", "2026-09-30"]]


def test_short_store_found_and_only_its_asked_session_removed(tmp_path):
    minute = tmp_path / "backtest" / "minute"
    store(minute, "RELIANCE", range(359, 375))                       # 16 bars from 15:14
    store(minute, "TCS", range(375))
    assert [(r["store"], r["held"]) for r in rs.short_stores(minute, DAY, 375)] == [("RELIANCE", 16)]
    assert rs.main(["--session", "2026-10-21", "--data", str(tmp_path)]) == 0          # dry run writes nothing
    assert json.loads((minute / "RELIANCE" / "meta.json").read_text())["asked"] == [["2026-10-01", "2026-11-13"]]
    assert rs.main(["--session", "2026-10-21", "--apply", "--data", str(tmp_path)]) == 0
    assert json.loads((minute / "RELIANCE" / "meta.json").read_text())["asked"] == [["2026-10-01", "2026-10-20"],
                                                                                     ["2026-10-22", "2026-11-13"]]
    assert json.loads((minute / "TCS" / "meta.json").read_text())["asked"] == [["2026-10-01", "2026-11-13"]]
    assert rs.short_stores(minute, DAY, 375) == []                     # no longer asked: the fetch asks it again
