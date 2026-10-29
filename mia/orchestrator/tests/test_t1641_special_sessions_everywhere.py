"""T-1641: every session/holiday helper asks the one schedule reader, so the served Muhurat session counts everywhere.

Fixed clock around Diwali 2026 (expected values written out from the NSE circulars, never derived from the code):
  Fri 6 Nov regular session; Sat 7 Nov closed (weekend); Sun 8 Nov Muhurat (NSE/FAOP/76940, NSE/CMTR/76941:
  F&O 14:20-15:40, CM_CAS official close known 15:35); Mon 9 Nov regular; Tue 10 Nov exchange holiday (NSE/FAOP/71777).
Before T-1641 these helpers used weekday rules: scan.next_weekday skipped Sunday and holidays alike, the ideas service's
last completed session skipped Muhurat, the expiry previous-trading-day walk never landed on it, the premarket
holiday flags and pre-break notice judged weekdays, the option chain showed WEEKEND CLOSED during Muhurat and the
Insight archive / VIX gap check did not count it.
"""
from __future__ import annotations

from datetime import date, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

import market_schedule as ms

IST = ZoneInfo("Asia/Kolkata")
FRI, SAT, MUHURAT, MON, HOLIDAY_TUE = (date(2026, 11, d) for d in (6, 7, 8, 9, 10))


def at(day: date, h: int, m: int) -> datetime:
    return datetime(day.year, day.month, day.day, h, m, tzinfo=IST)


def test_reader_walks_next_and_previous_session_through_muhurat():
    closed = ms.load().closed_days()
    for kwargs in ({}, {"closed": closed}):        # default reader and an injected closed-day list
        assert ms.next_session(FRI, **kwargs) == MUHURAT
        assert ms.next_session(SAT, **kwargs) == MUHURAT
        assert ms.next_session(MUHURAT, **kwargs) == MON
        assert ms.next_session(MON, **kwargs) == date(2026, 11, 11)          # skips the Tue 10 Nov holiday
        assert ms.previous_session(MON, **kwargs) == MUHURAT
        assert ms.previous_session(MUHURAT, **kwargs) == FRI
        assert ms.previous_session(SAT, **kwargs) == FRI
        assert ms.previous_session(HOLIDAY_TUE, inclusive=True, **kwargs) == MON
        assert ms.previous_session(MUHURAT, inclusive=True, **kwargs) == MUHURAT
    assert [ms.is_holiday(d) for d in (SAT, MUHURAT, MON, HOLIDAY_TUE)] == [False, False, False, True]


def test_scan_picks_contracts_for_the_next_session(monkeypatch):
    from orchestrator.ideas import scan

    assert not hasattr(scan, "next_weekday")
    seen = []

    class Setup:
        side, family, trigger, distance_atr, score, reasons = "BUY", "BREAKOUT", 105.0, 0.5, 60.0, ("r",)

    monkeypatch.setattr(scan, "find_setups", lambda c, p: [Setup()])
    monkeypatch.setattr(scan, "flash_levels", lambda *a: (110.0, 100.0))
    monkeypatch.setattr(scan, "choose_contract", lambda contracts, spot, kind, session, params: seen.append(session))
    for session, want in ((FRI, MUHURAT), (SAT, MUHURAT), (MUHURAT, MON), (MON, date(2026, 11, 11))):
        ctx = SimpleNamespace(session=session, ret20=0.01, close=100.0)
        try:
            scan.rank_universe({"S": ctx}, {}, {}, lambda s: ["contract"])
        except Exception:   # noqa: BLE001 - only the session handed to choose_contract matters here
            pass
        assert seen[-1] == want


@pytest.mark.parametrize("now,want", [
    # G7 #15: the Muhurat day bar is final only after its CM post-close (15:50-16:00) + the bar settle (16:05)
    (at(SAT, 10, 0), FRI), (at(MUHURAT, 14, 30), FRI), (at(MUHURAT, 16, 0), FRI), (at(MUHURAT, 16, 10), MUHURAT),
    (at(MON, 10, 0), MUHURAT)])
def test_ideas_last_completed_session_fixed_clock(now, want):
    from orchestrator.ideas.service import IdeasService
    from orchestrator.session import MarketSessionEngine

    assert IdeasService.last_completed_session(SimpleNamespace(sessions=MarketSessionEngine()), now) == want


def test_expiry_previous_trading_day_helpers_use_the_reader():
    from replay_lab.backtest import engine
    from signal_engine import validation

    holidays = ms.load().holidays
    # T-1652: a session, but never an expiry day (NSE moved the 21 Oct 2025 Muhurat-day expiry to Mon 20 Oct 2025)
    assert engine.previous_trading_day(MUHURAT, holidays) == FRI
    assert engine.previous_trading_day(HOLIDAY_TUE, holidays) == MON
    assert engine.previous_trading_day(SAT, holidays) == FRI
    model = {"expiry_weekday": [{"from": "2025-09-01", "weekday": 1}], "weekly_expiry_underlyings": ["NIFTY"]}
    assert engine.modelled_expiries("NIFTY", FRI, model, holidays=holidays) == \
        validation.modelled_expiries("NIFTY", FRI, model, holidays=holidays)
    assert MON in engine.modelled_expiries("NIFTY", FRI, model, holidays=holidays)      # Tue 10 Nov holiday -> Mon 9


@pytest.mark.parametrize("today,flags", [
    (FRI, []), (SAT, []), (MUHURAT, []), (MON, ["Tomorrow is an exchange holiday"]),
    (HOLIDAY_TUE, ["Today is an exchange holiday"]), (date(2026, 11, 11), ["Yesterday was an exchange holiday"])])
def test_premarket_holiday_flags_fixed_clock(today, flags):
    from orchestrator import premarket_plan
    from market_contracts import option_facts

    block = premarket_plan.calendar_block(today, [], None, None, option_facts.holidays())
    assert block["holiday_adjacent"] == flags


def test_premarket_friday_flags_a_monday_holiday():
    from orchestrator import premarket_plan

    block = premarket_plan.calendar_block(date(2026, 10, 9), [], None, None, {"2026-10-12"})
    assert block["holiday_adjacent"] == ["Monday is an exchange holiday"]


def test_pre_break_notice_fixed_clock():
    from orchestrator import nifty_context

    assert nifty_context.pre_break_notice(at(FRI, 15, 20), 1)["kind"] == "PRE_WEEKEND"
    assert nifty_context.pre_break_notice(at(MUHURAT, 15, 20), 1) is None             # Mon 9 Nov is a session
    assert nifty_context.pre_break_notice(at(MON, 15, 20), 1)["kind"] == "PRE_HOLIDAY"


@pytest.mark.parametrize("now,state", [
    (at(SAT, 10, 0), "WEEKEND CLOSED"), (at(MUHURAT, 14, 30), "OPEN"), (at(MUHURAT, 16, 0), "POST-CLOSE"),
    (at(MON, 10, 0), "OPEN"), (at(HOLIDAY_TUE, 10, 0), "HOLIDAY CLOSED")])
def test_option_chain_session_fixed_clock(now, state):
    from insight_data.chain import market_session

    assert market_session(now)["session_state"] == state


def test_insight_archive_and_vix_gaps_count_muhurat():
    from insight_data import archive
    from replay_lab.tools import vix_history

    assert [archive.is_session(d) for d in (FRI, SAT, MUHURAT, MON, HOLIDAY_TUE)] == [True, False, True, True, False]
    assert archive.remaining_sessions(FRI, HOLIDAY_TUE) == 3
    assert vix_history._sessions(FRI, HOLIDAY_TUE) == [FRI, MUHURAT, MON]


def test_desk_day_and_ideas_monitor_use_the_reader_closed_days():
    from orchestrator import desk_day
    from orchestrator.ideas import monitor

    assert desk_day.previous_trading_day(MON, ms.load().closed_days()) == MUHURAT
    assert monitor._trading_day(MUHURAT) is True and monitor._trading_day(HOLIDAY_TUE) is False


def test_web_session_days_file_is_the_readers_answer():
    """The web client reads config/session_days.json instead of judging days itself; it must be this reader's output
    (regenerate with `python mia/market_schedule.py write` after editing the schedule or the holiday calendar)."""
    assert ms.SESSION_DAYS_PATH.read_text(encoding="utf-8") == ms.session_days_text(ms.load(ms.DEFAULT_PATH))
    body = ms.load().session_days()
    assert [body["days"][d.isoformat()] for d in (FRI, SAT, MUHURAT, MON, HOLIDAY_TUE)] == \
        ["OPEN", "WEEKEND", "OPEN", "OPEN", "HOLIDAY"]
    muhurat = body["special"][MUHURAT.isoformat()]
    assert muhurat["id"] == "NSE-MUHURAT-2026" and muhurat["segments"]["FO"]["continuous"] == ["14:20", "15:40"]
    assert muhurat["segments"]["CM_CAS"]["preopen"] == ["14:05", "14:20"]
