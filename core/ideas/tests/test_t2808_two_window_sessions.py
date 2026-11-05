"""T-2808: the one session owner (shared.session) holds a session that trades in TWO windows: the NSE DR-site Saturdays
2 Mar 2024 (NSE/MSD/60677, 14 Feb 2024) and 18 May 2024 (NSE/MSD/61893, 7 May 2024) traded 09:15-10:00 from the
primary site and 11:30-12:30 from the DR site (CM closing session 12:40-12:50, trade modification CM 13:00, F&O 12:40).
And Mon 22 Jan 2024 is a holiday cited by NSE/CMTR/60338 (19 Jan 2024), no longer an unvalidated note.

Expected values are written out from the circulars (PDFs at nsearchives.nseindia.com/content/circulars/, read
5 Nov 2026), never derived from shared/session.py. Fixed dates, no clock, no Kite. Old code: both Saturdays were
WEEKEND (no session), a segment could not hold a break, and 22 Jan 2024 carried an "F&O circular number not found"
note. A normal day answers exactly as before."""
from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

import pytest

import shared.session as ms

CONFIG = Path(__file__).resolve().parents[2] / "config"
DR_DAYS = {date(2024, 3, 2): "NSE/MSD/60677", date(2024, 5, 18): "NSE/MSD/61893"}
WINDOWS = [(time(9, 15), time(10, 0)), (time(11, 30), time(12, 30))]


@pytest.fixture(scope="module")
def sched() -> ms.Schedule:
    return ms.load(CONFIG / "session_schedule.yaml", CONFIG / "market_calendar.json")


def at(day: date, hh: int, mm: int) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=ms.IST)


@pytest.mark.parametrize("day", sorted(DR_DAYS))
def test_a_dr_saturday_is_a_session_with_two_windows(sched, day):
    assert sched.day_state(day) == ms.OPEN and sched.is_trading_day(day) is True        # old: WEEKEND
    era = sched.special_session(day)
    assert era is not None and era.circulars == (DR_DAYS[day],)
    for seg in ms.SEGMENTS:
        assert sched.continuous_windows(day, seg) == WINDOWS, seg
        assert sched.session_minutes(day, seg) == 45 + 60, seg                            # the break left out
        assert sched.open_time(day, seg) == time(9, 15) and sched.close_time(day, seg) == time(12, 30), seg
    assert sched.session_span(day) == (time(9, 0), time(13, 0))                           # pre-open .. CM trade mod.
    assert sched.window(day, "CM_CAS", "postclose") == (time(12, 40), time(12, 50))      # closing session
    assert sched.last_bar_open(day, "FO") == time(12, 29)
    assert ms.expiry_day(day) != day                                                      # never an expiry day


@pytest.mark.parametrize("day", sorted(DR_DAYS))
@pytest.mark.parametrize("hh,mm,trading", [
    (9, 14, False), (9, 15, True), (9, 59, True),           # window 1 [09:15, 10:00)
    (10, 0, False), (10, 45, False), (11, 29, False),       # between the windows
    (11, 30, True), (12, 29, True),                         # window 2 [11:30, 12:30)
    (12, 30, False), (13, 15, False)])                      # after the close
def test_bars_inside_between_and_after_the_windows(sched, day, hh, mm, trading):
    for seg in ("FO", "CM_CAS", "INDEX"):
        assert sched.in_continuous(at(day, hh, mm), seg) is trading, (seg, hh, mm)


def test_a_bar_series_of_both_windows_matches_the_schedule(sched):
    day = date(2024, 3, 2)
    ok = sched.check_observed([{"symbol": "NIFTY 50", "segment": "INDEX", "date": day, "last_bar_open": "12:29",
                                "bars": 105}])
    assert ok == []
    extra = sched.check_observed([{"symbol": "NIFTY 50", "segment": "INDEX", "date": day, "last_bar_open": "12:29",
                                   "bars": 106}])
    assert [r["reason"] for r in extra] == ["more 1m bars than the scheduled continuous session"]


def test_a_normal_day_answers_as_before(sched):
    day = date(2024, 3, 1)                                   # Friday before the first DR Saturday
    assert sched.continuous_windows(day, "FO") == [sched.window(day, "FO")] == [(time(9, 15), time(15, 30))]
    assert sched.session_minutes(day, "FO") == 375
    assert sched.in_continuous(at(day, 10, 45), "FO") is True
    assert "breaks" not in ms.era_json(sched.era_of(day))["segments"]["FO"]
    assert "breaks" not in sched.health(at(day, 10, 45))["segments"]["FO"]


def test_the_breaks_are_served_in_the_era_shape_and_health(sched):
    day = date(2024, 5, 18)
    assert ms.era_json(sched.era_of(day))["segments"]["FO"]["breaks"] == [["10:00", "11:30"]]
    assert sched.health(at(day, 10, 30))["segments"]["INDEX"]["breaks"] == [["10:00", "11:30"]]


@pytest.mark.parametrize("breaks", ['["09:00", "10:00"]', '["12:00", "12:30"]'])
def test_a_break_outside_the_continuous_window_is_refused(tmp_path, breaks):
    text = (CONFIG / "session_schedule.yaml").read_text(encoding="utf-8")
    row = text.index('  - id: "NSE-DR-SATURDAY-2024-03-02"')
    cut = text.index('          - ["10:00", "11:30"]', row)
    bad = text[:cut] + f"          - {breaks}" + text[cut + len('          - ["10:00", "11:30"]'):]
    (tmp_path / "session_schedule.yaml").write_text(bad, encoding="utf-8")
    s = ms.load(tmp_path / "session_schedule.yaml", CONFIG / "market_calendar.json")
    day = date(2024, 3, 2)
    assert "break" in s.special_problems[day.isoformat()] and s.is_trading_day(day) is False   # fail closed


def test_22_jan_2024_is_a_cited_holiday(sched):
    day = date(2024, 1, 22)
    assert sched.day_state(day) == ms.HOLIDAY
    cal = json.loads((CONFIG / "market_calendar.json").read_text(encoding="utf-8"))
    year = next(y for y in cal["years"] if y["year"] == 2024)
    assert "2024-01-22" in year["holidays"]
    assert all(u["date"] != "2024-01-22" for u in year.get("unvalidated", []))             # old: unvalidated note
    assert any("NSE/CMTR/60338" in e["title"] and e["url"].startswith("https://nsearchives.nseindia.com/")
               and e["retrieved"] for e in year["evidence"])
