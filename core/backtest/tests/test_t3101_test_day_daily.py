"""T-3101 (owner 6 Nov 2026, "why it shows nothing are you not running it daily?"): Test a day runs by itself in the
after-close chain, a failure shows on the page and in the chain, and every recorded day says what happened to it.

SIMULATED fixtures only (tmp folders, a fake step runner, a fixed clock). Fails on the old code: no chain job existed, a
run could only start from the button's spool, a stuck RUNNING status refused every later run, and a day with no run was
simply absent from the page."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from backtest.sandbox import day_runs
from jobs.jobs import load_settings

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 11, 6, 17, 0, tzinfo=IST)         # after the close of a verified NSE trading day (Friday)
DAYS = ["2026-11-06", "2026-11-05", "2026-11-04"]


@pytest.fixture()
def spool(tmp_path, monkeypatch):
    monkeypatch.setenv("MIA_FREEZE_START", "CM_CAS.open-60m")
    monkeypatch.setenv("MIA_FREEZE_END", "FO.close+5m")
    return tmp_path / "requests", tmp_path / "runs"


def ok(cmd, timeout_s):
    return None


def test_the_chain_runs_test_a_day_after_the_backtest_and_before_the_summary():
    names = [j.name for j in load_settings().jobs]
    job = next(j for j in load_settings().jobs if j.name == "test_day_run")
    assert names.index("backtest_run") < names.index("test_day_run") < names.index("chain_summary")
    assert job.module == "backtest.sandbox.day_runs" and list(job.args[:2]) == ["daily", "--session"]
    assert job.night_hold


def test_daily_runs_the_session_and_shows_like_any_run_without_the_buttons_spool(spool):
    requests, runs = spool
    ran = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS, backfill_days=0)
    assert [(r["session"], r["state"]) for r in ran] == [(DAYS[0], day_runs.DONE)]
    assert not requests.exists()                               # jobs never writes the decisions-owned spool
    row = day_runs.all_runs(requests, runs, NOW)[0]
    assert (row["session"], row["state"], row["scheduled"]) == (DAYS[0], day_runs.DONE, True)
    assert day_runs.waiting(requests, runs) == []              # the button's worker never picks a chain run


def test_daily_fills_one_older_day_per_night_and_never_repeats_a_finished_day(spool):
    requests, runs = spool
    first = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS)
    assert [r["session"] for r in first] == [DAYS[0], DAYS[1]]
    second = day_runs.daily(DAYS[0], NOW + timedelta(minutes=1), requests=requests, runs=runs, runner=ok, days=DAYS)
    assert [r["session"] for r in second] == [DAYS[2]]
    assert day_runs.daily(DAYS[0], NOW + timedelta(minutes=2), requests=requests, runs=runs, runner=ok, days=DAYS) == []


def test_a_failed_day_keeps_its_reason_and_fails_the_chain_job(spool, monkeypatch, capsys):
    requests, runs = spool
    monkeypatch.setenv(day_runs.REQUESTS_ENV, str(requests))
    monkeypatch.setenv(day_runs.RUNS_ENV, str(runs))
    monkeypatch.setattr(day_runs, "recorded_days", lambda *a, **k: DAYS)
    monkeypatch.setattr(day_runs, "_child", lambda cmd, timeout_s: "MemoryError")
    assert day_runs.main(["daily", "--session", DAYS[0], "--backfill-days", "0"]) == 1
    assert "MemoryError" in capsys.readouterr().err            # the runner keeps stderr's tail: the chain's reason
    view = day_runs.days_view(DAYS, day_runs.all_runs(requests, runs))
    assert (view[0]["state"], view[0]["error"]) == (day_runs.FAILED, "MemoryError")


def test_a_session_without_recorded_data_is_refused_with_the_reason(spool):
    requests, runs = spool
    ran = day_runs.daily("2026-11-09", NOW, requests=requests, runs=runs, runner=ok, days=DAYS, backfill_days=0)
    assert ran[0]["state"] == day_runs.REFUSED and "no recorded data" in ran[0]["error"]


def test_an_abandoned_running_status_no_longer_blocks_every_later_run(spool):
    requests, runs = spool
    stuck = "2026-11-05_20261105T120000Z"
    day_runs._write_json(runs / stuck / day_runs.REQUEST_FILE, {"run_id": stuck, "session": DAYS[1], "scheduled": True,
                                                                "requested_at": "2026-11-05T12:00:00+00:00"})
    day_runs._write_json(runs / stuck / day_runs.STATUS_FILE, {"state": day_runs.RUNNING,
                                                               "started_at": "2026-11-05T12:00:00+00:00"})
    row = day_runs.all_runs(requests, runs, NOW)[0]
    assert row["state"] == day_runs.FAILED and row["error"] == day_runs.ABANDONED
    ran = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS, backfill_days=0)
    assert ran[0]["state"] == day_runs.DONE


def test_a_real_run_in_the_way_refuses_the_day_and_says_which(spool):
    requests, runs = spool
    live = "2026-11-05_20261106T112500Z"
    day_runs._write_json(runs / live / day_runs.REQUEST_FILE, {"run_id": live, "session": DAYS[1], "requested_at": NOW.isoformat()})
    day_runs._write_json(runs / live / day_runs.STATUS_FILE, {"state": day_runs.RUNNING, "started_at": NOW.isoformat()})
    ran = day_runs.daily(DAYS[0], NOW, requests=requests, runs=runs, runner=ok, days=DAYS)
    assert [r["state"] for r in ran] == [day_runs.REFUSED]
    assert DAYS[1] in ran[0]["error"]


def test_every_recorded_day_says_what_happened_or_why_not():
    runs_list = [{"run_id": "b", "session": DAYS[0], "state": "DONE", "scheduled": True},
                 {"run_id": "a", "session": DAYS[2], "state": "FAILED", "error": "MemoryError", "scheduled": True}]
    older = "2026-11-03"
    view = day_runs.days_view([DAYS[0], DAYS[1], DAYS[2], older], runs_list)
    assert [r["state"] for r in view] == ["DONE", "NOT_RUN", "FAILED", "NOT_RUN"]
    assert "chain did not run it" in view[1]["reason"]        # after the daily test began
    assert "before the daily test started" in view[3]["reason"]
    assert all("reason" in r for r in day_runs.days_view(DAYS, []))


def test_only_the_newest_runs_keep_their_sandbox_store_and_every_report_stays(spool):
    requests, runs = spool
    for i in range(3):
        rid = f"2026-10-2{i}_20261020T00000{i}Z"
        day_runs._write_json(runs / rid / day_runs.REQUEST_FILE, {"run_id": rid, "session": f"2026-10-2{i}", "requested_at": "x"})
        day_runs._write_json(runs / rid / day_runs.STATUS_FILE, {"state": day_runs.DONE})
        day_runs._write_json(runs / rid / "report.json", {"label": "SIMULATED"})
        (runs / rid / "sandbox").mkdir()
        (runs / rid / day_runs.SANDBOX_DB).write_text("db")
    assert day_runs.prune_desk_stores(requests, runs, keep=2) == ["2026-10-20_20261020T000000Z"]
    gone = runs / "2026-10-20_20261020T000000Z"
    assert not (gone / "sandbox").exists() and json.loads((gone / "report.json").read_text())["label"] == "SIMULATED"
    rows = {r["session"]: r["desk_store"] for r in day_runs.all_runs(requests, runs)}
    assert rows == {"2026-10-22": True, "2026-10-21": True, "2026-10-20": False}
