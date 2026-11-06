"""T-3040 (live 6 Nov 2026: System > AI said Errors 86%, Answer time 0.0 s with sample_size 1766, the day after Ollama
stayed stopped all session). A failed call stores usage.seconds 0.0 and sat in the latency sample; a request made while
the model runtime was off counted as a failed answer. Now the time is over answers only and the off state is counted
apart (errors.ai_off_requests, reason model_off). Old code: p50 0.0, error_rate 0.9. SIMULATED rows."""
import json
from datetime import UTC, datetime, timedelta

from aiad.api import operations_summary
from aiad.intelligence import request_log
from aiad.providers.ollama_discovery import RUNTIME_DOWN
from aiad.storage.db import connect, migrate

NOW = datetime(2026, 11, 6, 7, 0, tzinfo=UTC)
OFF = {"status": "unavailable", "model_path": [], "data_quality": {"purpose": "desk_explain", "runtime": RUNTIME_DOWN},
       "warnings": ["generation unavailable: no installed local model with the required capabilities (text)"]}
NO_FIT = {"status": "unavailable", "model_path": [], "data_quality": {"purpose": "desk_explain"},
          "warnings": ["generation unavailable: no installed local model with the required capabilities (text)"]}


def _db(tmp_path, rows):
    conn = connect(tmp_path / "r.sqlite3")
    migrate(conn)
    for i, (cap, status, seconds, result) in enumerate(rows):
        conn.execute("INSERT INTO intelligence_requests (created_at, client, request_id, capability, priority, status,"
                     " seconds, context_json, result_json) VALUES (?,?,?,?,?,?,?,?,?)",
                     ((NOW - timedelta(minutes=i + 1)).isoformat(), "mia", f"r{i}", cap, "normal", status, seconds, "{}",
                      json.dumps(result)))
    return conn


def test_the_time_is_over_real_answers_only(tmp_path):
    q = "market/answer_question"
    view = operations_summary.requests_view(_db(tmp_path, [
        *[(q, "unavailable", 0.0, OFF)] * 8, (q, "unavailable", 0.0, NO_FIT), (q, "unavailable", 180.0, NO_FIT),
        (q, "ok", 6.0, {"status": "ok"}), (q, "ok", 8.0, {"status": "ok"}), (q, "ok", 0.0, {"status": "ok"})]), NOW)
    assert view["latency"]["sample_size"] == 2
    assert view["latency"]["p50_seconds"] == 6.0 and view["latency"]["p95_seconds"] == 8.0


def test_requests_while_the_ai_was_off_are_counted_apart_from_real_failures(tmp_path):
    q = "market/answer_question"
    view = operations_summary.requests_view(_db(tmp_path, [
        *[(q, "unavailable", 0.0, OFF)] * 7, (q, "unavailable", 0.0, NO_FIT),
        *[(q, "ok", 6.0, {"status": "ok"})] * 3]), NOW)
    assert view["errors"]["ai_off_requests"] == 7
    assert view["errors"]["requests"] == 4 and view["errors"]["errors"] == 1 and view["errors"]["error_rate"] == 0.25
    assert view["by_task"][0]["by_reason"] == {"model_off": 7, "model_down": 1}


def test_only_off_requests_leave_no_error_rate(tmp_path):
    view = operations_summary.requests_view(_db(tmp_path, [("market/answer_question", "unavailable", 0.0, OFF)]), NOW)
    assert view["errors"] == {**view["errors"], "requests": 0, "errors": 0, "error_rate": None, "ai_off_requests": 1}
    assert view["latency"]["sample_size"] == 0 and view["latency"]["p50_seconds"] is None


def test_the_reason_code_reads_the_runtime_mark_not_the_words():
    assert operations_summary.failure_reason("unavailable", OFF) == "model_off"
    assert operations_summary.failure_reason("unavailable", NO_FIT) == "model_down"   # no model fits with Ollama up: a fault
    assert "model_off" in operations_summary.FAILURE_REASONS


def test_a_compacted_row_still_says_the_ai_was_off(tmp_path):
    conn = _db(tmp_path, [("market/answer_question", "unavailable", 0.0, OFF)])
    conn.execute("UPDATE intelligence_requests SET created_at=?", ((NOW - timedelta(days=40)).isoformat(),))
    assert request_log.compact_old(conn, now=NOW, days=7) == 1
    raw = conn.execute("SELECT result_json FROM intelligence_requests").fetchone()[0]
    assert operations_summary.failure_reason("unavailable", json.loads(raw)) == "model_off"
