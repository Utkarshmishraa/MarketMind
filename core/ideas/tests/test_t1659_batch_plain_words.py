"""T-1659 (owner, System page 24 Oct 2026): batch incidents in plain words.

Seen live: "INCIDENT - Backtest Fetch: failed with exit code 1" at 02:46 IST (state.json: httpx.ConnectError [Errno -2]
Name or service not known - the market-data container had been stopped on purpose), "WARNING - Backtest Run: backtest
version mismatch (no further reason recorded)" while `stale_check --rebuild` was at 97/219, and Paper Replay's exit 2
(its pre-registration file was missing in that image). On the old code each test below fails: the connection failure
is a TRANSIENT INCIDENT that spends the job's attempt, the version warning has no reason and the exit 2 has no cause.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from jobs import retry_policy
from jobs.runner import FAILED, SUCCESS, Runner
from jobs.scheduler_view import view_of
from ideas import backtest_version_watch as watch
from ideas import batch_health
from jobs.tests.test_batch_scheduler import CALENDAR, at, job, settings_for
from backtest.core import gate_store, stale_check

FETCH_DOWN = ("Traceback (most recent call last):\n"
              '  File "/opt/mia/insight_data/gateway_client.py", line 40, in get\n'
              "httpcore.ConnectError: [Errno -2] Name or service not known\n\n"
              "The above exception was the direct cause of the following exception:\n\n"
              "httpx.ConnectError: [Errno -2] Name or service not known\n")
REFUSED = "INFO GET http://ideas:8001/api/ideas/ban-list\nhttpx.ConnectError: [Errno 111] Connection refused\n"
BLACKOUT = {"start": "08:45", "end": "15:45"}
FRI, SAT = date(2026, 10, 23), date(2026, 10, 24)


def is_trading(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in CALENDAR["holidays"]


# ── classification ────────────────────────────────────────────────────────────────────────────────────────────

def test_a_connection_failure_to_a_declared_service_is_dependency_down_in_plain_words():
    cls, why = retry_policy.classify(1, FETCH_DOWN, (2,), ("market-data",))
    assert cls == retry_policy.DEPENDENCY_DOWN                       # old code: TRANSIENT
    assert why == "market-data was not running (stopped or restarting): its address could not be found"
    env = {"ORCHESTRATOR_URL": "http://ideas:8001"}               # a service of this container's environment
    cls, why = retry_policy.classify(1, REFUSED, (), (), env)         # named in the stderr, no declaration needed
    assert (cls, why) == (retry_policy.DEPENDENCY_DOWN,
                          "ideas was not running (stopped or restarting): it refused the connection")


def test_an_outside_site_or_another_error_is_not_a_dependency():
    kite = "httpx.ConnectError: [Errno -3] Temporary failure in name resolution (api.kite.trade:443)\n"
    assert retry_policy.classify(1, kite, (), ())[0] == retry_policy.TRANSIENT       # nothing internal named
    earlier = "WARNING market-data: Name or service not known\nValueError: no catalogue entry for NIFTY\n"
    assert retry_policy.classify(1, earlier, (), ("market-data",))[0] == retry_policy.TRANSIENT   # last error decides
    assert retry_policy.classify(2, FETCH_DOWN, (2,), ("market-data",))[0] == retry_policy.PERMANENT


def test_internal_services_come_from_the_environment_urls():
    env = {"INSIGHT_DATA_BASE_URL": "http://market-data:8004", "AIAD_OLLAMA_URL": "http://host.docker.internal:11434",
           "LOCAL_URL": "http://127.0.0.1:8001", "NOT_A_URL": "market-data"}
    assert retry_policy.internal_services(env) == {"market-data": ("market-data", 8004)}
    assert retry_policy.probe("market-data", {}) is None              # address unknown: nothing to wait for


# ── the runner waits for the service instead of spending attempts ─────────────────────────────────────────────

class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


class Exec:
    def __init__(self, results):
        self.calls, self.results = [], list(results)

    def __call__(self, job, argv, timeout):
        self.calls.append(job.name)
        return self.results.pop(0) if self.results else (0, None)


def fetch_settings(tmp_path):
    return settings_for(tmp_path, [job("backtest_fetch", "backtest.core.cli", catch_up="latest", max_retries=0,
                                       schedule={"after_close_minutes": 30, "hold": "night"},
                                       depends_on=["market-data"], config_error_exit_codes=[2])],
                        night_blackout_ist=BLACKOUT)


def make_runner(settings, ex, clock, probe, events):
    return Runner(settings, executor=ex, module_check=lambda m: (True, None), sleep=clock.sleep, clock=clock,
                  emit=lambda e, **f: events.append((e, f)), dependency_probe=probe)


def state(tmp_path):
    return json.loads((tmp_path / "state.json").read_text())


def test_the_job_waits_for_market_data_to_come_back_and_then_runs(tmp_path):
    s, clock, events = fetch_settings(tmp_path), Clock(at(SAT, "02:46")), []
    answers = iter([False, False, False, True])                      # back after 90 s (3 polls of 30 s)
    ex = Exec([(1, "exit code 1", FETCH_DOWN), (0, None)])
    code, outcomes, _ = make_runner(s, ex, clock, lambda svc: next(answers), events).run()
    assert [o.status for o in outcomes] == [SUCCESS] and len(ex.calls) == 2   # old code: FAILED after 1 attempt
    assert code == 0 and not [f for e, f in events if e == "batch_job_failed"]
    assert ("batch_dependency_back", {"job": "backtest_fetch", "session": "2026-10-23", "service": "market-data"}) in events
    assert clock.now == at(SAT, "02:47") + timedelta(seconds=30)


def test_still_down_is_a_warning_retried_in_the_window_without_using_attempts(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    s, clock, events = fetch_settings(tmp_path), Clock(at(SAT, "02:46")), []
    ex = Exec([(1, "exit code 1", FETCH_DOWN)] * 3)
    code, outcomes, _ = make_runner(s, ex, clock, lambda svc: False, events).run()
    rec = state(tmp_path)["jobs"]["backtest_fetch"]["2026-10-23"]
    assert code == 0 and rec["status"] == FAILED and rec["failure_class"] == "DEPENDENCY_DOWN"
    assert rec["stopped"] is False and rec["passes"] == 0               # old code: a back-off pass used, TRANSIENT
    assert clock.now == at(SAT, "02:56")                                # waited dependency_wait_minutes (10)
    assert rec["next_attempt_at"] == at(SAT, "03:11").isoformat()       # dependency_retry_minutes (15) later
    assert rec["plain_reason"] == "market-data was not running (stopped or restarting): its address could not be found"
    assert rec["reason"].startswith(rec["plain_reason"] + " (exit code 1: httpx.ConnectError")
    assert "not counted against the job, will try again at about 24 Oct 03:11 IST" in rec["retry_status"]
    failed = [f for e, f in events if e == "batch_job_failed"]
    assert failed[0]["severity"] == "WARNING" and failed[0]["plain_reason"] == rec["plain_reason"]   # old: INCIDENT
    clock.now = at(SAT, "03:11")                                        # the next pass: still down, round kept
    make_runner(s, ex, clock, lambda svc: False, events).run()
    rec = state(tmp_path)["jobs"]["backtest_fetch"]["2026-10-23"]
    assert rec["attempts"] == 2 and rec["stopped"] is False and rec["passes"] == 0


def test_missing_the_window_is_an_incident(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    s, events = fetch_settings(tmp_path), []
    clock = Clock(at(date(2026, 10, 26), "08:25"))                     # Monday: the night hold begins at 08:45
    ex = Exec([(1, "exit code 1", FETCH_DOWN)])
    code, outcomes, _ = make_runner(s, ex, clock, lambda svc: False, events).run()
    rec = state(tmp_path)["jobs"]["backtest_fetch"]["2026-10-23"]
    assert rec["failure_class"] == "DEPENDENCY_DOWN" and rec["stopped"] is True and rec["next_attempt_at"] is None
    assert "still down when the job's window ended" in rec["retry_status"] and "26 Oct 08:45 IST" in rec["retry_status"]
    assert [f["severity"] for e, f in events if e == "batch_job_failed"] == ["INCIDENT"] and code == 1


# ── the System incident line's builder (batch-health alerts) ──────────────────────────────────────────────────

def snapshot(tmp_path, records, version=None):
    s = settings_for(tmp_path, [job(name, f"mod.{name}") for name in records])
    st = {"jobs": {name: {"2026-10-23": rec} for name, rec in records.items()}}
    return batch_health.build_snapshot(settings=view_of(s, SAT), state=st, events_config={}, source_status=[],
                                       ban_loaded=lambda d: True, is_trading_day=is_trading, today=SAT,
                                       observed_at=datetime(2026, 10, 24, 4, 0, tzinfo=timezone.utc),
                                       backtest_version=version)


DOWN_RECORD = {"status": "FAILED", "attempts": 1, "exit_code": 1, "failure_class": "DEPENDENCY_DOWN", "stopped": False,
               "plain_reason": "market-data was not running (stopped or restarting): its address could not be found",
               "reason": "market-data was not running (...) (exit code 1: httpx.ConnectError: [Errno -2] ...)",
               "next_attempt_at": "2026-10-24T03:11:00+05:30", "finished_at": "2026-10-24T02:56:00+05:30",
               "retry_status": "attempt 1 could not reach it; not counted against the job, will try again at about ..."}


def test_dependency_down_alert_is_a_warning_in_plain_words_until_the_window_is_missed(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    alert = snapshot(tmp_path, {"backtest_fetch": DOWN_RECORD})["alerts"][0]
    assert alert["severity"] == "WARNING"                                # old code: INCIDENT
    assert alert["plain_reason"] == DOWN_RECORD["plain_reason"]
    alert = snapshot(tmp_path, {"backtest_fetch": {**DOWN_RECORD, "stopped": True, "next_attempt_at": None}})["alerts"][0]
    assert alert["severity"] == "INCIDENT"
    assert alert["plain_reason"].endswith("and it was still down when the job's window ended")


def test_paper_replay_exit_2_names_the_missing_study_file_and_whether_it_is_fixed(tmp_path, monkeypatch):
    reason = ("exit code 2: CONFIG: t857-cap2-15m: pre-registration docs/reviews/2026-10/t857-preregistration.md not "
              "found (write it first); stopped after 1 attempt(s): permanent failure (configuration error (exit code 2))")
    (tmp_path / "docs/reviews/2026-10").mkdir(parents=True)
    assert batch_health.missing_file_text(reason, (tmp_path,), "") == (
        "a study file it needs (docs/reviews/2026-10/t857-preregistration.md) was missing in that version; "
        "still missing in the running version")
    (tmp_path / "docs/reviews/2026-10/t857-preregistration.md").write_text("x")
    assert batch_health.missing_file_text(reason, (tmp_path,), "3431cf51abc") == (
        "a study file it needs (docs/reviews/2026-10/t857-preregistration.md) was missing in that version; "
        "fixed since: the running version (build 3431cf51) has it")
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    monkeypatch.setenv("MARKETMIND_BUILD_SHA", "3431cf51abc")
    record = {"status": "FAILED", "attempts": 1, "exit_code": 2, "failure_class": "PERMANENT", "stopped": True,
              "reason": reason, "finished_at": "2026-10-23T16:45:30+05:30"}
    alert = snapshot(tmp_path, {"paper_replay": record})["alerts"][0]    # this repository has the file
    assert alert["severity"] == "INCIDENT" and alert["plain_reason"].endswith("(build 3431cf51) has it")


# ── the backtest version warning ──────────────────────────────────────────────────────────────────────────────

STALE = {"state": "STALE", "version": "v-new", "built_for": "v-old", "changed": None, "rebuild": None}


def assess(version):
    return watch.assess(session=SAT, version=version, counts=None, mode="enforce_negative",
                        observed_at=datetime(2026, 10, 24, 3, 26, tzinfo=timezone.utc))


def test_a_running_rebuild_says_how_far_it_is():
    rebuild = {"state": "RUNNING", "version": "v-new", "started_at": "2026-10-24T03:10:00+00:00",
               "fo": {"done": 97, "total": 219}, "equity": None}
    result = assess({**STALE, "rebuild": rebuild})
    assert result["plain_reason"] == "rebuilding for the new version: 97 of 219 symbols (started 24 Oct 08:40 IST)"
    assert "97 of 219 symbols" in result["message"]
    alert = watch.alert(result)
    assert alert["kind"] == "BACKTEST_VERSION_MISMATCH" and alert["plain_reason"] == result["plain_reason"]
    equity = {**rebuild, "fo": {"done": 219, "total": 219}, "equity": {"done": 50, "total": 400}}
    assert assess({**STALE, "rebuild": equity})["plain_reason"].startswith(
        "rebuilding for the new version: F&O symbols done, 50 of 400 stocks")


def test_without_a_rebuild_it_names_the_changed_files_never_no_reason():
    changed = ["ideas/ideas/options.py", "config/ideas.yaml", "market_rates.py", "orchestrator/numeric.py",
               "backtest/outcomes.py"]
    reason = assess({**STALE, "changed": changed})["plain_reason"]
    assert reason == ("results were built for an older version; changed since: ideas/ideas/options.py, "
                      "config/ideas.yaml, market_rates.py, orchestrator/numeric.py and 1 more; the previous "
                      "build's results stay in use, labelled; they are rebuilt by hand or at the next scheduled slot")
    old_run = assess(STALE)["plain_reason"]
    assert "which file changed is not known" in old_run and "v-old" in old_run and "no further reason" not in old_run


def _store(tmp_path, monkeypatch):
    path = tmp_path / "gate.sqlite3"
    store = gate_store.GateStore(path)
    store.initialize()
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", str(tmp_path))   # T-4138: never a stand-in a lazily imported module copies
    monkeypatch.setattr(gate_store, "store_path", lambda root, bt: path)
    return store


def test_stale_check_names_the_inputs_changed_since_the_stored_run(tmp_path, monkeypatch):
    store = _store(tmp_path, monkeypatch)
    monkeypatch.setattr(gate_store, "gate_config_version", lambda *a, **k: "v-new")
    run = store.begin_run("v-old", None, inputs={"config/ideas.yaml": "aaa", "ideas/ideas/options.py": "bbb"})
    store.finish_run(run, "v-old", [], [], 0)
    monkeypatch.setattr(gate_store, "version_inputs", lambda *a, **k: {"config/ideas.yaml": "aaa",
                                                                       "ideas/ideas/options.py": "ccc"})
    s = stale_check.status()
    assert s["changed"] == ["ideas/ideas/options.py"] and "changed since the stored run" in s["reason"]


def test_every_run_records_the_inputs_of_its_version():
    inputs = gate_store.version_inputs()
    assert set(inputs) == ({f"config/{n}" for n in gate_store.VERSIONED_CONFIG[:4]}
                           | {"config/risk.yaml (backtest_gate)", "config/backtest.yaml (engine, gate_cache, history_from)"}
                           | set(gate_store.IMPLEMENTATION_FILES))


def test_the_rebuild_writes_progress_that_the_status_reads(tmp_path):
    now = datetime(2026, 10, 24, 3, 55, tzinfo=timezone.utc)
    out = []

    class Sink:
        def write(self, text):
            out.append(text)

        def flush(self):
            pass

    writer = stale_check.ProgressWriter(Sink(), tmp_path, "v-new", "v-old", clock=lambda: now)
    print("a backtest run is already in progress: not starting a second one", file=writer)
    assert not stale_check.progress_path(tmp_path).exists()           # a refused run never claims the file
    print("96/219 HDFCBANK: 3 trades", file=writer)
    print("97/219 ICICIBANK: 0 trades", file=writer)
    assert "".join(out).endswith("97/219 ICICIBANK: 0 trades\n")       # the log still gets every line
    progress = stale_check.rebuild_progress(tmp_path, now)
    assert progress["state"] == "RUNNING" and progress["fo"] == {"done": 97, "total": 219}
    assert stale_check.rebuild_progress(tmp_path, now + timedelta(hours=1)) is None   # not updated: killed
    writer.finish("FINISHED")
    assert stale_check.rebuild_progress(tmp_path, now) is None


def test_t4211_the_messages_say_how_the_results_get_rebuilt_not_when_a_deploy_does_it():
    """T-4211: a deploy starts no rebuild (loop.stale_rebuild.on_deploy false, T-4209), so no line promises "the
    rebuild" (after 15:45 or tonight): the previous build's results are labelled and rebuilt by hand or at the next
    scheduled slot. Fails on the old code ("no backtest figure until the rebuild")."""
    now = datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc)
    blind = watch.assess(session=date(2026, 11, 19), version=STALE, counts={"checked": 4, "blind": 4, "with_figure": 0, "blind_share": 1.0},
                         mode="enforce_negative", observed_at=now)
    assert "until the results are rebuilt (by hand, or at the next scheduled slot)" in blind["message"]
    assert "until the rebuild" not in blind["message"] and "15:45" not in blind["message"]
    earlier = watch.assess(session=date(2026, 11, 19), version={**STALE, "state": "CURRENT"},
                           counts={"checked": 4, "blind": 2, "with_figure": 2, "blind_share": 0.5}, mode="enforce_negative", observed_at=now)
    assert "before the results were rebuilt" in earlier["message"] + earlier["plain_reason"]
