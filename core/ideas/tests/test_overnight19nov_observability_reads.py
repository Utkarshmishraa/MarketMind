"""Live 19 Nov 2026 (19:31 IST, market closed): "Database orchestrator-observability.sqlite3 was slow: connect took 2.1-4.9 s
(working 0.8-1.8 s, in write no)" every minute or two, "Ideas refresh took 1.0-2.2 s ... building the list". Root cause
(measured on a copy of the 905 MB live store): no lock. The Logs page polls GET /operations/logs every 15 s and each poll
redacted and worded up to 20 000 rows in pure Python (1.9 s CPU) inside the open read; the 24 h sparklines re-scanned all raw
http rows on every refresh (0.7 s). These tests pin the fix: a poll prepares only the rows that are new, does that outside the
open read, the answer is the same as a full read, and the sparklines read only the hours not yet settled."""
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest

from ideas import operations_logs, ops_board_history
from ideas.operations import Operations
from ideas.storage import Repository

NOW = datetime(2026, 11, 19, 14, 0, tzinfo=timezone.utc)


@pytest.fixture
def ops(tmp_path):
    return Operations(Repository(tmp_path / "ops.db"), {})


def put(ops, event_id, at, message="Something happened", service="ORCHESTRATOR", event="application_log", **data):
    payload = {"event_id": event_id, "timestamp": at.isoformat(), "service": service, "event": event,
               "data": {"level": "WARNING", "message": message, **data}}
    with ops.store.connect() as conn:
        conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                     (event_id, at.isoformat(), service, event, json.dumps(payload)))


def watch(monkeypatch, ops):
    """Counts the rows parsed and notes whether any was prepared while a store connection was open."""
    seen = {"prepared": 0, "inside": 0, "open": 0}
    real_connect, real_rows_of = ops.store.connect, operations_logs.rows_of

    @contextmanager
    def connect():
        seen["open"] += 1
        try:
            with real_connect() as conn:
                yield conn
        finally:
            seen["open"] -= 1

    def rows_of(raw):
        seen["prepared"] += len(raw)
        seen["inside"] += bool(seen["open"])
        return real_rows_of(raw)
    monkeypatch.setattr(operations_logs, "rows_of", rows_of)
    return connect, seen


def test_a_poll_prepares_only_the_new_rows_and_never_inside_the_open_read(ops, monkeypatch, tmp_path):
    for i in range(50):
        put(ops, f"old-{i}", NOW - timedelta(minutes=30, seconds=i), f"Old line {i}")
    connect, seen = watch(monkeypatch, ops)
    cache = operations_logs.LogRowCache()
    first = operations_logs.read(connect, tmp_path, since="1h", now=NOW, cache=cache)
    assert seen["prepared"] == 50 and seen["inside"] == 0
    for i in range(3):
        put(ops, f"new-{i}", NOW + timedelta(seconds=5 + i), f"New line {i}")
    seen["prepared"] = 0
    second = operations_logs.read(connect, tmp_path, since="1h", now=NOW + timedelta(seconds=15), cache=cache)
    assert seen["prepared"] == 3 and seen["inside"] == 0, "the 50 rows already prepared are not prepared again"
    assert first["matched"] == 50 and second["matched"] == 53
    assert second["items"][0]["message"] == "New line 2"
    assert cache.rebuilds == 1 and cache.increments == 1


def test_cached_rows_are_worded_and_redacted_only_when_shown_and_only_once(ops, monkeypatch, tmp_path):
    """T-4147 with the cache: a cached row keeps its redaction and words once made; a poll that shows the same rows makes
    none again, and a poll shows 5 of 60 rows words only those 5."""
    for i in range(58):
        put(ops, f"r-{i}", NOW - timedelta(minutes=58) + timedelta(minutes=i), f"Line {i} needle" if i % 20 == 0 else f"Line {i}")
    calls = {"words": 0, "redact": 0}
    real_words, real_redact = operations_logs.words_of, operations_logs._redacted

    def words(event, data):
        calls["words"] += 1
        return real_words(event, data)

    def redact(value):
        calls["redact"] += 1
        return real_redact(value)
    monkeypatch.setattr(operations_logs, "words_of", words)
    monkeypatch.setattr(operations_logs, "_redacted", redact)
    cache = operations_logs.LogRowCache()
    first = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, limit=5, cache=cache)
    assert len(first["items"]) == 5 and calls["words"] == 5, "old: every row of the window was worded"
    redacted_once = calls["redact"]
    second = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW + timedelta(seconds=15), limit=5, cache=cache)
    assert second["items"] == first["items"] and calls["words"] == 5 and calls["redact"] == redacted_once,         "the 5 rows shown before are not worded or redacted again"
    found = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW + timedelta(seconds=30), q="needle", cache=cache)
    assert found["matched"] == 3 and calls["words"] <= 5 + 3 and calls["redact"] < 58 * 3


def test_the_cached_answer_equals_a_full_read(ops, tmp_path):
    for i in range(40):
        put(ops, f"r-{i}", NOW - timedelta(minutes=50) + timedelta(minutes=i), f"Line {i}",
            service="TRACKER" if i % 3 else "SERVER", level="ERROR" if i % 7 == 0 else "WARNING")
    cache = operations_logs.LogRowCache()
    operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, cache=cache)
    put(ops, "late", NOW + timedelta(seconds=2), "Late line")
    later = NOW + timedelta(seconds=20)
    cached = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=later, cache=cache)
    full = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=later)
    for key in ("items", "matched", "counts", "pinned", "scanned", "truncated", "window"):
        assert cached[key] == full[key], key


def test_a_row_that_arrived_late_is_found_again_in_the_overlap_and_never_doubled(ops, tmp_path):
    put(ops, "a", NOW - timedelta(minutes=5), "A")
    cache = operations_logs.LogRowCache()
    operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, cache=cache)
    put(ops, "b", NOW - timedelta(seconds=40), "B stamped 40 s ago, delivered after the poll")
    out = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW + timedelta(seconds=15), cache=cache)
    again = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW + timedelta(seconds=30), cache=cache)
    assert [r["id"] for r in out["items"]] == ["b", "a"] and [r["id"] for r in again["items"]] == ["b", "a"]


def test_a_wider_window_rebuilds_and_a_narrower_one_reuses(ops, tmp_path):
    put(ops, "old", NOW - timedelta(hours=3), "Three hours ago")
    put(ops, "recent", NOW - timedelta(minutes=5), "Five minutes ago")
    cache = operations_logs.LogRowCache()
    narrow = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, cache=cache)
    wide = operations_logs.read(ops.store.connect, tmp_path, since="24h", now=NOW, cache=cache)
    back = operations_logs.read(ops.store.connect, tmp_path, since="15m", now=NOW, cache=cache)
    assert narrow["matched"] == 1 and wide["matched"] == 2 and back["matched"] == 1
    assert cache.rebuilds == 2 and cache.increments == 1


def test_the_scan_cap_says_truncated_only_for_a_window_that_reaches_past_the_kept_rows(ops, tmp_path):
    for i in range(8):
        put(ops, f"r-{i}", NOW - timedelta(minutes=40 - 5 * i), f"Line {i}")
    cache = operations_logs.LogRowCache()
    full = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, scan=5, cache=cache)
    plain = operations_logs.read(ops.store.connect, tmp_path, since="1h", now=NOW, scan=5)
    assert full["truncated"] and full["scanned"] == plain["scanned"] == 5 and full["items"] == plain["items"]
    short = operations_logs.read(ops.store.connect, tmp_path, since="15m", now=NOW + timedelta(seconds=10), scan=5,
                                 cache=cache)
    assert not short["truncated"] and short["matched"] == 2
    assert cache.rebuilds == 1


def test_a_window_with_an_end_never_uses_the_cache(ops, tmp_path):
    put(ops, "a", NOW - timedelta(minutes=5), "A")
    cache = operations_logs.LogRowCache()
    out = operations_logs.read(ops.store.connect, tmp_path, since="2h", until=NOW.isoformat(), now=NOW, cache=cache)
    assert out["matched"] == 1 and cache.rows is None


# ── the 24 h sparklines read the unsettled hours only ────────────────────────────────────────────────────────────────

def put_http(ops, event_id, at, ms, status=200, service="SERVER"):
    payload = {"data": {"duration_ms": ms, "status": status}}
    with ops.store.connect() as conn:
        conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                     (event_id, at.isoformat(), service, "http_request", json.dumps(payload)))


def test_sparklines_read_only_the_hours_not_yet_settled(ops, monkeypatch):
    now = datetime(2026, 11, 19, 14, 30, tzinfo=timezone.utc)
    for i, ms in enumerate((100, 300)):
        put_http(ops, f"h9-{i}", now - timedelta(hours=5, minutes=10), ms)
    put_http(ops, "now-0", now - timedelta(minutes=10), 50, status=500)
    asked = []
    real = ops_board_history.minute_stats
    monkeypatch.setattr(ops_board_history, "minute_stats", lambda conn, lo, hi: asked.append((lo, hi)) or real(conn, lo, hi))
    settled: dict = {}
    with ops.store.connect() as conn:
        first = ops_board_history.sparklines(conn, now, settled)
        put_http(ops, "now-1", now + timedelta(minutes=5), 150)
        second = ops_board_history.sparklines(conn, now + timedelta(minutes=10), settled)
        plain = ops_board_history.sparklines(conn, now + timedelta(minutes=10))
    assert asked[0][0] == "2026-11-18T15:00", "the first read covers the whole day"
    assert asked[1][0] == "2026-11-19T14:00", "the next one only the hour that has not ended"
    assert second == plain, "the settled hours give the same points as a full read"
    old = next(p for p in first["SERVER"] if p["hour"] == "2026-11-19T09")
    assert old == {"hour": "2026-11-19T09", "requests": 2, "errors_5xx": 0, "mean_ms": 200.0}
    assert next(p for p in second["SERVER"] if p["hour"] == "2026-11-19T14")["requests"] == 2


def test_an_hour_is_settled_only_after_it_has_ended_for_a_few_minutes(ops, monkeypatch):
    now = datetime(2026, 11, 19, 14, 2, tzinfo=timezone.utc)      # the 13:00 hour ended 2 minutes ago
    put_http(ops, "late-0", datetime(2026, 11, 19, 13, 59, tzinfo=timezone.utc), 10)
    settled: dict = {}
    with ops.store.connect() as conn:
        ops_board_history.sparklines(conn, now, settled)
    assert "2026-11-19T13" not in settled and "2026-11-19T12" in settled
    with ops.store.connect() as conn:
        put_http(ops, "late-1", datetime(2026, 11, 19, 13, 59, 30, tzinfo=timezone.utc), 30)
        out = ops_board_history.sparklines(conn, now + timedelta(minutes=1), settled)
    assert next(p for p in out["SERVER"] if p["hour"] == "2026-11-19T13")["requests"] == 2


# ── a slow block names the code that held it, not the connection helper around it ───────────────────────────────────

def read_the_log_rows(store):
    with store.connect() as conn:
        conn.execute("SELECT count(*) FROM operational_events").fetchone()


def test_a_slow_block_through_a_store_helper_names_the_reader_not_the_helper(ops, monkeypatch, caplog):
    import logging
    from shared.observability import sqlite_pool
    monkeypatch.setattr(sqlite_pool, "SLOW_WARN_S", 0.0)
    with caplog.at_level(logging.WARNING, logger=sqlite_pool.__name__):
        read_the_log_rows(ops.store)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("sqlite_slow")]
    assert len(lines) == 1 and ":read_the_log_rows" in lines[0], lines   # old: caller=side_stores.py:97:connect


# ── the status 5xx source never waits for the summary's query or its Kite usage read ─────────────────────────────────

def test_a_stale_ok_summary_answers_at_once_while_one_thread_computes_the_next(ops, monkeypatch):
    import threading
    from ideas import operations as operations_module
    monkeypatch.setenv("OPERATIONS_SUMMARY_CACHE_SECONDS", "0")      # every cached answer is already expired
    gate, started, calls = threading.Event(), threading.Event(), []

    def slow_usage(insight_base=None):
        calls.append(1)
        if len(calls) > 1:
            started.set()
            gate.wait(10)                                           # the market-data /health read that took seconds
        return {"status": "OK", "families": {}, "n": len(calls)}
    monkeypatch.setattr(operations_module, "_kite_usage", slow_usage)
    first = ops.summary(flush=False, stale_ok=True)                 # nothing kept yet: computed
    again = ops.summary(flush=False, stale_ok=True)                 # old code: waited for slow_usage, then answered
    assert again is first, "an expired answer is served at once"
    assert started.wait(5), "and one background thread computes the next"
    third = ops.summary(flush=False, stale_ok=True)
    assert third is first and len(calls) == 2, "a second refresh is not started while one runs"
    gate.set()
    for _ in range(200):
        if ops.summary(flush=False, stale_ok=True) is not first:
            break
        threading.Event().wait(0.01)
    assert ops.summary(flush=False, stale_ok=True)["market_data_requests"]["n"] >= 2


# ── the Ideas refresh's alerts feed reads today's critical rows only ─────────────────────────────────────────────────

def test_the_feed_reads_critical_rows_from_todays_floor_not_the_past_week():
    from datetime import date
    from types import SimpleNamespace
    from ideas.ideas import monitor_cards
    asked = []

    class Inbox:
        def select(self, **kwargs):
            asked.append(kwargs)
            return []
    monitor_cards._feed_rows(SimpleNamespace(inbox=Inbox()), {"alerts_feed_size": 30}, [], date(2026, 11, 19))
    extra = [k for k in asked if k.get("limit") == 500]
    assert extra, "the critical-alert read is made"
    assert extra[0]["not_before"] == "2026-11-18T18:30:00"      # old code: no floor, 500 rows of any day decoded
