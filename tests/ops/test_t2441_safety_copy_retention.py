"""T-2441 (4 Nov 2026): the safety volume held 24 hourly copies (20261030-1300 .. 20261104-1500, 59 GB) where the rule
says the newest 3. Root cause in volume_copy.prune: every incomplete folder newer than the newest COMPLETE copy was
skipped as "a newer copy still being written by another run". The last complete copies were 30 Oct 13:00-15:00; every
hourly copy of 2-4 Nov failed (no COMPLETE), so each one was newer than them and was never removed. Every run (ok or
failed) now keeps the newest N complete copies, the newest failed copy when newer than those, and a copy in progress;
everything else stamped is removed and reported. Fake stamped folders only; these tests fail on the old prune."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"
KEEP = 3   # the tool under test takes any N; the live setting (1, owner 6 Nov) is held by test_t946_volumes.py
NOW = datetime(2026, 11, 5, 3, 30, tzinfo=timezone.utc)   # Thu 5 Nov 09:00 IST


def _tool():
    spec = importlib.util.spec_from_file_location("t2441_retention_volume_copy", DOCKER / "volume_copy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _copy(dest: Path, stamp: str, complete: bool, report: bool = True) -> None:
    out = dest / stamp
    (out / "tracker-state").mkdir(parents=True)
    (out / "tracker-state" / "tracker.sqlite3").write_bytes(b"x" * 10)
    if report:
        (out / "report.json").write_text("{}", encoding="utf-8")
    if complete:
        (out / "COMPLETE").write_text(stamp, encoding="utf-8")


def _live_state(dest: Path) -> list[str]:
    """The volume as found on 4 Nov night: three complete copies of 30 Oct, then every hourly copy of 2-4 Nov failed."""
    complete = ["20261030-1300", "20261030-1400", "20261030-1500"]
    failed = [f"202611{d:02d}-{h:02d}00" for d in (2, 3, 4) for h in range(9, 16)]
    for s in complete:
        _copy(dest, s, complete=True)
    for s in failed:
        _copy(dest, s, complete=False)
    return complete + failed


def _names(dest: Path) -> list[str]:
    return sorted(p.name for p in dest.iterdir())


def test_a_failed_run_prunes_the_failed_copies_that_piled_up(tmp_path):
    tool = _tool()
    dest = tmp_path / "safety"
    _live_state(dest)
    code, report = tool.safety(tmp_path / "no-volumes", dest, keep=KEEP, since=0, now=NOW)   # the copy itself fails
    assert code == 1 and report["ok"] is False and report["problems"]
    this_run = "20261105-0900"
    assert (dest / this_run / "report.json").is_file() and not (dest / this_run / "COMPLETE").exists()
    # the newest N complete copies stay, plus this run's failed copy (the freshest data, its report says why)
    assert _names(dest) == ["20261030-1300", "20261030-1400", "20261030-1500", this_run]
    assert len(report["removed"]) == 21 and report["removed"][0] == "20261102-0900"   # logged, oldest first


def test_prune_keeps_the_newest_n_complete_copies_by_stamp(tmp_path):
    tool = _tool()
    dest = tmp_path / "safety"
    for s in ("20261104-1500", "20261030-1300", "20261104-0900", "20261103-1200", "20261102-1000"):   # written out of order
        _copy(dest, s, complete=True)
    _copy(dest, "20261103-1100", complete=False)          # a failed copy older than the newest complete one
    (dest / "notes").mkdir()                              # not a stamp: never touched
    removed = tool.prune(dest, 2, now=NOW)
    assert _names(dest) == ["20261104-0900", "20261104-1500", "notes"]
    assert removed == ["20261030-1300", "20261102-1000", "20261103-1100", "20261103-1200"]
    assert tool.prune(dest, 2, now=NOW) == []             # the second run has nothing left to remove


def test_only_the_newest_failed_copy_newer_than_the_complete_ones_is_kept(tmp_path):
    tool = _tool()
    dest = tmp_path / "safety"
    _copy(dest, "20261104-1400", complete=True)
    for s in ("20261104-1500", "20261105-0800", "20261105-0830"):
        _copy(dest, s, complete=False)
    assert tool.prune(dest, KEEP, now=NOW) == ["20261104-1500", "20261105-0800"]
    assert _names(dest) == ["20261104-1400", "20261105-0830"]


def test_prune_never_removes_the_copy_in_progress(tmp_path):
    tool = _tool()
    dest = tmp_path / "safety"
    for s in ("20261104-1300", "20261104-1400", "20261104-1500"):
        _copy(dest, s, complete=True)
    _copy(dest, "20261105-0600", complete=False, report=False)   # crashed 3 h ago: no report.json, long over
    _copy(dest, "20261105-0845", complete=False, report=False)   # another run, started 15 min ago, still writing
    _copy(dest, "20261105-0900", complete=False, report=False)   # this run's own folder
    removed = tool.prune(dest, KEEP, current="20261105-0900", now=NOW)
    assert removed == ["20261105-0600"]
    assert "20261105-0845" in _names(dest) and "20261105-0900" in _names(dest)


def test_a_run_refused_for_an_existing_stamp_still_prunes_and_keeps_that_stamp(tmp_path):
    tool = _tool()
    dest = tmp_path / "safety"
    _live_state(dest)
    _copy(dest, "20261105-0900", complete=False, report=False)   # the same minute's copy, still being written
    code, report = tool.safety(tmp_path / "no-volumes", dest, keep=KEEP, since=0, now=NOW)
    assert code == 3 and "exists" in report["refused"]
    # the in-progress copy and the newest finished failed copy stay; the other 20 failed ones go
    assert _names(dest) == ["20261030-1300", "20261030-1400", "20261030-1500", "20261104-1500", "20261105-0900"]
    assert len(report["removed"]) == 20


def test_a_successful_run_keeps_exactly_the_newest_n(tmp_path):
    tool = _tool()
    dest, root = tmp_path / "safety", tmp_path / "v"
    _live_state(dest)
    (root / "tracker-state").mkdir(parents=True)
    conn = sqlite3.connect(root / "tracker-state" / "tracker.sqlite3")
    conn.execute("CREATE TABLE t (x)")
    conn.commit()
    conn.close()
    code, report = tool.safety(root, dest, keep=KEEP, since=0, now=NOW)
    assert code == 0 and report["ok"], report
    assert _names(dest) == ["20261030-1400", "20261030-1500", "20261105-0900"]


def test_the_host_script_logs_what_a_failed_run_removed():
    code = (DOCKER / "Volume-Copy.ps1").read_text(encoding="utf-8")
    failed = code[code.index("if ($code -ne 0 -or -not $result"):code.index("$dbs = 0")]
    assert "removed = @($result.removed)" in failed
    assert 'failed (exit $code): $why" $failExtra' in failed
