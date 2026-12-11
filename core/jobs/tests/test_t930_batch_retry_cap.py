"""T-930: a FAILED batch job is not re-run on every scheduler pass.

Live state 16-17 Oct 2026 (scheduler container): scoreboard and backtest_run for session 2026-10-16 reached 19 and 18
attempts - every pass (4 timer slots plus an on-start run after each of 11 container restarts) re-ran the failed job
with its full in-run retries, although scoreboard failed on a read-only folder and backtest_run on a missing catalogue.
On the old code each test below fails: the job is run on every pass, permanent or not, with no cap and no back-off.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time

from jobs import retry_policy
from jobs.jobs import IST, Job, parse_config
from jobs.runner import FAILED, SUCCESS, Runner, subprocess_executor

CALENDAR = {"schema_version": 1, "exchange": "NSE", "year": 2026, "sources": ["test"],
            "holidays": ["2026-10-02", "2026-10-20"], "special_sessions_pending_times": []}
MON, TUE = date(2026, 10, 5), date(2026, 10, 6)
READ_ONLY = ("Traceback (most recent call last):\n  File \"scoreboard.py\", line 9, in main\n"
             "OSError: [Errno 30] Read-only file system: '/app/mia/replay_lab/data/scoreboard'\n")
CATALOGUE = "Traceback (most recent call last):\nValueError: No current NFO catalogue entry for NIFTY; cannot scale\n"


def settings_for(tmp_path, jobs, **extra):
    (tmp_path / "cal.json").write_text(json.dumps(CALENDAR))
    raw = {"settings": {"state_file": str(tmp_path / "state.json"), "calendar_file": str(tmp_path / "cal.json"),
                        "recovery_sessions": 3, "retry_delay_seconds": 0, **extra}, "jobs": jobs}
    return parse_config(raw)


def job(name="a", **kw):
    return {"name": name, "module": f"mod.{name}", "schedule": {"after_close_minutes": 30}, **kw}


class Exec:
    """Fails every time with the given result (2-tuple like the old executor, or 3-tuple with stderr)."""

    def __init__(self, result):
        self.calls, self.result = [], result

    def __call__(self, job, argv, timeout):
        self.calls.append((job.name, tuple(argv)))
        return self.result


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def run(settings, ex, now, events=None):
    return Runner(settings, executor=ex, module_check=lambda m: (True, None), sleep=lambda s: None,
                  clock=lambda: now, emit=(lambda e, **f: events.append((e, f))) if events is not None
                  else (lambda e, **f: None)).run()


# Monday evening, the night, Tuesday morning restarts: the passes of 16-17 Oct, all for Monday's session.
PASSES = [at(MON, t) for t in ("16:05", "16:20", "17:05", "17:20", "18:30", "20:00", "21:05", "22:00", "23:55")] + \
         [at(TUE, t) for t in ("06:00", "08:00", "11:00")]


def state(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())


def test_permanent_failure_runs_once_per_session_across_many_passes(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1)])
    ex, events = Exec((1, "exit code 1", READ_ONLY)), []
    for now in PASSES:
        run(s, ex, now, events)
    assert len(ex.calls) == 1                         # old code: 2 per pass = 24 for one session
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert rec["status"] == FAILED and rec["attempts"] == 1 and rec["stopped"] is True
    assert rec["failure_class"] == "PERMANENT" and rec["next_attempt_at"] is None
    assert "Read-only file system" in rec["reason"]
    assert "stopped after 1 attempt(s): permanent failure (read-only file system)" in rec["retry_status"]
    assert "will try again next session" in rec["retry_status"]
    incidents = [f for e, f in events if e == "batch_job_failed"]
    assert len(incidents) == 1 and incidents[0]["severity"] == "INCIDENT" and incidents[0]["stopped"] is True


def test_declared_config_error_exit_code_stops_at_once(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1, config_error_exit_codes=[2])])
    ex = Exec((2, "exit code 2"))
    for now in PASSES:
        run(s, ex, now)
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert len(ex.calls) == 1 and rec["failure_class"] == "PERMANENT"
    assert "configuration error (exit code 2)" in rec["retry_status"]


def test_transient_failure_retries_with_back_off_and_stops_at_the_cap(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1)])
    ex = Exec((1, "exit code 1"))                    # e.g. backtest_run's catalogue ValueError: not a permanent class
    run(s, ex, at(MON, "16:05"))
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert len(ex.calls) == 2 and rec["next_attempt_at"] == at(MON, "16:20").isoformat()
    assert rec["failure_class"] == "TRANSIENT" and "will try again at about 05 Oct 16:20 IST" in rec["retry_status"]
    run(s, ex, at(MON, "16:10"))                     # back-off not over: not run
    assert len(ex.calls) == 2
    run(s, ex, at(MON, "16:20"))                     # 1st later pass: one attempt, next back-off 60 min
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert len(ex.calls) == 3 and rec["next_attempt_at"] == at(MON, "17:20").isoformat()
    for now in PASSES[2:]:                           # 17:05 too early, 17:20 last pass, then stopped
        run(s, ex, now)
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert len(ex.calls) == 4 and rec["attempts"] == 4 and rec["stopped"] is True    # old code: 24
    assert rec["retry_status"] == "stopped after 4 attempt(s): retry limit reached; will try again next session"
    assert rec["reason"] == "exit code 1"


def test_transient_failure_that_heals_on_a_back_off_pass_succeeds(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=0)])
    ex = Exec((1, "exit code 1"))
    run(s, ex, at(MON, "16:05"))
    ex.result = (0, None)
    run(s, ex, at(MON, "16:21"))
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert rec["status"] == SUCCESS and rec["attempts"] == 2 and len(ex.calls) == 2


def test_a_new_session_starts_fresh(tmp_path):
    s = settings_for(tmp_path, [job("latest_job", catch_up="latest", max_retries=1, config_error_exit_codes=[2]),
                                job("each_job", catch_up="each", max_retries=0, args=["{session}"],
                                    config_error_exit_codes=[2])])
    ex = Exec((2, "exit code 2"))
    for now in PASSES:
        run(s, ex, now)
    # recovery_sessions=3: Thu 1 Oct, Fri... (2 Oct holiday) -> 30 Sep, 1 Oct, 5 Oct; each stopped after one try
    monday = list(ex.calls)
    assert monday.count(("latest_job", ())) == 1
    assert sorted(a for n, a in monday if n == "each_job") == [("2026-09-30",), ("2026-10-01",), ("2026-10-05",)]
    ex.calls.clear()
    run(s, ex, at(TUE, "16:05"))                     # Tuesday's session is due: a new round for every session
    run(s, ex, at(TUE, "20:00"))                     # ... and only one
    assert ex.calls.count(("latest_job", ())) == 1
    assert sorted(a for n, a in ex.calls if n == "each_job") == [("2026-10-01",), ("2026-10-05",), ("2026-10-06",)]
    rec = state(tmp_path)["jobs"]["latest_job"]["2026-10-06"]
    assert rec["attempts"] == 1 and rec["round_session"] == "2026-10-06"


def test_force_session_always_runs_a_stopped_job(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=0, config_error_exit_codes=[2])])
    ex = Exec((2, "exit code 2"))
    run(s, ex, at(MON, "16:05"))
    run(s, ex, at(MON, "16:50"))                     # stopped: a pass does not re-run it
    assert len(ex.calls) == 1
    Runner(s, executor=ex, module_check=lambda m: (True, None), sleep=lambda s: None,
           clock=lambda: at(MON, "17:00"), emit=lambda e, **f: None).run(only={"a"}, force_session=MON)
    assert len(ex.calls) == 2


def test_classification_and_redaction():
    assert retry_policy.classify(1, READ_ONLY) == ("PERMANENT", "read-only file system")
    assert retry_policy.classify(1, "PermissionError: [Errno 13] Permission denied: 'x'")[0] == "PERMANENT"
    assert retry_policy.classify(1, "ModuleNotFoundError: No module named 'x'")[0] == "PERMANENT"
    assert retry_policy.classify(2, "usage: prog [-h]\nprog: error: unrecognized arguments: --x\n")[0] == "PERMANENT"
    assert retry_policy.classify(1, CATALOGUE) == ("TRANSIENT", None)
    assert retry_policy.classify(None, READ_ONLY)[0] == "TRANSIENT"     # a timeout is never permanent
    assert retry_policy.classify(2, "", (2,))[0] == "PERMANENT"
    line = retry_policy.last_error_line("x\nRuntimeError: bad access_token=abcd1234 key " + "Z" * 40 + "\n")
    assert "abcd1234" not in line and "Z" * 40 not in line and line.startswith("RuntimeError:")


def test_real_executor_keeps_the_stderr_tail(tmp_path, monkeypatch):
    (tmp_path / "t930_fail_mod.py").write_text("raise OSError(30, 'Read-only file system')\n")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    code, reason, tail = subprocess_executor(Job(name="x", module="t930_fail_mod"), [], 60)
    assert code == 1 and reason == "exit code 1" and "Read-only file system" in tail
    assert retry_policy.classify(code, tail)[0] == "PERMANENT"


def test_loop_starts_one_pass_when_a_back_off_retry_is_due(tmp_path):
    from jobs.eligibility import Planner, RetryWake
    from jobs.loop import LoopState, due_actions, earliest_retry
    st = LoopState()
    due_actions(at(MON, "16:00"), st)                 # loop already running; the 16:00 slot ran
    due_actions(at(MON, "16:20"), st)                 # ... and the 16:20 slot
    retry = RetryWake(at(MON, "16:40"), "a", "2026-10-05")
    assert "batch" not in due_actions(at(MON, "16:39"), st, retry)
    assert "batch" in due_actions(at(MON, "16:40"), st, retry)
    assert st.batch_cause == f"retry a@2026-10-05 (due {retry.at.isoformat()})"
    assert "batch" not in due_actions(at(MON, "16:41"), st, retry)       # once per recorded retry time
    held = LoopState()
    due_actions(at(TUE, "07:00"), held)
    assert "batch" not in due_actions(at(TUE, "10:00"), held, RetryWake(at(TUE, "09:00"), "a", "2026-10-05"))
    # market hours: the 16:00 slot runs it
    s = settings_for(tmp_path, [job(catch_up="each")])
    (tmp_path / "state.json").write_text(json.dumps({"jobs": {"a": {
        "2026-10-05": {"status": "FAILED", "next_attempt_at": retry.at.isoformat(), "stopped": False},
        "2026-10-01": {"status": "FAILED", "next_attempt_at": at(MON, "16:10").isoformat(), "stopped": True}}}}))
    assert earliest_retry(tmp_path / "state.json", Planner(s), at(MON, "16:30")) == retry   # the stopped one never
    assert earliest_retry(tmp_path / "missing.json", Planner(s), at(MON, "16:30")) is None


def test_operations_status_says_stopped_and_when_it_tries_again(tmp_path):
    from ideas.batch_health import build_snapshot
    from jobs.scheduler_view import view_of
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1)])
    run(s, Exec((1, "exit code 1", READ_ONLY)), at(MON, "16:05"))
    snap = build_snapshot(settings=view_of(s, MON), state=state(tmp_path), events_config={}, source_status=[],
                          ban_loaded=lambda d: True, is_trading_day=lambda d: False, today=MON,
                          observed_at=at(MON, "16:30"))
    alert = next(a for a in snap["alerts"] if a["kind"] == "BATCH_JOB_FAILED")
    assert alert["severity"] == "INCIDENT" and alert["retry_stopped"] is True
    assert "stopped after 1 attempt(s)" in alert["reason"] and "next session" in alert["message"]
    assert "It is retried on the next run" not in alert["message"]


def test_an_old_failed_session_is_given_up_after_three_rounds(tmp_path):
    """T-4393: a `catch_up: each` job started every old failed day again on each new day. Old code: 5 calls for Monday."""
    s = settings_for(tmp_path, [job(catch_up="each", max_retries=0)], recovery_sessions=10)
    ex = Exec((1, "exit code 1", READ_ONLY))
    for day in range(5, 10):                      # Monday to Friday evenings
        run(s, ex, at(date(2026, 10, day), "16:05"))
    assert state(tmp_path)["jobs"]["a"]["2026-10-05"]["rounds"] == retry_policy.MAX_ROUNDS
    rec = state(tmp_path)["jobs"]["a"]["2026-10-05"]
    assert rec["status"] == FAILED and rec["attempts"] == 1 and "gave up on this session" in rec["retry_status"]
    before = len(ex.calls)
    run(s, ex, at(date(2026, 10, 12), "16:05"))   # next Monday: only the days not yet given up run
    assert "2026-10-05" not in {d for d, r in state(tmp_path)["jobs"]["a"].items() if r["rounds"] > retry_policy.MAX_ROUNDS}
    assert len(ex.calls) - before == 3            # Thu, Fri and the new Monday
    assert not retry_policy.gave_up({"stopped": True, "rounds": 9, "failure_class": retry_policy.LOGIN_NEEDED})
