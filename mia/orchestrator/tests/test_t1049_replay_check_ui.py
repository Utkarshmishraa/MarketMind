"""T-1049: the Backtest page runs the replay alert check for one recorded day (orchestrator/replay_check.py)."""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from orchestrator import replay_check as rc

AFTER_CLOSE = datetime(2026, 10, 19, 11, 30, tzinfo=timezone.utc)   # 17:00 IST Monday
IN_HOURS = datetime(2026, 10, 19, 5, 0, tzinfo=timezone.utc)        # 10:30 IST Monday


def report(day: str, failing: int = 0) -> dict:
    rows = [
        {"verdict": "MATCH", "event_time": f"{day} 10:15:00 IST", "symbol": "RELIANCE", "event_type": "ENTRY_READY",
         "expected": {"decision": "FIRED", "tier": "action", "rule": "R7 first report"},
         "actual": {"decision": "FIRED", "tier": "action"}, "differences": []},
        {"verdict": "NO-ALERT-AS-EXPECTED", "event_time": f"{day} 10:20:00 IST", "symbol": "TCS", "event_type": "NOTE",
         "expected": {"decision": "NOT_ALERT"}, "actual": {"decision": "NOT_ALERT"}, "differences": []},
    ]
    if failing:
        rows.append({"verdict": "MISSING", "event_time": f"{day} 11:00:00 IST", "symbol": "INFY", "event_type": "STOP_HIT",
                     "expected": {"decision": "FIRED", "tier": "critical", "rule": "R3"},
                     "actual": {"decision": "NOT_ALERT"}, "differences": ["expected FIRED; service did not raise"]})
    ideas = [{"symbol": "RELIANCE", "outcome": "TARGET_HIT"}, {"symbol": "INFY", "outcome": "STOP_HIT"},
             {"symbol": "TCS", "outcome": "OPEN_AT_END"}]
    return {"label": "TEST / HISTORICAL REPLAY", "sessions": [day], "generated_at": "2026-10-19T11:34:00Z", "ideas": ideas,
            "produced": {"ideas": 3}, "inbox_rows": len(rows), "failing": failing,
            "result": {"verdicts": {"MATCH": 1}, "rows": rows, "state_checks": [{"ok": True}, {"ok": True}]}}


FAKE = r"""
import json, sys, time, pathlib
day, out, failing, sleep = sys.argv[1], pathlib.Path(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4])
time.sleep(sleep)
if failing < 0:
    print("replay data missing: no bars", file=sys.stderr); raise SystemExit(2)
(out / f"alert_check_{day}_{day}.json").write_text(sys.argv[5])
raise SystemExit(1 if failing else 0)
"""


def runner(tmp_path, failing=0, sleep=0.0, now=AFTER_CLOSE):
    def command(day, out):
        return [sys.executable, "-c", FAKE, day, str(out), str(failing), str(sleep), json.dumps(report(day, max(failing, 0)))]
    return rc.Runner(folder=lambda: tmp_path / "ui", command=command, clock=lambda: now)


@pytest.fixture(autouse=True)
def days(monkeypatch):
    monkeypatch.setattr(rc, "recorded_days", lambda limit=30: ["2026-10-16", "2026-10-15"])
    monkeypatch.setattr("orchestrator.ideas.ban_gate.trading_day", lambda day: (day.weekday() < 5, ""))


def client(r):
    app = FastAPI()
    app.include_router(rc.build_router(r))
    return TestClient(app)


def wait(r, seconds=20):
    end = time.monotonic() + seconds
    while r.running and time.monotonic() < end:
        time.sleep(0.05)
    assert r.running is None


def test_a_run_shows_raised_vs_expected_and_survives_a_new_runner(tmp_path):
    r = runner(tmp_path)
    c = client(r)
    assert c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-16"}).status_code == 202
    wait(r)
    last = c.get("/api/orchestrator/replay/alert-check").json()["last"]
    assert last["result"] == "PASS" and last["raised"] == 1 and last["expected"] == 1
    assert [row["symbol"] for row in last["rows"]] == ["RELIANCE"]   # quiet rows are counted, not listed
    assert last["quiet_rows"] == 1 and last["state_checks"] == {"ok": 2, "total": 2}
    assert last["elapsed_s"] is not None
    assert last["outcomes"] == {"target": 1, "stopped": 1, "open_at_end": 1, "other": 0}   # T-1054: stops never hidden
    assert [i["symbol"] for i in last["idea_list"]] == ["RELIANCE", "INFY", "TCS"]
    again = client(runner(tmp_path)).get("/api/orchestrator/replay/alert-check/2026-10-16").json()   # read from disk
    assert again["sessions"] == ["2026-10-16"] and again["result"] == "PASS"


def test_findings_are_listed_and_fail_the_day(tmp_path):
    r = runner(tmp_path, failing=1)
    c = client(r)
    c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-15"})
    wait(r)
    last = c.get("/api/orchestrator/replay/alert-check/2026-10-15").json()
    assert last["result"] == "FAIL" and last["failing"] == 1
    missing = [row for row in last["rows"] if row["verdict"] == "MISSING"]
    assert missing and missing[0]["differences"] == ["expected FIRED; service did not raise"]


def test_one_run_at_a_time(tmp_path):
    r = runner(tmp_path, sleep=1.5)
    c = client(r)
    assert c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-16"}).status_code == 202
    busy = c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-15"})
    assert busy.status_code == 409 and "already running" in busy.json()["detail"]
    status = c.get("/api/orchestrator/replay/alert-check").json()
    assert status["running"]["session"] == "2026-10-16" and status["running"]["expected_s"] == rc.SECONDS_PER_DAY
    wait(r)


def test_market_hours_on_a_trading_day_refuse_and_a_weekend_does_not(tmp_path):
    c = client(runner(tmp_path, now=IN_HOURS))
    refused = c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-16"})
    assert refused.status_code == 423 and "outside market hours" in refused.json()["detail"]
    assert rc.in_freeze(datetime(2026, 10, 18, 5, 0, tzinfo=timezone.utc)) is False   # Sunday 10:30 IST
    assert rc.in_freeze(IN_HOURS, lambda d: (None, "unverified")) is True              # unknown calendar: fail closed


def test_only_recorded_days_and_real_dates(tmp_path):
    c = client(runner(tmp_path))
    assert c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-01"}).status_code == 400
    assert c.post("/api/orchestrator/replay/alert-check", json={"session": "yesterday"}).status_code == 400
    assert c.get("/api/orchestrator/replay/alert-check/2026-10-16").status_code == 404


def test_a_failed_run_is_stated_not_an_empty_result(tmp_path):
    r = runner(tmp_path, failing=-1)
    c = client(r)
    c.post("/api/orchestrator/replay/alert-check", json={"session": "2026-10-16"})
    wait(r)
    status = c.get("/api/orchestrator/replay/alert-check").json()
    assert status["last"] is None
    assert status["error"]["session"] == "2026-10-16" and "replay data missing" in status["error"]["message"]
