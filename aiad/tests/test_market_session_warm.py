"""The local model stays loaded through the market session (user, 5 Oct)."""
from datetime import datetime, timezone

from aiad.core.warm import session_keep_alive


def at(hh, mm, day=5):   # 5 Oct 2026 is a Monday
    return datetime(2026, 10, day, hh, mm, tzinfo=timezone.utc).replace(hour=hh, minute=mm)


def ist(hh, mm, day=5):
    from datetime import timedelta
    return datetime(2026, 10, day, hh, mm, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def test_session_keep_alive_inside_market_window_only(monkeypatch):
    monkeypatch.delenv("AIAD_MARKET_WINDOW_IST", raising=False)
    monkeypatch.delenv("AIAD_SESSION_KEEP_ALIVE", raising=False)
    assert session_keep_alive(ist(9, 30)) == -1
    assert session_keep_alive(ist(15, 45)) == -1
    assert session_keep_alive(ist(8, 0)) is None
    assert session_keep_alive(ist(16, 30)) is None
    assert session_keep_alive(ist(11, 0, day=10)) is None   # Saturday


def test_window_and_value_come_from_env(monkeypatch):
    monkeypatch.setenv("AIAD_MARKET_WINDOW_IST", "09:00-10:00")
    monkeypatch.setenv("AIAD_SESSION_KEEP_ALIVE", "8h")
    assert session_keep_alive(ist(9, 30)) == "8h" and session_keep_alive(ist(10, 30)) is None
    monkeypatch.setenv("AIAD_MARKET_WINDOW_IST", "")
    assert session_keep_alive(ist(9, 30)) is None
