"""T-3019 (market-data "p95 1.2 s all session", 5-6 Nov). A fast successful read is recorded at the sampling rate (one in
four) while every slow read is kept, so a rank over the recorded rows reads the slow tail as p95: 6 Nov market-data 1239 ms
recorded against 272 ms over all its reads. The operations figures weigh each row by the requests it stands for, as the
budget report and the slow list already did. Old code on these rows: p95 900 ms in all three."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from ideas import ops_board_history
from ideas import reliability_day as rd
from ideas.operations import Operations
from ideas.storage import Repository
from ideas.tests.test_t2443_reliability_day import DAY, NOW, ist, ops_store

FAST, SLOW = 20.0, 900.0
ROWS = [(FAST, 0.25)] * 95 + [(SLOW, None)] * 6      # 380 fast reads and 6 slow ones, as recorded: 5.9 % slow, truly 1.6 %


def _payload(ms: float, sampled: float | None) -> dict:
    data = {"duration_ms": ms, "status": 200, "method": "GET", "route": "/api/market/quotes", "streaming": False}
    return {"data": {**data, **({"sampled": sampled} if sampled else {})}}


def test_the_operations_summary_weighs_a_sampled_row_by_the_reads_it_stands_for(tmp_path):
    ops = Operations(Repository(tmp_path / "ops.db"), {})
    at = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with ops.store.connect() as conn:
        for i, (ms, sampled) in enumerate(ROWS):
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"s{i}", at, "INSIGHT_DATA", "http_request", json.dumps(_payload(ms, sampled))))
    m = ops.summary()["request_metrics"]["INSIGHT_DATA"]
    assert m["requests"] == 386 and m["p95_ms"] == FAST and m["p99_ms"] == SLOW


def test_the_board_baseline_reads_p95_the_same_way(tmp_path):
    now = datetime(2026, 11, 6, 6, 0, tzinfo=timezone.utc)
    store = Operations(Repository(tmp_path / "ops.db"), {}).store
    at = (now - timedelta(days=1, minutes=30)).isoformat()
    with store.connect() as conn:
        for i, (ms, sampled) in enumerate(ROWS):
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"b{i}", at, "INSIGHT_DATA", "http_request", json.dumps(_payload(ms, sampled))))
        base = ops_board_history.baseline(conn, now)
    assert base["INSIGHT_DATA"]["p95_ms"] == FAST and base["INSIGHT_DATA"]["sample_size"] == 101


def test_t3025_steady_reads_split_session_and_caller_and_keep_the_total(tmp_path):
    """T-3025: market-data's day figure mixed a night batch with what a trader waits for."""
    reports = [(ist(10, m), (100.0 + m if m < 5 else 1.0 + m, 50.0 + m)) for m in range(0, 11)]   # restart 10:04-10:05
    store = ops_store(tmp_path, reports, [])
    rows = [(ist(11, i), 100.0, "browser") for i in range(20)] + [(ist(12, i), 200.0, "orchestrator-candles") for i in range(20)]
    rows += [(ist(20, i), 3000.0, "jobs") for i in range(20)]                                      # after the close
    with store.connect() as conn:
        for i, (at, ms, caller) in enumerate(rows):
            payload = _payload(ms, None)
            payload["data"]["caller"] = caller
            conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                         (f"r{i}", at, "ORCHESTRATOR", "http_request", json.dumps(payload)))
    lo, hi = rd.day_bounds(DAY)
    with store.connect() as conn:
        out, _stack = rd.restart_latency(conn, lo, hi, {"ORCHESTRATOR": 500.0})
    calm = out["services"][0]["steady"]
    assert calm["reads"] == 60 and calm["p95_ms"] == 3000.0                 # the total stays
    assert calm["session"]["reads"] == 40 and calm["session"]["p95_ms"] == 200.0
    assert calm["off_session"]["reads"] == 20 and calm["off_session"]["p50_ms"] == 3000.0
    assert calm["user_facing"]["reads"] == 20 and calm["user_facing"]["p95_ms"] == 100.0
    assert calm["batch"]["reads"] == 40 and calm["batch"]["p95_ms"] == 3000.0


def test_the_steady_reads_of_a_day_with_no_session_are_all_off_session(tmp_path):
    assert rd._session_span(rd.day_bounds(date(2026, 11, 7))[0]) is None    # Sat 7 Nov 2026
    assert rd._user_facing("server-chart") and rd._user_facing("desk-watch-chart") and not rd._user_facing("service")


def test_the_day_report_weighs_reads_after_a_restart_and_steady_reads(tmp_path):
    reports = [(ist(10, m), (100.0 + m if m < 5 else 1.0 + m, 50.0 + m)) for m in range(0, 11)]   # restart 10:04-10:05
    store = ops_store(tmp_path, reports, [])
    with store.connect() as conn:
        for name, hour in (("after", 10), ("steady", 11)):
            for i, (ms, sampled) in enumerate(ROWS):
                at = ist(hour, 5, min(i, 55)) if name == "after" else ist(hour, 0, min(i, 59))
                conn.execute("INSERT INTO operational_events VALUES (?,?,?,?,?)",
                             (f"{name}{i}", at, "ORCHESTRATOR", "http_request", json.dumps(_payload(ms, sampled))))
    lo, _hi = rd.day_bounds(DAY)
    with store.connect() as conn:
        out, _stack = rd.restart_latency(conn, lo, NOW.astimezone(timezone.utc), {"ORCHESTRATOR": 500.0})
    svc = out["services"][0]
    assert svc["steady"]["reads"] == 101 and svc["steady"]["p95_ms"] == FAST
    assert svc["after"]["p95_ms"] == FAST and svc["over_budget"] is False
