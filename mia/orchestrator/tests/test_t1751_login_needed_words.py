"""T-1751: a batch job that stopped on a dead Kite login (LOGIN_NEEDED, T-1746) says so in plain words on Operations /
Batch health, and is a WARNING while later passes still run it inside its window.

Old code: the alert carried only the runner's raw text and was an INCIDENT even while the scheduler was going to run
the job again by itself after the login. SIMULATED scheduler state; no Kite, no orders."""
from __future__ import annotations

from orchestrator.tests.test_t1659_batch_plain_words import snapshot

LOGIN_RECORD = {"status": "FAILED", "attempts": 1, "exit_code": 77, "failure_class": "LOGIN_NEEDED", "stopped": False,
                "reason": "Kite session expired or not logged in (exit 77)", "finished_at": "2026-10-24T02:56:00+05:30",
                "retry_until": "2026-10-24T15:45:00+05:30",   # the snapshot is read at 09:30 IST
                "retry_status": "runs again on the next batch pass after the Kite login"}


def test_waiting_for_the_login_is_a_warning_that_says_what_happens_next(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    alert = snapshot(tmp_path, {"backtest_fetch": LOGIN_RECORD})["alerts"][0]
    assert alert["severity"] == "WARNING"                                # old code: INCIDENT
    assert alert["plain_reason"] == ("waiting for today's Kite login: it runs again by itself after you log in "
                                     "(until Sat 24 Oct 15:45 IST)")


def test_a_window_that_ended_without_a_login_is_an_incident(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    for record in ({**LOGIN_RECORD, "retry_until": "2026-10-24T08:00:00+05:30"}, {**LOGIN_RECORD, "stopped": True}):
        alert = snapshot(tmp_path, {"backtest_fetch": record})["alerts"][0]
        assert alert["severity"] == "INCIDENT"
        assert alert["plain_reason"].startswith("it needed a Kite login that did not happen before its window ended")
