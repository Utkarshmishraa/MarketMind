"""T-216: a failed / UNAVAILABLE after-close batch is visible (Operations incident, Batch page, ban-list hint)."""
from __future__ import annotations

import json
import logging
import time
from datetime import date, datetime, timezone

import httpx
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

from jobs import scheduler_view as scheduler_view_writer
from jobs.runner import FAILED, SUCCESS, Runner, advisory_jobs
from market_events import service as events_service
from market_events.repository import EventStore
from ideas import batch_health
from ideas.ban_list import BanListStore
from ideas.operations import BATCH_ALERT_EVENTS, Operations
from ideas.storage import Repository
from jobs.tests.test_batch_scheduler import Exec, at, job, runner, settings_for
from ideas.tests.test_market_events import FETCHED, Nse, config, http_for

MONDAY = date(2026, 10, 5)
SUNDAY = date(2026, 10, 4)
NOW = datetime(2026, 10, 5, 2, 0, tzinfo=timezone.utc)  # 07:30 IST Monday


# ---------------------------------------------------------------- scheduler raises the incident
def test_failed_job_emits_incident_event_and_success_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")   # non-advisory: INCIDENT (T-342 covers the advisory case)
    s = settings_for(tmp_path, [job("market_events", "market_events.cli", max_retries=2),
                                job("ok", "mod.ok")])
    events = []
    r = runner(s, Exec([(2, "exit code 2")] * 3 + [(0, None)]), at(date(2026, 10, 1)), events=events)
    code, outcomes, _ = r.run()
    assert code == 1 and [o.status for o in outcomes] == [FAILED, SUCCESS]
    failed = [f for e, f in events if e == "batch_job_failed"]
    assert len(failed) == 1
    assert failed[0]["severity"] == "INCIDENT" and failed[0]["job"] == "market_events"
    assert failed[0]["attempts"] == 3 and failed[0]["reason"] == "exit code 2" and failed[0]["session"] == "2026-10-01"


def test_default_emit_logs_failure_at_error_level(tmp_path, caplog):
    s = settings_for(tmp_path, [job("a")])
    r = Runner(s, executor=Exec([(1, "exit code 1")]), module_check=lambda m: (True, None),
               sleep=lambda x: None, clock=lambda: at(date(2026, 10, 1)))
    with caplog.at_level(logging.INFO, logger="batch_scheduler"):
        r.run()
    levels = {rec.getMessage(): rec.levelno for rec in caplog.records}
    assert levels["batch_job_failed"] == logging.ERROR and levels["batch_job_result"] == logging.INFO
    record = next(rec for rec in caplog.records if rec.getMessage() == "batch_job_failed")
    assert record.log_event == "batch_job_failed" and record.log_fields["severity"] == "INCIDENT"


# ---------------------------------------------------------------- market_events raises warnings
def test_unavailable_ban_source_warns_with_manual_route(tmp_path, caplog):
    def down(request):
        raise httpx.ReadTimeout("timed out", request=request)

    with caplog.at_level(logging.INFO, logger="market_events"):
        results = events_service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(down, tmp_path),
                                      now=lambda: FETCHED,   # T-396: the attempt record goes to a mock, never a real port
                                      push_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={})))
    assert results["nse_fo_ban"]["status"] == "UNAVAILABLE"
    [record] = [r for r in caplog.records if r.getMessage() == "market_events_source_unavailable"]
    assert record.levelno == logging.WARNING and record.log_fields["severity"] == "WARNING"
    assert "Load F&O ban list" in record.log_fields["action"] and "Batch page" in record.log_fields["action"]


def test_push_failure_warns(tmp_path, caplog):
    with caplog.at_level(logging.INFO, logger="market_events"):
        events_service.download(config(tmp_path), only=["nse_fo_ban"], http=http_for(Nse(), tmp_path), now=lambda: FETCHED,
                            push_transport=httpx.MockTransport(lambda r: httpx.Response(503)),
                            push_sleep=lambda s: None)   # T-1465: the push retries a 5xx
    [record] = [r for r in caplog.records if r.getMessage() == "market_events_ban_push_failed"]
    assert record.levelno == logging.WARNING and record.log_fields["trade_date"] == "2026-10-05"


# ---------------------------------------------------------------- the collector accepts and filters them
def _record(event_id, service, event, data=None):
    return {"event_id": event_id, "service": service, "event": event,
            "timestamp": datetime.now(timezone.utc).isoformat(), "data": data or {}}


def test_operations_accepts_batch_services_and_filters_alerts(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    ops.accept(_record("a", "BATCH_SCHEDULER", "batch_job_failed", {"level": "ERROR", "fields": {"job": "x"}}))
    ops.accept(_record("b", "MARKET_EVENTS", "market_events_source_unavailable", {"level": "WARNING"}))
    ops.accept(_record("c", "TRACKER", "http_request", {"status": 200}))
    ops.accept(_record("d", "INSIGHT_DATA", "http_request", {"status": 200}))  # :8004 telemetry was rejected too
    assert {e["event"] for e in ops.events(BATCH_ALERT_EVENTS)} == {"batch_job_failed", "market_events_source_unavailable"}
    assert len(ops.events()) == 4
    app = FastAPI()
    app.include_router(ops.router())
    body = TestClient(app).get("/api/ideas/operations/events", params={"event": "batch_job_failed"}).json()
    assert [i["event_id"] for i in body["items"]] == ["a"]


# ---------------------------------------------------------------- the snapshot / Batch page data
EVENTS_CONFIG = {"sources": {"nse_fo_ban": {"enabled": True, "push_url": "http://127.0.0.1:8001/api/ideas/ban-list"},
                             "nse_board_meetings": {"enabled": True}, "rbi_mpc": {"enabled": True},
                             "kite_expiries": {"enabled": False}}}
FAILED_STATE = {"jobs": {"market_events": {"2026-10-01": {
    "status": "FAILED", "attempts": 3, "exit_code": 2, "reason": "exit code 2",
    "started_at": "2026-10-04T21:30:00+00:00", "finished_at": "2026-10-04T21:41:46+00:00"}},
    "scoreboard": {"2026-10-01": {"status": "SUCCESS", "attempts": 1, "exit_code": 0, "reason": None,
                                  "started_at": "x", "finished_at": "y"}}}}
SOURCES = [{"source": "nse_fo_ban", "status": "UNAVAILABLE", "error": "ReadTimeout", "last_attempt_at": "2026-10-04T21:39:00+00:00",
            "last_success_at": None},
           {"source": "rbi_mpc", "status": "OK", "error": None, "last_attempt_at": "t", "last_success_at": "t"},
           {"source": "kite_expiries", "status": "UNAVAILABLE", "error": "disabled source ignored"}]


def _snapshot(tmp_path, *, state=FAILED_STATE, loaded=False, today=MONDAY, sources=SOURCES):
    s = settings_for(tmp_path, [job("market_events", "market_events.cli", max_retries=2), job("scoreboard", "mod.s")])
    view = scheduler_view_writer.view_of(s, today, advisory=advisory_jobs())   # T-3004: what the jobs loop writes
    return batch_health.build_snapshot(settings=view, state=state, events_config=EVENTS_CONFIG, source_status=sources,
                                       ban_loaded=lambda d: loaded, is_trading_day=lambda d: d.weekday() < 5,
                                       today=today, observed_at=NOW)


def test_minute_history_coverage_uses_final_candle_dates_not_scheduler_state(monkeypatch, tmp_path):
    from datetime import date
    monkeypatch.setattr(batch_health, "_minute_history_universe", lambda: {"NIFTY_50", "RELIANCE"})

    minute = tmp_path / "minute"
    minute.mkdir()
    (minute / "NIFTY_50.json").write_text(json.dumps({
        "symbol": "NIFTY 50", "interval": "minute", "from": "2026-10-01", "to": "2026-10-12",
        "candles": [["2026-10-12T15:29:00+0530", 1, 1, 1, 1, 0]],
    }))
    (minute / "RELIANCE.json").write_text(json.dumps({
        "symbol": "RELIANCE", "interval": "minute", "from": "2026-10-01", "to": "2026-10-12",
        "candles": [["2026-10-09T15:29:00+0530", 1, 1, 1, 1, 10]],
    }))

    coverage = batch_health.minute_history_coverage(date(2026, 10, 12), data_dir=minute)
    assert coverage == {"session": "2026-10-12", "state": "PARTIAL", "files_with_session": 1,
                        "files_total": 2, "latest_candle_session": "2026-10-12",
                        "source": "Windows-backed minute_history archive", "missing_symbols": ["RELIANCE"]}

    (minute / "RELIANCE.json").write_text(json.dumps({
        "symbol": "RELIANCE", "interval": "minute", "from": "2026-10-01", "to": "2026-10-12",
        "candles": [["2026-10-12T15:29:00+0530", 1, 1, 1, 1, 10]],
    }))
    coverage = batch_health.minute_history_coverage(date(2026, 10, 12), data_dir=minute)
    assert coverage["state"] == "SYNCED" and coverage["files_with_session"] == coverage["files_total"] == 2


def test_minute_history_coverage_is_unavailable_when_archive_has_no_files(tmp_path):
    from datetime import date

    assert batch_health.minute_history_coverage(date(2026, 10, 12), data_dir=tmp_path)["state"] == "UNAVAILABLE"


def test_minute_history_scan_runs_again_only_when_an_archive_file_changes(monkeypatch, tmp_path):
    """T-1686: the head/tail scan of the Windows-backed archive (189 ms cold live) ran again after every 60 s; it now
    runs once per state of the files (added, removed, size or mtime), so a repeat read scans nothing."""
    import os
    from datetime import date

    (tmp_path / "NIFTY_50.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("MIA_MINUTE_HISTORY_DIR", str(tmp_path))
    calls = []
    result = {"session": "2026-10-12", "state": "SYNCED", "files_with_session": 235, "files_total": 235}
    monkeypatch.setattr(batch_health, "_scan_minute_history_coverage",
                        lambda target, files, current=None: calls.append((target, [f.name for f in files])) or result)
    first = batch_health.minute_history_coverage(date(2026, 10, 12))
    clock = [1_000.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    clock[0] += 3_600   # an hour later, nothing changed: no second scan (the old 60 s window scanned again here)
    second = batch_health.minute_history_coverage(date(2026, 10, 12))
    assert first == second == result and calls == [("2026-10-12", ["NIFTY_50.json"])]
    (tmp_path / "RELIANCE.json").write_text("{}", encoding="utf-8")         # a new file: scanned again
    batch_health.minute_history_coverage(date(2026, 10, 12))
    stat = (tmp_path / "NIFTY_50.json").stat()
    os.utime(tmp_path / "NIFTY_50.json", ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))   # rewritten
    batch_health.minute_history_coverage(date(2026, 10, 12))
    assert [c[1] for c in calls] == [["NIFTY_50.json"], ["NIFTY_50.json", "RELIANCE.json"],
                                     ["NIFTY_50.json", "RELIANCE.json"]]


def test_snapshot_uses_the_current_ist_session_day_for_previous_history(monkeypatch, tmp_path):
    """Regression: the archive health join previously referenced an undefined `today` local. T-3004: the previous
    session comes from the scheduler view's days (the jobs container writes them)."""
    import market_events.repository as event_store
    from shared.contracts import scheduler_view

    days = {date(2026, 10, d): {"trading_day": date(2026, 10, d).weekday() < 5, "hold": None} for d in range(1, 20)}
    view = scheduler_view.View(jobs=(), advisory=frozenset(), days=days, backtest_ready=None,
                               state_file=tmp_path / "state", chain_file=tmp_path / "chain.json")

    class Events:
        def __init__(self, _path):
            pass

        def status(self):
            return {}

    monkeypatch.setattr(scheduler_view, "read", lambda _now: view)
    monkeypatch.setattr(event_store, "load_config", lambda: {})
    monkeypatch.setattr(event_store, "data_dir", lambda _config: tmp_path)
    monkeypatch.setattr(event_store, "EventStore", Events)
    monkeypatch.setattr(batch_health, "minute_history_coverage", lambda session: {"session": session.isoformat(), "state": "SYNCED"})
    monkeypatch.setattr(batch_health, "build_snapshot", lambda **_kwargs: {"jobs": [], "alerts": []})

    snapshot = batch_health.snapshot(object(), now=datetime(2026, 10, 13, 3, 22, tzinfo=timezone.utc))

    assert snapshot["minute_history_data"] == {"session": "2026-10-12", "state": "SYNCED"}


def test_advisory_job_failure_is_a_warning_not_an_incident(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "market_events")
    snap = _snapshot(tmp_path)
    failed = next(a for a in snap["alerts"] if a["kind"] == "BATCH_JOB_FAILED")
    assert failed["severity"] == "WARNING" and failed["advisory"] is True
    assert ("INCIDENT", "FO_BAN_LIST_NOT_LOADED") in [(a["severity"], a["kind"]) for a in snap["alerts"]]  # own check


def test_snapshot_reports_failed_job_unavailable_source_and_missing_ban_list(tmp_path, monkeypatch):
    monkeypatch.setenv("ADVISORY_BATCH_JOBS", "")
    snap = _snapshot(tmp_path)
    kinds = [(a["severity"], a["kind"]) for a in snap["alerts"]]
    assert ("INCIDENT", "BATCH_JOB_FAILED") in kinds and ("INCIDENT", "FO_BAN_LIST_NOT_LOADED") in kinds
    assert ("WARNING", "SOURCE_UNAVAILABLE") in kinds and kinds.index(("WARNING", "SOURCE_UNAVAILABLE")) == 2
    failed = next(a for a in snap["alerts"] if a["kind"] == "BATCH_JOB_FAILED")
    assert failed["job"] == "market_events" and failed["attempts"] == 3 and failed["reason"] == "exit code 2"
    assert failed["at"] == "2026-10-04T21:41:46+00:00" and failed["sources_unavailable"] == ["nse_fo_ban"]
    # disabled sources are not reported
    assert [s["source"] for s in snap["sources"]] == ["nse_fo_ban", "rbi_mpc"]
    ban = next(a for a in snap["alerts"] if a["kind"] == "FO_BAN_LIST_NOT_LOADED")
    assert "Load F&O ban list" in ban["message"] and "curl" not in ban["message"] and "2026-10-05" in ban["message"]
    assert snap["ban_list"]["manual_load"]["path"] == "/api/ideas/ban-list"
    assert snap["ban_list"]["manual_load"]["body"]["source"] == "MANUAL"
    assert snap["incident_count"] == 2 and snap["warning_count"] == 1
    jobs = {j["job"]: j for j in snap["jobs"]}
    assert jobs["market_events"]["status"] == "FAILED" and jobs["market_events"]["last_success_session"] is None
    assert jobs["scoreboard"]["status"] == "SUCCESS"


def test_snapshot_is_quiet_when_healthy_and_ban_list_loaded(tmp_path):
    ok_sources = [{**SOURCES[1]}]
    snap = _snapshot(tmp_path, state={"jobs": {}}, loaded=True, sources=ok_sources)
    assert snap["alerts"] == [] and snap["ban_list"]["loaded"] is True
    assert {j["status"] for j in snap["jobs"]} == {"NEVER_RUN"}
    # a non-trading day does not require a ban list
    snap = _snapshot(tmp_path, state={"jobs": {}}, loaded=False, today=SUNDAY, sources=ok_sources)
    assert snap["alerts"] == [] and snap["ban_list"]["trading_day"] is False and snap["ban_list"]["loaded"] is None


def test_endpoint_reads_deployed_files_and_ban_store(tmp_path, monkeypatch):
    s = settings_for(tmp_path, [job("market_events", "market_events.cli", max_retries=2)])
    (tmp_path / "state.json").write_text(json.dumps(FAILED_STATE))
    cfg_path = tmp_path / "batches.yaml"
    cfg_path.write_text(yaml.safe_dump({"settings": {"state_file": str(s.state_file),
                                                     "calendar_file": str(s.calendar_file)},
                                        "jobs": [job("market_events", "market_events.cli")]}))
    events_cfg = config(tmp_path)
    (tmp_path / "events.yaml").write_text(yaml.safe_dump(events_cfg))
    events_service.record_failure(EventStore(tmp_path / "events"), "nse_fo_ban", "ReadTimeout", attempted_at=FETCHED, source_url="u")
    monkeypatch.setenv("BATCH_SCHEDULER_CONFIG", str(cfg_path))
    monkeypatch.setenv("MARKET_EVENTS_CONFIG", str(tmp_path / "events.yaml"))
    monkeypatch.delenv("BATCH_SCHEDULER_STATE", raising=False)
    monkeypatch.delenv("MARKET_EVENTS_DIR", raising=False)
    scheduler_view_writer.write(NOW, cfg_path)   # T-3004: the jobs loop writes the view the snapshot reads
    store = BanListStore(tmp_path / "orch.sqlite3")
    store.initialize()
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    ops.accept(_record("i1", "BATCH_SCHEDULER", "batch_job_failed", {"fields": {"job": "market_events"}}))
    # T-3135: the snapshot only reads; the queued row shows once the writer thread flushes (telemetry_writer.flush_seconds)
    assert batch_health.snapshot(store, ops, now=NOW)["collector_incidents"] == []
    ops.writer.flush()

    snap = batch_health.snapshot(store, ops, now=NOW)
    assert {a["kind"] for a in snap["alerts"]} == {"BATCH_JOB_FAILED", "SOURCE_UNAVAILABLE", "FO_BAN_LIST_NOT_LOADED"}
    assert [i["event_id"] for i in snap["collector_incidents"]] == ["i1"]

    store.set_ban_list(["SAIL"], as_of=MONDAY, source="MANUAL")
    snap = batch_health.snapshot(store, ops, now=NOW)
    assert snap["ban_list"]["loaded"] is True
    assert "FO_BAN_LIST_NOT_LOADED" not in {a["kind"] for a in snap["alerts"]}

    scheduler_view_writer.write(None, cfg_path)   # the real clock's today
    app = FastAPI()
    app.include_router(batch_health.build_router(store, ops))
    reply = TestClient(app).get("/api/ideas/batch-health")  # real clock: shape only
    body = reply.json()
    assert body["read_only"] is True and body["jobs"][0]["status"] == "FAILED"
    # T-2693: the read names each input's time (Server-Timing -> the request's steps_ms), so a slow one is seen live
    named = [part.split(";")[0].strip() for part in reply.headers["Server-Timing"].split(",")]
    assert named == ["config", "incidents", "minute_history", "state", "backtest", "version", "build", "chain",
                     "encode"]


def test_endpoint_reports_unreadable_state_as_incident(monkeypatch, tmp_path):
    monkeypatch.setenv("BATCH_SCHEDULER_CONFIG", str(tmp_path / "missing.yaml"))
    app = FastAPI()
    app.include_router(batch_health.build_router(BanListStore(tmp_path / "o.sqlite3")))
    body = TestClient(app).get("/api/ideas/batch-health").json()
    assert body["incident_count"] == 1 and body["alerts"][0]["kind"] == "BATCH_HEALTH_UNAVAILABLE"


# ---------------------------------------------------------------- FT-10: stored list without a ledger row
def test_stored_ban_list_without_ledger_row_is_loaded(tmp_path):
    """FT-10: rows stored for the day count as loaded even when fno_ban_list_loads has no entry for it."""
    import sqlite3
    from datetime import date
    store = BanListStore(tmp_path / "ban.sqlite3")
    store.initialize()
    day = date(2026, 10, 5)
    assert batch_health.ban_list_loaded(store, day) is False
    store.set_ban_list(["ABC", "XYZ"], as_of=day, source="NSE")
    with sqlite3.connect(tmp_path / "ban.sqlite3") as conn:   # simulate a list stored before the ledger existed
        conn.execute("DELETE FROM fno_ban_list_loads")
    assert store.loaded(day) is False and batch_health.ban_list_loaded(store, day) is True
    snap = _snapshot(tmp_path, state={"jobs": {}}, loaded=batch_health.ban_list_loaded(store, day), sources=[], today=day)
    assert not [a for a in snap["alerts"] if a["kind"] == "FO_BAN_LIST_NOT_LOADED"]


def _archive(folder, name, last_day):
    (folder / f"{name}.json").write_text(json.dumps({
        "symbol": name, "interval": "minute", "from": "2026-10-01", "to": last_day,
        "candles": [[f"{last_day}T15:29:00+0530", 1, 1, 1, 1, 1]]}))


def test_t1960_renamed_symbols_stale_file_is_history_not_a_readiness_failure(monkeypatch, tmp_path):
    from datetime import date
    _archive(tmp_path, "ICICILIFE", "2026-10-28")
    _archive(tmp_path, "RELIANCE", "2026-10-28")
    _archive(tmp_path, "ICICIPRULI", "2026-10-22")       # renamed: not in today's universe
    monkeypatch.setattr(batch_health, "_minute_history_universe", lambda: {"ICICILIFE", "RELIANCE"})
    coverage = batch_health.minute_history_coverage(date(2026, 10, 28), data_dir=tmp_path)
    assert coverage["state"] == "SYNCED" and coverage["files_total"] == 2
    assert coverage["not_in_universe"] == ["ICICIPRULI"] and "missing_symbols" not in coverage


def test_t1960_current_symbol_without_the_session_is_partial_and_named(monkeypatch, tmp_path):
    from datetime import date
    _archive(tmp_path, "RELIANCE", "2026-10-28")
    _archive(tmp_path, "TCS", "2026-10-27")
    _archive(tmp_path, "ICICIPRULI", "2026-10-22")
    monkeypatch.setattr(batch_health, "_minute_history_universe", lambda: {"RELIANCE", "TCS"})
    coverage = batch_health.minute_history_coverage(date(2026, 10, 28), data_dir=tmp_path)
    assert coverage["state"] == "PARTIAL" and coverage["missing_symbols"] == ["TCS"]


# ---------------------------------------------------------------- T-3004: the scheduler view, fail closed
def test_the_view_fails_closed_and_batch_health_imports_no_jobs_code(tmp_path, monkeypatch):
    """The ideas service reads the jobs container's scheduler view; a missing, other-config or old view is an
    incident, never a healthy jobs card. Fails on the old code: batch_health imported jobs.jobs / jobs.runner / jobs.chain."""
    import ast
    from pathlib import Path

    import pytest
    from shared.contracts import scheduler_view

    for module in ("batch_health.py", "backtest_freshness.py"):
        tree = ast.parse((Path(batch_health.__file__).parent / module).read_text(encoding="utf-8"))
        imported = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module] + \
                   [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert not [m for m in imported if m == "jobs" or m.startswith("jobs.")], module
    s = settings_for(tmp_path, [job("market_events", "market_events.cli")])
    cfg_path = tmp_path / "batches.yaml"
    cfg_path.write_text(yaml.safe_dump({"settings": {"state_file": str(s.state_file), "calendar_file": str(s.calendar_file)},
                                        "jobs": [job("market_events", "market_events.cli")]}))
    monkeypatch.setenv("BATCH_SCHEDULER_CONFIG", str(cfg_path))
    monkeypatch.delenv("BATCH_SCHEDULER_STATE", raising=False)
    with pytest.raises(scheduler_view.SchedulerViewError) as missing:
        scheduler_view.read(NOW)
    assert missing.value.code == "NO_VIEW"
    path = scheduler_view_writer.write(NOW, cfg_path)
    view = scheduler_view.read(NOW)
    assert [j.name for j in view.jobs] == ["market_events"] and view.day_state(MONDAY) is True
    assert view.day_state(date(2020, 1, 1)) is None   # outside the window: UNKNOWN, never a holiday
    with pytest.raises(scheduler_view.SchedulerViewError) as old:
        scheduler_view.read(datetime(2026, 12, 1, 4, 0, tzinfo=timezone.utc))
    assert old.value.code == "VIEW_STALE"
    cfg_path.write_text(cfg_path.read_text() + "\n# edited\n")
    with pytest.raises(scheduler_view.SchedulerViewError) as other:
        scheduler_view.read(NOW)
    assert other.value.code == "VIEW_VERSION_MISMATCH"
    path.write_text("{not json")
    scheduler_view_writer.write(NOW, cfg_path)
    assert scheduler_view.read(NOW).jobs[0].name == "market_events"
    app = FastAPI()
    path.unlink()
    app.include_router(batch_health.build_router(BanListStore(tmp_path / "o.sqlite3")))
    body = TestClient(app).get("/api/ideas/batch-health").json()
    assert body["alerts"][0]["kind"] == "BATCH_HEALTH_UNAVAILABLE"
