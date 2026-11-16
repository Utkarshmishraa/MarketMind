"""T-2800: the past special sessions 2017-2025 are trading sessions of the one calendar (shared.session), each with
the times of its NSE circular, so the replay judges their bars by the session they traded in.

Expected values are written out from the circulars (PDFs at nsearchives.nseindia.com/content/circulars/, read
5 Nov 2026), never derived from shared/session.py. Old code: every one of these days was a WEEKEND or a HOLIDAY, and a
Muhurat bar (18:15) was "outside the session" of the regular era.
"""
from __future__ import annotations

from datetime import date, time
from pathlib import Path

import shared.session as ms
from backtest.core.data import full_session_bars

CORE = Path(__file__).resolve().parents[2]
REAL = CORE / "config" / "session_schedule.yaml"
CALENDAR = CORE / "config" / "market_calendar.json"

# date: (CM normal market, F&O normal market, circulars)
CITED = {
    date(2017, 10, 19): ((18, 30, 19, 30), ("NSE/CMTR/35993", "NSE/FAOP/35994")),
    date(2018, 11, 7): ((17, 30, 18, 30), ("NSE/CMTR/39216", "NSE/FAOP/39218")),
    date(2019, 10, 27): ((18, 15, 19, 15), ("NSE/CMTR/42483", "NSE/FAOP/42404")),
    date(2020, 2, 1): ((9, 15, 15, 30), ("NSE/CMTR/43290", "NSE/FAOP/43291")),
    date(2020, 11, 14): ((18, 15, 19, 15), ("NSE/CMTR/46230", "NSE/FAOP/46231")),
    date(2021, 11, 4): ((18, 15, 19, 15), ("NSE/CMTR/50050", "NSE/FAOP/50049")),
    date(2022, 10, 24): ((18, 15, 19, 15), ("NSE/CMTR/54023", "NSE/FAOP/54024")),
    date(2023, 11, 12): ((18, 15, 19, 15), ("NSE/CMTR/59124", "NSE/FAOP/59126")),
    date(2024, 1, 20): ((9, 15, 15, 30), ("NSE/MSD/60340",)),
    date(2024, 11, 1): ((18, 0, 19, 0), ("NSE/CMTR/64628", "NSE/FAOP/64630")),
    date(2025, 2, 1): ((9, 15, 15, 30), ("NSE/CMTR/65729", "NSE/FAOP/65730")),
    date(2025, 10, 21): ((13, 45, 14, 45), ("NSE/CMTR/70319", "NSE/FAOP/70320")),
}


def test_every_cited_past_special_session_is_a_trading_session_with_its_circular_times():
    s = ms.load()
    for day, ((h0, m0, h1, m1), circulars) in CITED.items():
        normal = (time(h0, m0), time(h1, m1))
        assert s.day_state(day) == ms.OPEN and s.is_trading_day(day) is True, day
        assert s.window(day, "CM_CAS") == normal and s.window(day, "FO") == normal, day
        assert s.window(day, "INDEX") == normal, day
        era = s.special_session(day)
        assert era is not None and era.circulars == circulars, day
        assert all(u.startswith("https://nsearchives.nseindia.com/content/circulars/") for u in era.sources), day
        assert ms.expiry_day(day) != day, day        # never an expiry day (expiry moves to the previous regular day)


def test_session_specific_times_from_the_circulars():
    s = ms.load()
    muhurat_2025 = date(2025, 10, 21)
    assert s.window(muhurat_2025, "CM_CAS", "preopen") == (time(13, 30), time(13, 45))
    assert s.window(muhurat_2025, "CM_CAS", "postclose") == (time(14, 55), time(15, 5))     # closing session
    assert s.session_span(muhurat_2025) == (time(13, 30), time(15, 15))                     # CM trade modification
    assert s.session_span(date(2017, 10, 19)) == (time(18, 15), time(19, 45))               # F&O trade modification
    assert s.day_bar_end(date(2020, 2, 1)) == time(16, 0)                                    # post-close 15:40-16:00
    assert full_session_bars(date(2021, 11, 4), "5minute") == 12                             # a one-hour session


def test_uncited_or_unmodelled_days_are_not_sessions(tmp_path):
    s = ms.load()
    for day in (date(2024, 3, 2), date(2024, 5, 18)):   # T-2808: DR-site Saturdays are two-window sessions now
        assert s.is_trading_day(day) is True               # (MSD60677 / MSD61893; tested in test_t2808_two_window_sessions)
    text = REAL.read_text(encoding="utf-8")
    cut = text.index('  - id: "NSE-MUHURAT-2021"')
    start = text.index("    evidence:", cut)
    end = text.index("    notes:", start)
    folder = tmp_path / "cfg"
    folder.mkdir()
    (folder / "session_schedule.yaml").write_text(text[:start] + text[end:], encoding="utf-8")   # no evidence rows
    (folder / "market_calendar.json").write_text(CALENDAR.read_text(encoding="utf-8"), encoding="utf-8")
    uncited = ms.load(folder / "session_schedule.yaml")
    day = date(2021, 11, 4)
    assert day.isoformat() in uncited.special_problems and uncited.is_trading_day(day) is False
    assert uncited.is_trading_day(date(2022, 10, 24)) is True        # the other cited rows are still served


def test_a_muhurat_bar_is_valid_in_its_own_session_and_not_outside_it():
    from backtest.core.data import valid_candles
    rows = [["2021-11-04T18:15:00+0530", 100, 101, 99, 100, 5], ["2021-11-04T19:15:00+0530", 100, 101, 99, 100, 5],
            ["2021-11-04T10:00:00+0530", 100, 101, 99, 100, 5]]
    kept, refused = valid_candles(rows, "5minute", False)
    assert [r[0][11:16] for r in kept] == ["18:15"]
    assert sorted(r["row"][0][11:16] for r in refused) == ["10:00", "19:15"]
