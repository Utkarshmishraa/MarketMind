"""T-3809 (owner 17 Nov 2026, System page): a job that failed overnight and whose jobs service was deployed again
after the failure stayed an incident in "Needs fixing" all day; the Jobs row said "1 job(s) failed (mood history); 60…"
with no word on when it runs again; the session recorder said "Not started" before its start; the memory card took
Docker's start time from nowhere ("Since: Not known"). Each fails on the old code. Fixed clocks, no network."""
from __future__ import annotations

import json
from datetime import datetime, time, timezone

from ideas import batch_health, header_facts, ops_board, reliability_day
from ideas.tests.test_batch_health import EVENTS_CONFIG, MONDAY, NOW, scheduler_view_writer, settings_for, job

# mood_history failed at 05:58 IST on Mon 5 Oct (the fixture's day), retries stopped
FAILED = {"jobs": {"mood_history": {"2026-10-02": {
    "status": "FAILED", "attempts": 3, "exit_code": 1, "reason": "exit code 1: KeyError: 'id'", "stopped": True,
    "retry_status": "stopped after 3 attempt(s): retry limit reached; will try again next session",
    "started_at": "2026-10-05T00:20:00+00:00", "finished_at": "2026-10-05T00:28:48+00:00"}}}}


def _snapshot(tmp_path, deployed_at, observed=NOW):
    s = settings_for(tmp_path, [job("mood_history", "mood.history")])
    view = scheduler_view_writer.view_of(s, MONDAY, advisory=frozenset())
    return batch_health.build_snapshot(settings=view, state=FAILED, events_config=EVENTS_CONFIG, source_status=[],
                                       ban_loaded=lambda d: True, is_trading_day=lambda d: True, today=MONDAY,
                                       observed_at=observed, jobs_deployed_at=deployed_at)


def test_a_failed_job_whose_service_was_deployed_again_after_it_waits_not_needs_you(tmp_path):
    before = _snapshot(tmp_path, datetime(2026, 10, 4, 22, 0, tzinfo=timezone.utc))["alerts"]
    assert [a["severity"] for a in before if a["kind"] == "BATCH_JOB_FAILED"] == ["INCIDENT"]
    after = [a for a in _snapshot(tmp_path, datetime(2026, 10, 5, 1, 22, tzinfo=timezone.utc))["alerts"]
             if a["kind"] == "BATCH_JOB_FAILED"]
    assert after[0]["severity"] == "WARNING" and after[0]["redeployed_at"].startswith("2026-10-05T01:22")
    assert "deployed at 05 Oct 06:52 IST, after this failure: it runs again with it in the next after-close run" \
        in after[0]["message"]
    # review S3: the wait ends 24 h after the deploy (or the night after its next slot): an incident again
    later = datetime(2026, 10, 6, 2, 0, tzinfo=timezone.utc)
    stale = [a for a in _snapshot(tmp_path, datetime(2026, 10, 5, 1, 22, tzinfo=timezone.utc), later)["alerts"]
             if a["kind"] == "BATCH_JOB_FAILED"]
    assert stale[0]["severity"] == "INCIDENT" and stale[0]["redeployed_at"] is None


def test_the_jobs_deploy_time_comes_from_the_watchdogs_deploy_record(tmp_path):
    rows = [{"at": "2026-11-17T06:52:34+05:30", "target": "all", "reached": True},
            {"at": "2026-11-17T08:51:45+05:30", "target": "trades", "reached": True},
            {"at": "2026-11-17T07:00:00+05:30", "target": "jobs", "reached": False},
            # review S3: a rollback brings back an older build, never a fix
            {"at": "2026-11-17T07:30:00+05:30", "target": "all", "reached": True, "rollback": True}]
    (tmp_path / "deploys.json").write_text(json.dumps({"rows": rows}), encoding="utf-8")
    assert batch_health.jobs_deployed_at(tmp_path) == datetime(2026, 11, 17, 1, 22, 34, tzinfo=timezone.utc)
    assert batch_health.jobs_deployed_at(tmp_path / "none") is None and batch_health.jobs_deployed_at(None) is None


def test_the_jobs_row_says_when_a_failed_job_runs_again():
    rows = [{"job": "mood_history", "session": "2026-11-16", "status": "FAILED"},
            {"job": "other", "session": "2026-11-16", "status": "SUCCESS"}]
    morning = datetime(2026, 11, 17, 3, 15, tzinfo=timezone.utc)   # 08:45 IST
    view = ops_board.jobs_view(rows, morning, (time(8, 45), time(16, 0)), trading_day=True)
    assert view["message"].startswith("1 job(s) failed (mood_history), runs again 16:00 IST; 1 of 2 jobs done")
    evening = datetime(2026, 11, 17, 12, 0, tzinfo=timezone.utc)  # 17:30 IST: after the first slot, no promise
    assert "runs again" not in ops_board.jobs_view(rows, evening, (time(8, 45), time(16, 0)), trading_day=True)["message"]


def test_the_recorder_before_its_start_says_when_it_starts():
    today = {"checks": [{"name": "Session recorder", "status": "UNKNOWN", "detail": "No recording for today yet (starts 09:00 IST)"}]}
    item = header_facts.recorder_item(today, datetime(2026, 11, 17, 3, 0, tzinfo=timezone.utc))
    assert item["glance"] == "Starts 09:00" and item["level"] == header_facts.INFO


def test_dockers_start_time_is_kept_with_the_memory_sample():
    assert reliability_day._started_iso("2026-11-17T03:15:33.765913154Z") == "2026-11-17T03:15:33.765913+00:00"
    assert reliability_day._started_iso("") is None
