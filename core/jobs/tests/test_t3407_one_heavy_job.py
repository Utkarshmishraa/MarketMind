"""T-3407: one heavy job at a time in the jobs container.

Live 12 Nov 2026: a deploy (15:09 UTC) started a stale-cache backtest rebuild in the jobs container (docker exec, outside the
scheduler; main process 0.26 GB + two workers 1.15 GB each), the start-up batch pass ran kite_archive beside it at 15:15, the
archive loaded the day's tick tape into memory and the container hit its 4.5 GB cap (OOMKilled true): exit -9. It had
already been killed the same way in the 17:00 IST chain beside the earlier deploy's rebuild (jobs 3.3 GB at 200 % CPU), so
the record ended FAILED, TRANSIENT, attempts 4, stopped: no pass would run it again that night.
On the old code: kite_archive starts beside the rebuild, and a -9 is a TRANSIENT failure that uses up the back-off and stops.
Fixed clock, fake executor, fake backtest probe (no real process, no real data root)."""
from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta

from jobs import retry_policy
from jobs.eligibility import Planner
from jobs.jobs import IST, parse_config
from jobs.runner import DEFERRED, FAILED, SUCCESS, Runner

CALENDAR = {"schema_version": 1, "exchange": "NSE", "year": 2026, "sources": ["test"],
            "holidays": ["2026-11-10"], "special_sessions_pending_times": []}
THU = date(2026, 11, 12)
REBUILD = "a stale-cache rebuild started 2026-11-12T15:09:59+00:00 (84/224 symbols)"


def at(hhmm: str) -> datetime:
    h, m = map(int, hhmm.split(":"))
    return datetime.combine(THU, time(h, m), IST)


def settings_for(tmp_path, *jobs):
    (tmp_path / "cal.json").write_text(json.dumps(CALENDAR))
    raw = {"settings": {"state_file": str(tmp_path / "state.json"), "calendar_file": str(tmp_path / "cal.json"),
                        "recovery_sessions": 2, "retry_delay_seconds": 0, "dependency_retry_minutes": 15},
           "jobs": list(jobs)}
    return parse_config(raw)


def archive(**kw):
    return {"name": "kite_archive", "module": "backtest.tools.kite_archive", "args": ["--date", "{session}"],
            "schedule": {"after_close_minutes": 30}, "catch_up": "latest", "max_retries": 1, "memory_heavy": True, **kw}


class Exec:
    def __init__(self, *results):
        self.calls, self.results = [], list(results)

    def __call__(self, job, argv, timeout):
        self.calls.append(job.name)
        return self.results.pop(0) if len(self.results) > 1 else self.results[0]


def runner(settings, ex, now, busy, events=None):
    return Runner(settings, executor=ex, module_check=lambda m: (True, None), sleep=lambda s: None, clock=lambda: now,
                  emit=(lambda e, **f: events.append((e, f))) if events is not None else (lambda e, **f: None),
                  heavy_probe=lambda: busy)


def record(tmp_path, job="kite_archive", session="2026-11-12"):
    return json.loads((tmp_path / "state.json").read_text())["jobs"][job][session]


def test_the_config_marks_the_day_loaders_memory_heavy():
    from jobs.jobs import load_settings
    heavy = {j.name for j in load_settings().jobs if j.memory_heavy}
    assert {"kite_archive", "raw_retention"} <= heavy


def test_a_memory_heavy_job_never_starts_beside_a_backtest_run(tmp_path):
    s = settings_for(tmp_path, archive())
    ex, events = Exec((0, None)), []
    code, outcomes, _ = runner(s, ex, at("20:45"), REBUILD, events).run()
    assert ex.calls == []                               # old code: started beside the rebuild
    rec = record(tmp_path)
    assert rec["status"] == DEFERRED and rec["failure_class"] == retry_policy.HEAVY_BUSY
    assert rec["attempts"] == 0 and rec["passes"] == 0 and rec["stopped"] is False
    assert "84/224 symbols" in rec["reason"] and "one heavy job at a time" in rec["reason"]
    assert rec["next_attempt_at"] == (at("20:45") + timedelta(minutes=15)).isoformat()
    assert code == 0 and not [e for e, _f in events if e == "batch_job_failed"]   # not an incident


def test_a_job_that_is_not_memory_heavy_still_runs_beside_it(tmp_path):
    s = settings_for(tmp_path, archive(name="light", memory_heavy=False))
    ex = Exec((0, None))
    runner(s, ex, at("20:45"), REBUILD).run()
    assert ex.calls == ["light"] and record(tmp_path, "light")["status"] == SUCCESS


def test_a_kill_beside_a_backtest_run_is_deferred_not_a_stopped_failure(tmp_path):
    # the job started while nothing was computing; the rebuild began while it ran and the memory cap killed it
    s = settings_for(tmp_path, archive(memory_heavy=False))
    probes = iter([REBUILD])
    ex, events = Exec((-9, "exit code -9", "")), []
    r = Runner(s, executor=ex, module_check=lambda m: (True, None), sleep=lambda s: None, clock=lambda: at("20:45"),
               emit=lambda e, **f: events.append((e, f)), heavy_probe=lambda: next(probes, None))
    r.run()
    assert ex.calls == ["kite_archive"]                 # no in-run retry into the same memory cap
    rec = record(tmp_path)
    assert rec["status"] == DEFERRED and rec["failure_class"] == retry_policy.HEAVY_BUSY and rec["stopped"] is False
    assert rec["attempts"] == 1 and rec["passes"] == 0 and "exit -9" in rec["reason"]
    assert not [e for e, _f in events if e == "batch_job_failed"]


def test_it_runs_again_the_same_night_once_the_backtest_run_ends(tmp_path):
    s = settings_for(tmp_path, archive())
    runner(s, Exec((0, None)), at("20:45"), REBUILD).run()
    planner, state = Planner(s), json.loads((tmp_path / "state.json").read_text())
    wake = planner.retry_wake(at("20:46"), state)       # old code: no wake for a deferred job (next day's chain)
    assert wake is not None and wake.job == "kite_archive" and wake.at == at("21:00")
    runner(s, Exec((0, None)), at("21:00"), REBUILD).run()          # still computing: deferred again, new wake
    assert record(tmp_path)["status"] == DEFERRED
    ex = Exec((0, None))
    runner(s, ex, at("21:15"), None).run()              # the rebuild ended
    assert ex.calls == ["kite_archive"] and record(tmp_path)["status"] == SUCCESS
    assert planner.retry_wake(at("21:16"), json.loads((tmp_path / "state.json").read_text())) is None


def test_a_kill_with_no_backtest_running_stays_a_transient_failure(tmp_path):
    s = settings_for(tmp_path, archive())
    ex = Exec((-9, "exit code -9", ""))
    runner(s, ex, at("20:45"), None).run()
    rec = record(tmp_path)
    assert len(ex.calls) == 2                           # its in-run retry, as before
    assert rec["status"] == FAILED and rec["failure_class"] == retry_policy.TRANSIENT and rec["next_attempt_at"]


def test_the_probe_never_holds_a_job_on_an_unreadable_backtest_config(monkeypatch):
    import backtest.core as core
    from jobs import runner as runner_module

    def broken(*_a, **_k):
        raise OSError("no config")
    monkeypatch.setattr(core, "load_config", broken)
    assert runner_module.backtest_busy() is None
