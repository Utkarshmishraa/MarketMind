"""T-3784 follow-up: Test a setup clears a stale RUNNING mark the way Test a day does, by its owner record (container
host, boot id, pid and the pid's start time; day_runs.clear_stale, the one function), never by the mark's age. Before,
a mark left by a restarted jobs container refused every new run ("one at a time") until it was over two hours old.

SIMULATED fixtures only (tmp folders, a fake process table, a fixed clock)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from backtest import setup_runs
from backtest.sandbox import day_runs

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 6, 18, 0, tzinfo=IST)   # a Friday after the close
BODY = {"config": {}, "date_from": "2026-10-15", "date_to": "2026-11-06", "nearby": False}
HERE = {"host": "jobs-b", "boot_id": "boot-1", "pid": 40, "pid_start": "9000"}


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv(setup_runs.HOME_ENV, str(tmp_path / "home"))
    monkeypatch.setenv(setup_runs.RUNS_ENV, str(tmp_path / "runs"))
    monkeypatch.setenv("MIA_FREEZE_START", "08:15")
    monkeypatch.setenv("MIA_FREEZE_END", "15:45")
    (tmp_path / "runs").mkdir()
    monkeypatch.setattr(day_runs, "run_owner", lambda pid=None: dict(HERE))
    return tmp_path


def _running(dirs, owner, minutes_ago=5):
    first = setup_runs.submit(BODY, NOW - timedelta(minutes=1))
    status = dirs / "runs" / first["run_id"] / setup_runs.STATUS_FILE
    status.parent.mkdir()
    body = {"run_id": first["run_id"], "state": "RUNNING", "started_at": (NOW - timedelta(minutes=minutes_ago)).isoformat()}
    if owner is not None:
        body["owner"] = owner
    status.write_text(json.dumps(body), encoding="utf-8")
    return status


@pytest.mark.parametrize("owner, table, why", [
    ({"host": "jobs-a", "boot_id": "boot-1", "pid": 40, "pid_start": "100"}, {40: "9000"}, "replaced"),
    ({"host": "jobs-b", "boot_id": "boot-0", "pid": 40, "pid_start": "100"}, {40: "100"}, "machine restarted"),
    ({"host": "jobs-b", "boot_id": "boot-1", "pid": 77, "pid_start": "100"}, {77: "8000"}, "newer process"),
    (None, {}, "names no owner"),
])
def test_a_fresh_mark_of_a_gone_owner_stops_refusing_at_the_jobs_loop_s_look(dirs, monkeypatch, owner, table, why):
    status = _running(dirs, owner)
    monkeypatch.setattr(day_runs, "_pid_start", table.get)
    with pytest.raises(setup_runs.SetupTestError):          # five minutes old: the age rule alone never frees it
        setup_runs.submit(BODY, NOW)
    assert setup_runs.waiting() == []                       # the jobs loop's look clears it (jobs container)
    cleared = json.loads(status.read_text(encoding="utf-8"))
    assert cleared["state"] == "FAILED" and why in cleared["error"] and day_runs.OWNER_GONE in cleared["error"]
    assert setup_runs.submit(BODY, NOW + timedelta(seconds=1))["state"] == "QUEUED"


def test_a_live_owner_keeps_its_mark_however_old(dirs, monkeypatch):
    status = _running(dirs, dict(HERE), minutes_ago=300)
    monkeypatch.setattr(day_runs, "_pid_start", {40: "9000"}.get)
    setup_runs.waiting()
    assert json.loads(status.read_text(encoding="utf-8"))["state"] == "RUNNING"


def test_a_run_s_mark_names_its_owner(dirs):
    first = setup_runs.submit(BODY, NOW)
    seen = {}

    def runner(cmd, timeout):
        seen.update(json.loads((dirs / "runs" / first["run_id"] / setup_runs.STATUS_FILE).read_text(encoding="utf-8")))
        return "stopped"
    setup_runs.work(NOW, runner=runner)
    assert seen["state"] == "RUNNING" and seen["owner"] == HERE
