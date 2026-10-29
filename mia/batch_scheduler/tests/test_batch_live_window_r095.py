"""R-095: on-boot / Persistent catch-up inside the live session must DEFER Kite-heavy jobs (fake clock, fake executor)."""
from __future__ import annotations

import json
from datetime import date

from batch_scheduler.runner import DEFERRED, EXIT_OK, SUCCESS
from batch_scheduler.tests.test_batch_scheduler import Exec, at, job, runner, settings_for

HEAVY = dict(kite_heavy=True)


def jobs():
    return [job("light", "mod.light", catch_up="each"), job("heavy", "mod.heavy", catch_up="each", **HEAVY)]


def run_at(tmp_path, day, hhmm):
    tmp_path.mkdir(parents=True, exist_ok=True)
    ex = Exec()
    code, outcomes, _ = runner(settings_for(tmp_path, jobs()), ex, at(day, hhmm)).run()
    return code, outcomes, ex


def test_boot_at_1030_on_trading_day_defers_heavy_only(tmp_path):
    code, outcomes, ex = run_at(tmp_path, date(2026, 10, 6), "10:30")   # Tue 6 Oct, open
    status = {(o.job, o.session): o.status for o in outcomes}
    assert code == EXIT_OK
    assert status[("light", "2026-10-05")] == SUCCESS and status[("heavy", "2026-10-05")] == DEFERRED
    assert all(name == "light" for name, _ in ex.calls)            # the heavy job never reached the executor
    reason = next(o.reason for o in outcomes if o.status == DEFERRED)
    assert "deferred until after the close" in reason
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["jobs"]["heavy"]["2026-10-05"]["status"] == DEFERRED


def test_deferred_job_runs_after_the_close(tmp_path):
    s = settings_for(tmp_path, jobs())
    ex = Exec()
    runner(s, ex, at(date(2026, 10, 6), "10:30")).run()
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "16:00")).run()
    assert code == EXIT_OK
    assert ("heavy", ()) in ex.calls
    assert {o.status for o in outcomes if o.job == "heavy"} == {SUCCESS}


def test_boot_at_1600_runs_everything(tmp_path):
    code, outcomes, ex = run_at(tmp_path, date(2026, 10, 6), "16:00")
    assert code == EXIT_OK and DEFERRED not in {o.status for o in outcomes}
    assert {n for n, _ in ex.calls} == {"light", "heavy"}


def test_window_edges(tmp_path):
    # T-360 (RV R-28): the live window ends at the F&O close of the day's schedule era: 15:40 since 3 Aug 2026 (F&O
    # trades 15:30-15:40, so Kite-heavy jobs still wait), 15:30 before. G8 #9: it opens at the 09:00 pre-open
    # (market_schedule.quiet_since: quotes move from then), not at a fixed 09:15.
    for hhmm, deferred in (("08:59", False), ("09:00", True), ("09:14", True), ("15:29", True), ("15:30", True),
                           ("15:39", True), ("15:40", False)):
        _, outcomes, _ = run_at(tmp_path / hhmm.replace(":", ""), date(2026, 10, 6), hhmm)
        assert (DEFERRED in {o.status for o in outcomes}) is deferred, hhmm
    for hhmm, deferred in (("15:29", True), ("15:30", False)):          # pre-CAS era session (Thu 30 Jul 2026)
        _, outcomes, _ = run_at(tmp_path / ("jul" + hhmm.replace(":", "")), date(2026, 7, 30), hhmm)
        assert (DEFERRED in {o.status for o in outcomes}) is deferred, hhmm


def test_weekend_and_holiday_are_not_live(tmp_path):
    for name, day in (("sat", date(2026, 10, 10)), ("hol", date(2026, 10, 20))):   # Sat; NSE holiday (test calendar)
        code, outcomes, ex = run_at(tmp_path / name, day, "10:30")
        assert code == EXIT_OK and DEFERRED not in {o.status for o in outcomes}, name
        assert any(n == "heavy" for n, _ in ex.calls), name


def test_forced_session_keeps_the_market_hours_guard_for_heavy_jobs(tmp_path):
    """T-1307: a forced backtest ran 09:11-10:07 and slowed the Desk to 7 s p50; --force no longer lifts the guard."""
    s = settings_for(tmp_path, jobs())
    ex = Exec()
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "10:30")).run(only={"heavy"}, force_session=date(2026, 10, 5))
    assert [o.status for o in outcomes] == [DEFERRED] and ex.calls == []
    assert "--allow-market-hours" in outcomes[0].reason and "slows the Desk" in outcomes[0].reason


def test_forced_light_job_and_after_close_heavy_job_still_run(tmp_path):
    s = settings_for(tmp_path, jobs())
    ex = Exec()
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "10:30")).run(only={"light"}, force_session=date(2026, 10, 5))
    assert [o.status for o in outcomes] == [SUCCESS]
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "16:00")).run(only={"heavy"}, force_session=date(2026, 10, 5))
    assert [o.status for o in outcomes] == [SUCCESS]


def test_a_refused_forced_heavy_run_keeps_the_sessions_success(tmp_path):
    """Review 23 Oct: the forced run's DEFERRED outcome overwrote the session's earlier SUCCESS in the state file."""
    s = settings_for(tmp_path, jobs())
    ex = Exec()
    runner(s, ex, at(date(2026, 10, 5), "16:00")).run(only={"heavy"}, force_session=date(2026, 10, 5))
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["jobs"]["heavy"]["2026-10-05"]["status"] == SUCCESS
    _, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "10:30")).run(only={"heavy"}, force_session=date(2026, 10, 5))
    assert [o.status for o in outcomes] == [DEFERRED]                    # still refused and reported
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["jobs"]["heavy"]["2026-10-05"]["status"] == SUCCESS     # old: DEFERRED


def test_allow_market_hours_runs_a_forced_heavy_job_and_logs_it(tmp_path):
    s = settings_for(tmp_path, jobs())
    ex, events = Exec(), []
    r = runner(s, ex, at(date(2026, 10, 6), "10:30"))
    r.emit = lambda e, **f: events.append(e)
    _, outcomes, _ = r.run(only={"heavy"}, force_session=date(2026, 10, 5), allow_market_hours=True)
    assert [o.status for o in outcomes] == [SUCCESS] and "batch_market_hours_override" in events


def test_code_review_12_an_override_that_ends_after_the_window_is_still_logged(tmp_path):
    """Code review 23 Oct #12: the window was checked AFTER the job, so a forced heavy job that started 15:20 with
    --allow-market-hours and ended 15:50 was never logged as an override."""
    from batch_scheduler.runner import Runner
    s = settings_for(tmp_path, jobs())
    clock, events = [at(date(2026, 10, 6), "15:20")], []

    def slow_exec(job_, argv, timeout):
        clock[0] = at(date(2026, 10, 6), "15:50")              # the job ran for 30 minutes
        return 0, None
    r = Runner(s, executor=slow_exec, module_check=lambda m: (True, None), sleep=lambda x: None,
               clock=lambda: clock[0], emit=lambda e, **f: events.append(e))
    _, outcomes, _ = r.run(only={"heavy"}, force_session=date(2026, 10, 5), allow_market_hours=True)
    assert [o.status for o in outcomes] == [SUCCESS] and "batch_market_hours_override" in events


def test_parse_marks_and_defaults(tmp_path):
    s = settings_for(tmp_path, jobs())
    assert [j.kite_heavy for j in s.jobs] == [False, True]
    assert s.live_window_end_spec == "FO.close"      # T-360: schedule anchor
    assert not hasattr(s, "live_window_start")       # G8 #9: the start is market_schedule's, no setting of its own
    assert s.live_end_on(date(2026, 10, 6)).strftime("%H:%M") == "15:40"
    assert s.live_end_on(date(2026, 7, 30)).strftime("%H:%M") == "15:30"
