"""G8 (time-awareness audit, docs/designs/time-awareness-audit.md): the batch scheduler, the jobs loop, the session
recorder, the Kite blackout and data quality read the one session owner (shared.session) and fail closed on a day the
calendar cannot verify. Fixed clocks, fake executors; the test calendar holds 2026 only, so every 2027 day is UNKNOWN
(the live state from 1 Jan 2027 until NSE's 2027 list is added, audit F3)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest

import shared.session
from jobs import loop
from jobs import blackout
from jobs.jobs import IST, CONFIG_PATH, load_settings, night_hold_reason
from jobs.runner import DEFERRED, SUCCESS
from jobs.tests.test_batch_scheduler import Exec, at, job, runner, settings_for

THU_31_DEC = date(2026, 12, 31)          # the last verified trading day
MON_4_JAN = date(2027, 1, 4)             # an UNKNOWN weekday (no 2027 holiday list)
MUHURAT = date(2026, 11, 8)              # Sun, served special session: pre-open 14:05, F&O 14:20-15:40
HOLIDAY = date(2026, 11, 10)             # Tue, NSE holiday (config/market_calendar.json)
TEST_HOLIDAY = date(2026, 10, 20)        # Tue, a holiday in the runner tests' calendar (test_batch_scheduler.CALENDAR)
TUE = date(2026, 10, 27)


def ist(day: date, hh: int, mm: int) -> datetime:
    return datetime.combine(day, time(hh, mm), IST)


def night_job():
    return job("fetch", "mod.fetch", schedule={"after_close_minutes": 30, "hold": "night"}, catch_up="latest",
               kite_heavy=True)


# ── #9: the runner treats UNKNOWN as closed for work, open for holds ─────────────────────────────────────────────

def test_an_unknown_weekday_defers_the_night_chain_instead_of_running_it_into_the_session(tmp_path):
    """Old: the bool calendar made UNKNOWN 'closed', so no hold and no live window: the up-to-4 h backtest chain
    started at 10:00 on every 2027 weekday until the holiday list arrives."""
    s = settings_for(tmp_path, [night_job()])
    ex = Exec()
    _, outcomes, _ = runner(s, ex, ist(MON_4_JAN, 10, 0)).run()
    assert ex.calls == [] and [(o.session, o.status) for o in outcomes] == [("2026-12-31", DEFERRED)]


def test_unknown_days_keep_both_night_holds_and_say_why(tmp_path):
    s = settings_for(tmp_path, [night_job()])
    r = runner(s, Exec(), ist(MON_4_JAN, 8, 50))
    assert r.calendar.is_trading_day(MON_4_JAN) is None
    held = night_hold_reason(s, ist(MON_4_JAN, 8, 50), r.calendar.is_trading_day)
    assert held and "not verified" in held
    assert r.seconds_to_night_hold(ist(MON_4_JAN, 8, 50)) == 0.0          # old: None (no hold within 4 days)
    # the night before an UNKNOWN day: the next hold is known (old: None, so the night job had no stop time)
    before = r.seconds_to_night_hold(ist(MON_4_JAN, 2, 0))
    assert before == (ist(MON_4_JAN, 8, 45) - ist(MON_4_JAN, 2, 0)).total_seconds()


def test_the_live_window_is_quiet_since_pre_open_muhurat_and_unknown_included(tmp_path):
    r = runner(settings_for(tmp_path, [night_job()]), Exec(), ist(TUE, 10, 0))
    assert r.in_live_window(ist(TUE, 9, 0)) and not r.in_live_window(ist(TUE, 8, 59))   # pre-open (old: from 09:15)
    assert r.in_live_window(ist(MON_4_JAN, 10, 0))                                      # UNKNOWN: fail closed
    assert not r.in_live_window(ist(MUHURAT, 10, 0))                                    # old: True (09:15-15:40)
    assert r.in_live_window(ist(MUHURAT, 14, 5)) and not r.in_live_window(ist(MUHURAT, 15, 40))
    assert not r.in_live_window(ist(TEST_HOLIDAY, 10, 0))
    # from Thu 31 Dec 20:00 the window next opens at the start of Fri 1 Jan 2027 (UNKNOWN); old: None
    assert r.seconds_to_live_window(ist(THU_31_DEC, 20, 0)) == 4 * 3600
    assert r.seconds_to_live_window(ist(MUHURAT, 9, 0)) == 5 * 3600 + 5 * 60            # 14:05 pre-open


def test_a_heavy_catch_up_on_muhurat_morning_runs_and_one_in_its_session_waits(tmp_path):
    s = settings_for(tmp_path, [job("heavy", "mod.heavy", catch_up="latest", kite_heavy=True)])
    ex = Exec()
    _, outcomes, _ = runner(s, ex, ist(MUHURAT, 10, 0)).run()
    assert [o.status for o in outcomes] == [SUCCESS]                      # old: DEFERRED all morning
    (tmp_path / "b").mkdir()
    s2 = settings_for(tmp_path / "b", [job("heavy", "mod.heavy", catch_up="latest", kite_heavy=True)])
    _, outcomes, _ = runner(s2, Exec(), ist(MUHURAT, 14, 30)).run()
    assert [o.status for o in outcomes] == [DEFERRED] and "14:05-15:40" in outcomes[0].reason


def test_the_pre_open_guard_counts_back_from_the_days_own_open(tmp_path):
    s = settings_for(tmp_path, [night_job()], night_blackout_ist={"start": "15:00", "end": "15:45"})
    answer = shared.session.load().is_trading_day
    assert "before the 14:20 IST open" in night_hold_reason(s, ist(MUHURAT, 13, 55), answer)   # old: 09:15 rule
    assert night_hold_reason(s, ist(MUHURAT, 8, 50), answer) is None


# ── #5: one Kite blackout rule ────────────────────────────────────────────────────────────────────────────────────

def test_one_blackout_rule_for_the_fetch_and_the_night_hold():
    s = load_settings(CONFIG_PATH)
    for moment, held in ((ist(TUE, 8, 45), True), (ist(TUE, 15, 45), False), (ist(HOLIDAY, 10, 0), False),
                         (ist(MUHURAT, 13, 50), True), (ist(MON_4_JAN, 12, 0), True), (ist(date(2026, 10, 24), 12, 0), False)):
        assert blackout.active(moment, s.night_blackout_start, s.night_blackout_end) is held, moment
        assert blackout.active_now(moment) is held, moment                     # the fetch / user-strategy reading
        assert (night_hold_reason(s, moment, shared.session.load().is_trading_day) is not None) is held, moment


# ── #20 / item 3: the loop's day rule, anchors and the recorder window ───────────────────────────────────────────

def test_a_weekday_holiday_has_no_recorder_no_slots_and_no_day_hold():
    """Old: Mon-Fri rule: the recorder wrote a fake session log 08:50-15:35 and the day hold blocked catch-up."""
    state = loop.LoopState(started_at=ist(HOLIDAY, 7, 0), batch_on_start_done=True)
    actions = [a for m in range(9 * 60, 17 * 60) for a in loop.due_actions(ist(HOLIDAY, m // 60, m % 60), state)]
    assert "recorder" not in actions and "batch" not in actions and "ban_list" not in actions
    assert loop.day_held(ist(HOLIDAY, 10, 0)) is False


def test_an_unknown_weekday_keeps_the_hold_but_records_nothing():
    assert loop.day_held(ist(MON_4_JAN, 10, 0)) is True
    state = loop.LoopState(started_at=ist(MON_4_JAN, 8, 0), batch_on_start_done=True)
    assert "recorder" not in loop.due_actions(ist(MON_4_JAN, 9, 0), state)


def test_muhurat_moves_the_hold_and_the_recorder_window_with_its_era():
    day = loop.SCHEDULE.on(MUHURAT)
    assert day.day_hold_start == time(13, 50) and day.recorder == (time(13, 55), time(15, 40))
    assert day.batch_slots == (time(16, 0),)                              # T-2063: the after-close chain
    state = loop.LoopState(started_at=ist(MUHURAT, 8, 0), batch_on_start_done=True)
    assert "recorder" not in loop.due_actions(ist(MUHURAT, 8, 50), state)   # old: started 5 h early
    assert "recorder" in loop.due_actions(ist(MUHURAT, 13, 55), state)
    assert loop.day_held(ist(MUHURAT, 10, 0)) is False and loop.day_held(ist(MUHURAT, 13, 50)) is True


# ── item 4: a login re-runs a LOGIN_NEEDED job at once ────────────────────────────────────────────────────────────

def test_a_login_while_a_job_waits_for_it_starts_one_pass():
    """T-3568: the wake is a VERIFIED login while a job waits (old: the login file's change), once per
    LOGIN_WAKE_MINUTES."""
    state = loop.LoopState(started_at=ist(TUE, 17, 0), batch_on_start_done=True)
    state.batch_slots_done.update((TUE, slot) for slot in loop.SCHEDULE.on(TUE).batch_slots)
    assert "batch" not in loop.due_actions(ist(TUE, 20, 5), state, login_ready=False)   # waits, not verified yet
    assert "batch" in loop.due_actions(ist(TUE, 20, 6), state, login_ready=True)   # old: waited for 01:30
    assert state.batch_cause == "login"
    assert "batch" not in loop.due_actions(ist(TUE, 20, 7), state, login_ready=True)
    later = ist(TUE, 20, 6) + timedelta(minutes=loop.LOGIN_WAKE_MINUTES)
    assert "batch" in loop.due_actions(later, state, login_ready=True)   # still waiting after its pass: once more


def test_login_waiting_reads_open_login_needed_rounds(tmp_path):
    """Owner brief 10 Nov 2026: only a record the runner would run counts (jobs.eligibility): the latest due session of
    a catch_up latest job, inside its login window."""
    import json
    from jobs.eligibility import Planner
    planner = Planner(settings_for(tmp_path, [night_job()]))
    path = tmp_path / "state.json"
    later = (ist(TUE, 20, 0) + timedelta(hours=10)).isoformat()
    waiting = {"status": "FAILED", "failure_class": "LOGIN_NEEDED", "retry_until": later}
    path.write_text(json.dumps({"jobs": {"fetch": {"2026-10-27": waiting}}}))
    assert loop.login_waiting(path, ist(TUE, 20, 0), planner) is True
    assert loop.login_waiting(path, ist(TUE, 20, 0) + timedelta(hours=11), planner) is False
    assert loop.login_waiting(tmp_path / "missing.json", ist(TUE, 20, 0), planner) is False
    assert loop.login_waiting(path, ist(TUE, 20, 0), None) is False          # no readable config: the slots still run
    # an older session of a latest job is never run again (the 27 Oct session is the one due): it waits for nothing
    path.write_text(json.dumps({"jobs": {"fetch": {"2026-10-26": waiting}}}))
    assert loop.login_waiting(path, ist(TUE, 20, 0), planner) is False


# ── #20: the recorder itself ──────────────────────────────────────────────────────────────────────────────────────

def test_the_recorder_refuses_a_day_that_is_not_a_verified_session_and_stops_at_the_fo_close():
    from backtest.tools import live_session_recorder as rec
    stop, why = rec.plan(HOLIDAY, None)
    assert stop is None and "HOLIDAY" in why
    assert rec.plan(MON_4_JAN, None)[0] is None
    assert rec.plan(TUE, None) == (time(15, 40), None)                        # old default 15:35
    assert rec.plan(MUHURAT, None) == (time(15, 40), None)
    assert rec.plan(TUE, "15:30") == (time(15, 30), None)


def test_the_recorder_writes_no_log_on_a_holiday(tmp_path, monkeypatch):
    from backtest.tools import live_session_recorder as rec
    monkeypatch.setattr(rec, "_log_path", lambda day: pytest.fail("no session log on a holiday"))
    assert rec.main(["--date", HOLIDAY.isoformat()]) == rec.EXIT_NOT_A_SESSION


# ── item 7: the ban-list cutoff takes a schedule anchor ──────────────────────────────────────────────────────────

def test_ban_cutoff_accepts_an_anchor():
    from market_events.ban_retry import target_date
    trading = lambda d: d.weekday() < 5     # noqa: E731
    assert target_date(ist(TUE, 15, 59), trading, "CM_NONCAS.close+30m") == TUE
    assert target_date(ist(TUE, 16, 0), trading, "CM_NONCAS.close+30m") == TUE + timedelta(days=1)
    assert target_date(ist(TUE, 16, 0), trading, "16:00") == TUE + timedelta(days=1)


# ── #6: data quality uses the day's own open ─────────────────────────────────────────────────────────────────────

def test_a_muhurat_series_is_complete_and_its_bars_are_aligned():
    """Old: SESSION_OPEN 09:15 marked the Muhurat day INCOMPLETE (~305 'missing' bars from 09:15) and every 15-minute
    bar from 14:20 SUSPECT (misaligned to the 09:15 grid)."""
    from data_quality.validate import candle_quality, series_report
    bars = [ist(MUHURAT, 14, 20) + timedelta(minutes=15 * k) for k in range(4)]     # 14:20 .. 15:05 (CM_CAS to 15:15)
    report = series_report(bars, interval_minutes=15)
    assert report["by_session"][MUHURAT.isoformat()] == {"bars": 4, "missing": 0, "state": "VALID",
                                                         "first_missing": []}
    assert candle_quality(bars[0], 100, 101, 99, 100, 10, interval_minutes=15).state == "VALID"
    assert candle_quality(ist(MUHURAT, 10, 0), 100, 101, 99, 100, 10).state == "SUSPECT"      # outside its session
    regular = [ist(TUE, 9, 15) + timedelta(minutes=15 * k) for k in range(24)]           # 09:15 .. 15:00
    assert series_report(regular, interval_minutes=15)["by_session"][TUE.isoformat()]["state"] == "VALID"
