"""T-2130 (index audit 29 Oct, "reads that need a code change"): the snapshot store's day reads matched
``captured_at LIKE 'day%'``, which SQLite never serves from an index (the column is not NOCASE), so every day summary
scanned every snapshot. They now range the indexed column, [day, day-prefix end). The test builds the store with its own
connect() and fake rows, captures the real statements (sqlite3 trace, parameters expanded), asserts no step scans a
snapshot table, and checks every read returns exactly what the old LIKE SQL returned. Old code: the plans SCAN."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

import pytest

from market_data import snapshots
from market_data.snapshots import SnapshotStore, day_range

DAYS = ("2026-10-27", "2026-10-28", "2026-10-29", "2026-10-30")
SYMBOLS = ("NIFTY", "BANKNIFTY")
EXPIRIES = ("2026-11-04", "2026-11-11")


@pytest.fixture
def store(tmp_path):
    s = SnapshotStore(tmp_path / "snapshots.db")
    with s.connect() as conn:   # T-2441: the store's pooled connection (commits on leaving the block)
        _seed(conn)
    return s


def _seed(conn) -> None:
    sid = 0
    for day in DAYS:
        start = datetime.fromisoformat(f"{day}T09:15:00+05:30")
        for minute in range(20):
            at = (start + timedelta(minutes=minute)).isoformat()
            for symbol in SYMBOLS:
                conn.execute("INSERT INTO index_snapshots VALUES (?,?,?,?,?,?)", (at, symbol, 100.0 + minute, 1, 1,
                                                                                  "KITE_LIVE"))
                for expiry in EXPIRIES:
                    sid += 1
                    conn.execute("INSERT INTO chain_snapshots (id, captured_at, symbol, expiry, source, spot, atm, pcr,"
                                 " total_ce_oi, total_pe_oi) VALUES (?,?,?,?,?,?,?,?,?,?)",
                                 (sid, at, symbol, expiry, "KITE_LIVE", 25000 + minute, 25000, 1.1, 1000 + sid,
                                  900 + sid))
                    conn.executemany("INSERT INTO chain_rows (snapshot_id, strike, side, oi, oi_change) VALUES (?,?,?,?,?)",
                                     [(sid, 25000 + k * 50, side, 10 * k, k) for k in range(3) for side in ("CE", "PE")])


def _captured(store, call) -> tuple[object, list[str]]:
    """The statements `call` runs on the store's connection (T-2441: one pooled connection per thread, traced)."""
    seen: list[str] = []
    with store.connect() as conn:
        conn.set_trace_callback(seen.append)
    try:
        out = call()
    finally:
        with store.connect() as conn:
            conn.set_trace_callback(None)
    return out, [s for s in seen if s.startswith("SELECT") and "_snapshots" in s]


def _scans(conn, sql: str) -> list[str]:
    steps = [str(r[-1]) for r in conn.execute("EXPLAIN QUERY PLAN " + sql)]
    return [s for s in steps if s.startswith("SCAN") and "chain_rows" not in s and not s.startswith("SCAN r")]


def test_day_range_is_the_like_prefix():
    assert day_range("2026-10-29") == ("2026-10-29", "2026-10-2:")
    with pytest.raises(ValueError):
        day_range("")


def test_day_reads_use_an_index_and_return_what_like_returned(store):
    day, like = "2026-10-29", "2026-10-29%"
    calls = {
        "day_counts": lambda: store.day_counts(day),
        "summary": lambda: store.summary(day),
        "timeline": lambda: store.timeline("NIFTY", day),
        "chain_headers": lambda: store.chain_headers("NIFTY", ["2026-10-28", day]),
        "chain_rows": lambda: store.chain_rows("NIFTY", days=["2026-10-28", day], expiry=EXPIRIES[0]),
    }
    results, statements = {}, {}
    for name, call in calls.items():
        results[name], statements[name] = _captured(store, call)
        assert statements[name], name
    conn = sqlite3.connect(store.path)
    try:
        for name, sqls in statements.items():
            for sql in sqls:
                assert _scans(conn, sql) == [], (name, sql)
        # the old LIKE SQL on the same rows: identical answers
        old_snaps = dict(conn.execute("SELECT symbol, COUNT(*) FROM chain_snapshots WHERE captured_at LIKE ? GROUP BY symbol",
                                      (like,)).fetchall())
        old_rows = dict(conn.execute("SELECT s.symbol, COUNT(*) FROM chain_rows r JOIN chain_snapshots s ON s.id ="
                                     " r.snapshot_id WHERE s.captured_at LIKE ? GROUP BY s.symbol", (like,)).fetchall())
        old_idx = conn.execute("SELECT COUNT(*) FROM index_snapshots WHERE captured_at LIKE ?", (like,)).fetchone()[0]
        assert results["day_counts"] == {"chain_snapshots": old_snaps, "chain_rows": old_rows, "index_snapshots": old_idx}
        assert old_snaps == {"NIFTY": 40, "BANKNIFTY": 40} and old_idx == 40
        old_summary = conn.execute("SELECT symbol, COUNT(*), COUNT(DISTINCT captured_at), MIN(captured_at), "
                                   "MAX(captured_at) FROM chain_snapshots WHERE captured_at LIKE ? GROUP BY symbol",
                                   (like,)).fetchall()
        assert results["summary"]["symbols"] == {s: {"snapshots": n, "minutes": m, "first": a, "last": b}
                                                 for s, n, m, a, b in old_summary}   # T-2443: + distinct minutes
        old_timeline = conn.execute("SELECT s.captured_at FROM chain_snapshots s WHERE s.symbol='NIFTY' AND s.captured_at"
                                    " LIKE ? AND s.expiry=? ORDER BY s.captured_at", (like, EXPIRIES[0])).fetchall()
        assert [p["timestamp"] for p in results["timeline"]] == [r[0] for r in old_timeline] and len(old_timeline) == 20
        old_headers = conn.execute("SELECT id FROM chain_snapshots WHERE symbol='NIFTY' AND (captured_at LIKE ? OR"
                                   " captured_at LIKE ?) ORDER BY captured_at", ("2026-10-28%", like)).fetchall()
        assert [h["id"] for h in results["chain_headers"]] == [r[0] for r in old_headers] and len(old_headers) == 80
        old_chain = {r[0] for r in conn.execute("SELECT id FROM chain_snapshots WHERE symbol='NIFTY' AND expiry=? AND"
                                                " (captured_at LIKE ? OR captured_at LIKE ?)",
                                                (EXPIRIES[0], "2026-10-28%", like))}
        assert set(results["chain_rows"]) == old_chain and len(old_chain) == 40
    finally:
        conn.close()


def test_prune_deletes_whole_sessions_before_the_hot_window(store, monkeypatch, tmp_path):
    monkeypatch.setenv("INSIGHT_SNAPSHOT_DAYS", "1")
    monkeypatch.setattr(snapshots, "keep_days", lambda: 1)
    from market_data import archive
    from market_data.tests.test_t3028_hot_window import mirrored_day
    monkeypatch.setattr(archive, "archive_required", lambda: False)
    monkeypatch.setenv("MIA_ARCHIVE_OUTBOX", str(tmp_path / "outbox"))
    mirrored_day(tmp_path / "outbox", "2026-10-27", {"oi_chain": 80, "index_snapshots": 40})
    deleted = store.prune(datetime.fromisoformat("2026-10-29T09:20:00+05:30"))
    conn = sqlite3.connect(store.path)
    try:
        left = conn.execute("SELECT MIN(captured_at) FROM chain_snapshots").fetchone()[0]
    finally:
        conn.close()
    # T-3028: one session kept before Thu 29 Oct = Wed 28 Oct whole; all of 27 Oct (80 snapshots) goes
    assert deleted == 80 and left == "2026-10-28T09:15:00+05:30"
