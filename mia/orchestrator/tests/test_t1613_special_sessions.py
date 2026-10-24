"""T-1613: special sessions (a session on an otherwise closed day) are served from session_schedule.yaml.

Expected values are written out from the NSE circulars, never derived from market_schedule.py:
  Muhurat Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941): pre-open 14:05, normal market 14:20, CAS 15:15-15:35,
  non-CAS cash to 15:30, F&O to 15:40, F&O trade modification to 15:50.
  Budget Sun 1 Feb 2026 (NSE/FAOP/72352, NSE/CMTR/72349): standard pre-CAS timings 09:00 / 09:15-15:30.
Before T-1613 no code read the special_sessions block: 8 Nov stayed SPECIAL_PENDING (session CLOSED all day) and
1 Feb was a weekend (no session, not counted). A listed special session that is uncited or incomplete stays closed.
"""
from __future__ import annotations

import shutil
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import market_schedule as ms
from orchestrator.session import MarketSession, MarketSessionEngine

IST = ZoneInfo("Asia/Kolkata")
MIA = Path(__file__).resolve().parents[2]
REAL = MIA / "config" / "session_schedule.yaml"
CALENDAR = MIA / "config" / "market_calendar.json"
MUHURAT, BUDGET = date(2026, 11, 8), date(2026, 2, 1)


def at(day: date, h: int, m: int) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def edited(tmp_path: Path, old: str, new: str, *, calendar_pending: list[str] | None = None) -> ms.Schedule:
    text = REAL.read_text(encoding="utf-8")
    assert text.count(old) >= 1, old
    folder = tmp_path / "cfg"
    folder.mkdir(exist_ok=True)
    (folder / "session_schedule.yaml").write_text(text.replace(old, new, 1), encoding="utf-8")
    cal = CALENDAR.read_text(encoding="utf-8")
    if calendar_pending is not None:
        cal = cal.replace('"special_sessions_pending_times": []',
                          '"special_sessions_pending_times": [' + ", ".join(f'"{d}"' for d in calendar_pending) + "]")
    (folder / "market_calendar.json").write_text(cal, encoding="utf-8")
    return ms.load(folder / "session_schedule.yaml")


def test_muhurat_is_a_trading_day_with_its_own_windows():
    s = ms.load()
    assert s.day_state(MUHURAT) == ms.OPEN and s.is_trading_day(MUHURAT) is True
    assert s.window(MUHURAT, "FO") == (time(14, 20), time(15, 40))
    assert s.window(MUHURAT, "FO", "preopen") == (time(14, 5), time(14, 15))
    assert s.window(MUHURAT, "CM_CAS") == (time(14, 20), time(15, 15))
    assert s.window(MUHURAT, "CM_CAS", "auction") == (time(15, 15), time(15, 35))
    assert s.window(MUHURAT, "CM_NONCAS") == (time(14, 20), time(15, 30))
    assert s.window(MUHURAT, "INDEX") == (time(14, 20), time(15, 15))
    assert s.official_close_known_at(MUHURAT, "FO") == time(15, 40)
    assert s.official_close_known_at(MUHURAT, "CM_CAS") == time(15, 35)
    assert s.session_span(MUHURAT) == (time(14, 5), time(15, 50))
    assert s.trading_window(MUHURAT) == (time(14, 20), time(15, 40))
    assert ms.resolve_time("FO.close", MUHURAT, s) == time(15, 40)
    assert ms.resolve_time("CM_CAS.open", MUHURAT, s) == time(14, 20)
    assert ms.fetch_start(MUHURAT, schedule=s) == at(MUHURAT, 14, 20)
    assert ms.fetch_end(MUHURAT, schedule=s) == at(MUHURAT, 15, 40)
    health = s.health(at(MUHURAT, 14, 30))
    assert health["new_alerts_allowed"] is True and health["era"] == "NSE-MUHURAT-2026"
    assert health["special_session"]["span"] == ["14:05", "15:50"]
    assert any("FAOP76940" in src for src in health["sources"])
    # the regular days around it keep their era's timings
    assert s.day_state(date(2026, 11, 7)) == ms.WEEKEND and s.session_span(date(2026, 11, 9)) is None
    assert s.window(date(2026, 11, 9), "FO") == (time(9, 15), time(15, 40))


@pytest.mark.parametrize("hhmm,expected", [
    ((14, 0), MarketSession.CLOSED), ((14, 5), MarketSession.PRE_MARKET), ((14, 21), MarketSession.OPENING),
    ((14, 40), MarketSession.ACTIVE), ((15, 20), MarketSession.CLOSING_AUCTION), ((15, 41), MarketSession.POST_MARKET)])
def test_session_clock_on_muhurat_fixed_clock(hhmm, expected):
    engine = MarketSessionEngine()
    assert engine.current_session(at(MUHURAT, *hhmm)) is expected
    assert engine.is_market_open_today(MUHURAT) is True
    assert engine.session_open_time(MUHURAT).astimezone(IST).time() == time(14, 20)
    assert engine.derivatives_close_time(MUHURAT).astimezone(IST).time() == time(15, 40)


def test_budget_day_is_a_pre_cas_session_in_replays_and_counts():
    s = ms.load()
    assert s.day_state(BUDGET) == ms.OPEN
    assert s.window(BUDGET, "FO") == (time(9, 15), time(15, 30))
    assert s.window(BUDGET, "CM_CAS") == (time(9, 15), time(15, 30))
    assert s.window(BUDGET, "FO", "preopen") == (time(9, 0), time(9, 8))
    assert ms.option_expiry_at(BUDGET, s) == at(BUDGET, 15, 30)
    engine = MarketSessionEngine()
    assert engine.current_session(at(BUDGET, 10, 0)) is MarketSession.ACTIVE
    assert engine.current_session(at(BUDGET, 15, 31)) is MarketSession.POST_MARKET
    # session counts, also with an injected holiday list (desk / option guide / replay callers)
    holidays = s.holidays
    assert ms.may_be_session(BUDGET) is True and ms.may_be_session(BUDGET, holidays) is True
    assert ms.may_be_session(date(2026, 2, 8), holidays) is False                 # an ordinary Sunday
    # Fri 30 Jan -> Tue 3 Feb: Sun 1 Feb, Mon 2, Tue 3 are sessions (old: 2)
    assert ms.trading_sessions_to_expiry(date(2026, 1, 30), date(2026, 2, 3), schedule=s) == 3


def test_consumers_count_muhurat_desk_ideas_and_batch_loop():
    from orchestrator import desk_day
    from orchestrator.ideas import event_check, monitor
    from batch_scheduler import loop

    holidays = set(desk_day.load_calendar()["holidays"])
    assert desk_day.is_trading_day(MUHURAT, holidays) is True
    assert desk_day.previous_trading_day(date(2026, 11, 9), holidays) == MUHURAT
    assert monitor._trading_day(MUHURAT) is True and monitor._trading_day(date(2026, 11, 7)) is False
    assert event_check.add_trading_days(date(2026, 11, 6), 1, holidays) == MUHURAT
    assert loop.session_day(MUHURAT) is True and loop.session_day(date(2026, 11, 7)) is False
    assert loop.day_held(at(MUHURAT, 14, 30)) is True                  # no catch-up pass during the session
    state = loop.LoopState(started_at=at(MUHURAT, 13, 0), batch_on_start_done=True)
    assert "batch" in loop.due_actions(at(MUHURAT, 16, 0), state)         # the after-close batch slot runs


def test_uncited_or_incomplete_special_session_stays_closed(tmp_path):
    no_evidence = edited(tmp_path, '        retrieved: "2026-10-24"\n      - url: "https://nsearchives.nseindia.com/content/circulars/CMTR76941.pdf"',
                         '      - url: "https://nsearchives.nseindia.com/content/circulars/CMTR76941.pdf"')
    assert no_evidence.day_state(MUHURAT) == ms.SPECIAL_PENDING and no_evidence.is_trading_day(MUHURAT) is False
    assert "evidence" in no_evidence.special_problems[MUHURAT.isoformat()]
    assert no_evidence.session_span(MUHURAT) is None
    assert no_evidence.health(at(MUHURAT, 14, 30))["new_alerts_allowed"] is False
    assert MarketSessionEngine(schedule_path=tmp_path / "cfg" / "session_schedule.yaml").current_session(
        at(MUHURAT, 14, 30)) is MarketSession.CLOSED
    assert no_evidence.day_state(BUDGET) == ms.OPEN                      # the other row is still served


@pytest.mark.parametrize("old,new,why", [
    ('session_span: ["14:05", "15:50"]', 'session_span: ["14:05", "15:45"]', "does not match"),
    ('    circulars: ["NSE/FAOP/76940", "NSE/CMTR/76941"]\n', '', "circulars"),
    ('        trade_modification_end: "15:50"\n      INDEX:\n        # T-1613',
     '        trade_modification_end: "15:50"\n      XINDEX:\n        # T-1613', "segments"),
])
def test_broken_special_rows_fail_closed(tmp_path, old, new, why):
    s = edited(tmp_path, old, new)
    assert s.day_state(MUHURAT) == ms.SPECIAL_PENDING
    assert why in s.special_problems[MUHURAT.isoformat()]


def test_calendar_pending_date_is_served_once_the_schedule_has_the_cited_row(tmp_path):
    s = edited(tmp_path, 'name: "Diwali Muhurat trading"', 'name: "Diwali Muhurat trading"',
               calendar_pending=["2026-11-08", "2026-12-06"])
    assert s.day_state(MUHURAT) == ms.OPEN
    assert s.day_state(date(2026, 12, 6)) == ms.SPECIAL_PENDING          # listed pending, no cited row: closed
