"""T-826: a Kite login saved before 07:35 IST today is inside Kite's morning token flush (16 Oct: a 06:12 login was
rejected by ~06:45, so every option quote failed). /health says so, from the session file's time only."""
from datetime import datetime, timedelta, timezone

from insight_data import api

IST = api.IST
NOW = datetime(2026, 10, 16, 8, 0, tzinfo=IST)


def test_a_login_before_0735_today_is_in_the_flush_window():
    early = api.login_timing(datetime(2026, 10, 16, 6, 12, tzinfo=IST), NOW)
    assert early["in_flush_window"] is True and "06:12" in early["detail"] and "after 07:35" in early["detail"]
    ok = api.login_timing(datetime(2026, 10, 16, 7, 40, tzinfo=IST), NOW)
    assert ok["in_flush_window"] is False and "07:40" in ok["detail"]
    yesterday = api.login_timing(datetime(2026, 10, 15, 6, 12, tzinfo=IST), NOW)
    assert yesterday["in_flush_window"] is False                      # an old session expires; the token state says so
    utc = api.login_timing(datetime(2026, 10, 16, 0, 42, tzinfo=timezone.utc), NOW)   # 06:12 IST written as UTC
    assert utc["in_flush_window"] is True and utc["saved_at"].startswith("2026-10-16T06:12")


def test_unknown_save_time_is_unknown_not_safe():
    out = api.login_timing(None, NOW)
    assert out["in_flush_window"] is None and out["saved_at"] is None


def test_session_saved_at_is_the_recorded_login_time_not_the_file_time(tmp_path, monkeypatch):
    """T-839 (16 Oct live): The server rewrote the session file on restart, so its mtime read 10:09 for a 07:39 login.
    The login time is the ZERODHA_LOGIN_AT line written at login; without it the time is unknown, never a guess."""
    f = tmp_path / "session.env"
    f.write_text("ZERODHA_ACCESS_TOKEN=SIMULATED\nZERODHA_LOGIN_AT=2026-10-16T02:09:00+00:00\n", encoding="utf-8")
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(f))
    assert api.session_saved_at() == datetime(2026, 10, 16, 2, 9, tzinfo=timezone.utc)
    f.write_text("ZERODHA_ACCESS_TOKEN=SIMULATED\n", encoding="utf-8")
    assert api.session_saved_at() is None   # fresh file, but no recorded login time: unknown
    monkeypatch.setenv("SERVER_KITE_ENV_FILE", str(tmp_path / "missing.env"))
    assert api.session_saved_at() is None
