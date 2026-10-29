"""Live 29 Oct (no night rest): the deploy's stale-cache rebuild (17:12-18:48 IST) held the backtest run lock, the
after-close chain's backtest_run refused at once (exit 1), spent its retries inside the rebuild and ended FAILED, so
rest_cycle held the stack up all night although the rebuild had left the results current through the session.
Old code: backtest_run was `cli run --gate` (refuses when the lock is held) and stale_check called cli.main directly.
Fixed clock and an injected wait: no sleep, no Kite, no order."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import date, datetime, time
from pathlib import Path

import pytest

from batch_scheduler import chain, retry_policy
from batch_scheduler.jobs import IST, load_settings
from batch_scheduler.runner import SUCCESS, Runner
from batch_scheduler.tests.test_batch_scheduler import job, settings_for
from replay_lab.backtest import coverage, gate_store, run_wait, stale_check
from replay_lab.backtest.cli import single_run_lock

ROOT = Path(__file__).resolve().parents[3]
SESSION = date(2026, 10, 29)
CONFIG: dict = {}


class Held:
    """Another run holding the lock until the fake clock reaches ``release_at`` seconds (never when None)."""
    def __init__(self, root: Path, release_at: float | None):
        self.handle, self.release_at, self.t, self.waits = single_run_lock(root), release_at, 0.0, []
        assert self.handle is not None

    def now(self) -> float:
        return self.t

    def wait(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.t += seconds
        if self.release_at is not None and self.t >= self.release_at and self.handle is not None:
            self.handle.close()
            self.handle = None

    def close(self) -> None:
        if self.handle is not None:
            self.handle.close()


@pytest.fixture
def held(tmp_path):
    made: list[Held] = []

    def make(release_at):
        h = Held(tmp_path, release_at)
        made.append(h)
        return h
    yield make
    for h in made:
        h.close()


def _run(tmp_path, h, *, current=True, budget=3600.0, monkeypatch=None):
    calls, checked = [], []
    monkeypatch.setattr(run_wait, "current_for", lambda root, config, session: (
        checked.append(session) or (current, "current through Thu 29 Oct" if current else "data only to Wed 28 Oct",
                                    {"run_id": "r-rebuild", "started_at": "2026-10-29T11:42:00+00:00",
                                     "finished_at": "2026-10-29T13:18:00+00:00", "cells": 1200})))
    code = run_wait.run(["run", "--gate"], SESSION, budget, root=tmp_path, config=CONFIG, now=h.now, wait=h.wait,
                        main=lambda argv: calls.append(argv) or 0)
    return code, calls, checked


def test_lock_held_then_released_and_results_current_is_success_without_a_second_run(tmp_path, held, monkeypatch,
                                                                                      capsys):
    from batch_scheduler import result
    monkeypatch.setenv(result.ENV, str(tmp_path / "result.json"))
    h = held(release_at=5700.0 / 2)                       # the holder ends 47.5 min into the wait
    code, calls, checked = _run(tmp_path, h, monkeypatch=monkeypatch)
    assert code == 0 and calls == [] and checked == [SESSION]
    assert all(w <= run_wait.POLL_SECONDS for w in h.waits) and h.t >= 2850.0
    out = capsys.readouterr().out
    assert "already current, built by run r-rebuild" in out
    written = result.read(tmp_path / "result.json")
    assert written["already_current"] is True and result.judge(written, require_output=True)[0] == "OK"


def test_lock_held_then_released_and_results_not_current_runs_itself(tmp_path, held, monkeypatch):
    h = held(release_at=600.0)
    code, calls, _ = _run(tmp_path, h, current=False, monkeypatch=monkeypatch)
    assert code == 0 and calls == [["run", "--gate"]]


def test_lock_held_past_the_budget_exits_with_the_retryable_code(tmp_path, held, monkeypatch, capsys):
    h = held(release_at=None)
    code, calls, checked = _run(tmp_path, h, budget=3600.0, monkeypatch=monkeypatch)
    assert code == run_wait.EXIT_LOCK_BUSY and calls == [] and checked == []
    assert h.t == pytest.approx(3600.0)                    # waited exactly the budget, never longer
    err = capsys.readouterr().err
    assert ".backtest-run.lock" in err and "after 60 min" in err
    assert retry_policy.classify(code, err, (2,), ())[0] == retry_policy.TRANSIENT


def test_a_free_lock_runs_at_once_without_a_currency_check(tmp_path, monkeypatch):
    t = [0.0]
    code, calls, checked = _run(tmp_path, type("Free", (), {"now": lambda self: t[0], "wait": lambda self, s: None})(),
                                monkeypatch=monkeypatch)
    assert code == 0 and calls == [["run", "--gate"]] and checked == []


def test_the_budget_is_the_chain_wait_budget_and_the_job_passes_its_session():
    settings = load_settings()
    assert run_wait.budget_seconds() == settings.chain_wait_max_minutes * 60
    backtest_run = next(j for j in settings.jobs if j.name == "backtest_run")
    assert backtest_run.module == "replay_lab.backtest.run_wait" and backtest_run.critical
    assert "--session" in backtest_run.argv(SESSION) and SESSION.isoformat() in backtest_run.argv(SESSION)
    assert backtest_run.timeout_seconds > settings.chain_wait_max_minutes * 60


# ── what counts as current (fail closed) ────────────────────────────────────────────────────────────────────────
def _cache(root: Path, version: str, *, record_newest: str | None):
    path = gate_store.store_path(root, CONFIG)
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE runs (run_id TEXT PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, "
                     "config_version TEXT NOT NULL, as_of TEXT, trials INTEGER, cells INTEGER, status TEXT NOT NULL, "
                     "detail TEXT, inputs_json TEXT)")
        conn.execute("INSERT INTO runs VALUES ('r-rebuild', '2026-10-29T11:42:00+00:00', '2026-10-29T13:18:00+00:00', "
                     "?, NULL, 10, 1200, 'COMPLETE', NULL, NULL)", (version,))
    if record_newest:
        layer = {"label": "index daily bars", "as_of_session": record_newest, "newest_session": record_newest}
        target = coverage.path(root, CONFIG)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps({"layers": {"index_day": layer}, "newest_session": record_newest,
                                      "as_of_session": record_newest, "source": coverage.SOURCE_GATE_RUN,
                                      "written_at": "2026-10-29T13:17:00+00:00"}), encoding="utf-8")


def test_current_needs_the_version_and_a_data_record_holding_the_session(tmp_path, monkeypatch):
    monkeypatch.setattr(gate_store, "current_version", lambda *a, **k: "v-29")
    _cache(tmp_path, "v-29", record_newest="2026-10-29")
    ok, why, run = run_wait.current_for(tmp_path, CONFIG, SESSION)
    assert ok and run["run_id"] == "r-rebuild" and "2026-10-29" in why
    assert run_wait.current_for(tmp_path, CONFIG, None)[0]                       # stale_check: version only


@pytest.mark.parametrize("version, newest", [("v-28", "2026-10-29"), ("v-29", "2026-10-28"), ("v-29", None)])
def test_another_version_older_data_or_no_record_is_never_current(tmp_path, monkeypatch, version, newest):
    monkeypatch.setattr(gate_store, "current_version", lambda *a, **k: "v-29")
    _cache(tmp_path, version, record_newest=newest)
    assert run_wait.current_for(tmp_path, CONFIG, SESSION)[0] is False


@pytest.mark.parametrize("change", [{"source": coverage.SOURCE_DATA_JOBS}, {"written_at": "2026-10-29T11:00:00+00:00"}])
def test_a_record_not_written_by_that_run_is_never_current(tmp_path, monkeypatch, change):
    # the after-close data_coverage job's record (data on disk, not the run) or one older than the run's start
    monkeypatch.setattr(gate_store, "current_version", lambda *a, **k: "v-29")
    _cache(tmp_path, "v-29", record_newest="2026-10-29")
    target = coverage.path(tmp_path, CONFIG)
    target.write_text(json.dumps({**json.loads(target.read_text(encoding="utf-8")), **change}), encoding="utf-8")
    assert run_wait.current_for(tmp_path, CONFIG, SESSION)[0] is False


def test_no_cache_is_not_current(tmp_path):
    assert run_wait.current_for(tmp_path, CONFIG, SESSION) == (False, "no backtest cache yet", {})


# ── the stale-cache rebuild job waits the same way ─────────────────────────────────────────────────────────────
def test_the_stale_rebuild_job_waits_for_the_holder_and_exits_0_when_it_left_the_cache_current(monkeypatch, tmp_path):
    monkeypatch.setattr(stale_check, "status", lambda: {"state": "STALE", "reason": "code changed", "version": "v"})
    monkeypatch.setattr(stale_check, "rebuild_running", lambda: False)
    monkeypatch.setattr(stale_check, "in_live_window", lambda: False)
    monkeypatch.setattr(stale_check, "seconds_until_live_window", lambda: None)
    monkeypatch.setattr("replay_lab.backtest.data_root", lambda bt: None)
    seen = []
    monkeypatch.setattr(run_wait, "run", lambda args, session, budget, **kw: seen.append((args, session, kw)) or 0)
    assert stale_check.main(["--rebuild", "--workers", "1"]) == 0
    assert seen and seen[0][0] == ["run", "--gate", "--workers", "1"] and seen[0][1] is None


# ── the night rest proceeds after such a chain ─────────────────────────────────────────────────────────────────
def _rest_cycle():
    spec = importlib.util.spec_from_file_location("rest_cycle_lock_wait", ROOT / "deploy" / "docker" / "rest_cycle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_rest_proceeds_after_a_chain_whose_backtest_waited_for_the_rebuild(tmp_path, held, monkeypatch):
    s = settings_for(tmp_path, [job("a"), job("backtest_run", "replay_lab.backtest.run_wait", critical=True,
                                            require_output=True, max_retries=1,
                                            args=["--session", "{session}", "--gate"]),
                                job(chain.SUMMARY_JOB, "batch_scheduler.chain")], recovery_sessions=1)
    data = tmp_path / "data"
    data.mkdir()
    h = Held(data, release_at=1800.0)                     # the deploy's rebuild ends 30 min into the wait
    monkeypatch.setattr(run_wait, "current_for", lambda root, config, session: (
        True, "current through Thu 29 Oct", {"run_id": "r-rebuild", "cells": 1200}))
    clock_now = [datetime.combine(SESSION, time(16, 0), IST)]

    def executor(job_, argv, timeout):
        if job_.name != "backtest_run":
            return 0, None
        assert "--session" in argv
        code = run_wait.run(["run", "--gate"], SESSION, 3600.0, root=data, config=CONFIG, now=h.now, wait=h.wait,
                            main=lambda a: pytest.fail("the holder's results are current: no second run"))
        return code, None if code == 0 else "exit code 1"
    try:
        runner = Runner(s, executor=executor, module_check=lambda m: (True, None), sleep=lambda x: None,
                        clock=lambda: clock_now[0], emit=lambda e, **f: None)
        _, outcomes, _ = runner.run()
    finally:
        h.close()
    assert ("backtest_run", SUCCESS) in [(o.job, o.status) for o in outcomes]
    state = json.loads(Path(s.state_file).read_text(encoding="utf-8"))
    summary = chain.summarize(s, state, SESSION, datetime.combine(SESSION, time(19, 0), IST))
    assert summary["done"] and summary["critical_not_ok"] == []
    rc = _rest_cycle()
    decision = rc.rest_decision(summary, session=SESSION, rested=None, awake=None, enabled=True, freeze_held=False,
                                maintenance=False)
    assert decision["action"] == "rest", decision
