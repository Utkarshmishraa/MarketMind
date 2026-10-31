"""R-070: request detail kept for AIAD_REQUEST_DETAIL_DAYS, then compacted (not deleted). SIMULATED rows."""
import json
import sqlite3
from datetime import UTC, datetime, timedelta

from aiad.intelligence import request_log
from aiad.storage.db import MIGRATIONS


def _db():
    conn = sqlite3.connect(":memory:")
    for _, sql in MIGRATIONS:
        if "intelligence_requests" in sql:
            conn.execute(sql)
    return conn


def _row(conn, days_old):
    created = (datetime.now(UTC) - timedelta(days=days_old)).isoformat()
    result = {"status": "ok", "model_path": [{"model_id": "qwen3:8b", "outcome": "pass"}], "usage": {"seconds": 2},
              "result": {"text": "SIMULATED long answer"}}
    conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status, "
                 "context_json, result_json, model) VALUES (?,?,?,?,?,?,?,?,?)",
                 (created, "mia", f"r{days_old}", "text/generate", "normal", "ok", '{"prompt": "SIMULATED"}',
                  json.dumps(result), "qwen3:8b"))


def test_rows_past_the_detail_window_are_compacted_not_deleted(monkeypatch):
    monkeypatch.setenv("AIAD_REQUEST_DETAIL_DAYS", "90")
    conn = _db()
    for days in (10, 89, 91, 400):
        _row(conn, days)
    assert request_log.compact_old(conn) == 2
    rows = {r[0]: r[1:] for r in conn.execute("SELECT request_id, context_json, result_json, model FROM intelligence_requests")}
    assert len(rows) == 4                                            # nothing deleted
    assert rows["r89"][0] == '{"prompt": "SIMULATED"}'               # inside the window: full detail
    ctx, result, model = rows["r400"]
    assert ctx == request_log.COMPACTED and model == "qwen3:8b"
    summary = json.loads(result)
    assert summary["status"] == "ok" and summary["model_path"][0]["model_id"] == "qwen3:8b" and "result" not in summary
    assert request_log.compact_old(conn) == 0                        # idempotent


def test_detail_days_default_and_bad_values(monkeypatch):
    monkeypatch.delenv("AIAD_REQUEST_DETAIL_DAYS", raising=False)
    assert request_log.detail_days() == 30
    monkeypatch.setenv("AIAD_REQUEST_DETAIL_DAYS", "abc")
    assert request_log.detail_days() == 30
