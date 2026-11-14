"""T-024 batch scheduler: exchange calendar, due times, missed-job recovery, idempotence, retries,
SKIPPED modules, exit codes. Jobs run through a fake executor (one real-subprocess smoke test)."""
from __future__ import annotations

import json
from datetime import date, datetime, time
from pathlib import Path

import pytest

from jobs import cli
from jobs.jobs import IST, ConfigError, Job, load_settings, parse_config
from jobs.runner import EXIT_BUSY, EXIT_FAILED, EXIT_OK, FAILED, SKIPPED, SUCCESS, TIMEOUT, Runner

CALENDAR = {"schema_version": 1, "exchange": "NSE", "year": 2026, "sources": ["test"],
            "holidays": ["2026-10-02", "2026-10-20"], "special_sessions_pending_times": []}


def settings_for(tmp_path, jobs, **extra):
    (tmp_path / "cal.json").write_text(json.dumps(CALENDAR))
    raw = {"settings": {"state_file": str(tmp_path / "state.json"), "calendar_file": str(tmp_path / "cal.json"),
                        "recovery_sessions": 3, "retry_delay_seconds": 0, **extra}, "jobs": jobs}
    return parse_config(raw)


def job(name="a", module="mod.a", **kw):
    return {"name": name, "module": module, "schedule": kw.pop("schedule", {"after_close_minutes": 30}), **kw}


class Exec:
    def __init__(self, results=None):
        self.calls, self.results = [], list(results or [])

    def __call__(self, job, argv, timeout):
        self.calls.append((job.name, tuple(argv)))
        return self.results.pop(0) if self.results else (0, None)


def at(day, hhmm="16:05"):
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(day, time(h, m), IST)


def runner(settings, executor, now, module_check=lambda m: (True, None), events=None, login_probe=lambda: None):
    return Runner(settings, executor=executor, module_check=module_check, sleep=lambda s: None,
                  clock=lambda: now, emit=(lambda e, **f: events.append((e, f))) if events is not None else (lambda e, **f: None),
                  login_probe=login_probe)


def test_due_time_and_trading_days(tmp_path):
    s = settings_for(tmp_path, [job(args=["--day", "{session}"], catch_up="each")])
    ex = Exec()
    # Mon 5 Oct 15:50 IST: today not due yet (16:00); Fri 2 Oct is a holiday, so recovery finds Wed 30 Sep / Thu 1 Oct.
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5), "15:50")).run()
    assert code == EXIT_OK and ex.calls == [("a", ("--day", "2026-09-30")), ("a", ("--day", "2026-10-01"))]
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5), "16:00")).run()
    assert [o.session for o in outcomes] == ["2026-10-05"]


def test_never_twice_for_a_successful_session(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="each")])
    ex = Exec()
    runner(s, ex, at(date(2026, 10, 5))).run()
    first = len(ex.calls)
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5), "20:00")).run()
    assert code == EXIT_OK and outcomes == [] and len(ex.calls) == first
    state = json.loads((tmp_path / "state.json").read_text())
    assert state["jobs"]["a"]["2026-10-05"]["status"] == SUCCESS


def test_failed_job_is_recovered_next_run_with_retries(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1)])
    events = []
    ex = Exec([(3, "exit code 3"), (3, "exit code 3")])
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5)), events=events).run()
    assert code == EXIT_FAILED and outcomes[0].status == FAILED and outcomes[0].attempts == 2
    # T-216: the result record is followed by a batch_job_failed incident for the Operations collector.
    # Owner brief 10 Nov (P1): the pass then ends with its own summary (cause, jobs, failed, duration).
    assert [e for e, _ in events[-3:]] == ["batch_job_result", "batch_job_failed", "batch_pass_finished"]
    assert events[-3][1]["status"] == FAILED and events[-2][1]["severity"] == "INCIDENT"
    assert events[-1][1]["failed"] == 1 and events[-1][1]["cause"] == "manual"
    # Next morning (on-boot recovery): Tuesday 6 Oct not due yet, Monday is retried and succeeds.
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 6), "08:00")).run()
    assert code == EXIT_OK and [(o.session, o.status, o.attempts) for o in outcomes] == [("2026-10-05", SUCCESS, 3)]


def test_latest_catch_up_only_runs_newest_session(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="latest")])
    ex = Exec()
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 7))).run()
    assert [o.session for o in outcomes] == ["2026-10-07"]


def test_missing_module_is_skipped_not_failed(tmp_path):
    s = settings_for(tmp_path, [job("archive", "market_data.archive"), job("ok", "mod.ok")])
    ex = Exec()
    check = lambda m: (False, f"module {m} not installed yet") if m == "market_data.archive" else (True, None)  # noqa: E731
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5)), module_check=check).run()
    assert code == EXIT_OK
    assert {o.job: o.status for o in outcomes} == {"archive": SKIPPED, "ok": SUCCESS}
    assert "not installed" in outcomes[0].reason and ex.calls == [("ok", ())]
    # SKIPPED is retried on the next run once the module exists.
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5), "20:00")).run()
    assert [(o.job, o.status) for o in outcomes] == [("archive", SUCCESS)]


def test_timeout_status_and_fixed_time_schedule(tmp_path):
    s = settings_for(tmp_path, [job(schedule={"at_ist": "18:30"})])
    ex = Exec([(None, "timed out after 10s")])
    planned = runner(s, ex, at(date(2026, 10, 5), "18:00")).run(dry_run=True)[2]
    assert planned == [("a", "2026-10-01")]  # today's 18:30 slot not due yet; recovery offers the last session
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 5), "18:31")).run()
    assert code == EXIT_FAILED and outcomes[0].status == TIMEOUT


def test_holiday_and_non_trading_job(tmp_path):
    s = settings_for(tmp_path, [job("t", "m.t"), job("daily", "m.d", trading_days_only=False)])
    ex = Exec()
    code, outcomes, _ = runner(s, ex, at(date(2026, 10, 20))).run()  # Diwali holiday (Tuesday)
    assert {(o.job, o.session) for o in outcomes} == {("t", "2026-10-19"), ("daily", "2026-10-20")}


def test_unverified_calendar_year_runs_nothing(tmp_path):
    s = settings_for(tmp_path, [job()])
    events = []
    code, outcomes, _ = runner(s, Exec(), at(date(2027, 1, 5)), events=events).run()
    # No 2027 calendar: no 2027 sessions are guessed (recovery may still finish the last verified 2026 one).
    assert all(o.session.startswith("2026") for o in outcomes)
    assert any(e == "batch_calendar_unverified" for e, _ in events)


def test_force_session_and_dry_run(tmp_path):
    s = settings_for(tmp_path, [job(catch_up="each")])
    ex = Exec()
    code, outcomes, planned = runner(s, ex, at(date(2026, 10, 5))).run(dry_run=True)
    assert outcomes == [] and ex.calls == [] and ("a", "2026-10-05") in planned
    runner(s, ex, at(date(2026, 10, 5))).run()
    calls = len(ex.calls)
    runner(s, ex, at(date(2026, 10, 5))).run(only={"a"}, force_session=date(2026, 10, 5))
    assert len(ex.calls) == calls + 1


def test_lock_busy_exit_code(tmp_path):
    import fcntl
    s = settings_for(tmp_path, [job()])
    lock = open(tmp_path / "state.json.lock", "a+")
    fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        code, outcomes, _ = runner(s, Exec(), at(date(2026, 10, 5))).run()
        assert code == EXIT_BUSY and outcomes == []
    finally:
        lock.close()


def test_real_subprocess_executor(tmp_path):
    from jobs.runner import module_available, subprocess_executor
    assert module_available("json.tool") == (True, None)
    assert module_available("backtest.tools.does_not_exist")[0] is False
    ok = Job(name="x", module="json.tool", args=("--help",), after_close_minutes=0, timeout_seconds=30)
    code, reason, stderr_tail = subprocess_executor(ok, ["--help"], 30)   # T-930: + the stderr tail
    assert (code, reason, stderr_tail) == (0, None, "")


def test_config_validation_and_shipped_config():
    with pytest.raises(ConfigError):
        parse_config({"jobs": [{"name": "a", "module": "m", "schedule": {}}]})
    with pytest.raises(ConfigError):
        parse_config({"jobs": [job(), job()]})
    shipped = load_settings()
    names = {j.name for j in shipped.jobs}
    assert {"market_events", "minute_history", "insight_archive", "scoreboard"} <= names
    minute = next(j for j in shipped.jobs if j.name == "minute_history")
    assert minute.argv(date(2026, 10, 5)) == ["--from", "2026-10-05", "--to", "2026-10-05"]
    assert Path(shipped.calendar_file).exists()


def test_cli_list_and_unknown_job(capsys):
    assert cli.main(["list"]) == 0
    assert "market_events" in capsys.readouterr().out
    assert cli.main(["run", "--job", "nope"]) == 2


def test_advisory_job_failure_is_a_warning_and_exit_zero(tmp_path, monkeypatch):
    """T-342: an ADVISORY job failing all attempts is a WARNING (not an INCIDENT) and does not fail the chain."""
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "a")
    s = settings_for(tmp_path, [job(catch_up="latest", max_retries=1)])
    events = []
    code, outcomes, _ = runner(s, Exec([(2, "exit code 2"), (2, "exit code 2")]), at(date(2026, 10, 5)), events=events).run()
    assert outcomes[0].status == FAILED and code == EXIT_OK
    failed = [f for e, f in events if e == "batch_job_failed"]
    assert failed[0]["severity"] == "WARNING" and failed[0]["advisory"] is True
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "other")   # not listed: INCIDENT and exit 1 as before
    (tmp_path / "x").mkdir()
    s2 = settings_for(tmp_path / "x", [job(catch_up="latest")])
    events = []
    code, _, _ = runner(s2, Exec([(2, "exit code 2")]), at(date(2026, 10, 5)), events=events).run()
    assert code == EXIT_FAILED and [f for e, f in events if e == "batch_job_failed"][0]["severity"] == "INCIDENT"


def test_advisory_jobs_reads_ops_conf(tmp_path, monkeypatch):
    from jobs.runner import advisory_jobs
    monkeypatch.delenv("ADVISORY_BATCH_JOBS", raising=False)
    conf = tmp_path / "ops.conf"
    conf.write_text('FOO=1\nADVISORY_BATCH_JOBS="market_events, other"  # c\n', encoding="utf-8")
    assert advisory_jobs(conf) == {"market_events", "other"}
    assert advisory_jobs(tmp_path / "missing.conf") == set()
