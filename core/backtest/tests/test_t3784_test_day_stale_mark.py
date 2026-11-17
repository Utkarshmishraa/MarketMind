"""T-3784 (16 Nov 2026): an evening deploy restarted the jobs container while a Test-a-day run was RUNNING; its mark
then refused the night's run ("a run of 2026-11-16 was still running; one run at a time"), the chain retried it and the
night rest waited. A RUNNING mark now names its owner (container host, boot, pid and the pid's start time) and the jobs
worker clears it once something that changes on a restart proves the owner gone, never by the mark's age.

SIMULATED fixtures only (tmp folders, a fake step runner, a fake process table, a fixed clock). Fails on the old code:
no owner was written, a fresh mark of a restarted container refused the run until it was over two hours old."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backtest.sandbox import day_runs

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 16, 17, 0, tzinfo=IST)
DAYS = ["2026-11-16", "2026-11-13"]
HERE = {"host": "jobs-b", "boot_id": "boot-1", "pid": 40, "pid_start": "9000"}


@pytest.fixture()
def spool(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_FREEZE_START", "CM_CAS.open-60m")
    monkeypatch.setenv("MIA_FREEZE_END", "FO.close+5m")
    return tmp_path / "requests", tmp_path / "runs"


def ok(cmd, timeout_s):
    return None


def _mark(runs, owner, minutes_ago=5):
    run_id = "2026-11-16_20261116T110000Z"
    started = (NOW - timedelta(minutes=minutes_ago)).isoformat()   # fresh: the old age rule never cleared it
    day_runs._write_json(runs / run_id / day_runs.REQUEST_FILE, {"run_id": run_id, "session": DAYS[0], "scheduled": True,
                                                                 "requested_at": started})
    body = {"run_id": run_id, "session": DAYS[0], "state": day_runs.RUNNING, "started_at": started}
    if owner is not None:
        body["owner"] = owner
    day_runs._write_json(runs / run_id / day_runs.STATUS_FILE, body)
    return run_id


@pytest.mark.parametrize("owner, table, why", [
    ({"host": "jobs-a", "boot_id": "boot-1", "pid": 40, "pid_start": "100"}, {40: "9000"}, "replaced"),
    ({"host": "jobs-b", "boot_id": "boot-0", "pid": 40, "pid_start": "100"}, {40: "100"}, "machine restarted"),
    ({"host": "jobs-b", "boot_id": "boot-1", "pid": 77, "pid_start": "100"}, {}, "no longer exists"),
    ({"host": "jobs-b", "boot_id": "boot-1", "pid": 77, "pid_start": "100"}, {77: "8000"}, "newer process"),
    (None, {}, "names no owner"),
])
def test_a_mark_left_by_a_restarted_container_does_not_refuse_the_next_run(spool, monkeypatch, owner, table, why):
    requests, runs = spool
    stale = _mark(runs, owner)
    monkeypatch.setattr(day_runs, "run_owner", lambda pid=None: dict(HERE))
    monkeypatch.setattr(day_runs, "_pid_start", table.get)
    ran = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS, backfill_days=0)
    assert [r["state"] for r in ran] == [day_runs.DONE]
    old = day_runs._read_json(runs / stale / day_runs.STATUS_FILE)
    assert old["state"] == day_runs.FAILED and why in old["error"] and "restarted during the run" in old["error"]


def test_a_live_owners_mark_still_refuses_and_is_kept(spool, monkeypatch):
    requests, runs = spool
    live = _mark(runs, dict(HERE, pid=41, pid_start="555"))
    monkeypatch.setattr(day_runs, "run_owner", lambda pid=None: dict(HERE))
    monkeypatch.setattr(day_runs, "_pid_start", {41: "555"}.get)
    ran = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS, backfill_days=0)
    assert [r["state"] for r in ran] == [day_runs.REFUSED] and DAYS[0] in ran[0]["error"]
    assert day_runs._read_json(runs / live / day_runs.STATUS_FILE)["state"] == day_runs.RUNNING


def test_a_run_records_its_owner_while_it_runs(spool):
    requests, runs = spool
    seen = []

    def runner(cmd, timeout_s):
        if not seen:
            status = next(runs.glob(f"*/{day_runs.STATUS_FILE}"))
            seen.append(day_runs._read_json(status))
        return None
    day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=runner, days=DAYS, backfill_days=0)
    owner = seen[0]["owner"]
    assert seen[0]["state"] == day_runs.RUNNING and owner["pid"] and owner["host"]
    assert day_runs.owner_gone(seen[0]) is None          # this very process: alive, so never cleared


def test_the_button_worker_clears_a_stale_mark_before_it_looks_for_work(spool, monkeypatch):
    requests, runs = spool
    stale = _mark(runs, {"host": "jobs-a", "boot_id": "boot-1", "pid": 40, "pid_start": "100"})
    monkeypatch.setattr(day_runs, "run_owner", lambda pid=None: dict(HERE))
    assert day_runs.work(NOW, requests=requests, runs=runs, runner=ok) is None
    assert day_runs._read_json(runs / stale / day_runs.STATUS_FILE)["state"] == day_runs.FAILED
