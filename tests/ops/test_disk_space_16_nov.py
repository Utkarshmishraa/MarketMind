"""Owner 16 Nov 2026 ("D: must hold at least 150 GB free"; that day a backup restore into WSL filled D: to 0.2 GB):
every restore of a backup refuses, in plain words and before a byte is written, when it would leave a drive under
deploy/ops.conf DISK_FREE_FLOOR_GB; large restores default to the external drive; System > Storage reads Watch under
DISK_WATCH_GB and Act now under DISK_WARN_GB. Mocked disks only: nothing large is written."""
from __future__ import annotations

import json
import sqlite3
import sys
from collections import namedtuple
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "core"))

from shared import disk_room  # noqa: E402

GIB = 2**30
Usage = namedtuple("Usage", "total used free")


def ops_conf() -> dict:
    out = {}
    for line in (ROOT / "deploy" / "ops.conf").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, value = line.split("=", 1)
            out[key.strip()] = value.strip().strip('"')
    return out


def test_ops_conf_holds_the_disk_numbers_and_the_tool_default_matches():
    conf = ops_conf()
    assert float(conf["DISK_FREE_FLOOR_GB"]) == disk_room.FREE_FLOOR_GB == 60
    assert float(conf["DISK_WATCH_GB"]) == 150
    assert float(conf["DISK_WARN_GB"]) == 60
    assert int(conf["BUILD_CACHE_KEEP_GB"]) == 4
    assert int(conf["BACKUP_KEEP_NO_EXTERNAL"]) == 2
    assert int(conf["BACKUP_PARTIAL_MAX_DAYS"]) == 1


def test_floor_comes_from_the_environment_or_the_default(monkeypatch):
    monkeypatch.delenv(disk_room.FLOOR_ENV, raising=False)
    assert disk_room.free_floor_gb() == 60
    monkeypatch.setenv(disk_room.FLOOR_ENV, "80")
    assert disk_room.free_floor_gb() == 80
    monkeypatch.setenv(disk_room.FLOOR_ENV, "not a number")
    assert disk_room.free_floor_gb() == 60


def test_a_restore_that_would_leave_the_drive_under_the_floor_is_refused_in_plain_words(tmp_path):
    drives = [("D:", tmp_path)]
    usage = lambda _p: Usage(1000 * GIB, 900 * GIB, 100 * GIB)   # noqa: E731
    why = disk_room.restore_room(tmp_path / "r", 50 * GIB, 60, usage=usage, drives=drives,
                                 external=Path("/mnt/e/MarketMind-restore"))
    assert why and why.startswith("not restored:")
    assert "50.0 GB" in why and "100.0 GB free" in why and "60 GB must stay free" in why
    assert "external drive" in why
    assert disk_room.restore_room(tmp_path / "r", 30 * GIB, 60, usage=usage, drives=drives) is None   # 70 GB left
    assert disk_room.restore_room(tmp_path / "r", GIB // 2, 60, usage=usage, drives=drives) is None   # under 1 GB
    assert disk_room.restore_room(tmp_path / "r", 50 * GIB, 0, usage=usage, drives=drives) is None   # floor off


def test_a_restore_inside_wsl_also_counts_against_the_windows_drive_holding_the_linux_disk(tmp_path, monkeypatch):
    vm = tmp_path / "d"
    vm.mkdir()
    monkeypatch.setattr(disk_room.os, "name", "posix")
    drives = disk_room.restore_drives(Path("/var/tmp/restore"), vm_disk_drive=vm)
    assert [folder for _, folder in drives][-1] == vm
    assert len(disk_room.restore_drives(Path("/mnt/e/restore"), vm_disk_drive=vm)) == 1


def test_a_drive_that_is_not_attached_is_not_there_and_never_crashes_the_restore_plan(tmp_path, monkeypatch):
    """19 Nov 2026 (the precheck of an ops branch): with the external disk unplugged WSL answers ENODEV 'No such device'
    to a stat of /mnt/e/..., Path.exists() raised it, and planning a restore to that drive crashed instead of climbing to a
    folder that exists. Old code: OSError out of restore_drives."""
    real = Path.exists

    def detached(self):
        if str(self).startswith("/mnt/e"):
            raise OSError(19, "No such device", str(self))
        return real(self)
    monkeypatch.setattr(Path, "exists", detached)
    assert disk_room._there(Path("/mnt/e/restore")) is False
    assert disk_room._existing(Path("/mnt/e/restore")) != Path("/mnt/e/restore")
    monkeypatch.setattr(disk_room.os, "name", "posix")
    assert len(disk_room.restore_drives(Path("/mnt/e/restore"), vm_disk_drive=tmp_path)) == 1


def test_large_restores_default_to_the_external_drive_when_it_is_attached(tmp_path):
    listing = tmp_path / "data-volumes.json"
    listing.write_text(json.dumps({"after_close": {"external_copy": "E:\\MarketMind-Backups"}}), encoding="utf-8")
    root = disk_room.external_restore_root(listing, exists=lambda _p: True)
    assert root is not None and root.name == disk_room.EXTERNAL_RESTORE_FOLDER and "e" in str(root).lower()
    assert disk_room.external_restore_root(listing, exists=lambda _p: False) is None


def test_the_snapshot_drill_is_refused_before_writing(tmp_path, monkeypatch):
    from data_backup import snapshot as sn
    backup = tmp_path / "20261116-043000"
    backup.mkdir()
    (backup / "COMPLETE").write_text("x")
    (backup / "manifest.json").write_text(json.dumps({"files": [{"path": "a.sqlite3", "raw_bytes": 200 * GIB}]}))
    monkeypatch.setattr(sn, "restore_room", lambda *a, **k: "not restored: no room")
    scratch = tmp_path / "scratch"
    result = sn.drill(backup, scratch)
    assert result == {"ok": False, "refused": True, "problems": ["not restored: no room"]}
    assert not scratch.exists()


def test_the_sandbox_replay_copy_of_a_backed_up_database_is_refused_before_writing(tmp_path, monkeypatch):
    from backtest.sandbox import run_day
    src = tmp_path / "orchestrator.sqlite3"
    with sqlite3.connect(src) as conn:
        conn.execute("CREATE TABLE t (x)")
    seen = {}

    def no_room(scratch, need, *a, **k):
        seen["need"] = need
        return "not restored: no room"
    monkeypatch.setattr(disk_room, "restore_room", no_room)
    dest = tmp_path / "out" / "sandbox.sqlite3"
    dest.parent.mkdir()
    with pytest.raises(SystemExit, match="not restored: no room"):
        run_day.copy_database(src, dest)
    assert seen["need"] == src.stat().st_size and not dest.exists()


def test_storage_page_reads_watch_under_150_and_act_now_under_60():
    from ideas import storage_view as sv
    th = {"headroom_act_days": 3, "headroom_check_days": 14}
    row = lambda gb: sv._disk_row("backup", "Backup drive", {"free_bytes": gb * GIB, "total_bytes": 1000 * GIB},  # noqa: E731
                                  None, "", th, 60, 150)
    assert row(200)["level"] == "ok"
    assert row(120)["level"] == "check" and "150 GB" in row(120)["why"]
    assert row(40)["level"] == "act"


def test_the_watchdog_hands_the_watch_line_to_the_storage_page():
    text = (ROOT / "deploy" / "docker" / "watchdog.py").read_text(encoding="utf-8")
    assert '"disk_watch_gb": float(conf.get("DISK_WATCH_GB", 150))' in text
    run_docker = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8")
    assert "MM_DISK_FREE_FLOOR_GB=$floorGb" in run_docker
