"""T-3304 (6-12 Nov 2026): the watchdog held the night rest every night ("the chain ... is still running (still to run:
capture_recover)": the job was DEFERRED, nothing ran it again) and the nightly full suite, which only the rest started,
never ran.

Fixed clocks, fake reads (no Docker, no process is started). Fails on the old code: a DEFERRED job or a critical job
that failed with no retry left held the rest (and the collector's rest) forever, and nothing but the rest started the
nightly suite (rest_cycle had no nightly_step)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rc = _load("rest_cycle_t3304", ROOT / "deploy" / "docker" / "rest_cycle.py")
wd = _load("watchdog_t3304", ROOT / "deploy" / "docker" / "watchdog.py")
CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
THU, FRI = date(2026, 10, 15), date(2026, 10, 16)
MAX = rc.hold_max_minutes(CONF)
COLLECTOR_JOBS = ("signal_outcomes", "live_reconcile", "kite_archive")


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def summary(**kw) -> dict:
    base = {"session": "2026-10-15", "done": False, "verdict": "INCOMPLETE", "waiting": ["capture_recover"],
            "retrying": [], "failed": [], "critical": [], "critical_not_ok": [],
            "counts": {"ok": 27, "failed": 0, "waiting": 1, "not_run": 0}}
    return {**base, **kw}


def rows(tmp_path: Path) -> list[dict]:
    log = tmp_path / rc.REST_LOG
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def rest_pass(body: dict, when: datetime, state: dict, tmp_path: Path, launched: list, conf=CONF, dry_run=False):
    new: dict = {}
    out = rc.rest_step(state, new, conf, when.timestamp(), dry_run=dry_run, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(body), ""),
                       launch=launched.append, state_dir=tmp_path, rebuild=lambda: {"state": "none", "line": ""})
    return out, new


# ── the night rest ────────────────────────────────────────────────────────────────────────────────────────────────

def test_the_config_value_is_in_ops_conf_and_read_with_a_default():
    assert int(CONF["REST_HOLD_MAX_MINUTES"]) == MAX == 120
    assert rc.hold_max_minutes({"REST_HOLD_MAX_MINUTES": "45"}) == 45
    assert rc.hold_max_minutes({}) == rc.hold_max_minutes({"REST_HOLD_MAX_MINUTES": "x"}) == rc.REST_HOLD_MAX_MINUTES


def test_a_deferred_job_holds_the_rest_only_for_the_bounded_wait_then_one_incident(tmp_path):
    launched, state = [], {}
    start = at(THU, 18, 0)
    for minutes in (0, 1, MAX - 1):                                   # held, said once, the clock kept
        out, state = rest_pass(summary(), start + timedelta(minutes=minutes), state, tmp_path, launched)
        assert out["action"] == "none" and "capture_recover" in out["reason"] and "at most 120 min" in out["reason"]
    assert launched == [] and datetime.fromisoformat(state["rest"]["stuck_hold"]["since"]) == start
    out, state = rest_pass(summary(), start + timedelta(minutes=MAX), state, tmp_path, launched)   # old: held forever
    assert out["action"] == "rest" and launched[0][-2:] == ["rest", "2026-10-15"]
    assert out["incident"]["action"] == "report" and "capture_recover" in out["incident"]["reason"]
    assert state["rest"]["rested_session"] == "2026-10-15" and "stuck_hold" not in state["rest"]
    assert [r["event"] for r in rows(tmp_path)] == ["rest_held", "rest_hold_over"]
    assert rows(tmp_path)[-1]["jobs"] == ["capture_recover"]
    again, _ = rest_pass(summary(), start + timedelta(minutes=MAX + 1), state, tmp_path, launched)
    assert again["action"] == "none" and "incident" not in again and len(launched) == 1   # once


def test_a_critical_job_that_failed_with_no_retry_left_is_bounded_too(tmp_path):
    body = summary(done=True, verdict="FAILED", waiting=[], failed=["day_close"],
                   counts={"ok": 27, "failed": 1, "waiting": 0, "not_run": 0},
                   critical_not_ok=[{"job": "day_close", "status": "FAILED", "reason": "x"}])
    launched, state = [], {}
    _, state = rest_pass(body, at(THU, 18), state, tmp_path, launched)
    out, _ = rest_pass(body, at(THU, 18) + timedelta(minutes=MAX), state, tmp_path, launched)
    assert out["action"] == "rest" and "day_close" in out["incident"]["reason"] and len(launched) == 1


@pytest.mark.parametrize("body", [
    summary(counts={"ok": 26, "failed": 0, "waiting": 1, "not_run": 1}),          # a job still to run: the chain runs
    summary(waiting=[], retrying=["kite_archive"], failed=["kite_archive"],       # a retry is pending
            counts={"ok": 27, "failed": 1, "waiting": 0, "not_run": 0}),
    {k: v for k, v in summary().items() if k != "counts"},                         # an older summary that does not say
])
def test_a_chain_still_running_or_retrying_holds_as_before(tmp_path, body):
    launched, state = [], {}
    for hours in (0, 4, 10):
        out, state = rest_pass(body, at(THU, 18) + timedelta(hours=hours), state, tmp_path, launched)
        assert out["action"] == "none" and "incident" not in out
    assert launched == [] and "stuck_hold" not in state["rest"]


def test_the_wait_comes_from_ops_conf_and_a_dry_run_keeps_no_clock(tmp_path):
    launched, state = [], {}
    conf = {**CONF, "REST_HOLD_MAX_MINUTES": "30"}
    _, state = rest_pass(summary(), at(THU, 18), state, tmp_path, launched, conf=conf)
    out, _ = rest_pass(summary(), at(THU, 18, 30), state, tmp_path, launched, conf=conf)
    assert out["action"] == "rest" and len(launched) == 1
    _, dry = rest_pass(summary(), at(THU, 18), {}, tmp_path / "dry", [], dry_run=True)
    assert "stuck_hold" not in dry["rest"] and rows(tmp_path / "dry") == []


def test_the_host_rule_for_a_pending_retry_is_the_chain_summarys_rule(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "core"))
    for name in [m for m in sys.modules if m == "jobs" or m.startswith("jobs.")]:
        monkeypatch.delitem(sys.modules, name)
    from jobs import chain
    for record in ({"status": "FAILED", "next_attempt_at": "x"}, {"status": "TIMEOUT", "retry_until": "x"},
                   {"status": "FAILED", "next_attempt_at": "x", "stopped": True}, {"status": "FAILED"},
                   {"status": "DEFERRED", "next_attempt_at": "x"}, {}):
        assert rc._record_retrying(record) == chain._retrying(record), record


# ── the collector's own rest ──────────────────────────────────────────────────────────────────────────────────────

def jobs_state(**status) -> dict:
    return {name: {"2026-10-16": status.get(name, {"status": "SUCCESS"})} for name in COLLECTOR_JOBS}


def collector_pass(state_jobs, when, state, tmp_path, launched):
    def docker(*args, timeout=60):
        if args[2] == "cat":
            return subprocess.CompletedProcess(args, 0, json.dumps({"jobs": state_jobs}), "")
        return subprocess.CompletedProcess(args, 0, "", "")             # test -f: the tape is compacted
    new: dict = {}
    out = rc.collector_rest_step(state, new, CONF, when.timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                                 schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path,
                                 jobs=COLLECTOR_JOBS)
    return out, new


def test_a_deferred_collector_job_holds_the_collector_only_for_the_bounded_wait(tmp_path):
    stuck = jobs_state(kite_archive={"status": "DEFERRED", "reason": "blackout"})
    launched, state = [], {}
    out, state = collector_pass(stuck, at(FRI, 16, 20), state, tmp_path, launched)
    assert out["action"] == "none" and "at most 120 min" in out["reason"]
    out, state = collector_pass(stuck, at(FRI, 16, 20) + timedelta(minutes=MAX - 1), state, tmp_path, launched)
    assert out["action"] == "none" and launched == []
    out, state = collector_pass(stuck, at(FRI, 16, 20) + timedelta(minutes=MAX), state, tmp_path, launched)
    assert out["action"] == "rest-collector" and launched[0][-2:] == ["rest-collector", "2026-10-16"]
    assert "kite_archive" in out["incident"]["reason"] and out["incident"]["service"] == "collector-rest"
    assert [r["event"] for r in rows(tmp_path)] == ["collector_rest_held", "collector_rest_hold_over"]


@pytest.mark.parametrize("record", [{"status": "FAILED", "next_attempt_at": "2026-10-16T17:00:00+05:30"},
                                    {"status": "RUNNING"}, None])
def test_a_collector_job_with_a_retry_or_still_to_run_holds_as_before(tmp_path, record):
    state_jobs = jobs_state(kite_archive=record) if record else {k: v for k, v in jobs_state().items() if k != "kite_archive"}
    launched, state = [], {}
    for hours in (0, 3, 6):
        out, state = collector_pass(state_jobs, at(FRI, 16, 20) + timedelta(hours=hours), state, tmp_path, launched)
        assert out["action"] == "none" and "incident" not in out
    assert launched == []


# ── the watchdog writes the incident ──────────────────────────────────────────────────────────────────────────────

def test_the_watchdog_writes_one_incident_row_naming_the_jobs(tmp_path):
    note = {"action": "rest", "incident": {"service": "after-close-chain", "action": "report", "reason": "on capture_recover"}}
    assert wd.rest_incident_actions(note) == [note["incident"]]
    assert wd.rest_incident_actions({"action": "none", "collector": {"incident": {"service": "collector-rest"}}}) \
        == [{"service": "collector-rest"}]
    assert wd.rest_incident_actions({"action": "none", "collector": {"action": "none"}}) == []
    path = tmp_path / "incidents.jsonl"
    wd.write_incident(path, {"at": "20261015T200000Z", "actions": wd.rest_incident_actions(note)})
    row = json.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert row["actions"][0]["reason"] == "on capture_recover" and row["count"] == 1
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "rest_incidents = rest_incident_actions(rest_note)" in text and "REST.nightly_step(" in text


# ── the nightly suite without the rest ────────────────────────────────────────────────────────────────────────────

def latest() -> datetime:
    return rc.rest_latest(at(THU, 20), CONF, SCHEDULE)


def nightly_pass(when, state, tmp_path, launched, dry_run=False):
    new: dict = {}
    out = rc.nightly_step(state, new, CONF, when.timestamp(), dry_run=dry_run, schedule=SCHEDULE,
                          launch=launched.append, state_dir=tmp_path)
    return out, new


def test_the_watchdog_starts_the_nightly_suite_once_when_no_rest_did(tmp_path):
    fallback = int(CONF["NIGHTLY_FALLBACK_MINUTES"])
    launched, state = [], {}
    out, state = nightly_pass(at(THU, 20), state, tmp_path, launched)                 # the evening: the rest's job
    assert out["action"] == "none" and launched == []
    out, state = nightly_pass(latest() - timedelta(minutes=fallback), state, tmp_path, launched)   # old: never
    assert out["action"] == "start" and launched == [rc.NIGHTLY]
    assert rows(tmp_path)[-1]["event"] == "nightly" and rows(tmp_path)[-1]["by"] == "watchdog"
    again, _ = nightly_pass(latest() - timedelta(minutes=fallback - 5), state, tmp_path, launched)
    assert again["action"] == "none" and len(launched) == 1
    # the rest that comes after it does not start a second suite
    host = _Host(latest())
    assert rc._rest(host, "2026-10-15", state_dir=tmp_path, conf=CONF, schedule=SCHEDULE, ai_on=False) == 0
    assert host.started == [] and "already started" in rows(tmp_path)[-1]["nightly"]


def test_a_suite_the_rest_decided_is_not_started_again_and_past_the_latest_time_none(tmp_path):
    host = _Host(at(THU, 19))
    assert rc._rest(host, "2026-10-15", state_dir=tmp_path, conf=CONF, schedule=SCHEDULE, ai_on=False) == 0
    assert host.started == [rc.NIGHTLY]
    out, _ = nightly_pass(latest() - timedelta(minutes=10), {}, tmp_path, launched := [])
    assert out["action"] == "none" and launched == []
    out, _ = nightly_pass(latest() + timedelta(minutes=1), {}, tmp_path / "other", launched)
    assert out["action"] == "none" and launched == []                                    # too close to the morning start
    out, new = nightly_pass(latest() - timedelta(minutes=10), {}, tmp_path / "dry", launched, dry_run=True)
    assert out["action"] == "start" and launched == [] and rows(tmp_path / "dry") == [] and new["nightly"] == {}


class _Host:
    def __init__(self, clock: datetime):
        self.clock, self.started, self.commands, self.lines = clock, [], [], []

    def run(self, argv, timeout=3600):
        self.commands.append(argv)
        return 0, ""

    def start(self, argv):
        self.started.append(argv)

    def now(self):
        return self.clock

    def say(self, line):
        self.lines.append(line)
