"""In a session the local model is kept for the idle keep-alive only, never beyond the session end the caller tells
AIAD (T-2206, owner 29 Oct 2026: keeping it to 15:45 held ~8.3 GB of host RAM all session). Fails on the T-2206-old AIAD:
every in-session request kept the model to the told end ("20700s" at 10:00).

G9 (time-awareness audit, 24 Oct 2026): AIAD has no market clock of its own. Fails on the old AIAD: its own
AIAD_MARKET_WINDOW_IST 08:55-15:45 + weekday rule kept the model to 15:45 on a weekday NSE holiday (~5.75 h of GPU for one
chat) and kept only the 30 min idle keep-alive on Muhurat Sun 8 Nov 2026, so the watchdog reloaded it every 10 minutes.
"""
from datetime import datetime, timedelta, timezone

import pytest

from aiad.core import warm as warm_mod
from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE, SESSION_MIN_KEEP_ALIVE_S, session_keep_alive, set_session_until

IST = timezone(timedelta(hours=5, minutes=30))


def ist(hh, mm, day=5, month=10):   # 5 Oct 2026 is a Monday
    return datetime(2026, month, day, hh, mm, tzinfo=IST)


@pytest.fixture(autouse=True)
def _data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AIAD_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AIAD_KEEP_ALIVE", raising=False)
    monkeypatch.delenv("AIAD_SESSION_KEEP_ALIVE", raising=False)
    return tmp_path / "data"


def test_without_a_told_session_end_every_day_is_idle():
    for when in (ist(10, 0), ist(10, 0, day=10, month=11), ist(14, 30, day=8, month=11)):   # Mon, holiday Tue, Muhurat
        assert session_keep_alive(when) == DEFAULT_IDLE_KEEP_ALIVE, when


def test_in_session_the_idle_keep_alive_bounded_by_the_told_end_and_never_unbounded(monkeypatch):
    """Owner, 21 Oct: every service on need basis; T-2206: an idle model unloads in the session too."""
    monkeypatch.setenv("AIAD_SESSION_KEEP_ALIVE", "-1")         # an old installer value is ignored
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "-1")                 # unbounded idle value falls back to the default
    set_session_until("2026-10-05", "15:45")
    assert session_keep_alive(ist(9, 30)) == DEFAULT_IDLE_KEEP_ALIVE   # 30m, not the 6h15m to the end
    assert session_keep_alive(ist(10, 0)) == DEFAULT_IDLE_KEEP_ALIVE
    assert session_keep_alive(ist(15, 30)) == "900s"            # cut to the 15 minutes left
    assert session_keep_alive(ist(15, 44)) == f"{SESSION_MIN_KEEP_ALIVE_S}s"   # floor near the close
    assert session_keep_alive(ist(15, 45)) == f"{SESSION_MIN_KEEP_ALIVE_S}s"
    assert session_keep_alive(ist(15, 46)) == DEFAULT_IDLE_KEEP_ALIVE
    assert session_keep_alive(ist(10, 0, day=6)) == DEFAULT_IDLE_KEEP_ALIVE   # told for the 5th only
    for hh in range(24):
        value = session_keep_alive(ist(hh, 30))
        assert value not in (-1, "-1") and not str(value).startswith("-")


def test_muhurat_end_is_the_special_sessions_and_a_holiday_clears_it():
    set_session_until("2026-11-08", "15:50")
    assert session_keep_alive(ist(15, 35, day=8, month=11)) == "900s"      # cut to the 15:50 end
    set_session_until("2026-11-08", None)
    assert session_keep_alive(ist(14, 30, day=8, month=11)) == DEFAULT_IDLE_KEEP_ALIVE


def test_idle_value_comes_from_aiad_keep_alive(monkeypatch):
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "10m")
    set_session_until("2026-10-05", "10:00")
    assert session_keep_alive(ist(9, 30)) == "10m" and session_keep_alive(ist(9, 55)) == "300s"
    assert session_keep_alive(ist(10, 30)) == "10m"
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "600")
    assert session_keep_alive(ist(9, 30)) == 600 and session_keep_alive(ist(10, 30)) == 600
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "1h30m")
    assert session_keep_alive(ist(8, 0)) == "1h30m" and session_keep_alive(ist(9, 30)) == "1800s"
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "soon")                # not a duration: the default inside the session
    assert session_keep_alive(ist(8, 0)) == DEFAULT_IDLE_KEEP_ALIVE


def test_a_bad_end_is_refused_and_an_unreadable_file_is_idle(_data_dir):
    with pytest.raises(ValueError):
        set_session_until("2026-10-05", "25:99")
    _data_dir.mkdir(parents=True, exist_ok=True)
    (_data_dir / warm_mod.SESSION_FILE).write_text("{not json", encoding="utf-8")
    assert session_keep_alive(ist(10, 0)) == DEFAULT_IDLE_KEEP_ALIVE
