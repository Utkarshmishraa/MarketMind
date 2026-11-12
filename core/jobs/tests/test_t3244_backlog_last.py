"""T-3244 (live 11-12 Nov 2026): the nightly research rules did not run on 11 Nov. near_atm_band (catch_up: each, ~40 min a
session) was new that evening with 11 older sessions due; the plan runs the oldest session first, so its backlog came ahead of
the newest session's night jobs (backtest_run, research_rules) and they did not run before the morning hold.

A job marked ``backlog_last`` keeps its newest session in chain order and runs its older sessions after the rest of the plan.
Fails on the old code: the band's older sessions are planned first. Test calendar, fixed clock, fake executor; no Kite, no Docker.
"""
from __future__ import annotations

from datetime import date

from jobs.eligibility import Planner
from jobs.jobs import CONFIG_PATH, load_settings
from jobs.tests.test_batch_scheduler import Exec, at, job, runner, settings_for

TUE, WED = date(2026, 10, 6), date(2026, 10, 7)   # trading days of the test calendar (Mon 5 Oct before them)


def _jobs(backlog_last: bool):
    return [job("band", "mod.band", catch_up="each", backlog_last=backlog_last),
            job("night_run", "mod.night", catch_up="latest"),
            job("summary", "mod.summary", catch_up="latest")]


def test_a_backlog_last_job_runs_its_older_sessions_after_the_newest_session_chain(tmp_path):
    s = settings_for(tmp_path, _jobs(True))
    plan = [(j.name, d.isoformat()) for j, d in Planner(s).plan(at(WED, "16:30"), {"jobs": {}})]
    newest = WED.isoformat()
    assert plan[:3] == [("band", newest), ("night_run", newest), ("summary", newest)], plan
    assert plan[3:] and all(name == "band" and day < newest for name, day in plan[3:])
    assert [day for _, day in plan[3:]] == sorted(day for _, day in plan[3:]), "the backlog itself stays oldest first"
    ex = Exec()
    runner(s, ex, at(WED, "16:30")).run()
    assert [name for name, _ in ex.calls][:3] == ["band", "night_run", "summary"]


def test_without_the_flag_the_order_is_unchanged_oldest_session_first(tmp_path):
    s = settings_for(tmp_path, _jobs(False))
    plan = [(j.name, d) for j, d in Planner(s).plan(at(WED, "16:30"), {"jobs": {}})]
    assert plan[0][0] == "band" and plan[0][1] < WED and plan[-1] == ("summary", WED)


def test_near_atm_band_is_the_backlog_last_job_in_the_live_config():
    jobs = {j.name: j for j in load_settings(CONFIG_PATH).jobs}
    assert jobs["near_atm_band"].backlog_last and jobs["near_atm_band"].catch_up == "each"
    assert not any(j.backlog_last for name, j in jobs.items() if name != "near_atm_band")
