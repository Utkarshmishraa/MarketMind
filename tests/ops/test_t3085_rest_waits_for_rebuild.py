"""T-3085 (6 Nov 2026): the night rest stopped a running backtest rebuild (a deploy started it, the rest stopped it 24 min
later, results stale until the next start), and start_failed was logged in a deploy and right after the rest, from the
morning's attempt that had come up.

Fixed clocks, fake reads (no Docker, no HTTP, no process is started). Fails on the old code: rest_step had no rebuild
state to wait for and start_step reported the morning's attempt as failed."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("rest_cycle_t3085", ROOT / "deploy" / "docker" / "rest_cycle.py")
rc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rc)

CONF = rc.POLICY.load_conf()
SCHEDULE = rc.POLICY.session_reader(CONF)
IST = rc.POLICY.session_module().IST
THU, FRI = date(2026, 10, 15), date(2026, 10, 16)   # Thursday's rest is limited by Friday's morning start
DONE = {"session": "2026-10-15", "done": True, "verdict": "OK", "critical": [], "critical_not_ok": []}
RUNNING = {"state": "running", "line": "a backtest rebuild is running (started X)"}
NONE = {"state": "none", "line": ""}


def at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime(day.year, day.month, day.day, hh, mm, tzinfo=IST)


def latest() -> datetime:
    day, _clock, begins = rc.next_morning_start(at(THU, 18), CONF, SCHEDULE)
    assert day == FRI
    return begins - timedelta(minutes=int(CONF["NIGHTLY_RUN_MINUTES"]))


def docker(*args, timeout=60):
    return subprocess.CompletedProcess(args, 0, json.dumps(DONE), "")


def step(when: datetime, status: dict, state: dict, tmp_path: Path, launched: list, dry_run: bool = False) -> tuple[dict, dict]:
    new: dict = {}
    out = rc.rest_step(state, new, CONF, when.timestamp(), dry_run=dry_run, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path,
                       rebuild=lambda: status)
    return out, new


def rows(tmp_path: Path) -> list[dict]:
    log = tmp_path / rc.REST_LOG
    return [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_a_running_rebuild_holds_the_rest_and_says_so_once(tmp_path):
    launched, state = [], {}
    for minute in range(3):                                    # the watchdog runs every minute
        out, state = step(at(THU, 18, minute), RUNNING, state, tmp_path, launched)
    assert launched == [] and out["action"] == "none" and "rested_session" not in state["rest"]
    assert [r["event"] for r in rows(tmp_path)] == ["rest_held"]
    assert "a backtest rebuild is running" in rows(tmp_path)[0]["reason"]
    assert "at the latest until" in rows(tmp_path)[0]["reason"]


def test_the_rest_goes_ahead_once_the_rebuild_ended(tmp_path):
    launched, state = [], {}
    _, state = step(at(THU, 18), RUNNING, state, tmp_path, launched)
    out, state = step(at(THU, 20), NONE, state, tmp_path, launched)
    assert out["action"] == "rest" and state["rest"]["rested_session"] == "2026-10-15"
    assert launched[0][-2:] == ["rest", "2026-10-15"]
    assert [r["event"] for r in rows(tmp_path)] == ["rest_held", "rest_wait_ended"]


def test_with_no_rebuild_the_rest_is_as_before_with_no_extra_row(tmp_path):
    launched: list = []
    out, _ = step(at(THU, 18), NONE, {}, tmp_path, launched)
    assert out["action"] == "rest" and len(launched) == 1 and rows(tmp_path) == []


@pytest.mark.parametrize("status", [RUNNING, {"state": "unknown", "line": "the backtest rebuild state could not be read (x)"}])
def test_past_the_latest_time_no_rest_starts_and_the_rebuild_keeps_running(tmp_path, status):
    # T-3443 (13 Nov 2026): past the night's last rest time a rest only cuts the rebuild and the stack's start; the
    # chain is recorded done and the stack stays up (it went ahead before and stopped the stack at 07:59)
    launched: list = []
    out, state = step(latest() - timedelta(minutes=1), status, {}, tmp_path, launched)
    assert out["action"] == "none" and launched == [] and state["rest"]["rebuild_wait"] is True
    out, state = step(latest(), status, state, tmp_path, launched)
    assert out["action"] == "none" and launched == [] and "rebuild_wait" not in state["rest"]
    last = rows(tmp_path)[-1]
    assert last["event"] == "rest_skipped" and "too late for a night rest" in last["reason"]


def test_the_latest_time_comes_from_ops_conf_and_leaves_the_night_suite_its_time():
    assert rc.nightly_decision(latest(), CONF, SCHEDULE)["action"] == "start"
    assert rc.nightly_decision(latest() + timedelta(minutes=1), CONF, SCHEDULE)["action"] == "skip"
    assert rc.rest_latest(at(THU, 18), {**CONF, "NIGHTLY_RUN_MINUTES": ""}, SCHEDULE) is None
    assert rc.rest_latest(at(THU, 18), {**CONF, "NIGHTLY_RUN_MINUTES": "x"}, SCHEDULE) is None
    # the one hold rule reads a missing MORNING_START as the whole day held: an earlier limit, never an open-ended wait
    assert rc.rest_latest(at(THU, 18), {**CONF, "MORNING_START": ""}, SCHEDULE) < latest()


def test_with_no_latest_time_the_rest_never_waits_and_logs_it(tmp_path):
    launched: list = []
    out = rc.rest_step({}, {}, {**CONF, "NIGHTLY_RUN_MINUTES": ""}, at(THU, 18).timestamp(), dry_run=False, maintenance=False, freeze_held=False,
                       schedule=SCHEDULE, docker=docker, launch=launched.append, state_dir=tmp_path,
                       rebuild=lambda: RUNNING)
    assert out["action"] == "rest" and len(launched) == 1
    assert rows(tmp_path)[0]["event"] == "rest_wait_over" and "no latest time" in rows(tmp_path)[0]["reason"]


def test_a_dry_run_writes_nothing(tmp_path):
    out, new = step(at(THU, 18), RUNNING, {}, tmp_path, [], dry_run=True)
    assert out["action"] == "none" and rows(tmp_path) == [] and "rebuild_wait" not in new["rest"]


def test_the_rebuild_is_read_only_when_a_rest_would_follow(tmp_path):
    out = rc.rest_step({"rest": {"rested_session": "2026-10-15"}}, {}, CONF, at(THU, 18).timestamp(), dry_run=False,
                       maintenance=False, freeze_held=False, schedule=SCHEDULE,
                       docker=lambda *a, **k: pytest.fail("no read needed"), launch=lambda a: None, state_dir=tmp_path,
                       rebuild=lambda: pytest.fail("no read needed"))
    assert out["action"] == "none"


@pytest.mark.parametrize("code,body,expected", [
    (200, {"backtest_version": {"version_state": "STALE", "rebuild": {"state": "RUNNING", "started_at": "T"}}}, "running"),
    (200, {"backtest_version": {"version_state": "STALE", "rebuild": None}}, "none"),   # finished, failed or killed
    (200, {"backtest_version": {"version_state": "CURRENT"}}, "none"),
    (200, {"backtest_version": {"version_state": "STALE", "rebuild": {"state": "UNREADABLE", "error": "ValueError"}}}, "unknown"),
    (200, {"backtest_version": {"version_state": None, "state": "UNKNOWN"}}, "unknown"),
    (200, {"jobs": [], "read_only": True}, "unknown"),                                  # the route's own error answer
    (404, None, "unknown"),
    (None, None, "unknown"),
])
def test_the_route_answer_is_read_as_the_rebuilds_own_state(code, body, expected):
    assert rc.rebuild_status(code, body)["state"] == expected


def test_the_host_reads_it_over_http_from_the_web_front_door_and_the_watchdog_passes_it():
    urls = []

    def http(url, timeout=10):
        urls.append(url)
        return 200, {"backtest_version": {"version_state": "CURRENT"}}
    assert rc.read_rebuild(http)["state"] == "none"
    assert urls == [f"{rc.WEB}/api/ideas/batch-health"]
    routes = (ROOT / "core" / "ideas" / "batch_health.py").read_text(encoding="utf-8")
    assert "@router.get('/api/ideas/batch-health')" in routes
    watchdog = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert "rebuild=REST.read_rebuild" in watchdog


# ── no start_failed from a morning attempt that is over ───────────────────────────────────────────────────────────

WINDOW = {"day": "2026-10-16", "session": True, "verified": True, "start": "x", "clock": "z"}   # a clock after the start
ATTEMPT = at(FRI, 8, 0).timestamp()
DOWN: list[dict] = []


def start(tmp_path: Path, now: datetime, mine: dict, **kw) -> dict:
    args = dict(window=WINDOW, rested=None, rows=DOWN, maintenance=False, dry_run=False, launch=lambda a: None,
                state_dir=tmp_path, deploying="")
    out = rc.start_step({"start": {"day": "2026-10-16", **mine}}, {}, now.timestamp(), **{**args, **kw})
    return {"out": out, "events": [r["event"] for r in rows(tmp_path)]}


def test_no_start_failed_right_after_the_rest(tmp_path):
    got = start(tmp_path, at(FRI, 18), {"attempts": [ATTEMPT], "up_logged": True}, rested="2026-10-16")
    assert got["events"] == [] and got["out"]["actions"] == []
    got = start(tmp_path, at(FRI, 18), {"attempts": [ATTEMPT]}, rested="2026-10-16")   # also if it never logged 'up'
    assert got["events"] == [] and got["out"]["actions"] == []


@pytest.mark.parametrize("kw", [{"maintenance": True}, {"deploying": "deploy abc"}])
def test_no_start_failed_while_a_deploy_recreates_the_containers(tmp_path, kw):
    got = start(tmp_path, at(FRI, 17), {"attempts": [ATTEMPT]}, **kw)
    assert got["events"] == [] and got["out"]["actions"] == []


def test_an_attempt_that_came_up_is_not_a_failed_one_when_the_stack_goes_down_later(tmp_path):
    got = start(tmp_path, at(FRI, 17), {"attempts": [ATTEMPT], "up_logged": True})
    assert "start_failed" not in got["events"]


def test_a_start_that_never_came_up_is_still_reported(tmp_path):
    got = start(tmp_path, datetime.fromtimestamp(ATTEMPT + rc.START_GRACE_S, timezone.utc), {"attempts": [ATTEMPT]})
    assert "start_failed" in got["events"] and {a["action"] for a in got["out"]["actions"]} == {"report"}


def test_a_new_attempt_has_to_come_up_again(tmp_path):
    new: dict = {}
    rc.start_step({"start": {"day": "2026-10-16", "attempts": [ATTEMPT], "up_logged": True}}, new, at(FRI, 17).timestamp(),
                  window=WINDOW, rested=None, rows=DOWN, maintenance=False, dry_run=False, launch=lambda a: None,
                  state_dir=tmp_path)
    assert len(new["start"]["attempts"]) == 2 and "up_logged" not in new["start"]
