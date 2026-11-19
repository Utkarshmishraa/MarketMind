"""T-4083 (4): the backup copies sit under local-data, so on this machine System > Storage showed a "Backup drive" row that
only repeated the data drive's free space (D: twice). One row per drive: when both are the same drive (same total size, both
measured on the host) the data drive's row stays and names the backup copies in its basis; two different drives keep two rows.
Fails on the old view (two rows for one drive)."""
from __future__ import annotations

from datetime import datetime, timezone

from ideas import storage_view as sv
from ideas.tests.test_t1516_storage_view import GB, NOW, body


def disks(raw: dict) -> list[dict]:
    return sv.build_view(raw, NOW)["disks"]


def test_one_drive_is_one_row_with_the_backup_copies_named():
    raw = body(backup_disk={"free_bytes": 199 * GB, "total_bytes": 1000 * GB})   # the same 1000 GB drive as host_drive
    [row] = disks(raw)
    assert row["id"] == "drive" and row["name"] == "Data drive D:"
    assert "the 6 backup copies on this drive grow with the data" in row["basis"]


def test_two_different_drives_keep_two_rows():
    raw = body(backup_disk={"free_bytes": 300 * GB, "total_bytes": 900 * GB})
    assert sorted(d["id"] for d in disks(raw)) == ["backup", "drive"]


def test_an_unmeasured_drive_is_never_merged_on_a_guess():
    assert not sv.same_drive({"total_bytes": None}, {"total_bytes": None})
    assert not sv.same_drive(None, {"total_bytes": 1000 * GB})
    assert not sv.same_drive({"total_bytes": 1000 * GB}, {"total_bytes": True})
    assert sv.same_drive({"total_bytes": 1000 * GB}, {"total_bytes": 1000 * GB})


def test_the_merged_row_still_counts_in_the_headline_when_the_drive_is_full():
    raw = body(backup_disk={"free_bytes": 5 * GB, "total_bytes": 1000 * GB},
               host_drive={"drive": "D:", "free_bytes": 5 * GB, "total_bytes": 1000 * GB, "measured_at": NOW.isoformat(),
                           "folders": {}, "folders_day": None, "folders_growth_bytes_per_day": None, "folders_trend_days": 0})
    view = sv.build_view(raw, NOW)
    assert len(view["disks"]) == 1 and view["level"] == "act" and "Data drive D:" in view["headline"]
