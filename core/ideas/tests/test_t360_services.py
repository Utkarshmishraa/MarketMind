"""T-360: every service follows config/session_schedule.yaml per session date (pre-CAS vs closing-auction era),
fails closed on an UNVERIFIED year, and moves with a changed schedule.

Expected values are written out from NSE/CMTR/74466 (CAS 15:15-15:35 for F&O stocks, non-F&O cash to 15:30),
NSE/FAOP/74467 (derivatives to 15:40) and NSE/FAOP/71777 (2026 holidays), never derived from shared/session.py.
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import shared.session as ms

IST = ZoneInfo("Asia/Kolkata")
CORE = Path(__file__).resolve().parents[2]
PRE, CAS = date(2026, 7, 30), date(2026, 10, 6)      # Thu before 3 Aug 2026 / Tue in the closing-auction era
HOLIDAY, UNVERIFIED_DAY = date(2026, 10, 20), date(2027, 1, 4)


def at(d: date, hh: int, mm: int) -> datetime:
    return datetime(d.year, d.month, d.day, hh, mm, tzinfo=IST)


# --- Trade Tracker: valid F&O fills 15:30-15:40 since 3 Aug 2026 (RV-005) ----------------------------------------------
@pytest.mark.parametrize("day,hhmm,ok", [
    (CAS, (15, 35), True), (CAS, (15, 40), True), (CAS, (15, 41), False), (CAS, (9, 14), False),
    (PRE, (15, 30), True), (PRE, (15, 35), False)])
def test_tracker_fill_window_follows_the_era(day, hhmm, ok):
    from trades.manual_trades import _check_in_session
    now = at(day, 23, 0)
    if ok:
        _check_in_session(at(day, *hhmm), day, "entry_at", now)
    else:
        with pytest.raises(ValueError, match="market hours"):
            _check_in_session(at(day, *hhmm), day, "entry_at", now)


def test_tracker_rejects_a_fill_on_an_unverified_day():
    from trades.manual_trades import fill_window
    assert fill_window(CAS) == (time(9, 15), time(15, 40)) and fill_window(PRE) == (time(9, 15), time(15, 30))
    assert fill_window(date(1999, 12, 31)) is None                       # no era: rejected (fail closed)


def test_personal_trades_session_bounds_follow_the_schedule(monkeypatch):
    from trades.personal_trades import PersonalConfig
    from trades.personal_config import session_bounds
    for name in ("PERSONAL_SESSION_OPEN_IST", "PERSONAL_SESSION_CLOSE_IST"):   # no operator override from the machine
        monkeypatch.delenv(name, raising=False)
    cfg = PersonalConfig()
    assert not cfg.session_open and not cfg.session_close
    assert session_bounds(cfg, CAS) == (time(9, 15), time(15, 40))
    assert session_bounds(cfg, PRE) == (time(9, 15), time(15, 30))


# --- Insight data: option chain session -------------------------------------------------------------------------
def test_insight_chain_session_cas_era_and_unverified():
    from market_data.chain import market_session
    s = market_session(at(CAS, 15, 20))
    assert s["session_state"] == "OPEN" and s["index_frozen"] is True     # F&O trades, index frozen by the auction
    assert market_session(at(CAS, 15, 35))["session_state"] == "OPEN"
    assert market_session(at(CAS, 15, 10))["index_frozen"] is False
    assert market_session(at(CAS, 15, 40))["session_state"] == "POST-CLOSE"
    assert market_session(at(PRE, 15, 35))["session_state"] == "POST-CLOSE"
    assert market_session(at(CAS, 9, 5))["session_state"] == "PRE-OPEN"
    assert market_session(at(HOLIDAY, 10, 0))["session_state"] == "HOLIDAY CLOSED"
    unverified = market_session(at(UNVERIFIED_DAY, 10, 0))
    assert unverified["session_state"] == "UNVERIFIED" and unverified["is_market_open"] is False


# --- the server market state (loads the same reader file by path, no package import) -----------------------------------
def _server_market_state():
    path = CORE / "broker" / "src" / "services" / "market_state_service.py"
    spec = importlib.util.spec_from_file_location("server_market_state_t360", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["server_market_state_t360"] = mod
    spec.loader.exec_module(mod)
    return mod


def test_server_market_state_follows_the_schedule(monkeypatch):
    monkeypatch.delenv("MARKET_CALENDAR_FILE", raising=False)
    mod = _server_market_state()
    assert mod.get_market_state(at(CAS, 15, 35))["isOpen"] is True        # F&O continuous to 15:40
    assert mod.get_market_state(at(PRE, 15, 35))["isOpen"] is False
    assert mod.get_market_state(at(HOLIDAY, 10, 0))["session"] == "closed_holiday"
    state = mod.get_market_state(at(UNVERIFIED_DAY, 10, 0))
    assert state["isOpen"] is False and state["session"] == "unverified" and "2027" in state["reason"]
    assert mod.fo_close_minutes(CAS) == 15 * 60 + 40 and mod.fo_close_minutes(PRE) == 15 * 60 + 30


# --- signal engine -----------------------------------------------------------------------------------------------
def test_signal_engine_session_and_scanner_capacity():
    from collector import bars, scanner
    from collector.service import is_trading_day, load_calendar, session_open
    assert bars.in_session(at(CAS, 15, 14)) and not bars.in_session(at(CAS, 15, 15))     # auction bars excluded
    assert bars.in_session(at(PRE, 15, 29)) and not bars.in_session(at(PRE, 15, 30))
    assert not bars.in_session(at(date(1999, 12, 31), 10, 0))                            # no era: fail closed
    cal = load_calendar()
    assert session_open(at(CAS, 10, 0), cal) is True and session_open(at(CAS, 15, 20), cal) is False
    assert is_trading_day(UNVERIFIED_DAY, cal) is False
    # the scanner's fixed minute capacity must hold the longest continuous session of every era
    s = ms.load()
    longest = max(s.session_minutes(e.valid_from, seg, any_day=True) for e in s.eras for seg in ("CM_CAS", "INDEX"))
    assert scanner.SESSION_MINUTES >= longest == 375


def test_signal_engine_startup_check_flags_bars_after_the_scheduled_close():
    """The engine's start-of-session validation: CAS-era history still ending 15:29 is a HIGH contradiction."""
    from collector.warmup import observe_last_session
    candles = [[f"2026-10-05T{h:02d}:{m:02d}:00+0530", 1, 1, 1, 1, 1]
               for h in range(9, 16) for m in range(60) if (9, 15) <= (h, m) < (15, 30)]
    seen = observe_last_session(candles, CAS)
    assert seen["last_bar_open"] == time(15, 29) and seen["bars"] == 375
    found = ms.load().check_observed([{"symbol": "X", "segment": "CM_CAS", **seen}])
    assert len(found) == 1 and found[0]["code"] == "DATA_CONTRADICTS_SCHEDULE" and found[0]["expected_last_bar"] == "15:14"


# --- batch scheduler defaults, backtest cache coverage, replay sessions ------------------------------------------
def test_batch_settings_without_config_follow_the_schedule(tmp_path):
    from jobs.jobs import Settings
    s = Settings(state_file=tmp_path / "s.json", calendar_file=tmp_path / "c.json")
    assert s.close_on(CAS) == time(15, 30) and s.live_end_on(CAS) == time(15, 40)       # cash close / F&O close
    assert s.live_end_on(PRE) == time(15, 30)
    assert s.live_end_on(date(1999, 12, 31)) == time(23, 59)                           # no era: window stays closed
    fixed = Settings(state_file=tmp_path / "s.json", calendar_file=tmp_path / "c.json", live_window_end=time(16, 0))
    assert fixed.live_end_on(CAS) == time(16, 0)                                       # explicit override kept


def test_backtest_cache_covers_today_only_after_the_official_close():
    from backtest.core.live_verdict import covered_through
    assert covered_through({"finished_at": "2026-10-06T15:32:00+05:30"}) == "2026-10-05"   # CAS: known at 15:35
    assert covered_through({"finished_at": "2026-10-06T15:36:00+05:30"}) == "2026-10-06"
    assert covered_through({"finished_at": "2026-07-30T15:32:00+05:30"}) == "2026-07-30"   # pre-CAS: 15:30


def test_replay_default_sessions_wait_for_the_official_close():
    from ideas.test_mode import last_sessions
    assert last_sessions(at(date(2026, 10, 5), 15, 32))[-1] == "2026-10-01"     # Mon 5 Oct, close known 15:35
    assert last_sessions(at(date(2026, 10, 5), 15, 36))[-1] == "2026-10-05"
