"""T-1649: the Operations database gives the space the prune freed back to the disk. Before, nothing ever ran VACUUM:
after the archive-before-prune DELETEs the file kept its peak size for good (auto_vacuum NONE, pages on the freelist).
Fixture databases in temp folders only."""
import json
import sqlite3
from collections import namedtuple

import pytest

from market_observability import compaction as cp
from market_observability.sqlite_pool import close_all


def _db(path, rows=6000):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE operational_events (event_id TEXT PRIMARY KEY, payload TEXT)")
    conn.executemany("INSERT INTO operational_events VALUES (?, ?)", [(f"e{i}", "x" * 900) for i in range(rows)])
    conn.commit()
    return conn


def _prune(conn, keep):
    conn.execute("DELETE FROM operational_events WHERE CAST(substr(event_id, 2) AS INTEGER) >= ?", (keep,))
    conn.commit()


@pytest.fixture(autouse=True)
def _pool():
    yield
    close_all()


def test_nothing_pruned_yet_means_nothing_is_rewritten(tmp_path):
    db = tmp_path / "obs.sqlite3"
    _db(db).close()
    before = db.stat().st_size
    r = cp.compact(db, tmp_path / "tmp", min_free_mb=0.1, min_free_ratio=0.2)
    assert r["ok"] and r["action"] == "skip" and "not worth a rewrite" in r["reason"]
    assert db.stat().st_size == before and r["auto_vacuum"] == 0
    assert not (tmp_path / "tmp").exists()


def test_after_a_prune_one_vacuum_shrinks_the_file_keeps_the_rows_and_switches_to_incremental(tmp_path):
    db = tmp_path / "obs.sqlite3"
    writer = _db(db)                                      # the service's connection stays open (WAL)
    _prune(writer, keep=1000)
    before = db.stat().st_size
    r = cp.compact(db, tmp_path / "tmp", min_free_mb=0.1, min_free_ratio=0.2)
    assert r["action"] == "vacuum" and r["auto_vacuum"] == cp.AUTO_VACUUM_INCREMENTAL
    assert db.stat().st_size < before / 3 and r["free_pages_after"] == 0
    assert not (tmp_path / "tmp").exists()
    writer.execute("INSERT INTO operational_events VALUES ('late', 'y')")   # the service keeps writing afterwards
    writer.commit()
    assert writer.execute("SELECT COUNT(*) FROM operational_events").fetchone()[0] == 1001
    assert writer.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    # the next prune is returned with incremental_vacuum: no second full rewrite
    _prune(writer, keep=200)
    writer.execute("DELETE FROM operational_events WHERE event_id = 'late'")
    writer.commit()
    mid = db.stat().st_size
    r2 = cp.compact(db, tmp_path / "tmp", min_free_mb=1000, min_free_ratio=0.9)   # thresholds only gate the full VACUUM
    assert r2["action"] == "incremental" and r2["free_pages_after"] == 0 and db.stat().st_size < mid
    assert writer.execute("SELECT COUNT(*) FROM operational_events").fetchone()[0] == 200
    writer.close()


def test_not_enough_disk_for_the_rewrite_skips_and_says_so(tmp_path, monkeypatch):
    db = tmp_path / "obs.sqlite3"
    w = _db(db)
    _prune(w, keep=3000)
    w.close()
    before = db.stat().st_size
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(cp.shutil, "disk_usage", lambda p: Usage(10, 10, 1000))
    r = cp.compact(db, tmp_path / "tmp", min_free_mb=0.1, min_free_ratio=0.2)
    assert r["action"] == "skip" and "not enough disk" in r["reason"] and db.stat().st_size == before


def test_the_cli_prints_one_json_line(tmp_path, capsys):
    db = tmp_path / "obs.sqlite3"
    _db(db, rows=10).close()
    assert cp.main(["--db", str(db), "--tmp", str(tmp_path / "t"), "--min-free-mb", "200", "--min-free-ratio", "0.2"]) == 0
    assert json.loads(capsys.readouterr().out)["action"] == "skip"
    assert cp.main(["--db", str(tmp_path / "missing.sqlite3"), "--tmp", str(tmp_path / "t"), "--min-free-mb", "1",
                    "--min-free-ratio", "0.1"]) == 1
