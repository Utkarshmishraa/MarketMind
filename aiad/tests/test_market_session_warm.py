"""The local model stays loaded through the market session (user, 5 Oct)."""
from datetime import datetime, timezone

from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE, SESSION_MIN_KEEP_ALIVE_S, session_keep_alive


def at(hh, mm, day=5):   # 5 Oct 2026 is a Monday
    return datetime(2026, 10, day, hh, mm, tzinfo=timezone.utc).replace(hour=hh, minute=mm)


def ist(hh, mm, day=5):
    from datetime import timedelta
    return datetime(2026, 10, day, hh, mm, tzinfo=timezone(timedelta(hours=5, minutes=30)))


def test_session_keep_alive_inside_market_window_only(monkeypatch):
    monkeypatch.delenv("AIAD_MARKET_WINDOW_IST", raising=False)
    monkeypatch.delenv("AIAD_SESSION_KEEP_ALIVE", raising=False)
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    assert session_keep_alive(ist(9, 30)) == "22500s"           # 6h15m until the 15:45 window end
    assert session_keep_alive(ist(8, 0)) == DEFAULT_IDLE_KEEP_ALIVE
    assert session_keep_alive(ist(16, 30)) == DEFAULT_IDLE_KEEP_ALIVE
    assert session_keep_alive(ist(11, 0, day=10)) == DEFAULT_IDLE_KEEP_ALIVE   # Saturday


def test_keep_alive_ends_at_the_window_end_and_is_never_unbounded(monkeypatch):
    """Owner, 21 Oct: every service on need basis; Ollama must unload qwen by itself at the close (no timer)."""
    monkeypatch.delenv("AIAD_MARKET_WINDOW_IST", raising=False)
    monkeypatch.setenv("AIAD_SESSION_KEEP_ALIVE", "-1")         # an old installer value is ignored
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "-1")                 # unbounded idle value falls back to the default
    assert session_keep_alive(ist(10, 0)) == "20700s"           # 5h45m to 15:45
    assert session_keep_alive(ist(15, 44)) == f"{SESSION_MIN_KEEP_ALIVE_S}s"   # floor near the close
    assert session_keep_alive(ist(15, 45)) == f"{SESSION_MIN_KEEP_ALIVE_S}s"
    assert session_keep_alive(ist(15, 46)) == DEFAULT_IDLE_KEEP_ALIVE
    for hh in range(24):
        for day in (5, 10):
            value = session_keep_alive(ist(hh, 30, day=day))
            assert value not in (-1, "-1") and not str(value).startswith("-")


def test_idle_value_comes_from_aiad_keep_alive(monkeypatch):
    monkeypatch.setenv("AIAD_MARKET_WINDOW_IST", "09:00-10:00")
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "10m")
    assert session_keep_alive(ist(9, 30)) == "1800s" and session_keep_alive(ist(10, 30)) == "10m"
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "600")
    assert session_keep_alive(ist(10, 30)) == 600
    monkeypatch.setenv("AIAD_MARKET_WINDOW_IST", "")
    assert session_keep_alive(ist(9, 30)) == 600
