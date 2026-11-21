"""T-4303 (live 20-21 Nov 2026: 'Database orchestrator-observability.sqlite3 was slow: operations.py:_summary took 7.3 s
(7.1 s waiting on a lock ... working 0.0 s)', ops_board_history 23.8 s, the Logs and Health reads and the Ideas refresh
waiting beside them).

Root cause, measured on a copy of the live 905 MB store: no lock. Python's sqlite3 gives up the interpreter lock around
EVERY row it fetches and must win it back before the row is handed over; beside busy threads each of those turns waits for
the 5 ms switch interval. A 1,390-row summary read took 7 ms alone, 3.9 s beside one busy thread, 72 s beside three; packed
into ONE row (shared.observability.packed_read) 0.09 s and 0.24 s. These tests count the rows each read hands to Python (one
interpreter turn each): the old reads handed over one per stored event, the fixed ones a constant."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from ideas import operations_logs, ops_board_history, reliability_day
from ideas.operations import Operations
from ideas.storage import Repository
from shared.observability import ops_minutes, page_timing
from shared.observability.packed_read import packed_rows

NOW = datetime(2026, 11, 20, 10, 0, tzinfo=timezone.utc)
EVENTS = 400


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / "ops.db"), {})


def put(ops, event_id, at, event, service="ORCHESTRATOR", **data):
    payload = {"event_id": event_id, "timestamp": at.isoformat(), "service": service, "event": event, "data": data}
    with ops.store.connect() as conn:
        conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                     (event_id, at.isoformat(), service, event, json.dumps(payload)))


def seed_requests(ops, at, n=EVENTS, service="ORCHESTRATOR", status=200):
    for i in range(n):
        put(ops, f"{service}-{at.isoformat()}-{i}", at + timedelta(seconds=i % 50), "http_request", service,
            method="GET", path="/api/x", route="/api/x", status=status if i % 100 else 503, duration_ms=10.0 + i % 40,
            sampled=1)


@contextmanager
def counting(ops):
    """A connection of the store whose every fetched row is counted: one count = one turn of the interpreter."""
    delivered = [0]

    def factory(cursor, row):
        delivered[0] += 1
        return row
    with ops.store.connect() as conn:
        conn.row_factory = factory
        try:
            yield conn, delivered
        finally:
            conn.row_factory = sqlite3.Row


def test_packed_rows_are_the_rows_of_the_plain_read_in_the_same_order(ops):
    seed_requests(ops, NOW - timedelta(minutes=5), 30)
    sql = ("SELECT service, json_extract(payload,'$.data.duration_ms'), json_extract(payload,'$.data.route'), "
           "json_extract(payload,'$.data.unavailable') FROM operational_events WHERE event='http_request' "
           "ORDER BY timestamp DESC, event_id LIMIT ?")
    with ops.store.connect() as conn:
        plain = [tuple(r) for r in conn.execute(sql, (25,)).fetchall()]
        packed = packed_rows(conn, sql, (25,), 4)
        assert packed == plain and len(packed) == 25 and packed[0][3] is None      # None and floats survive the JSON
        assert packed_rows(conn, sql, (0,), 4) == []                                # an empty read is an empty list


def test_the_summary_hands_python_a_constant_number_of_rows_not_one_per_event(ops, monkeypatch):
    seed_requests(ops, datetime.now(timezone.utc) - timedelta(minutes=10))
    seed_requests(ops, datetime.now(timezone.utc) - timedelta(minutes=9), service="TRACKER")
    ops.writer.flush()
    with counting(ops) as (conn, delivered):
        monkeypatch.setattr(ops.store, "connect", lambda: _same(conn))
        metrics = ops._summary(flush=False)["request_metrics"]
    assert delivered[0] <= 3, f"{delivered[0]} rows reached Python; the old read handed over one per event ({2 * EVENTS})"
    assert metrics["ORCHESTRATOR"]["sample_size"] == EVENTS and metrics["TRACKER"]["sample_size"] == EVENTS
    assert metrics["ORCHESTRATOR"]["errors"] == 4 and metrics["ORCHESTRATOR"]["p95_ms"] == 47.0


@contextmanager
def _same(conn):
    yield conn


@pytest.mark.parametrize("read", ["baseline", "reliability", "page_timing", "api_rows", "minutes", "logs", "restarts"])
def test_every_history_read_hands_python_one_row(ops, read):
    day_before = NOW - timedelta(days=1, minutes=20)
    seed_requests(ops, day_before)
    for i in range(60):
        put(ops, f"pt-{i}", NOW - timedelta(minutes=i), "page_timing", "CLIENT", page="/home", settled_ms=500 + i)
        put(ops, f"log-{i}", NOW - timedelta(minutes=i), "application_log", level="WARNING", message=f"line {i}")
        with ops.store.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO operational_reports VALUES (?,?)",
                         ((NOW - timedelta(minutes=i)).isoformat(), json.dumps({"services": []})))
    with counting(ops) as (conn, delivered):
        if read == "baseline":
            rows = ops_board_history._http_rows(conn, ops_board_history._stamp(day_before - timedelta(hours=1)),
                                                ops_board_history._stamp(day_before + timedelta(hours=1)))
            assert len(rows) == EVENTS
        elif read == "reliability":
            rows = reliability_day.http_rows(conn, day_before - timedelta(hours=1), day_before + timedelta(hours=1))
            assert len(rows) == EVENTS
        elif read == "page_timing":
            assert len(page_timing.rows_since(conn, NOW - timedelta(hours=2))) == 60
        elif read == "api_rows":
            assert len(page_timing.api_rows_since(conn, day_before - timedelta(hours=1))) == EVENTS
        elif read == "minutes":
            rows = ops_minutes.minute_stats(conn, (NOW - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M"),
                                            NOW.strftime("%Y-%m-%dT%H:%M"))
            assert sum(r["events"] for r in rows if r["event"] == "http_request") == EVENTS
        elif read == "logs":
            assert len(operations_logs.fetch_raw(conn, NOW - timedelta(hours=2), NOW + timedelta(hours=1), 500)) == 60
        else:
            ops_board_history.restart_events(conn, NOW - timedelta(hours=2))
    assert delivered[0] <= 2, f"{read}: {delivered[0]} rows reached Python (old: one per stored row)"


def test_the_summary_route_answers_a_kept_answer_without_flushing_on_the_callers_thread(ops, monkeypatch):
    """The route used to flush the queued telemetry (a write that waits on the writer's lock and a prune) before every read."""
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")
    flushed_on = []
    real_flush = ops.writer.flush

    def flush():
        flushed_on.append(threading.current_thread().name)
        return real_flush()
    monkeypatch.setattr(ops.writer, "flush", flush)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()
    app.include_router(ops.router())
    client = TestClient(app)
    assert client.get("/api/ideas/operations/summary").status_code == 200        # nothing kept yet: computed with its flush
    first_reads = len(flushed_on)
    caller = threading.current_thread().name
    assert client.get("/api/ideas/operations/summary").status_code == 200        # expired answer: served at once
    for _ in range(300):                                                          # the refresh thread flushes, not the reader
        if len(flushed_on) > first_reads:
            break
        threading.Event().wait(0.01)
    assert len(flushed_on) > first_reads and all(name == "operations-summary-refresh" for name in flushed_on[first_reads:]), \
        (flushed_on, caller)


# ── the prune gives the telemetry writer the write lock between chunks ───────────────────────────────────────────────

def test_the_prune_commits_every_chunk_so_the_writer_can_write_between_chunks(ops, tmp_path, monkeypatch):
    """Live 21 Nov 06:13: the prune deleted a whole day in ONE transaction ('flush took 4.0 s ... in write yes'). Before each
    chunk after the first, another connection must be able to take the write lock at once."""
    from shared.observability import archive, ops_minutes
    monkeypatch.setattr(archive, "DELETE_PAUSE_S", 0)
    old_day = datetime(2026, 11, 1, 9, 0, tzinfo=timezone.utc)
    for i in range(archive.DELETE_CHUNK * 2 + 100):
        put(ops, f"old-{i}", old_day + timedelta(seconds=i), "http_request", status=200, duration_ms=5.0)
    chunks, free_between = [], []
    real_fold = ops_minutes.fold_rows

    def fold(conn, keys):
        chunks.append(len(keys))
        if len(chunks) > 1:                      # the earlier chunks are committed: a second writer gets in at once
            other = sqlite3.connect(str(ops.store.database_path), timeout=0)
            try:
                other.execute("BEGIN IMMEDIATE")
                free_between.append(True)
                other.rollback()
            except sqlite3.OperationalError:
                free_between.append(False)
            finally:
                other.close()
        return real_fold(conn, keys)
    monkeypatch.setattr(ops_minutes, "fold_rows", fold)
    result = archive.archive_operations(ops.store, tmp_path / "archive", 7, 14, NOW)
    assert result["errors"] == [] and result["events"]["pruned_rows"] == archive.DELETE_CHUNK * 2 + 100
    assert chunks == [archive.DELETE_CHUNK, archive.DELETE_CHUNK, 100]
    assert free_between == [True, True], "old code: the whole day was one transaction and the writer waited for all of it"
    with ops.store.connect() as conn:                 # the fold and the delete of each chunk stayed one transaction
        folded = conn.execute("SELECT SUM(events) FROM operational_minutes WHERE event='http_request'").fetchone()[0]
        assert folded == archive.DELETE_CHUNK * 2 + 100


# ── the Ideas refresh's outcome-record read (T-3589 / T-4199: 'stamp ideas' 0.04 s on one refresh, 3.1 s on the next) ─────

def test_the_outcome_record_read_hands_python_one_row_for_all_records(tmp_path, monkeypatch):
    """Measured on a copy of the live paper ledger: this read took 0.04 s alone, 17.7 s beside one busy thread and 87 s beside two
    (the interpreter turn each fetched row waits for). Packed it is one row, however many outcome records there are."""
    from ideas import alert_record
    from ideas.paper_ledger import PaperLedger
    from ideas.tests.test_t3768_alert_record import _write, rec
    path = tmp_path / "t-paper-ledger.sqlite3"
    _write(path, [rec(i) for i in range(1, 41)])
    delivered = [0]

    def factory(cursor, row):
        delivered[0] += 1
        return row
    real_read = PaperLedger.read

    @contextmanager
    def counting_read(self, busy_ms=500):
        with real_read(self, busy_ms) as conn:
            conn.row_factory = factory
            yield conn
    monkeypatch.setattr(PaperLedger, "read", counting_read)
    rows = alert_record.read_rows(path)
    assert len(rows) == 40 and rows[0]["family"] and set(rows[0]) == set(alert_record.COLUMNS)
    assert delivered[0] <= 3, f"{delivered[0]} rows reached Python for 40 records (old: one per record)"


def test_the_ideas_service_offers_the_interpreter_every_millisecond_not_every_five():
    """Measured on copies of the live stores, one busy thread beside the monitor build: 2.1 s at the default 5 ms, 0.46 s at 1 ms."""
    import sys
    from pathlib import Path
    from shared.observability import packed_read
    before = sys.getswitchinterval()
    try:
        assert packed_read.short_switch_interval({}) == 0.001 and sys.getswitchinterval() == pytest.approx(0.001)
        assert packed_read.short_switch_interval({"IDEAS_SWITCH_INTERVAL_SECONDS": "0.0005"}) == 0.0005
        for bad in ("fast", "0", "-1", "9"):                       # unreadable or out of range: the 1 ms default
            assert packed_read.short_switch_interval({"IDEAS_SWITCH_INTERVAL_SECONDS": bad}) == 0.001
    finally:
        sys.setswitchinterval(before)
    main = (Path(packed_read.__file__).parents[2] / "ideas" / "main.py").read_text(encoding="utf-8")
    assert "short_switch_interval()" in main, "the service's start-up applies it"
