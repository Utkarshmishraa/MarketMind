"""Ticker scanner polls only in trading-day sessions, at startup and once after the close (fake clock)."""
from datetime import date, datetime, timedelta, timezone

import pytest

from src.services import market_state_service as ms
from src.services import ticker_intelligence_service as tis

IST = timezone(timedelta(hours=5, minutes=30))


def ist(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


@pytest.fixture(autouse=True)
def calendar(tmp_path, monkeypatch):
    f = tmp_path / "cal.json"
    f.write_text('{"year": 2026, "sources": ["x"], "holidays": ["2026-10-20"], "special_sessions_pending_times": []}')
    monkeypatch.setenv("MARKET_CALENDAR_FILE", str(f))


def test_phases():
    # T-360 schedule: the scanner session is F&O continuous trading, 09:15-15:40 from 3 Aug 2026 (NSE/FAOP/74467)
    assert ms.scan_phase(ist(2026, 10, 6, 10)) == "session"
    assert ms.scan_phase(ist(2026, 10, 6, 9, 14)) == "idle"
    assert ms.scan_phase(ist(2026, 10, 6, 15, 31)) == "session"    # CAS era: derivatives still trade
    assert ms.scan_phase(ist(2026, 10, 6, 15, 41)) == "post_close"
    assert ms.scan_phase(ist(2026, 10, 6, 23)) == "post_close"
    assert ms.scan_phase(ist(2026, 7, 28, 15, 30)) == "session"    # pre-CAS era (Tue 28 Jul 2026): F&O to 15:30
    assert ms.scan_phase(ist(2026, 7, 28, 15, 31)) == "post_close"
    assert ms.scan_phase(ist(2026, 10, 10, 11)) == "idle"      # Saturday
    assert ms.scan_phase(ist(2026, 10, 20, 11)) == "idle"      # holiday
    assert ms.scan_phase(ist(2026, 10, 20, 17)) == "idle"


def test_unreadable_calendar_is_unknown_never_open(monkeypatch):
    """T-956: market_schedule's answer. Before, an unreadable calendar made every weekday (even the 20 Oct holiday) a
    trading day here while the Orchestrator said UNKNOWN."""
    monkeypatch.setenv("MARKET_CALENDAR_FILE", "/nonexistent/cal.json")
    assert ms.is_trading_day(date(2026, 10, 20)) is None
    assert ms.is_trading_day(date(2026, 10, 6)) is None
    assert ms.scan_phase(ist(2026, 10, 6, 10)) == "idle"
    state = ms.get_market_state(ist(2026, 10, 6, 10))
    assert state["isOpen"] is False and state["session"] == "unverified"


def test_pending_special_session_is_not_a_trading_day(tmp_path, monkeypatch):
    f = tmp_path / "cal2.json"
    f.write_text('{"year": 2026, "sources": ["x"], "holidays": [], "special_sessions_pending_times": ["2026-10-06"]}')
    monkeypatch.setenv("MARKET_CALENDAR_FILE", str(f))
    assert ms.is_trading_day(date(2026, 10, 6)) is False
    state = ms.get_market_state(ist(2026, 10, 6, 10))
    assert state["isOpen"] is False and state["session"] == "closed_special_pending"


def test_gate_startup_session_and_one_post_close_run():
    """The holiday startup scan runs when no scan on final bars exists; the post-close scan waits for the day bar to
    settle (CM post-close 15:50-16:00 plus the bar settle), then runs once per quiet spell."""
    run, mark = tis._scanner_should_run(ist(2026, 10, 20, 11), True, None)
    assert run is True                                          # startup run on a holiday: no scan stored yet
    assert tis._scanner_should_run(ist(2026, 10, 20, 11, 2), False, mark)[0] is False
    assert tis._scanner_should_run(ist(2026, 10, 6, 10), False, None)[0] is True
    assert tis._scanner_should_run(ist(2026, 10, 6, 15, 32), False, None) == (True, None)   # CAS era: still in session
    assert tis._scanner_should_run(ist(2026, 10, 6, 15, 42), False, None)[0] is False      # day bar not final yet
    run, mark = tis._scanner_should_run(ist(2026, 10, 6, 16, 6), False, None)              # day bar settled
    assert run is True and mark == ist(2026, 10, 6, 16, 5)
    assert tis._scanner_should_run(ist(2026, 10, 6, 16, 50), False, mark)[0] is False
    assert tis._scanner_should_run(ist(2026, 10, 7, 8, 0), False, mark)[0] is False
    run, mark = tis._scanner_should_run(ist(2026, 7, 28, 16, 6), False, None)              # pre-CAS era
    assert run is True
    assert tis._scanner_should_run(ist(2026, 7, 28, 16, 40), False, mark)[0] is False


def test_loop_with_fake_clock(monkeypatch):
    clock = {"t": ist(2026, 10, 20, 11)}                        # holiday
    runs, sleeps = [], []
    monkeypatch.setattr(tis, "_scanner_now", lambda: clock["t"])
    monkeypatch.setattr(tis, "_last_scan_finished", lambda: None)   # no scan stored yet
    monkeypatch.setattr(tis, "run_ticker_scan", lambda **k: runs.append(clock["t"]) or {"completed": True})

    class Stop(Exception):
        pass

    def fake_sleep(sec):
        sleeps.append(sec)
        clock["t"] += timedelta(seconds=sec)
        if len(sleeps) >= 4:
            raise Stop
    monkeypatch.setattr(tis.time, "sleep", fake_sleep)
    with pytest.raises(Stop):
        tis._scanner_loop()
    assert len(runs) == 1                                       # startup only; holiday afterwards is idle
    assert sleeps[1:] == [tis._SCAN_IDLE_SLEEP_SECONDS] * 3
