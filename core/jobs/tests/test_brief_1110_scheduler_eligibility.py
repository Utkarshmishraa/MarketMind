"""Owner incident brief 10 Nov 2026 (P0 scheduler retry eligibility, P0 restart-safe dedup, P1 observability),
regression tests 1-12.

Live state 11 Nov 2026 (jobs container, batch_scheduler/state.json): backtest_stale_rebuild, session 2026-11-08,
FAILED, next_attempt_at 2026-11-09T04:22Z, catch_up latest, max_retries 0, while its 2026-11-09 session was a
SUCCESS. The old ``earliest_retry`` returned that time (any failed record not stopped) although the Runner never runs
an older session of a latest-policy job, and ``LoopState.retries_done`` was empty after every restart, so each start of
the jobs container started one batch pass for nothing. On the old code tests 1, 4, 5, 7 and 12 fail (the obsolete,
stopped or expired record wakes the loop; a restart repeats the pass; a login made while the loop was down did not
wake it) and the rest fail on the old signatures. T-3568: the login wake is market-data's verified login, read again
after a restart (no login baseline kept). Fixed clocks, a test calendar, fake executors; no Kite, no Docker.
"""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta

from jobs import loop
from jobs.eligibility import Planner, RetryWake, runnable
from jobs.jobs import IST
from jobs.runner import FAILED, SUCCESS
from jobs.tests.test_batch_scheduler import Exec, job, runner, settings_for

MON, TUE, WED = date(2026, 10, 5), date(2026, 10, 6), date(2026, 10, 7)   # trading days (real and test calendar)


def at(day: date, hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def rebuild_job(**kw):
    """backtest_stale_rebuild's shape (config/batches.yaml): latest, no in-run retry, close + 30 min."""
    return job("backtest_stale_rebuild", "mod.rebuild", catch_up=kw.pop("catch_up", "latest"), max_retries=0, **kw)


def failed(retry_at: datetime | None, **kw) -> dict:
    rec = {"status": FAILED, "attempts": 2, "failure_class": "TRANSIENT", "stopped": False,
           "next_attempt_at": retry_at.isoformat() if retry_at else None, "round_session": kw.pop("round", None)}
    rec.update(kw)
    return rec


def write_state(tmp_path, records: dict) -> None:
    (tmp_path / "state.json").write_text(json.dumps({"version": 1, "jobs": {"backtest_stale_rebuild": records}}))


def running_loop(day: date) -> loop.LoopState:
    """A loop that has been up all day: start-up pass and the day's slots done."""
    st = loop.LoopState(started_at=at(day, "06:00"), batch_on_start_done=True)
    st.batch_slots_done.update((day, slot) for slot in loop.SCHEDULE.on(day).batch_slots)
    return st


# 1 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_1_an_obsolete_latest_policy_retry_never_wakes_the_loop(tmp_path):
    s = settings_for(tmp_path, [rebuild_job()])
    # the 11 Nov shape on weekdays: Mon's session FAILED with a retry time on Tue morning, Tue's session a SUCCESS
    write_state(tmp_path, {MON.isoformat(): failed(at(TUE, "09:52"), round=MON.isoformat()),
                           TUE.isoformat(): {"status": SUCCESS, "finished_at": at(TUE, "16:30").isoformat()}})
    now = at(TUE, "18:00")
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), now) is None
    assert "batch" not in loop.due_actions(now, running_loop(TUE), None)
    # the runner agrees: nothing to run (one rule for both)
    _, outcomes, planned = runner(s, Exec(), now).run(dry_run=True)
    assert planned == []


# 2 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_2_a_valid_latest_retry_wakes_the_loop_once_and_the_runner_runs_it(tmp_path):
    s = settings_for(tmp_path, [rebuild_job()])
    write_state(tmp_path, {TUE.isoformat(): failed(at(TUE, "17:30"), round=TUE.isoformat())})
    wake = loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "17:30"))
    assert wake == RetryWake(at(TUE, "17:30"), "backtest_stale_rebuild", TUE.isoformat())
    st = running_loop(TUE)
    assert "batch" in loop.due_actions(at(TUE, "17:30"), st, wake)
    assert st.batch_cause == f"retry backtest_stale_rebuild@{TUE.isoformat()} (due {wake.at.isoformat()})"
    ex = Exec()
    _, outcomes, _ = runner(s, ex, at(TUE, "17:30")).run(cause=st.batch_cause)
    assert [(o.job, o.session, o.status) for o in outcomes] == [("backtest_stale_rebuild", TUE.isoformat(), SUCCESS)]


# 3 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_3_catch_up_each_still_retries_an_older_session(tmp_path):
    s = settings_for(tmp_path, [rebuild_job(catch_up="each")])
    write_state(tmp_path, {MON.isoformat(): failed(at(TUE, "17:10"), round=MON.isoformat()),
                           TUE.isoformat(): {"status": SUCCESS, "finished_at": at(TUE, "16:30").isoformat()}})
    wake = loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "17:20"))
    assert wake is not None and wake.session == MON.isoformat()
    assert "batch" in loop.due_actions(at(TUE, "17:20"), running_loop(TUE), wake)
    planned = [d for _, d in Planner(s).plan(at(TUE, "17:20"), json.loads((tmp_path / "state.json").read_text()))]
    assert MON in planned and TUE not in planned       # (the 1 Oct session has no record: the recovery runs it too)


# 4 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_4_a_stopped_round_never_wakes_the_loop(tmp_path):
    s = settings_for(tmp_path, [rebuild_job()])
    write_state(tmp_path, {TUE.isoformat(): failed(at(TUE, "17:10"), stopped=True, round=TUE.isoformat())})
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00")) is None


# 5 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_5_an_expired_login_window_never_wakes_the_loop(tmp_path):
    s = settings_for(tmp_path, [rebuild_job()])
    rec = failed(at(TUE, "17:10"), failure_class="LOGIN_NEEDED", retry_until=at(TUE, "17:00").isoformat(),
                 round=TUE.isoformat())
    write_state(tmp_path, {TUE.isoformat(): rec})
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00")) is None
    assert loop.login_waiting(tmp_path / "state.json", at(TUE, "18:00"), Planner(s)) is False
    assert runnable(rec, at(TUE, "18:00"), TUE) is False                   # the runner says the same


# 6 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_6_a_future_retry_time_does_not_start_a_pass_early(tmp_path):
    s = settings_for(tmp_path, [rebuild_job()])
    write_state(tmp_path, {TUE.isoformat(): failed(at(TUE, "19:00"), round=TUE.isoformat())})
    wake = loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00"))
    st = running_loop(TUE)
    assert wake is not None and "batch" not in loop.due_actions(at(TUE, "18:59"), st, wake)
    assert "batch" in loop.due_actions(at(TUE, "19:00"), st, wake)


# 7 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_7_a_restart_does_not_start_the_same_retry_again(tmp_path):
    wake = RetryWake(at(TUE, "17:30"), "backtest_stale_rebuild", TUE.isoformat())
    first = running_loop(TUE)
    assert "batch" in loop.due_actions(at(TUE, "17:31"), first, wake)
    path = loop.memory_path(tmp_path / "state.json")
    loop.save_memory(path, first, at(TUE, "17:31"))
    restarted = loop.LoopState()
    assert loop.load_memory(path, restarted) is None
    assert "batch" not in loop.due_actions(at(TUE, "17:40"), restarted, wake)   # inside the start delay: retry only
    # the old in-memory set: the same restart started a second pass for the same retry
    forgetful = loop.LoopState()
    assert "batch" in loop.due_actions(at(TUE, "17:40"), forgetful, wake)


# 8 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_8_a_changed_retry_time_is_a_new_retry(tmp_path):
    st = running_loop(TUE)
    first = RetryWake(at(TUE, "17:30"), "backtest_stale_rebuild", TUE.isoformat())
    assert "batch" in loop.due_actions(at(TUE, "17:30"), st, first)
    again = RetryWake(at(TUE, "18:30"), "backtest_stale_rebuild", TUE.isoformat())   # the pass failed: re-armed
    assert "batch" not in loop.due_actions(at(TUE, "18:29"), st, again)
    assert "batch" in loop.due_actions(at(TUE, "18:30"), st, again)
    assert first.key != again.key


# 9 ───────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_9_a_malformed_or_missing_memory_or_state_never_crashes(tmp_path):
    path = loop.memory_path(tmp_path / "state.json")
    st = loop.LoopState()
    assert loop.load_memory(path, st) is None and st.retries_done == {}          # no file yet: a fresh start
    for body in ("{not json", json.dumps([1, 2]), json.dumps({"retries_done": "x"})):
        path.write_text(body)
        st = loop.LoopState()
        assert loop.load_memory(path, st) is not None and st.retries_done == {}
    path.write_text(json.dumps({"retries_done": {}, "login_stamp": 5}))           # an older memory file still loads
    assert loop.load_memory(path, loop.LoopState()) is None
    loop.save_memory(path, st, at(TUE, "18:00"))                                  # the next write repairs it
    assert json.loads(path.read_text())["retries_done"] == {}
    s = settings_for(tmp_path, [rebuild_job()])
    (tmp_path / "state.json").write_text("{broken")
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00")) is None
    (tmp_path / "state.json").write_text(json.dumps({"jobs": {"backtest_stale_rebuild": {"2026-10-06": "junk"}}}))
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00")) is None
    (tmp_path / "state.json").write_text(json.dumps({"jobs": {"backtest_stale_rebuild": {
        "2026-10-06": failed(None, next_attempt_at="not a time")}}}))
    assert loop.earliest_retry(tmp_path / "state.json", Planner(s), at(TUE, "18:00")) is None


def test_9b_old_entries_are_dropped_from_the_memory(tmp_path):
    path = loop.memory_path(tmp_path / "state.json")
    st = loop.LoopState(retries_done={"a|x|old": at(MON, "10:00").isoformat(), "a|x|new": at(WED, "10:00").isoformat()})
    loop.save_memory(path, st, at(WED, "10:00") + timedelta(days=loop.MEMORY_KEEP_DAYS - 1))
    assert set(json.loads(path.read_text())["retries_done"]) == {"a|x|new"}


# 10 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_10_the_after_close_slot_still_starts_the_chain_and_says_so():
    st = loop.LoopState(started_at=at(TUE, "06:00"), batch_on_start_done=True)
    slot = loop.SCHEDULE.on(TUE).batch_slots[0]
    before = datetime.combine(TUE, slot, IST) - timedelta(minutes=1)
    assert "batch" not in loop.due_actions(before, st)
    assert "batch" in loop.due_actions(datetime.combine(TUE, slot, IST), st)
    assert st.batch_cause == f"slot {slot:%H:%M}"


# 11 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_11_the_start_delay_holds_the_startup_pass_then_starts_it():
    st = loop.LoopState()
    start = at(TUE, "18:00")
    assert "batch" not in loop.due_actions(start, st)
    assert "batch" not in loop.due_actions(start + timedelta(minutes=loop.BATCH_START_DELAY_MINUTES - 1), st)
    assert "batch" in loop.due_actions(start + timedelta(minutes=loop.BATCH_START_DELAY_MINUTES), st)
    assert st.batch_cause == "startup"


# 12 ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_12_a_login_while_the_loop_was_down_starts_a_pass_after_the_restart(tmp_path):
    path = loop.memory_path(tmp_path / "state.json")
    before = running_loop(TUE)
    loop.due_actions(at(TUE, "18:00"), before, login_ready=False)     # a job waits, no verified login yet
    loop.save_memory(path, before, at(TUE, "18:00"))
    restarted = loop.LoopState()
    loop.load_memory(path, restarted)
    acts = loop.due_actions(at(TUE, "18:30"), restarted, login_ready=True)   # the owner logged in at 18:20
    assert "batch" in acts and restarted.batch_cause == "login"
    nobody = loop.LoopState()
    loop.load_memory(path, nobody)
    assert "batch" not in loop.due_actions(at(TUE, "18:30"), nobody, login_ready=False)   # nobody waits for it


def test_the_batch_command_carries_its_cause_and_the_runner_logs_it(tmp_path):
    assert loop.batch_command(["python", "-m", "jobs.cli", "run"], "slot 16:00")[-2:] == ["--cause", "slot 16:00"]
    assert loop.batch_command(["x"], None) == ["x"]
    s = settings_for(tmp_path, [rebuild_job()])
    write_state(tmp_path, {TUE.isoformat(): {"status": SUCCESS, "finished_at": at(TUE, "16:30").isoformat()},
                           MON.isoformat(): failed(at(TUE, "09:52"), round=MON.isoformat())})
    events: list = []
    runner(s, Exec(), at(TUE, "18:00"), events=events).run(cause="retry x")
    names = [e for e, _ in events]
    assert names[:2] == ["batch_plan", "batch_no_work"] and names[-1] == "batch_pass_finished"
    plan = events[0][1]
    assert plan["cause"] == "retry x" and plan["selected"] == []
    assert plan["skipped"] == []        # the obsolete Monday record is not even a candidate of a latest job
