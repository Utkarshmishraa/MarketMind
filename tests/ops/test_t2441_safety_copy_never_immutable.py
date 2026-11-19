"""T-2441 (30 Oct 2026 12:00 IST: the hourly in-session safety copy produced a torn copy of snapshots.db, "invalid page
number"). Root cause in the copy tool: on the read-only mount, when a WAL database had no -wal/-shm at that instant
(its writer's connections came and went), volume_copy._ro fell back to `immutable=1` and read the main file with no
locks while market-data checkpointed into it. In session (safety) a database is now never read immutable: it is
SKIPPED with its reason and the run is not ok. The offline migration (stack stopped) still may. These tests fail on the
old code. 4 Nov follow-up: such a database is byte-copied when provably unchanged during the copy (stable_copy),
skipped otherwise. The read-only mount is simulated: the lock-taking read-only open of one database fails as it does there."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 10, 30, 6, 30, tzinfo=timezone.utc)   # 12:00 IST


def _tool():
    spec = importlib.util.spec_from_file_location("t2441_volume_copy", ROOT / "deploy" / "docker" / "volume_copy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _db(path: Path, rows: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("CREATE TABLE t (x)")
    conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    conn.commit()
    conn.close()   # the last connection: -wal/-shm are gone, as on the read-only mount at 12:00


def _read_only_mount(monkeypatch, tool, name: str) -> list[str]:
    """Every URI the tool opens; the locked read-only open of `name` fails like a read-only mount without -shm."""
    opened: list[str] = []
    real = sqlite3.connect

    def connect(target, *args, **kwargs):
        uri = str(target)
        opened.append(uri)
        if kwargs.get("uri") and name in uri and "immutable=1" not in uri:
            raise sqlite3.OperationalError("unable to open database file")
        return real(target, *args, **kwargs)

    monkeypatch.setattr(tool.sqlite3, "connect", connect)
    return opened


def _volumes(tmp_path: Path) -> Path:
    root = tmp_path / "v"
    _db(root / "insight-data-state" / "snapshots.db", 7)
    _db(root / "tracker-state" / "tracker.sqlite3", 4)
    return root


def _touch_during_copy(monkeypatch, tool, name: str) -> None:
    """A service writes `name` while its bytes are copied (its modification time moves on every copy)."""
    real = tool.shutil.copyfile

    def copyfile(src, dst, *a, **k):
        out = real(src, dst, *a, **k)
        if name in str(src):
            st = os.stat(src)
            os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        return out

    monkeypatch.setattr(tool.shutil, "copyfile", copyfile)


def test_in_session_a_database_without_wal_files_that_changes_is_skipped_never_read_immutable(tmp_path, monkeypatch):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    opened = _read_only_mount(monkeypatch, tool, "snapshots.db")
    _touch_during_copy(monkeypatch, tool, "snapshots.db")
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW, retry_pause=0)
    assert not any("immutable" in uri for uri in opened), opened
    # 19 Nov 2026: a database still in use after the retries makes the run WAITING (exit 4), not a failure (exit 1)
    assert code == 4 and report["ok"] is False and report["waiting"] and not report["problems"]
    assert [s["path"] for s in report["skipped_databases"]] == ["insight-data-state/snapshots.db"]
    assert "never read immutable" in report["skipped_databases"][0]["reason"]
    assert "changed during a byte copy" in report["skipped_databases"][0]["reason"]
    assert "insight-data-state/snapshots.db" in report["waiting"] and "next hourly run" in report["waiting"]
    out = dest / "20261030-1200"
    assert not (out / "insight-data-state" / "snapshots.db").exists()        # no torn copy
    assert not (out / "COMPLETE").exists()                                   # never silently ok
    assert not (out / tool.STAGE).exists()                                   # no staged bytes left behind
    assert json.loads((out / "report.json").read_text())["skipped_databases"]
    assert (out / "tracker-state" / "tracker.sqlite3").is_file()            # the readable databases are still copied


def test_in_session_an_unchanged_database_without_wal_files_is_byte_copied_and_verified(tmp_path, monkeypatch):
    """2-4 Nov 2026: all 21 hourly safety copies failed on aiad.sqlite3, news.sqlite3 and instrument_master.sqlite3
    (WAL databases no service held open). Unchanged during the copy, such a file is complete: copied, never immutable."""
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    opened = _read_only_mount(monkeypatch, tool, "v/insight-data-state/snapshots.db")   # the live mount only
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW)
    assert not any("immutable" in uri for uri in opened), opened
    assert code == 0 and report["ok"] and report["skipped_databases"] == [], report
    assert report["stable_copies"] == ["insight-data-state/snapshots.db"]
    out = dest / "20261030-1200"
    assert (out / "COMPLETE").exists() and not (out / tool.STAGE).exists()
    copy = sqlite3.connect(out / "insight-data-state" / "snapshots.db")
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 7
    assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"    # one self-contained file
    copy.close()


def test_a_database_with_a_wal_file_is_never_byte_copied(tmp_path):
    tool = _tool()
    db = tmp_path / "x.db"
    _db(db, 3)
    (tmp_path / "x.db-wal").write_bytes(b"")
    assert tool.stable_copy(db, tmp_path / "stage" / "x.db") is None


def test_in_session_a_readable_wal_database_is_still_copied_and_verified(tmp_path):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW)
    assert code == 0 and report["ok"] and report["skipped_databases"] == [], report
    copy = sqlite3.connect(dest / "20261030-1200" / "insight-data-state" / "snapshots.db")
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 7
    copy.close()


def test_the_offline_migration_still_reads_a_stopped_database_immutable(tmp_path, monkeypatch):
    tool = _tool()
    src, dest = tmp_path / "src", tmp_path / "dest"
    _db(src / "snapshots.db", 5)
    dest.mkdir()
    opened = _read_only_mount(monkeypatch, tool, "src/snapshots.db")
    owner = f"{os.getuid()}:{os.getgid()}" if hasattr(os, "getuid") else "0:0"
    code, report = tool.migrate(src, dest, owner=owner)
    assert code == 0 and report["verify"]["ok"], report
    assert any("immutable=1" in uri for uri in opened)                       # stack stopped: the main file is complete
    copy = sqlite3.connect(dest / "snapshots.db")
    assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 5
    copy.close()
