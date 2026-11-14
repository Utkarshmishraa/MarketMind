"""T-3543: the BSE equity derivatives (BFO) session in the one schedule (config/session_schedule.yaml bse_derivatives, read
only through shared.session), (the collector side: collector/tests/test_t3543_bse_judged.py).

Expected values are written out from the BSE notices (read 14 Nov 2026), never derived from the reader:
  20260612-9 / 20260801-2: from 3 Aug 2026 pre-open 09:00-09:08, continuous 09:15-15:40, trade modification 16:15;
  20260803-36 / 20260825-28: from 7 Sep 2026 pre-open 09:00-09:05 / 09:05-09:10 (random close 09:08-09:10), matching
  09:10-09:12, buffer 09:12-09:15;
  BSE Trading Holidays 2026 (Equity Derivative Segment): e.g. Tue 10 Nov 2026 (Diwali Balipratipada).
Old code: shared.session had no BSE segment (every answer below was unavailable) and the collector never judged a BSE
contract quiet.
"""
from __future__ import annotations

from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import shared.session as ms

IST = ZoneInfo("Asia/Kolkata")
REAL = Path(__file__).resolve().parents[2] / "config" / "session_schedule.yaml"
AUG, SEP, LATE = date(2026, 8, 4), date(2026, 11, 16), date(2026, 12, 8)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


def test_bse_windows_come_from_the_bse_notices():
    s = ms.load()
    assert s.bse_problems == ()
    assert s.bse_fo_era(AUG).id == "BSE-FO-CAS-2026-08" and s.bse_fo_era(SEP).id == "BSE-FO-CAS-2026-09"
    assert s.bse_fo_window(AUG) == (time(9, 15), time(15, 40)) == s.bse_fo_window(SEP)
    assert s.bse_fo_window(AUG, "preopen") == (time(9, 0), time(9, 8))
    assert s.bse_fo_window(SEP, "preopen") == (time(9, 0), time(9, 10))
    assert s.bse_fo_era(SEP).segment["preopen_phases"]["random_close"] == (time(9, 8), time(9, 10))
    assert s.bse_fo_era(SEP).segment["trade_modification_end"] == time(16, 15)
    # BSE's own notices; from 7 Dec 2026 (T-3555) also the SEBI circular itself, addressed to every stock exchange
    assert all(src.startswith(("https://www.bseindia.com/", "https://www.sebi.gov.in/"))
               for e in s.bse_eras for src in e.sources)


def test_bse_day_states_follow_the_bse_holiday_list():
    s = ms.load()
    assert s.bse_fo_day_state(date(2026, 11, 10)) == ms.HOLIDAY       # Diwali Balipratipada
    assert s.bse_fo_day_state(date(2026, 11, 14)) == ms.WEEKEND
    assert s.bse_fo_day_state(date(2026, 11, 8)) == ms.UNKNOWN        # NSE Muhurat Sunday: no BSE special session modelled
    assert s.bse_fo_day_state(date(2027, 1, 4)) == ms.UNKNOWN         # no verified BSE 2027 list
    assert s.bse_fo_window(date(2026, 11, 10)) is None


@pytest.mark.parametrize("now, expected", [
    (at(SEP, 10, 0), True),
    (at(SEP, 15, 39), True),
    (at(SEP, 15, 40), False),                    # continuous ends 15:40 (end-exclusive)
    (at(SEP, 9, 5), False),                      # pre-open: not continuous trading
    (at(date(2026, 11, 10), 11, 0), False),      # BSE holiday
    (at(date(2026, 11, 14), 11, 0), False),      # Saturday
    (at(date(2026, 7, 31), 11, 0), None),        # before the first BSE era (no BSE source read)
    (at(LATE, 11, 0), True),                     # T-3555: from 7 Dec 2026 era BSE-FO-CAS-2026-12 (SEBI para 4.2.4)
    (at(date(2027, 1, 4), 11, 0), None),         # no verified BSE 2027 holiday list
    (at(date(2026, 11, 8), 14, 30), None),       # NSE Muhurat day: BSE not modelled
])
def test_bse_fo_in_session(now, expected):
    assert ms.bse_fo_in_session(now) is expected


def test_the_nse_schedule_is_unchanged_by_the_bse_block():
    s = ms.load()
    assert set(s.era_of(SEP).segments) == set(ms.SEGMENTS)
    assert s.window(SEP, "FO") == (time(9, 15), time(15, 40))
    assert s.trading_window(SEP) == (time(9, 15), time(15, 40))


def _text_with(replace_from: str, replace_to: str) -> str:
    text = REAL.read_text(encoding="utf-8")
    assert replace_from in text
    return text.replace(replace_from, replace_to, 1)


def test_a_bse_era_without_a_verified_holiday_year_is_not_served_and_nse_still_is(tmp_path):
    text = _text_with('      valid_to: "2026-12-06"\n      verified_on: "2026-11-14"\n      circulars: ["BSE 20260801-2"',
                      '      valid_to: "2027-01-08"\n      verified_on: "2026-11-14"\n      circulars: ["BSE 20260801-2"')
    s = ms.parse_schedule(text, REAL.parent / "market_calendar.json", str(tmp_path / "s.yaml"))
    assert s.bse_eras == () and "no verified BSE holiday list for [2027]" in s.bse_problems[0]
    assert ms.bse_fo_in_session(at(SEP, 10, 0), s) is None
    assert s.window(SEP, "FO") == (time(9, 15), time(15, 40)) and s.errors == ()


def test_a_bse_era_without_evidence_is_not_served(tmp_path):
    text = _text_with('url: "https://www.bseindia.com/downloads/UploadDocs/Notices/20260612-9/',
                      'url: "http://www.bseindia.com/downloads/UploadDocs/Notices/20260612-9/')
    s = ms.parse_schedule(text, REAL.parent / "market_calendar.json", str(tmp_path / "s.yaml"))
    assert s.bse_eras == () and "https url" in s.bse_problems[0]
    assert s.eras and s.window(SEP, "FO") == (time(9, 15), time(15, 40))

