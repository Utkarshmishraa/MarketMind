"""T-491: the evening budget report, a jobs batch since the WSL session bundle that was to carry it is retired (P19).

Fails on the old code: there was no orchestrator.budget_report and no budget_report job. Temp databases only; every
request row is SIMULATED; no Kite, no network, no orders."""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from orchestrator import budget_report as br
from orchestrator.operations import Operations
from orchestrator.side_stores import observability_store
from orchestrator.storage import Repository

MIA = Path(__file__).resolve().parents[2]
BUDGETS = json.loads((MIA / "config" / "ui" / "perf-budget.json").read_text(encoding="utf-8"))["apiP95Ms"]
SESSION = "2026-10-22"
WINDOW = br.day_window(date(2026, 10, 22), datetime(2026, 10, 23, 12, 0, tzinfo=timezone.utc))


def _svc(report, name):
    return next(s for s in report["services"] if s["service"] == name)


def test_sampled_fast_reads_are_weighted_so_the_p95_is_not_biased_slow():
    # 76 fast reads kept at 1 in 4 (= 304 real reads) and 16 slow reads that are always kept: the real p95 is fast.
    rows = [("ORCHESTRATOR", "/api/orchestrator/picks", 12.0, 0.25)] * 76
    rows += [("ORCHESTRATOR", "/api/orchestrator/picks", 1500.0, None)] * 16
    report = br.build(rows, BUDGETS, SESSION, WINDOW)
    decisions = _svc(report, "decisions")
    assert decisions["p95_ms"] == 12.0 and decisions["verdict"] == "WITHIN" and decisions["reads"] == 320
    unweighted = br.weighted_p95([(d, 1.0) for _, _, d, _ in rows])
    assert unweighted == 1500.0                       # what an unweighted p95 of the kept rows would have said


def test_over_budget_names_the_slow_paths_and_a_quiet_service_is_no_data_not_within():
    rows = [("TRACKER", "/api/tracker/status", 900.0, None)] * 30 + [("TRACKER", "/api/tracker/x", 5.0, None)] * 5
    rows += [("TRACKER", "/health/live", 9000.0, None)] * 50        # probes do not count
    report = br.build(rows, BUDGETS, SESSION, WINDOW)
    trades = _svc(report, "trades")
    assert trades["verdict"] == "OVER" and trades["budget_p95_ms"] == BUDGETS["trades"]
    assert trades["slow_paths"] == [{"path": "/api/tracker/status", "p95_ms": 900.0, "reads": 30}]
    assert _svc(report, "server")["verdict"] == "NO DATA" and _svc(report, "server")["p95_ms"] is None
    assert report["verdict"] == "OVER" and report["over"] == ["trades"]
    assert br.build([], BUDGETS, SESSION, WINDOW)["verdict"] == "NO DATA"


def _event(i, ts, service="ORCHESTRATOR", **data):
    body = {"method": "GET", "path": "/api/orchestrator/picks", "status": 200, "duration_ms": 40.0, "streaming": False}
    body.update(data)
    return {"event_id": f"e{i}", "timestamp": ts, "service": service, "event": "http_request", "data": body}


def _rows(db, events):
    with observability_store(db).connect() as conn:
        conn.executemany("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         [(e["event_id"], e["timestamp"], e["service"], e["event"], json.dumps(e)) for e in events])


def test_the_job_reads_the_day_from_the_observability_file_and_writes_the_report(tmp_path, capsys):
    db = tmp_path / "orchestrator.sqlite3"
    Operations(Repository(db), {})                                   # creates the side files
    _rows(db, [
        _event(1, "2026-10-22T04:00:00+00:00"),                      # 09:30 IST: counts
        _event(2, "2026-10-22T04:01:00+00:00", duration_ms=60.0),
        _event(3, "2026-10-22T04:02:00+00:00", method="POST", duration_ms=9000.0),     # writes do not count
        _event(4, "2026-10-22T04:03:00+00:00", streaming=True, duration_ms=9000.0),    # streams do not count
        _event(5, "2026-10-21T18:00:00+00:00", duration_ms=9000.0),  # 23:30 IST the day before: another session
        _event(6, "2026-10-22T19:00:00+00:00", duration_ms=9000.0),  # 00:30 IST the next day
        _event(7, "2026-10-22T05:00:00+00:00", service="INSIGHT_DATA", duration_ms=700.0),
    ])
    assert br.main(["--session", SESSION, "--db", str(db)]) == 0
    report = json.loads((tmp_path / "budget_reports" / f"budget-{SESSION}.json").read_text(encoding="utf-8"))
    assert (_svc(report, "decisions")["recorded_rows"], _svc(report, "decisions")["p95_ms"]) == (2, 60.0)
    assert _svc(report, "market-data")["verdict"] == "OVER" and report["window_utc"][0] == "2026-10-21T18:30:00+00:00"
    assert "budget report 2026-10-22: OVER" in capsys.readouterr().out


def test_a_missing_observability_file_is_a_configuration_error(tmp_path):
    assert br.main(["--session", SESSION, "--db", str(tmp_path / "none" / "orchestrator.sqlite3")]) == br.EXIT_CONFIG_ERROR
    assert not (tmp_path / "none").exists()                          # nothing created


def test_the_report_runs_as_an_evening_jobs_batch_with_its_config_error_code():
    jobs = yaml.safe_load((MIA / "config" / "batches.yaml").read_text(encoding="utf-8"))["jobs"]
    job = next((j for j in jobs if j["name"] == "budget_report"), None)
    assert job is not None, "the budget report is not scheduled"
    assert job["module"] == "orchestrator.budget_report" and job["args"] == ["--session", "{session}"]
    assert job["trading_days_only"] is True and job["catch_up"] == "each" and job["kite_heavy"] is False
    assert job["config_error_exit_codes"] == [br.EXIT_CONFIG_ERROR]


@pytest.mark.parametrize("service", sorted(set(br.BUDGET_SERVICES.values())))
def test_every_reported_service_has_its_budget_in_the_one_budget_file(service):
    assert service in BUDGETS
