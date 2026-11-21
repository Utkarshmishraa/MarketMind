"""T-2130 (index audit 29 Oct): two Tracker reads filtered through a function on the column, which hides it from any
index: today's leg records (``substr(first_seen,1,10) >= ? OR status='OPEN' OR substr(closed_at,1,10) >= ?``, every
sync) and the paper-trade day (``date(created_at) = ?``). They now compare the raw ISO text with precomputed bounds:
first_seen / closed_at against the date (exactly the substr() comparison; indexes from migration 5), created_at inside
[day - 1, day + 2) on idx_pt_created with date() kept as the exact check. Built with TradeRepository.initialize() and
fake rows; the real statements are captured (sqlite3 trace) and every answer equals the old SQL's. Old code: SCAN."""
from __future__ import annotations

import json
import sqlite3

from trades.personal_trades import PersonalTracker
from trades.storage import TradeRepository

OLD_LEGS = ("SELECT payload FROM personal_positions WHERE substr(first_seen,1,10) >= ? OR status='OPEN' OR"
            " substr(closed_at,1,10) >= ?")


def _plan(conn, sql: str) -> str:
    return " | ".join(str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql))


def _traced(repo: TradeRepository, call):
    seen: list[str] = []
    with repo.connect() as conn:   # the pool keeps one connection per database per thread (T-565)
        conn.set_trace_callback(seen.append)
    try:
        out = call()
    finally:
        with repo.connect() as conn:
            conn.set_trace_callback(None)
    return out, seen


def test_paper_trade_day_reads_use_the_created_index_and_match_date(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    stamps = ["2026-10-28T23:59:59+00:00", "2026-10-29T00:00:00+00:00", "2026-10-29T12:00:00.123456+00:00",
              "2026-10-29T23:59:59Z", "2026-10-30T00:00:00+00:00",
              "2026-10-30T02:00:00+05:30",    # local 30 Oct, UTC 29 Oct 20:30: date() says 29 Oct
              "2026-10-29T03:00:00+05:30",    # local 29 Oct, UTC 28 Oct: not 29 Oct
              "2026-10-28T20:00:00-05:00",    # local 28 Oct, UTC 29 Oct 01:00: 29 Oct
              "2026-10-29 10:00:00", "garbage"]
    for n, at in enumerate(stamps):
        repo.log_trade({"id": f"t{n}", "created_at": at, "state": "CLOSED" if n % 2 else "OPEN", "pnl_points": n, "lot_size": 65})
    for n in range(200):   # history around it
        repo.log_trade({"id": f"h{n}", "created_at": f"2026-09-{1 + n % 28:02d}T05:00:00+00:00", "lot_size": 65})
    with repo.connect() as conn:
        old = [json.loads(r[0])["id"] for r in conn.execute(
            "SELECT payload_json FROM paper_trades WHERE date(created_at) = ? ORDER BY created_at DESC", ("2026-10-29",))]
    assert set(old) == {"t1", "t2", "t3", "t5", "t7", "t8"}
    listed, seen = _traced(repo, lambda: repo.list_trades(limit=100, trade_date="2026-10-29"))
    assert [t["id"] for t in listed] == old
    perf, seen_perf = _traced(repo, lambda: repo.daily_performance("2026-10-29"))
    assert perf["total_trades"] == len(old)
    assert repo.list_trades(trade_date="20261029") == [] and repo.daily_performance("bad")["total_trades"] == 0
    statements = [s for s in seen + seen_perf if "FROM paper_trades WHERE" in s]
    assert len(statements) == 2, seen + seen_perf
    conn = sqlite3.connect(repo.database_path)
    try:
        for sql in statements:
            plan = _plan(conn, sql)
            assert "idx_pt_created" in plan and "SCAN paper_trades" not in plan, plan
    finally:
        conn.close()


def test_todays_leg_records_read_three_index_searches_with_the_old_rows(tmp_path):
    repo = TradeRepository(tmp_path / "tracker.sqlite3")
    repo.initialize()
    tracker = PersonalTracker(repo)
    tracker.initialize()
    with repo.connect() as conn:
        for n in range(300):
            day = f"2026-{9 + n // 150:02d}-{1 + n % 28:02d}"
            status = "OPEN" if n % 50 == 0 else "CLOSED"
            closed = None if status == "OPEN" else (f"{day}T15:00:00+05:30" if n % 3 else "2026-10-28T10:00:00+05:30")
            conn.execute("INSERT INTO personal_positions (id, position_key, status, opened_at, first_seen, closed_at,"
                         " updated_at, payload) VALUES (?,?,?,?,?,?,?,?)",
                         (f"p{n}", f"k{n}", status, f"{day}T09:20:00+05:30", f"{day}T09:20:00+05:30", closed,
                          f"{day}T15:00:00+05:30", json.dumps({"id": f"p{n}", "status": status,
                                                               "first_seen": f"{day}T09:20:00+05:30"})))
        old = sorted(r[0] for r in conn.execute(OLD_LEGS, ("2026-10-27", "2026-10-27")))
    assert len(old) > 0
    seen: list[str] = []
    with repo.connect() as conn:
        conn.set_trace_callback(seen.append)
        try:
            tracker._records_today(conn, "2026-10-29")
        finally:
            conn.set_trace_callback(None)
        # T-4303: the read runs packed (shared.observability.packed_read wraps the statement); its inner SELECT is the read
        packed = [s for s in seen if s.startswith("WITH _packed(c0) AS (SELECT payload FROM personal_positions WHERE")]
        assert len(packed) == 1, seen
        new_sql = [packed[0][len("WITH _packed(c0) AS ("):packed[0].index(") SELECT '['")]]
        assert sorted(r[0] for r in conn.execute(new_sql[0])) == old
    plain = sqlite3.connect(repo.database_path)
    try:
        plan = _plan(plain, new_sql[0])
    finally:
        plain.close()
    assert "MULTI-INDEX OR" in plan and "SCAN personal_positions" not in plan, plan
    for index in ("idx_personal_first_seen", "idx_personal_open", "idx_personal_closed"):
        assert index in plan, plan
