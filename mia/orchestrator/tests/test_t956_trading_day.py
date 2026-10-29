"""T-956 (audit T-912 row 3): every trading-day / holiday answer comes from market_schedule.

Decisions (documented in market_schedule.day_state):
  (a) a day no verified holiday list covers (2027 today) is UNKNOWN: never "open" (the server said open on any weekday),
      None from is_trading_day; session COUNTS (days to expiry, staleness) keep the documented weekday approximation.
  (b) a special session whose timings are pending is NOT a trading day (False) until the times are verified; before,
      the Orchestrator said UNKNOWN, the desk / option guide / backtest gate said open and the ban gate said None.
Dates: NSE/FAOP/71777 (2026 holidays: 20 Oct 2026 Diwali Laxmi Pujan). Synthetic calendars; no Kite, no orders."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

import market_schedule as ms

IST = ZoneInfo("Asia/Kolkata")
MIA = Path(__file__).resolve().parents[2]
OPEN_DAY, SATURDAY, HOLIDAY = date(2026, 10, 6), date(2026, 10, 10), date(2026, 10, 20)
PENDING, UNKNOWN_DAY = date(2026, 10, 7), date(2027, 1, 4)    # a pending special session on a weekday / 2027 Monday
CASES = [(OPEN_DAY, ms.OPEN, True), (SATURDAY, ms.WEEKEND, False), (HOLIDAY, ms.HOLIDAY, False),
         (PENDING, ms.SPECIAL_PENDING, False), (UNKNOWN_DAY, ms.UNKNOWN, None)]
COUNTS = {OPEN_DAY: True, SATURDAY: False, HOLIDAY: False, PENDING: False, UNKNOWN_DAY: True}


@pytest.fixture()
def cal(tmp_path):
    real = json.loads((MIA / "config" / "market_calendar.json").read_text(encoding="utf-8"))
    real["special_sessions_pending_times"] = [PENDING.isoformat()]
    path = tmp_path / "config" / "market_calendar.json"
    path.parent.mkdir()
    path.write_text(json.dumps(real), encoding="utf-8")
    shutil.copy(MIA / "config" / "session_schedule.yaml", tmp_path / "config" / "session_schedule.yaml")
    return path


@pytest.mark.parametrize("day,state,answer", CASES)
def test_the_one_answer(cal, day, state, answer):
    sched = ms.load(cal.parent / "session_schedule.yaml", calendar_path=cal)
    assert sched.day_state(day) == state and sched.is_trading_day(day) is answer
    assert sched.may_be_session(day) is COUNTS[day]


@pytest.mark.parametrize("day,state,answer", CASES)
def test_every_trading_day_answer_agrees(cal, day, state, answer, monkeypatch):
    from orchestrator.desk_day import session_facts
    from orchestrator.ideas import ban_gate
    from orchestrator.session import MarketSessionEngine
    from batch_scheduler.jobs import ExchangeCalendar
    from signal_engine import service
    from trade_tracker.personal_trades import PersonalConfig, market_open

    engine = MarketSessionEngine(cal)
    assert engine.trading_day(day) is answer
    assert engine.is_market_open_today(day) is (answer is True)
    assert session_facts(datetime(day.year, day.month, day.day, 10, 0, tzinfo=IST), lambda: engine)["trading_day"] is answer
    monkeypatch.setattr(ban_gate, "_exchange_calendar", lambda: ExchangeCalendar(cal))
    assert ban_gate.trading_day(day)[0] is answer
    assert service.is_trading_day(day, json.loads(cal.read_text(encoding="utf-8"))) is (answer is True)
    ok, code = market_open(datetime(day.year, day.month, day.day, 10, 0, tzinfo=IST),
                           PersonalConfig(calendar_path=cal))
    assert ok is (answer is True)
    assert code == {True: "OPEN", False: "MARKET_CLOSED_TODAY", None: "CALENDAR_UNVERIFIED"}[answer]
    assert _server(monkeypatch, cal).is_trading_day(day) is answer


@pytest.mark.parametrize("day,state,answer", CASES)
def test_every_session_count_agrees(cal, day, state, answer):
    from orchestrator import desk_day, settings_overview
    from market_contracts import option_facts
    from orchestrator.ideas import backtest_gate
    from orchestrator.session import MarketSessionEngine

    sched = ms.load(cal.parent / "session_schedule.yaml", calendar_path=cal)
    want = COUNTS[day]
    assert ms.may_be_session(day, sched.closed_days()) is want
    assert option_facts.is_trading_day(day, sched.closed_days()) is want
    assert desk_day.is_trading_day(day, sched.closed_days()) is want
    assert backtest_gate.trading_day(day, MarketSessionEngine(cal)) is want
    files = settings_overview.Files(MIA.parent, config_dir=cal.parent)
    assert settings_overview.is_trading_day(datetime(day.year, day.month, day.day, 10, tzinfo=IST), files) is want


def test_server_market_state_follows_the_answer(cal, monkeypatch):
    mod = _server(monkeypatch, cal)
    sessions = {d: mod.get_market_state(datetime(d.year, d.month, d.day, 10, 0, tzinfo=IST))["session"]
                for d, _, _ in CASES}
    assert sessions == {OPEN_DAY: "open", SATURDAY: "closed_weekend", HOLIDAY: "closed_holiday",
                        PENDING: "closed_special_pending", UNKNOWN_DAY: "unverified"}
    assert mod.scan_phase(datetime(2027, 1, 4, 10, 0, tzinfo=IST)) == "idle"   # before T-956: "session" (any weekday)


def test_desk_day_shortlist_skips_a_pending_special_session(cal):
    from orchestrator import desk_day
    closed = set(desk_day.load_calendar(cal)["holidays"]) | {PENDING.isoformat()}
    assert desk_day.previous_trading_day(date(2026, 10, 8), closed) == OPEN_DAY


def test_session_engine_pending_special_session_is_closed_not_unknown(cal):
    from orchestrator.session import MarketSession, MarketSessionEngine
    engine = MarketSessionEngine(cal)
    assert engine.current_session(datetime(2026, 10, 7, 11, 0, tzinfo=IST)) == MarketSession.CLOSED
    assert engine.current_session(datetime(2027, 1, 4, 11, 0, tzinfo=IST)) == MarketSession.UNKNOWN
    assert engine.calendar_verified(PENDING) is False      # health still says the day is not verified


def _server(monkeypatch, cal):
    monkeypatch.setenv("MARKET_CALENDAR_FILE", str(cal))
    path = MIA / "server" / "src" / "services" / "market_state_service.py"
    spec = importlib.util.spec_from_file_location("t956_market_state_service", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Known remaining copies (follow-up ticket; T-927 is editing ideas/event_check.py and ideas/monitor.py). The guard keeps
# any NEW weekday/holiday rule out; shrinking this list is allowed, growing it is not.
REMAINING = {
    "batch_scheduler/loop.py", "insight_data/chain.py", "market_observability/archive.py",
    "orchestrator/ideas/event_check.py", "orchestrator/ideas/monitor.py", "orchestrator/ideas/picks.py",
    "orchestrator/ideas/scan.py", "orchestrator/ideas/service.py", "orchestrator/nifty_context.py",
    "orchestrator/premarket_plan.py", "replay_lab/backtest/engine.py", "replay_lab/tools/vix_history.py",
    "signal_engine/validation.py"}
WEEKDAY_RULE = re.compile(r"weekday\(\)\s*(<|>|<=|>=|==|in)\s|isoweekday\(")


def test_guard_one_trading_day_implementation():
    found = set()
    for path in MIA.rglob("*.py"):
        rel = path.relative_to(MIA).as_posix()
        if "/tests/" in f"/{rel}" or ".venv" in rel or "node_modules" in rel or rel == "market_schedule.py":
            continue
        if WEEKDAY_RULE.search(path.read_text(encoding="utf-8", errors="ignore")):
            found.add(rel)
    assert found <= REMAINING, f"new weekday/holiday rule outside market_schedule.py: {sorted(found - REMAINING)}"
    fixed = {"orchestrator/session.py", "signal_engine/service.py", "trade_tracker/personal_trades.py",
             "server/src/services/market_state_service.py", "orchestrator/desk_day.py",
             "orchestrator/option_guide.py", "orchestrator/settings_overview.py", "orchestrator/ideas/backtest_gate.py",
             "orchestrator/ideas/ban_gate.py"}
    assert not (found & fixed)
