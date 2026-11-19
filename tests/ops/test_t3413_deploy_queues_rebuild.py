"""T-3413 (follow-up of T-3407, 12 Nov evening: kite_archive was killed while a deploy's stale-cache rebuild ran beside
the after-close chain): the deploy started `stale_check --rebuild` with a detached `docker exec -d`, outside the jobs
runner, so it competed with the chain for the run lock and the memory. Now the deploy only queues the rebuild
(`stale_check --request`); the jobs scheduler loop runs it as the backtest_stale_rebuild job through the jobs runner,
outside the change freeze, never beside a batch pass or a Test-a-day run, and removes only the request it ran.
Fixed clocks, the real session schedule, tmp data roots; no Docker, no Kite."""
from __future__ import annotations

import json
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "core") not in sys.path:
    sys.path.insert(0, str(ROOT / "core"))

from backtest.core import stale_check  # noqa: E402
from jobs import loop  # noqa: E402
import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _rebuild_on_deploy_switch_on(monkeypatch):
    """Owner 19 Nov 2026: batches.yaml ships loop.stale_rebuild.on_deploy false; these tests check the plan that applies
    with the switch ON (the other path: jobs/tests/test_owner_19nov_rebuild_switch.py)."""
    import dataclasses
    monkeypatch.setattr(loop, "SCHEDULE", dataclasses.replace(loop.SCHEDULE, rebuild_on_deploy=True))

IST = loop.IST
SAT = date(2026, 10, 17)            # not a session: no slot, no freeze
FRI = date(2026, 10, 16)            # a trading day


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def quiet_state(day=SAT):
    st = loop.LoopState(started_at=at(day, "00:10"), batch_on_start_done=True, aiad_intake_at=at(day, "23:59"))
    st.batch_slots_done.update((day, slot) for slot in loop.SCHEDULE.on(day).batch_slots)
    st.ban_slots_done.update((day, slot) for slot in loop.BAN_SLOTS)
    return st


def test_the_deploy_queues_and_never_starts_a_detached_rebuild():
    text = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    # T-4060: the words of the read in the jobs container (Get-MmJobsLine: plain words, no shell string)
    assert "-Words @('python', '-m', 'backtest.core.stale_check', '--request')" in text
    assert "stale_check --rebuild" not in text            # old: docker exec -d ... stale_check --rebuild
    assert "docker exec -d" not in text


def test_request_round_trip_and_only_the_claimed_one_is_removed(tmp_path):
    first = stale_check.request_rebuild(tmp_path, {"version": "v2", "built_for": "v1"},
                                        clock=lambda: datetime(2026, 11, 14, 12, 0, tzinfo=timezone.utc))
    assert stale_check.rebuild_request(tmp_path) == first and first["version"] == "v2"
    stale_check.request_rebuild(tmp_path, {"version": "v3"},       # a second deploy replaces it: one request
                                clock=lambda: datetime(2026, 11, 14, 12, 5, tzinfo=timezone.utc))
    assert stale_check.clear_rebuild_request(tmp_path, first["requested_at"]) is False   # newer one stays
    newer = stale_check.rebuild_request(tmp_path)
    assert newer["version"] == "v3"
    assert stale_check.clear_rebuild_request(tmp_path, newer["requested_at"]) is True
    assert stale_check.rebuild_request(tmp_path) is None
    stale_check.request_path(tmp_path).write_text("not json", encoding="utf-8")
    assert stale_check.rebuild_request(tmp_path) is None          # unreadable: never run on a guess


def test_request_flag_queues_when_stale_and_starts_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "STALE", "version": "v2", "built_for": "v1",
                                                        "reason": "changed"})
    monkeypatch.setattr(stale_check, "request_root", lambda: tmp_path)
    monkeypatch.setattr(stale_check, "_main_rebuild", lambda *a: (_ for _ in ()).throw(AssertionError("rebuilt")))
    assert stale_check.main(["--request"]) == 3
    assert stale_check.rebuild_request(tmp_path)["version"] == "v2"
    assert "queued for the jobs scheduler" in capsys.readouterr().out
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "CURRENT", "version": "v2", "reason": ""})
    stale_check.request_path(tmp_path).unlink()
    assert stale_check.main(["--request"]) == 0 and stale_check.rebuild_request(tmp_path) is None


# owner 17 Nov 2026: a request starts only after a quiet spell (jobs.loop.rebuild_plan); OLD = one past it
OLD = at(SAT, "00:10") - timedelta(minutes=loop.SCHEDULE.rebuild_quiet_minutes)


def test_the_loop_runs_a_waiting_request_off_market_once():
    st = quiet_state()
    assert "stale_rebuild" in loop.due_actions(at(SAT, "01:30"), st, rebuild_requested_at=OLD)
    # the busy-lock retry waits REBUILD_RETRY_MINUTES
    assert "stale_rebuild" not in loop.due_actions(at(SAT, "01:31"), st, rebuild_requested_at=OLD)
    later = at(SAT, "01:30") + timedelta(minutes=loop.REBUILD_RETRY_MINUTES)
    assert "stale_rebuild" in loop.due_actions(later, st, rebuild_requested_at=OLD)
    assert "stale_rebuild" not in loop.due_actions(at(SAT, "03:00"), quiet_state())   # nothing queued


def test_never_in_the_freeze_never_beside_a_batch_pass_or_a_test_day():
    assert "stale_rebuild" not in loop.due_actions(at(FRI, "11:00"), quiet_state(FRI), rebuild_requested_at=at(FRI, "01:00"))
    assert "stale_rebuild" not in loop.due_actions(at(SAT, "01:30"), quiet_state(), rebuild_requested_at=OLD,
                                                   batch_running=True)
    assert "stale_rebuild" not in loop.due_actions(at(SAT, "01:30"), quiet_state(), rebuild_requested_at=OLD,
                                                   rebuild_running=True)
    acts = loop.due_actions(at(SAT, "01:30"), quiet_state(), rebuild_requested_at=OLD, test_day_waiting=True)
    assert "test_day" in acts and "stale_rebuild" not in acts
    starting = loop.LoopState(started_at=at(SAT, "01:00"))        # the start-up pass is due: the pass goes first
    acts = loop.due_actions(at(SAT, "01:00") + timedelta(minutes=loop.BATCH_START_DELAY_MINUTES), starting,
                            rebuild_requested_at=OLD)
    assert "batch" in acts and "stale_rebuild" not in acts


def test_a_batch_refused_on_the_lock_during_the_rebuild_runs_after_it():
    st = quiet_state()
    loop.batch_finished(st, loop.EXIT_BUSY, rebuild_running=True)
    assert "batch" not in loop.due_actions(at(SAT, "02:00"), st, rebuild_running=True)
    assert "batch" in loop.due_actions(at(SAT, "02:01"), st) and st.batch_cause == "after the deploy rebuild"
    assert "batch" not in loop.due_actions(at(SAT, "02:02"), st)   # once
    other = quiet_state()
    loop.batch_finished(other, loop.EXIT_BUSY, rebuild_running=False)   # busy for another reason: the slots decide
    assert other.batch_after_rebuild is False


def test_finish_removes_the_claimed_request_unless_the_lock_was_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(stale_check, "request_root", lambda: tmp_path)
    req = stale_check.request_rebuild(tmp_path, {"version": "v2"})
    st = quiet_state()
    st.rebuild_claim = req["requested_at"]
    loop.rebuild_finished(st, loop.EXIT_BUSY)
    assert loop.rebuild_waiting() == req and st.rebuild_claim is None      # busy: kept, asked again later
    st.rebuild_claim = req["requested_at"]
    loop.rebuild_finished(st, 1)                                           # failed / stopped: the chain resumes it
    assert loop.rebuild_waiting() is None


def test_command_records_the_newest_due_session_through_the_jobs_runner():
    job = SimpleNamespace(name=loop.REBUILD_JOB)
    planner = SimpleNamespace(settings=SimpleNamespace(jobs=[job]), due_sessions=lambda j, now: [FRI - timedelta(1), FRI])
    session = loop.rebuild_session(planner, at(SAT, "01:30"))
    assert session == FRI
    cmd = loop.rebuild_command(session)
    assert cmd[1:] == ["-m", "jobs.cli", "run", "--job", "backtest_stale_rebuild", "--force-session", "2026-10-16",
                       "--cause", "deploy rebuild"]
    assert loop.rebuild_session(None, at(SAT, "01:30")) == FRI            # no planner: the previous session


def test_the_scheduled_job_is_the_one_the_loop_runs():
    text = (ROOT / "core" / "config" / "batches.yaml").read_text(encoding="utf-8")
    assert f"- name: {loop.REBUILD_JOB}\n" in text
    assert json.dumps(loop.STALE_REBUILD[1][1:]) == json.dumps(["-m", "jobs.cli", "run", "--job", loop.REBUILD_JOB])
