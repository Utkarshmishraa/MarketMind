"""T-4238: the watch window is the session owner's (shared.session): cash open + the margin to cash close - the margin on a verified
trading day; a holiday, a weekend or an unverified day has none; the after-day step waits for the day's final bars."""
from datetime import date, datetime, timezone

import pytest
from tests.channel_synth import IST, at, clock  # noqa: F401 (fixture)

from aiad.channel_watch import window


def test_the_window_is_the_cash_open_plus_five_to_the_cash_close_minus_five(clock):
    start, end = clock.window(date(2026, 11, 19))
    assert (start.hour, start.minute, end.hour, end.minute) == (9, 20, 15, 25) and start.tzinfo is not None
    assert start == clock.session_open(date(2026, 11, 19)).replace(minute=20)
    assert end == clock.schedule.at(date(2026, 11, 19), clock.schedule.close_time(date(2026, 11, 19), "FO")).replace(minute=25)


def test_a_holiday_a_weekend_and_a_day_beyond_the_verified_calendar_have_no_window(clock):
    assert clock.window(date(2026, 11, 10)) is None      # Tuesday, NSE holiday
    assert clock.window(date(2026, 11, 21)) is None      # Saturday
    assert clock.window(date(2031, 6, 2)) is None        # not verified: fails closed


def test_in_window_is_true_inside_and_false_on_either_edge_outside(clock):
    assert not clock.in_window(at(9, 19, 59))
    assert clock.in_window(at(9, 20))
    assert clock.in_window(at(15, 24, 59))
    assert not clock.in_window(at(15, 25))
    assert not clock.in_window(at(9, 30, day=date(2026, 11, 10)))     # holiday, same clock time
    assert clock.in_window(datetime(2026, 11, 19, 4, 0, tzinfo=timezone.utc))       # 09:30 IST, given in UTC


def test_the_two_edges_are_session_owner_anchors_and_a_bad_value_falls_back(clock, monkeypatch):
    monkeypatch.setenv("AIAD_CHANNEL_WINDOW_START", "CM_CAS.open+10m")
    monkeypatch.setenv("AIAD_CHANNEL_WINDOW_END", "FO.close-20m")
    start, end = clock.window(date(2026, 11, 19))
    assert (start.minute, end.hour, end.minute) == (25, 15, 20)
    monkeypatch.setenv("AIAD_CHANNEL_WINDOW_START", "09:30")           # a clock time is not an anchor: ignored
    monkeypatch.setenv("AIAD_CHANNEL_WINDOW_END", "not an anchor")
    assert clock.window(date(2026, 11, 19)) == (at(9, 20), at(15, 25))


def test_the_days_bars_are_final_only_after_the_owners_quiet_rule(clock):
    assert clock.bars_final(at(15, 40)) is None                       # still inside the F&O session
    assert clock.bars_final(at(15, 42)) is None                       # closed, not yet settled
    late = clock.bars_final(at(16, 30))
    assert late == date(2026, 11, 19)
    assert clock.bars_final(at(11, 0)) is None


def test_minutes_since_open_and_sessions_to_expiry_come_from_the_owner(clock):
    assert window.minutes_since_open(clock, at(9, 36)) == 21
    assert window.minutes_since_open(clock, at(9, 36, day=date(2026, 11, 21))) is None
    assert clock.sessions_to(date(2026, 11, 19), date(2026, 11, 25)) == 3       # Fri, Mon, then Wed: Tue 24 Nov is a holiday
    assert clock.previous_day(date(2026, 11, 19)) == date(2026, 11, 18)


def test_without_the_session_owner_the_clock_says_so(monkeypatch):
    import builtins
    real = builtins.__import__

    def refuse(name, *a, **k):
        if name == "shared":
            raise ImportError("no shared")
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", refuse)
    with pytest.raises(window.CalendarUnavailable):
        window.Clock()
