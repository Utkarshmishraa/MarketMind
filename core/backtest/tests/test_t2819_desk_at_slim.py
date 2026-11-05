"""T-2819: the Test-a-day Desk read for one slider minute (GET /test-day/runs/{id}/desk?at=) answered 14.3 MB in 1.06 s:
every move re-read the whole sandbox store and sent each pending row in full (the level inputs and evidence copies,
the full backtest-gate record, every LATER status change and the later decision). Now the rows are parsed once per
finished run and each is sent in the live Desk list's shape as it stood at that minute (``day_runs.desk_item``), keeping
the fields the Desk reads (desk-format.js testQueueRows / queueKind, the case-file keys of desk-model.js
CASE_DETAIL_KEYS). SIMULATED fixture store in a temporary folder; no clock, no network, no Kite."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone

from backtest.sandbox import day_runs

IST = timezone(timedelta(hours=5, minutes=30))
DAY = "2026-10-22"
RUN = f"{DAY}_20261022T123000Z"


def ist(hhmm: str) -> datetime:
    h, m = (int(x) for x in hhmm.split(":"))
    return datetime(2026, 10, 22, h, m, tzinfo=IST)


def _store(runs, rows):
    db = runs / RUN / "sandbox" / "orchestrator.sqlite3"
    db.parent.mkdir(parents=True)
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE notification_inbox (event_id TEXT PRIMARY KEY, received_at TEXT, event_at TEXT, source TEXT,"
                 " category TEXT, symbol TEXT, test INTEGER, title TEXT, message TEXT, payload_json TEXT, status TEXT,"
                 " decided_at TEXT, history_json TEXT, decision_snapshot TEXT)")
    for r in rows:
        conn.execute("INSERT INTO notification_inbox VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    (runs / RUN / day_runs.STATUS_FILE).write_text(json.dumps({"run_id": RUN, "session": DAY, "state": day_runs.DONE}),
                                                   encoding="utf-8")
    return db


def _fat_row(event_id: str, at: str, decided: str | None):
    payload = {"idea_id": event_id, "event_type": "NEW_IDEA", "price": 101.5,
               "detail": {"stop": 95.0, "targets": [110.0], "level_inputs": {"bars": list(range(4000))},
                          "evidence": {"copy": "x" * 20000}, "short_rule": {"text": "y" * 2000}},
               "backtest_gate": {"verdict": "PASS", "code": "OK", "mode": "SHADOW", "reasons": ["z" * 500] * 40,
                                 "regime": {"cells": list(range(2000))}}}
    history = [{"at": ist(decided).isoformat(), "from": "PENDING", "to": "APPROVED"}] if decided else []
    snapshot = json.dumps({"decided": "later", "blob": "w" * 30000}) if decided else None
    return (event_id, ist(at).isoformat(), ist(at).isoformat(), "ORCHESTRATOR", "IDEA", "RELIANCE", 0,
            f"idea {event_id}", "SIMULATED", json.dumps(payload), "APPROVED" if decided else "PENDING",
            ist(decided).isoformat() if decided else None, json.dumps(history), snapshot)


def test_a_slider_minute_sends_the_slim_row_as_it_stood_then(tmp_path, monkeypatch):
    monkeypatch.setenv(day_runs.RUNS_ENV, str(tmp_path))
    _store(tmp_path, [_fat_row("q:a", "09:20", "11:00"), _fat_row("q:b", "09:25", None)])
    old_size = sum(len(json.dumps(r)) for r in [_fat_row("q:a", "09:20", "11:00"), _fat_row("q:b", "09:25", None)])
    body = day_runs.desk_at(RUN, ist("10:00"))
    items = {i["event_id"]: i for i in body["items"]}
    assert set(items) == {"q:a", "q:b"}
    a = items["q:a"]
    # what the Desk reads stays
    assert a["status"] == "PENDING" and a["test"] is True and a["received_at"] and a["category"] == "IDEA"
    assert a["payload"]["detail"]["stop"] == 95.0 and a["payload"]["detail"]["targets"] == [110.0]
    assert a["payload"]["backtest_gate"]["verdict"] == "PASS" and a["message"] == "SIMULATED" and "history" in a
    # what no Desk reader uses, and what had not happened yet at 10:00, is gone
    for key in ("level_inputs", "evidence", "short_rule"):
        assert key not in a["payload"]["detail"]
    assert "reasons" not in a["payload"]["backtest_gate"] and "regime" not in a["payload"]["backtest_gate"]
    assert a["history"] == [] and a["decided_at"] is None and a["decision_snapshot"] is None
    assert len(json.dumps(body)) < old_size / 10
    # after the approval the row is off the queue (unchanged rule)
    assert [i["event_id"] for i in day_runs.desk_at(RUN, ist("11:05"))["items"]] == ["q:b"]


def test_the_finished_store_is_read_once_per_run(tmp_path, monkeypatch):
    monkeypatch.setenv(day_runs.RUNS_ENV, str(tmp_path))
    _store(tmp_path, [_fat_row("q:a", "09:20", None)])
    opened = []
    real = day_runs._ro
    monkeypatch.setattr(day_runs, "_ro", lambda path: opened.append(path) or real(path))
    for hhmm in ("09:30", "09:31", "09:32"):
        assert len(day_runs.desk_at(RUN, ist(hhmm))["items"]) == 1
    assert len(opened) == 1
