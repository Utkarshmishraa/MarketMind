"""T-1392 (Test a day 7/8): the one runner through the jobs spool, the read-only TEST API and the one freeze rule.

SIMULATED fixtures only (tmp folders, a fake step runner): nothing here runs a real day, reads a live store or calls
Kite. Fails on the old code: there was no spool or TEST API (two in-process runners), and run_day / replay_check kept
their own 08:15-15:45 IST copies instead of shared.session.change_freeze."""
from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import shared.session
from jobs import loop
from ideas import day_runs_router, test_mode
from backtest.sandbox import day_runs

IST = timezone(timedelta(hours=5, minutes=30))
ANCHORS = ("CM_CAS.open-60m", "FO.close+5m")   # deploy/ops.conf FREEZE_START / FREEZE_END
DAY = "2026-10-22"                             # a verified NSE trading day (Thursday)


def ist(day: str, hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(*(int(x) for x in day.split("-")), h, m, tzinfo=IST)


@pytest.fixture()
def open_air(monkeypatch):
    """The freeze anchors of ops.conf, and no freeze unless a test moves the clock into it."""
    monkeypatch.setenv("MIA_FREEZE_START", ANCHORS[0])
    monkeypatch.setenv("MIA_FREEZE_END", ANCHORS[1])


@pytest.fixture()
def spool(tmp_path, monkeypatch, open_air):
    req, runs = tmp_path / "requests", tmp_path / "runs"
    monkeypatch.setenv(day_runs.REQUESTS_ENV, str(req))
    monkeypatch.setenv(day_runs.RUNS_ENV, str(runs))
    monkeypatch.setattr(day_runs, "recorded_days", lambda *a, **k: [DAY, "2026-10-21"])
    return req, runs


# ----------------------------------------------------------------------------- the one freeze rule

def test_change_freeze_is_the_ops_conf_window_on_a_trading_day(open_air):
    held = lambda day, hhmm: shared.session.change_freeze(ist(day, hhmm))["held"]   # noqa: E731
    assert held(DAY, "08:15") and held(DAY, "15:44")
    assert not held(DAY, "08:14") and not held(DAY, "15:45") and not held(DAY, "21:00")
    assert not held("2026-10-24", "11:00")                     # Saturday: no session, nothing held
    f = shared.session.change_freeze(ist(DAY, "10:00"))
    assert (f["start"], f["end"], f["state"]) == ("08:15", "15:45", shared.session.OPEN)


def test_change_freeze_without_a_window_holds_the_whole_trading_day():
    f = shared.session.change_freeze(ist(DAY, "21:00"), anchors=(None, None))
    assert f["held"] is True and (f["start"], f["end"]) == shared.session.FREEZE_FAIL_SAFE
    assert shared.session.change_freeze(ist("2026-10-24", "21:00"), anchors=(None, None))["held"] is False


def test_the_ops_tools_ask_the_same_rule():
    import importlib.util
    root = Path(shared.session.__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("_t1392_mm_policy", root / "scripts" / "mm_policy.py")
    policy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(policy)
    sched = shared.session.load()
    day = date.fromisoformat(DAY)
    assert policy.day_window(day, *ANCHORS, sched) == shared.session.hold_window(day, *ANCHORS, sched)


# ----------------------------------------------------------------------------- the spool

def test_submit_queues_one_request_and_refuses_the_rest(spool):
    req, runs = spool
    now = ist(DAY, "18:00")
    with pytest.raises(day_runs.TestDayError) as bad:
        day_runs.submit("yesterday", now)
    assert bad.value.status == 400
    with pytest.raises(day_runs.TestDayError) as missing:
        day_runs.submit("2026-10-01", now)
    assert missing.value.status == 400
    with pytest.raises(day_runs.TestDayError) as frozen:
        day_runs.submit(DAY, ist(DAY, "10:00"))
    assert frozen.value.status == 423 and "08:15-15:45" in str(frozen.value)
    first = day_runs.submit(DAY, now)
    assert first["state"] == day_runs.QUEUED and (req / f"{first['run_id']}.json").is_file()
    with pytest.raises(day_runs.TestDayError) as busy:
        day_runs.submit("2026-10-21", now)
    assert busy.value.status == 409
    assert [r["run_id"] for r in day_runs.waiting()] == [first["run_id"]]


def test_submit_without_a_spool_is_unconfigured(monkeypatch, open_air):
    monkeypatch.delenv(day_runs.REQUESTS_ENV, raising=False)
    with pytest.raises(day_runs.TestDayError) as exc:
        day_runs.submit(DAY, ist(DAY, "18:00"), days=[DAY])
    assert exc.value.status == 503


def test_work_runs_the_day_then_its_report_in_the_run_folder(spool, monkeypatch):
    req, runs = spool
    monkeypatch.setenv("ORCHESTRATOR_DB_PATH", "/var/lib/mia/orchestrator/orchestrator.sqlite3")
    monkeypatch.setenv("MIA_BACKTEST_DATA_DIR", "/opt/mia/replay_lab/data")
    run = day_runs.submit(DAY, ist(DAY, "18:00"))
    calls = []
    done = day_runs.work(ist(DAY, "18:01"), runner=lambda cmd, timeout: calls.append((cmd, timeout)))
    out = runs / run["run_id"]
    assert done["state"] == day_runs.DONE and done["error"] is None
    assert [c[0][2] for c in calls] == ["backtest.sandbox.run_day", "backtest.sandbox.report"]
    day_cmd = calls[0][0]
    assert day_cmd[day_cmd.index("--out") + 1] == str(out) and day_cmd[day_cmd.index("--date") + 1] == DAY
    # T-2080: the guard is the resident-memory budget, never an address-space cap (RLIMIT_AS failed at 988 MB resident)
    assert day_cmd[day_cmd.index("--memory-budget-mb") + 1] == str(day_runs.MEMORY_BUDGET_MB)
    assert "--memory-cap-mb" not in day_cmd
    assert day_cmd[day_cmd.index("--orchestrator-db") + 1].endswith("orchestrator.sqlite3")
    assert day_runs.waiting() == [] and day_runs.work(ist(DAY, "18:02")) is None   # nothing left: nothing runs


def test_work_records_a_failed_step_and_refuses_in_the_freeze(spool):
    run = day_runs.submit(DAY, ist(DAY, "18:00"))
    failed = day_runs.work(ist(DAY, "18:01"), runner=lambda cmd, timeout: "no decisions database to copy")
    assert failed["state"] == day_runs.FAILED and failed["error"] == "no decisions database to copy"
    later = day_runs.submit("2026-10-21", ist("2026-10-23", "08:00"))
    refused = day_runs.work(ist("2026-10-23", "09:00"), runner=lambda cmd, timeout: pytest.fail("ran in the freeze"))
    assert refused["state"] == day_runs.REFUSED and refused["run_id"] == later["run_id"]
    assert run["run_id"] != later["run_id"]


# ----------------------------------------------------------------------------- the Desk at a simulated instant

def _sandbox(runs: Path, run_id: str) -> None:
    db = runs / run_id / "sandbox" / "orchestrator.sqlite3"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT, event_at TEXT, source TEXT,"
                 " category TEXT, symbol TEXT, test INTEGER, title TEXT, message TEXT, payload_json TEXT, status TEXT,"
                 " decided_at TEXT, history_json TEXT, decision_snapshot TEXT)")
    approved = [{"at": ist(DAY, "09:40").isoformat(), "from": "PENDING", "to": "APPROVED"}]
    for event_id, at, status, history in (("q:a", "09:20", "APPROVED", approved), ("q:b", "10:00", "PENDING", [])):
        conn.execute("INSERT INTO notification_inbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (event_id, ist(DAY, at).isoformat(), ist(DAY, at).isoformat(), "ORCHESTRATOR", "IDEA", "RELIANCE",
                      0, f"idea {event_id}", "SIMULATED", json.dumps({"idea_id": event_id}), status, None,
                      json.dumps(history), None))
    conn.commit()
    conn.close()
    (runs / run_id / day_runs.STATUS_FILE).write_text(json.dumps({"run_id": run_id, "session": DAY,
                                                                  "state": day_runs.DONE}), encoding="utf-8")


def test_desk_at_serves_the_queue_as_it_stood_at_the_slider_time(spool):
    req, runs = spool
    run_id = f"{DAY}_20261022T123000Z"
    _sandbox(runs, run_id)
    ids = lambda hhmm: [i["event_id"] for i in day_runs.desk_at(run_id, ist(DAY, hhmm))["items"]]   # noqa: E731
    assert ids("09:10") == []
    assert ids("09:30") == ["q:a"]            # received, not yet approved: pending then
    assert ids("09:50") == []                 # approved at 09:40: off the queue
    assert ids("10:05") == ["q:b"]
    body = day_runs.desk_at(run_id, ist(DAY, "09:30"))
    assert body["test"] is True and body["label"] == day_runs.LABEL and body["items"][0]["test"] is True
    # Part 9: every answer says how many rows the run recorded and when its first came (the Desk opens there; an empty
    # instant says why). Old code: neither field, so the slider's first minute (09:15) drew an empty queue with no reason.
    early = day_runs.desk_at(run_id, ist(DAY, "09:10"))
    assert early["items"] == [] and early["rows_total"] == 2
    assert early["first_at"] == ist(DAY, "09:20").astimezone(timezone.utc).isoformat()
    with pytest.raises(day_runs.TestDayError) as nope:
        day_runs.desk_at("../etc", ist(DAY, "09:30"))
    assert nope.value.status == 404


# ----------------------------------------------------------------------------- the TEST API and the jobs loop

def _client(available: bool, monkeypatch, clock):
    gate = {"available": available, "reason": "ENABLED" if available else "MARKET_SESSION_LIVE",
            "disabled_reason": None if available else "TEST data is off while the market session is live."}
    monkeypatch.setattr(test_mode, "status", lambda *a, **k: gate)
    app = FastAPI()
    app.include_router(day_runs_router.build_router(clock=lambda: clock))
    return TestClient(app)


def test_api_is_read_only_labelled_and_only_the_record_is_read_in_session(spool, monkeypatch):
    req, runs = spool
    shut = _client(False, monkeypatch, ist(DAY, "10:00"))
    # T-3955: in the session the record of past runs is still read (the list, a run's report: labelled TEST); the Desk
    # view of a run's ideas and starting a run stay refused while TEST data is off
    listed = shut.get("/api/ideas/test-day/runs")
    assert listed.status_code == 200 and listed.json()["test"] is True and listed.json()["label"] == day_runs.LABEL
    assert listed.json()["runs"] == [] and listed.json()["freeze"]["held"] is True
    assert shut.get(f"/api/ideas/test-day/runs/{DAY}_20261022T123000Z/report").status_code == 404   # no such run yet
    r = shut.get(f"/api/ideas/test-day/runs/{DAY}_20261022T123000Z/desk?at=2026-10-22T09:30:00%2B05:30")
    assert r.status_code == 403 and "MARKET_SESSION_LIVE" in r.json()["detail"]
    refused = shut.post("/api/ideas/test-day/runs", json={"session": DAY})
    assert refused.status_code == 403 and "MARKET_SESSION_LIVE" in refused.json()["detail"]
    assert not list(req.glob("*.json"))                                         # nothing was queued
    c = _client(True, monkeypatch, ist(DAY, "18:00"))
    started = c.post("/api/ideas/test-day/runs", json={"session": DAY})
    assert started.status_code == 202 and started.json()["state"] == "QUEUED"
    assert c.post("/api/ideas/test-day/runs", json={"session": DAY}).status_code == 409
    body = c.get("/api/ideas/test-day/runs").json()
    assert body["test"] is True and body["label"] == day_runs.LABEL and body["days"] == [DAY, "2026-10-21"]
    assert [r["state"] for r in body["runs"]] == ["QUEUED"] and body["freeze"]["held"] is False
    run_id = started.json()["run_id"]
    assert c.get(f"/api/ideas/test-day/runs/{run_id}/report").status_code == 404
    assert c.get(f"/api/ideas/test-day/runs/{run_id}/desk?at=09:30").status_code == 422


def test_jobs_loop_starts_the_worker_only_while_a_request_waits_outside_the_freeze(open_air):
    evening, frozen = ist(DAY, "18:00"), ist(DAY, "10:00")
    assert "test_day" in loop.due_actions(evening, loop.LoopState(), test_day_waiting=True)
    assert "test_day" not in loop.due_actions(evening, loop.LoopState(), test_day_waiting=False)
    assert "test_day" not in loop.due_actions(frozen, loop.LoopState(), test_day_waiting=True)
    assert loop.TEST_DAY[1][2:] == ["backtest.sandbox.day_runs", "work"]
