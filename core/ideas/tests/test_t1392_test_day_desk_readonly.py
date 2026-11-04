"""Runtime review 4 Nov item 7: GET /api/ideas/test-day/runs/{id}/desk answered HTTP 500 (40 times in 5 ms each, 3 Nov
01:29 IST) on a finished run. The sandbox store is a WAL database and ideas mounts the jobs-owned run folders read-only;
a closed WAL database has no -shm, and a plain ``mode=ro`` open has to create one ("unable to open database file").
Here the -shm path is taken by a directory, so no open can create it (works as root too, where chmod would not)."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backtest.sandbox import day_runs
from ideas import day_runs_router, test_mode

IST = timezone(timedelta(hours=5, minutes=30))
DAY = "2026-10-22"
RUN = f"{DAY}_20261022T123000Z"


def _closed_wal_sandbox(runs):
    db = runs / RUN / "sandbox" / "orchestrator.sqlite3"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode = WAL")   # as IdeaStore.connect makes it
    conn.execute("CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT, event_at TEXT,"
                 " source TEXT, category TEXT, symbol TEXT, test INTEGER, title TEXT, message TEXT, payload_json TEXT,"
                 " status TEXT, decided_at TEXT, history_json TEXT, decision_snapshot TEXT)")
    at = datetime(2026, 10, 22, 9, 20, tzinfo=IST).isoformat()
    conn.execute("INSERT INTO notification_inbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 ("q:a", at, at, "ORCHESTRATOR", "IDEA", "RELIANCE", 0, "idea q:a", "SIMULATED",
                  json.dumps({"idea_id": "q:a"}), "PENDING_APPROVAL", None, "[]", None))
    conn.commit()
    conn.close()
    assert not (db.parent / "orchestrator.sqlite3-shm").exists()   # the last close removed the side files
    (db.parent / "orchestrator.sqlite3-shm").mkdir()   # the read-only mount: no -shm can be created
    (runs / RUN / day_runs.STATUS_FILE).write_text(json.dumps({"run_id": RUN, "session": DAY, "state": day_runs.DONE}),
                                                   encoding="utf-8")


def test_desk_of_a_finished_wal_run_reads_without_creating_side_files(tmp_path, monkeypatch):
    runs = tmp_path / "runs"
    monkeypatch.setenv(day_runs.RUNS_ENV, str(runs))
    monkeypatch.setenv(day_runs.REQUESTS_ENV, str(tmp_path / "requests"))
    _closed_wal_sandbox(runs)
    monkeypatch.setattr(test_mode, "status", lambda *a, **k: {"available": True, "reason": "ENABLED",
                                                               "disabled_reason": None})
    app = FastAPI()
    app.include_router(day_runs_router.build_router(clock=lambda: datetime(2026, 10, 22, 18, 0, tzinfo=IST)))
    r = TestClient(app, raise_server_exceptions=False).get(
        f"/api/ideas/test-day/runs/{RUN}/desk", params={"at": "2026-10-22T09:30:00+05:30"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [i["event_id"] for i in body["items"]] == ["q:a"] and body["test"] is True
    assert sorted(p.name for p in (runs / RUN / "sandbox").iterdir()) == ["orchestrator.sqlite3",
                                                                        "orchestrator.sqlite3-shm"]
