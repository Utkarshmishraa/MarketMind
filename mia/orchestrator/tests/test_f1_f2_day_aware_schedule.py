"""F1 / F2 (time-awareness audit 24 Oct 2026, batch 3 G0).

F1: ``Schedule.window / open_time / close_time / era_for`` returned 09:00 / 09:15 / 15:30 on a Saturday, a holiday and
an UNKNOWN day, so any caller that did not also ask ``is_trading_day`` saw a session that day. They now answer None
on every day that is not a verified trading day; the times of the ERA are asked for explicitly (``era_of`` /
``any_day=True``).
F2: the batch scheduler's ``ExchangeCalendar.is_trading_day`` was ``MarketSessionEngine.is_market_open_today`` (a
bool: UNKNOWN -> False), so the night blackout hold failed OPEN on an unverified weekday. It is now market_schedule's
tri-state (None = UNKNOWN), and the hold reads ``is not False``."""
from __future__ import annotations

from datetime import date, datetime, time

import pytest

import market_schedule
from batch_scheduler.jobs import ExchangeCalendar, Settings, night_hold_reason
from orchestrator.session import MarketSessionEngine

IST = market_schedule.IST
SAT = date(2026, 10, 24)            # Saturday
HOLIDAY = date(2026, 11, 10)        # weekday NSE holiday (market_calendar.json 2026)
OPEN_DAY = date(2026, 10, 23)       # Friday, a trading day
MUHURAT = date(2026, 11, 8)         # Sunday special session (served)
UNKNOWN_DAY = date(2027, 1, 4)      # Monday in a year with no verified holiday list
HISTORIC = date(2025, 6, 2)         # Monday before the first verified calendar year (UNKNOWN, recorded bars exist)


@pytest.fixture()
def sched():
    return market_schedule.load()


@pytest.mark.parametrize("day", [SAT, HOLIDAY, UNKNOWN_DAY])
def test_session_times_are_none_on_a_day_without_a_verified_session(sched, day):
    assert sched.era_for(day) is None
    assert sched.window(day, "FO") is None
    assert sched.window(day, "CM_CAS", "preopen") is None
    assert sched.open_time(day, "CM_CAS") is None and sched.close_time(day, "FO") is None
    assert sched.session_minutes(day, "CM_CAS") is None and sched.trading_window(day) is None
    assert sched.day_bar_end(day) is None and sched.official_close_known_at(day, "CM_CAS") is None
    assert sched.minutes_before_close(day, "CM_CAS", 30) is None and sched.last_bar_open(day, "FO") is None
    assert sched.in_continuous(datetime.combine(day, time(11, 0), IST), "FO") is False
    assert market_schedule.session_open_at(day) is None


def test_trading_days_keep_their_session_times(sched):
    assert sched.window(OPEN_DAY, "FO") == (time(9, 15), time(15, 40))
    assert sched.in_continuous(datetime.combine(OPEN_DAY, time(11, 0), IST), "FO") is True
    # the served Muhurat special session answers with its OWN windows (not 09:15)
    assert sched.era_for(MUHURAT).special is True
    assert sched.open_time(MUHURAT, "CM_CAS") == sched.era_of(MUHURAT).segments["CM_CAS"]["continuous"][0]
    assert sched.open_time(MUHURAT, "CM_CAS") != time(9, 15)


@pytest.mark.parametrize("day", [SAT, HOLIDAY, UNKNOWN_DAY, HISTORIC])
def test_era_times_are_explicit(sched, day):
    """``era_of`` / ``any_day``: the era's timings of a date (replays of recorded bars, contract instants, fetch bounds,
    config times): unchanged from before F1."""
    assert sched.era_of(day) is not None
    assert sched.era_for(day, any_day=True) is sched.era_of(day)
    assert sched.open_time(day, "CM_CAS", any_day=True) == time(9, 15)
    assert sched.session_minutes(day, "CM_CAS", any_day=True) in (360, 375)
    assert market_schedule.session_open_at(day, any_day=True) == datetime.combine(day, time(9, 15), IST)
    assert market_schedule.fetch_start(day) == datetime.combine(day, time(9, 15), IST)
    assert market_schedule.resolve_time("CM_CAS.open", day, sched) == time(9, 15)   # a config time: era
    assert market_schedule.option_expiry_at(day, sched).time() == sched.era_of(day).index_option_expiry_instant


def test_day_state_is_unchanged_by_the_day_aware_lookups(sched):
    """status() reads the era of the date (no recursion through era_for): the states stay WEEKEND / HOLIDAY / UNKNOWN."""
    assert [sched.day_state(d) for d in (SAT, HOLIDAY, OPEN_DAY, MUHURAT, UNKNOWN_DAY)] == [
        market_schedule.WEEKEND, market_schedule.HOLIDAY, market_schedule.OPEN, market_schedule.OPEN,
        market_schedule.UNKNOWN]


def test_bars_on_a_weekend_are_a_contradiction_with_the_day_state(sched):
    out = sched.check_observed([{"symbol": "X", "segment": "FO", "date": SAT, "last_bar_open": "15:39"}])
    assert out[0]["code"] == "DATA_CONTRADICTS_SCHEDULE" and out[0]["day_state"] == market_schedule.WEEKEND
    assert "no verified session" in out[0]["reason"]


def test_engine_session_times_raise_off_session_but_give_the_era_on_request():
    engine = MarketSessionEngine()
    with pytest.raises(ValueError):
        engine.session_open_time(SAT)
    assert engine.session_open_time(SAT, any_day=True) == datetime.combine(SAT, time(9, 15), IST)
    assert engine.is_market_open_today(UNKNOWN_DAY) is False and engine.trading_day(UNKNOWN_DAY) is None


# ---- F2 ---------------------------------------------------------------------------------------------------------
def _calendar(tmp_path):
    src = market_schedule.DEFAULT_PATH.parent / "market_calendar.json"
    path = tmp_path / "market_calendar.json"
    path.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
    return ExchangeCalendar(path)


def test_exchange_calendar_is_the_tri_state(tmp_path):
    cal = _calendar(tmp_path)
    assert cal.is_trading_day(OPEN_DAY) is True
    assert cal.is_trading_day(SAT) is False and cal.is_trading_day(HOLIDAY) is False
    assert cal.is_trading_day(MUHURAT) is True
    assert cal.is_trading_day(UNKNOWN_DAY) is None          # was False: UNKNOWN became "closed"
    assert cal.verified(OPEN_DAY) is True and cal.verified(UNKNOWN_DAY) is False
    assert not hasattr(cal, "answer")                        # one answer, no duplicate method


def test_night_blackout_holds_on_an_unknown_weekday(tmp_path):
    """Fails on the old bool calendar: UNKNOWN Mon 4 Jan 2027 11:00 was "not a trading day", so no blackout hold and a
    heavy night job could start in the session."""
    cal = _calendar(tmp_path)
    settings = Settings(state_file=tmp_path / "s.json", calendar_file=tmp_path / "market_calendar.json")
    at = datetime.combine(UNKNOWN_DAY, time(11, 0), IST)
    assert night_hold_reason(settings, at, cal.is_trading_day) is not None
    assert night_hold_reason(settings, datetime.combine(SAT, time(11, 0), IST), cal.is_trading_day) is None


def test_recent_trading_days_skip_unknown_days(tmp_path):
    cal = _calendar(tmp_path)
    days = cal.recent_days(date(2027, 1, 6), 3, trading_only=True, lookback_days=10)
    assert all(d.year == 2026 for d in days)                  # nothing runs for a guessed 2027 session
    assert days[-1] == date(2026, 12, 31)


def test_chart_ttl_on_a_weekend_waits_for_the_next_session():
    """F1 caller: a Saturday daily chart kept 60 s (refetched all weekend) once Saturday had no session times."""
    from orchestrator.http_perf import chart_ttl_seconds
    sat = datetime.combine(SAT, time(11, 0), IST)
    assert chart_ttl_seconds("day", sat) == 86400.0
    assert chart_ttl_seconds("5m", sat) == 86400.0
    fri = datetime.combine(OPEN_DAY, time(11, 2), IST)
    assert chart_ttl_seconds("5m", fri) == pytest.approx(3 * 60 + 3.0)


def test_settled_since_is_set_only_once_the_bars_are_final(sched):
    """bars_final_at right after the F&O close (15:41) is already the FUTURE instant 15:45; settled_since says None
    until it has passed (G1: "bars final" means set AND <= now)."""
    def at(h, m):
        return datetime.combine(OPEN_DAY, time(h, m), IST)
    assert market_schedule.bars_final_at(at(15, 41), sched) == at(15, 45)
    assert market_schedule.settled_since(at(15, 41), sched) is None
    assert market_schedule.settled_since(at(15, 45), sched) == at(15, 45)
    assert market_schedule.settled_since(at(15, 50), sched, day_bars=True) is None     # CM post-close to 16:00
    assert market_schedule.settled_since(at(16, 5), sched, day_bars=True) == at(16, 5)
    assert market_schedule.settled_since(at(11, 0), sched) is None                       # in session
    assert market_schedule.settled_since(datetime.combine(SAT, time(11, 0), IST), sched) == at(15, 45)
    assert market_schedule.settled_since(datetime.combine(UNKNOWN_DAY, time(11, 0), IST), sched) is None
