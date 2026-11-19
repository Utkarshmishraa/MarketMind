"""19 Nov 2026 (System > Health 11:20 IST "Backups 2 of 4 OK": the 11:00 hourly safety copy FAILED on aiad-state/news.sqlite3,
"changed during a byte copy", while the 10:00 copy was good; 11 Nov 14:00 the same on aiad.sqlite3). Root cause: a WAL
database no service holds open cannot be read with locks on the read-only mount, so it is byte-copied when provably
unchanged; the three tries followed each other at once, and a service that opened or wrote the file in that instant made
every one of them fail, so the whole run FAILED and an incident was raised for a database the next hour copies. Now the
database is tried again after the others (three rounds, 20 s apart); one still in use makes the run WAITING (exit 4,
report.waiting, no COMPLETE, nothing torn), never a failure; any other problem is still a failure with its reason."""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NOW = datetime(2026, 11, 19, 5, 30, tzinfo=timezone.utc)   # 11:00 IST
SQLITE_BROKEN = b"SQLite format 3\x00" + b"\xff" * 4000


def _tool():
    spec = importlib.util.spec_from_file_location("t3789_volume_copy", ROOT / "deploy" / "docker" / "volume_copy.py")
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
    conn.close()


def _volumes(tmp_path: Path) -> Path:
    root = tmp_path / "v"
    _db(root / "aiad-state" / "news.sqlite3", 9)
    _db(root / "tracker-state" / "tracker.sqlite3", 4)
    return root


def _read_only_mount(monkeypatch, tool, name: str) -> None:
    real = tool.sqlite3.connect

    def connect(target, *args, **kwargs):
        if kwargs.get("uri") and name in str(target) and "immutable=1" not in str(target):
            raise sqlite3.OperationalError("unable to open database file")
        return real(target, *args, **kwargs)

    monkeypatch.setattr(tool.sqlite3, "connect", connect)


def _busy_for(monkeypatch, tool, name: str, copies: int) -> None:
    """A service writes `name` during its first `copies` byte copies (its modification time moves on)."""
    real, seen = tool.shutil.copyfile, []

    def copyfile(src, dst, *a, **k):
        out = real(src, dst, *a, **k)
        if name in str(src):
            seen.append(1)
            if len(seen) <= copies:
                st = os.stat(src)
                os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
        return out

    monkeypatch.setattr(tool.shutil, "copyfile", copyfile)


def test_a_database_busy_in_the_first_pass_is_copied_in_a_retry_round_and_the_run_is_ok(tmp_path, monkeypatch):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    _read_only_mount(monkeypatch, tool, "v/aiad-state/news.sqlite3")   # the live mount only, not the copy
    _busy_for(monkeypatch, tool, "news.sqlite3", copies=3)    # the three immediate tries all lose, the retry wins
    pauses: list[float] = []
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW, retry_pause=20, sleep=pauses.append)
    assert code == 0 and report["ok"] is True and report["waiting"] is None and report["problems"] == [], report
    assert pauses == [20]                                    # one retry round was enough
    assert report["skipped_databases"] == [] and report["stable_copies"] == ["aiad-state/news.sqlite3"]
    out = dest / "20261119-1100"
    assert (out / "COMPLETE").exists()
    copy = sqlite3.connect(out / "aiad-state" / "news.sqlite3")
    assert copy.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 9
    copy.close()
    assert [d["path"] for d in report["volumes"]["aiad-state"]["databases"]] == ["news.sqlite3"]


def test_a_database_that_stays_busy_makes_the_run_waiting_not_failed(tmp_path, monkeypatch):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    _read_only_mount(monkeypatch, tool, "v/aiad-state/news.sqlite3")   # the live mount only, not the copy
    _busy_for(monkeypatch, tool, "news.sqlite3", copies=10_000)
    pauses: list[float] = []
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW, retry_pause=20, sleep=pauses.append)
    assert code == 4 and report["ok"] is False, report            # old code: exit 1 and a problem per database
    assert pauses == [20, 20, 20]                                    # three rounds, then it stops asking
    assert report["problems"] == []
    assert "aiad-state/news.sqlite3" in report["waiting"] and "next hourly run" in report["waiting"]
    out = dest / "20261119-1100"
    assert not (out / "COMPLETE").exists() and not (out / "aiad-state" / "news.sqlite3").exists()   # nothing torn
    assert (out / "tracker-state" / "tracker.sqlite3").is_file()
    assert json.loads((out / "report.json").read_text())["waiting"]


def test_a_real_problem_beside_a_busy_database_still_fails_the_run(tmp_path, monkeypatch):
    tool = _tool()
    root, dest = _volumes(tmp_path), tmp_path / "safety"
    (root / "tracker-state" / "tracker.sqlite3").write_bytes(SQLITE_BROKEN)   # a header with no valid pages
    _read_only_mount(monkeypatch, tool, "v/aiad-state/news.sqlite3")   # the live mount only, not the copy
    _busy_for(monkeypatch, tool, "news.sqlite3", copies=10_000)
    code, report = tool.safety(root, dest, keep=3, since=0, now=NOW, retry_pause=0)
    assert code == 1 and report["ok"] is False and report["problems"], report
    assert any(p.startswith("aiad-state/news.sqlite3: SKIPPED") for p in report["problems"])
    assert any(p.startswith("tracker-state/tracker.sqlite3") for p in report["problems"])   # the reason is named
