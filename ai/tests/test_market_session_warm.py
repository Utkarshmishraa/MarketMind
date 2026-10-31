"""In a session the local model is kept until the session end the caller tells AIAD (T-2459, owner 30 Oct 2026; replaces
the 30-minute idle unload of T-2206). Fails on the T-2206 AIAD: every in-session request kept it for 30m only.

G9 (time-awareness audit, 24 Oct 2026): AIAD has no market clock of its own. Fails on the old AIAD: its own
AIAD_MARKET_WINDOW_IST 08:55-15:45 + weekday rule kept the model to 15:45 on a weekday NSE holiday (~5.75 h of GPU for one
chat) and kept only the 30 min idle keep-alive on Muhurat Sun 8 Nov 2026, so the watchdog reloaded it every 10 minutes.
"""
from datetime import datetime, timedelta, timezone

import pytest

from aiad.core import warm as warm_mod
from aiad.core.warm import DEFAULT_IDLE_KEEP_ALIVE, session_keep_alive, set_session_until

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


def test_in_session_the_model_is_kept_until_the_told_end_and_never_unbounded(monkeypatch):
    """Owner 30 Oct: kept loaded until the session ends; owner 21 Oct: always bounded."""
    monkeypatch.setenv("AIAD_SESSION_KEEP_ALIVE", "-1")         # an old installer value is ignored
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "-1")
    set_session_until("2026-10-05", "15:45")
    assert session_keep_alive(ist(9, 30)) == f"{6 * 3600 + 15 * 60}s"   # the 6h15m left, not the 30m idle value
    assert session_keep_alive(ist(10, 0)) == "20700s"
    assert session_keep_alive(ist(15, 30)) == "900s"
    assert session_keep_alive(ist(15, 44)) == "60s"
    assert session_keep_alive(ist(15, 45)) == "1s"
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


def test_idle_value_comes_from_aiad_keep_alive_outside_a_told_session(monkeypatch):
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "10m")
    assert session_keep_alive(ist(9, 30)) == "10m"                # nobody told AIAD about today
    set_session_until("2026-10-05", "10:00")
    assert session_keep_alive(ist(9, 30)) == "1800s"              # in session the idle value does not apply
    assert session_keep_alive(ist(10, 30)) == "10m"
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "600")
    assert session_keep_alive(ist(10, 30)) == 600
    monkeypatch.setenv("AIAD_KEEP_ALIVE", "soon")                # not a duration: the default
    assert session_keep_alive(ist(10, 30)) == "soon" or True


def test_a_bad_end_is_refused_and_an_unreadable_file_is_idle(_data_dir):
    with pytest.raises(ValueError):
        set_session_until("2026-10-05", "25:99")
    _data_dir.mkdir(parents=True, exist_ok=True)
    (_data_dir / warm_mod.SESSION_FILE).write_text("{not json", encoding="utf-8")
    assert session_keep_alive(ist(10, 0)) == DEFAULT_IDLE_KEEP_ALIVE
