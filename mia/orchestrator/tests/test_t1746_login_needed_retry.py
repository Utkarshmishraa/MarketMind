"""T-1746 (24 Oct 2026, from T-1739): a night job that stopped on a dead Kite login (exit 77) runs again at the next
batch pass inside its window, weekend night passes included, once the owner has logged in.

Before: exit 77 was a TRANSIENT failure with the 15 / 60 minute back-off; after two more passes the round stopped
"until the next session", so Fri 23 Oct's night fetch would only have run again on Tue 27 Oct 01:30 although the owner
could log in on Saturday. Now it is LOGIN_NEEDED: no back-off pass used, no timer (no next_attempt_at), every later
pass until the window ends runs it. Fake clock, fake executor, test calendar (Thu 15 - Wed 21 Oct 2026, Tue 20 Oct a
holiday); no Kite call, no credentials."""
from __future__ import annotations

import json
from datetime import date, datetime

from batch_scheduler import retry_policy
from batch_scheduler.loop import earliest_retry
from batch_scheduler.runner import FAILED, SUCCESS, Runner
from orchestrator.tests.test_batch_scheduler import Exec, at, job, runner, settings_for
from replay_lab.kite_session import EXIT_KITE_SESSION

BLACKOUT = {"start": "08:45", "end": "15:45", "weekdays": [0, 1, 2, 3, 4]}
FRI, SAT, SUN, MON = (date(2026, 10, d) for d in (16, 17, 18, 19))
DEAD = (EXIT_KITE_SESSION, f"exit code {EXIT_KITE_SESSION}")


def night_settings(tmp_path):
    fetch = job("fetch", "mod.fetch", schedule={"at_ist": "01:30", "for": "previous_session"}, catch_up="latest",
                kite_heavy=True)
    return settings_for(tmp_path, [fetch], night_blackout_ist=BLACKOUT)


def record(tmp_path, session=FRI):
    return json.loads((tmp_path / "state.json").read_text())["jobs"]["fetch"][session.isoformat()]


def test_a_dead_login_is_login_needed_with_no_timer_and_a_window(tmp_path):
    s = night_settings(tmp_path)
    _, outcomes, _ = runner(s, Exec([DEAD]), at(SAT, "01:30")).run()
    o = outcomes[0]
    assert o.status == FAILED and o.failure_class == retry_policy.LOGIN_NEEDED
    assert o.next_attempt_at is None and not o.stopped                      # no timer, not stopped
    # the window of Friday's night job runs to the next market-day hold: Mon 19 Oct 08:45 IST
    assert datetime.fromisoformat(o.retry_until) == at(MON, "08:45")
    assert "after you log in" in o.retry_status and o.passes == 0          # no back-off pass used
    assert earliest_retry(tmp_path / "state.json") is None                 # the loop starts no extra pass for it


def test_it_runs_again_at_each_later_pass_through_the_weekend_until_it_succeeds(tmp_path):
    s = night_settings(tmp_path)
    ex = Exec([DEAD, DEAD, DEAD, (0, None)])
    for now in (at(SAT, "01:30"), at(SAT, "01:45"), at(SAT, "02:45")):   # old back-off passes: all still dead
        runner(s, ex, now).run()
    assert record(tmp_path)["stopped"] is False
    # Sunday's night pass after the owner's Saturday login: the old code had stopped the round after three passes
    _, outcomes, _ = runner(s, ex, at(SUN, "01:30")).run()
    assert len(ex.calls) == 4 and [(o.session, o.status) for o in outcomes] == [(FRI.isoformat(), SUCCESS)]


def test_after_its_window_the_round_waits_for_the_next_session(tmp_path):
    s = night_settings(tmp_path)
    runner(s, Exec([DEAD]), at(SAT, "01:30")).run()
    rec = record(tmp_path)
    assert Runner.runnable(rec, at(SUN, "22:00"), FRI) is True
    assert Runner.runnable(rec, at(MON, "08:45"), FRI) is False            # the hold began: window over
    assert Runner.runnable(rec, at(MON, "08:45"), MON) is True             # a newer session starts a new round


def test_a_dead_login_is_still_an_incident_and_never_retried_inside_the_pass(tmp_path):
    s = night_settings(tmp_path)
    events, ex = [], Exec([DEAD, DEAD])
    runner(s, ex, at(SAT, "01:30"), events=events).run()
    assert len(ex.calls) == 1                                                # no in-run retry: a token cannot heal
    failed = [f for e, f in events if e == "batch_job_failed"]
    assert failed and failed[0]["severity"] == "INCIDENT" and failed[0]["failure_class"] == retry_policy.LOGIN_NEEDED
