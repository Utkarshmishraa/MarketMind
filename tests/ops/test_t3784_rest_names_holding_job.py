"""T-3784 (16 Nov 2026): Test a day refused its nightly run on a stale mark, the chain retried it, and the watchdog's
rest log said only "the chain of 2026-11-16 has not finished (newest summary: 2026-11-13)" while it held the night
rest. The held line now names the job, its state, its retry time and its reason, read from the scheduler state; the
collector's line says a job the chain has not reached is "not started yet" (not "not run").

Fake docker and fixed clocks only. Fails on the old code: the reason carried no job and no state."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3784", ROOT / "deploy" / "docker" / "rest_cycle.py")
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
MON = date(2026, 11, 16)
KEY = MON.isoformat()
REFUSED = "Test a day 2026-11-16: REFUSED a run of 2026-11-16 was still running; one run at a time"
STATE = {"backtest_run": {KEY: {"status": "SUCCESS"}},
         "test_day_run": {KEY: {"status": "FAILED", "reason": REFUSED, "next_attempt_at": "2026-11-16T15:20:00+00:00"}},
         "kite_archive": {"2026-11-13": {"status": "FAILED"}}}


@pytest.fixture(autouse=True)
def _no_real_deploy_lock(monkeypatch):
    monkeypatch.setattr(rc, "acquire_deploy_lock", lambda *a, **k: rc._NoLock())


def test_the_held_line_names_the_job_its_state_and_its_retry():
    old = {"session": "2026-11-13", "done": True}
    decision = rc.rest_decision(old, session=MON, rested=None, awake=None, enabled=True, freeze_held=False,
                                maintenance=False, jobs_state=STATE)
    assert decision["action"] == "none"
    reason = decision["reason"]
    assert reason.startswith("the chain of 2026-11-16 has not finished (newest summary: 2026-11-13)")
    assert "test_day_run failed, tried again at about 20:50 IST" in reason and "one run at a time" in reason
    assert "backtest_run" not in reason and "kite_archive" not in reason   # success, and another session's result


def test_a_failed_job_with_no_retry_left_says_so_and_a_still_running_chain_too():
    state = {"test_day_run": {KEY: {"status": "TIMEOUT", "stopped": True}}}
    running = {"session": KEY, "done": False, "retrying": []}
    reason = rc.rest_decision(running, session=MON, rested=None, awake=None, enabled=True, freeze_held=False,
                              maintenance=False, jobs_state=state)["reason"]
    assert "still running" in reason and "test_day_run timeout, no retry left" in reason
    assert rc.chain_progress(None, KEY) == "" and rc.chain_progress({}, KEY) == ""


def test_the_watchdog_step_reads_the_state_only_while_the_chain_is_unfinished(tmp_path):
    calls = []

    def docker(*args, timeout=60):
        calls.append(args[-1])
        body = {"session": "2026-11-13", "done": True} if args[-1].endswith("latest.json") else {"jobs": STATE}
        return subprocess.CompletedProcess(args, 0, json.dumps(body), "")
    now = datetime(2026, 11, 16, 20, 40, tzinfo=IST).timestamp()
    new = {}
    out = rc.rest_step({}, new, {**CONF, "CHAIN_REST_ENABLED": "1"}, now, dry_run=False, maintenance=False,
                       freeze_held=False, schedule=SCHEDULE, docker=docker, launch=lambda argv: None,
                       state_dir=tmp_path)
    assert out["action"] == "none" and "test_day_run failed" in out["reason"]
    assert [c.rsplit("/", 1)[-1] for c in calls] == ["latest.json", "state.json"]
    rows = [json.loads(line) for line in (tmp_path / rc.REST_LOG).read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["event"] == "rest_held" and "test_day_run failed" in rows[-1]["reason"]
