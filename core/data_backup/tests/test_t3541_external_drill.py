"""T-3541 (review 14 Nov 2026): the restore drill ran only on the D: snapshot; the copy on the external drive was checked
by SHA-256 alone (Copy-BackupToDrive.ps1 Test-Copy). ``external_drill`` restores the newest completed copy ON the drive
into a new scratch folder, verifies every file and database, checks the expected files, writes its own receipt, runs
off-market only (shared.session) and never changes the copy. Temp folders as the drive, fixed clocks."""
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import shared.session
from data_backup import snapshot as sn
from data_backup.tests.test_snapshot import root  # noqa: F401 - the simulated data root fixture

NOW = datetime(2026, 11, 14, 23, 0, tzinfo=timezone.utc)      # Sun 15 Nov 04:30 IST
OFF = lambda now: None                                        # noqa: E731 - the market is closed


def drive_with_copy(src, tmp_path, name="PC-snapshot-20261114-043000", compress=True):
    """A drive folder holding one completed copy, as Copy-BackupToDrive.ps1 leaves it (COPIED_FROM written last)."""
    drive = tmp_path / "E" / "MarketMind-Backups"
    sn.snapshot(src, drive / name, compress=compress)
    (drive / name / "COPIED_FROM").write_text("D:\\local-data\\snapshots\\20261114-043000", encoding="utf-8")
    return drive, drive / name


def tree_hash(folder):
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            h.update(p.relative_to(folder).as_posix().encode() + p.read_bytes())
    return h.hexdigest()


def test_the_newest_copy_on_the_drive_is_restored_verified_and_receipted(root, tmp_path):  # noqa: F811
    drive, copy = drive_with_copy(root, tmp_path)
    before = tree_hash(copy)
    r = sn.external_drill(drive, NOW, held=OFF)               # old code: no drill of the external copy at all
    assert r["ok"] is True and r["problems"] == [] and r["copy"] == copy.name
    assert r["files"] == 2 and r["databases"] == 1 and r["rows"] == 5 and r["manifests"] == 1
    assert tree_hash(copy) == before                          # the copy is only read
    assert r["scratch"] and not Path(r["scratch"]).exists()   # passed: its scratch folder is removed
    receipt = json.loads((drive / sn.DRILL_RECEIPT).read_text(encoding="utf-8"))
    assert receipt == r and receipt["schema"] == sn.DRILL_SCHEMA
    assert len((drive / sn.DRILL_HISTORY).read_text(encoding="utf-8").splitlines()) == 1


def test_a_damaged_file_on_the_drive_fails_the_drill_and_keeps_the_scratch(root, tmp_path):  # noqa: F811
    drive, copy = drive_with_copy(root, tmp_path, compress=False)
    notes = copy / "data" / "orchestrator-state" / "notes.json"
    notes.write_text('{"a": 2}', encoding="utf-8")            # same size, other bytes: bit rot on the drive
    r = sn.external_drill(drive, NOW, held=OFF)
    assert r["ok"] is False and any("notes.json" in p and "SHA-256" in p for p in r["problems"])
    assert r["scratch_kept"] is True and Path(r["scratch"]).is_dir() and Path(r["scratch"]).parent == drive
    again = sn.external_drill(drive, NOW + timedelta(days=1), held=OFF)   # a failed drill is due the next night
    assert again["ok"] is False
    kept = [d for d in drive.glob("restore-drill-*") if d.is_dir()]
    assert len(kept) == 1                                     # only the newest failed scratch stays


def volume_backup_copy(src, drive, name="PC-volume-backup-2026-11-16"):
    """An after-close copy as Copy-BackupToDrive.ps1 leaves it: one finished snapshot per volume, COPIED_FROM last."""
    for volume in ("ideas-state", "jobs-state"):
        sn.snapshot(src, drive / name / volume, compress=True)
    (drive / name / "COPIED_FROM").write_text("D:\\local-data\\volume-backup\\2026-11-16", encoding="utf-8")
    return drive / name


def test_every_backup_kind_on_the_drive_is_drilled_and_named_in_the_receipt(root, tmp_path):  # noqa: F811
    # 16 Nov 2026 (committee: a restore from the drive was never proven): old code drilled only the newest copy of any
    # kind, so the volume backup a real recovery uses went unproven whenever a snapshot was copied after it
    drive, snap = drive_with_copy(root, tmp_path)
    vols = volume_backup_copy(root, drive)
    r = sn.external_drill(drive, NOW, held=OFF)
    assert r["ok"] is True, r["problems"]
    assert [(c["kind"], c["copy"], c["ok"]) for c in r["copies"]] == [("snapshot", snap.name, True), ("volume-backup", vols.name, True)]
    assert r["files"] == 6 and r["databases"] == 3 and r["manifests"] == 3
    assert not Path(r["scratch"]).exists()


def test_a_damaged_volume_backup_fails_the_drill_although_the_snapshot_passed(root, tmp_path):  # noqa: F811
    drive, _snap = drive_with_copy(root, tmp_path)
    vols = volume_backup_copy(root, drive)
    stored = next(p for p in (vols / "jobs-state" / "data").rglob("*") if p.is_file())
    stored.write_bytes(stored.read_bytes() + b"x")
    r = sn.external_drill(drive, NOW, held=OFF)
    assert r["ok"] is False and [c["ok"] for c in r["copies"]] == [True, False]
    assert all(p.startswith(vols.name) for p in r["problems"]) and r["scratch_kept"] is True


def test_drill_mark_ok_writes_the_marker_only_after_a_pass(root, tmp_path, capsys):  # noqa: F811
    # 16 Nov 2026: the snapshot was written but its drill never ran; Nightly-Snapshot.ps1 runs it again with --mark-ok
    snap = tmp_path / "snapshots" / "20261116-043003"
    sn.snapshot(root, snap, compress=True)
    scratch = tmp_path / "restore" / "restore-drill-20261116-043003"
    assert sn.main(["drill", "--backup", str(snap), "--scratch", str(scratch), "--mark-ok"]) == 0
    assert json.loads((snap / "DRILL_OK").read_text(encoding="utf-8"))["ok"] is True and not scratch.exists()
    (snap / "DRILL_OK").unlink()
    stored = next(p for p in (snap / "data").rglob("*") if p.is_file())
    stored.write_bytes(stored.read_bytes() + b"x")
    assert sn.main(["drill", "--backup", str(snap), "--scratch", str(scratch), "--mark-ok"]) == 1
    assert not (snap / "DRILL_OK").exists() and scratch.exists()   # a failed drill keeps its restored copy, no marker
    capsys.readouterr()


def test_the_expected_files_an_unfinished_copy_fails(root, tmp_path):  # noqa: F811
    drive, copy = drive_with_copy(root, tmp_path)
    (copy / "COMPLETE").unlink()
    r = sn.external_drill(drive, NOW, held=OFF)
    assert r["ok"] is False and r["problems"] == [f"{copy.name}: no COMPLETE marker"]
    assert not list(drive.glob("restore-drill-*"))            # nothing restored from an unfinished copy


def test_only_completed_copies_count_and_the_newest_is_taken(root, tmp_path):  # noqa: F811
    drive, first = drive_with_copy(root, tmp_path, name="PC-snapshot-20261113-043000")
    sn.snapshot(root, drive / "PC-snapshot-20261114-043000.partial")          # a copy still being made: never
    (drive / "PC-snapshot-20261114-043000.partial" / "COPIED_FROM").write_text("x", encoding="utf-8")
    sn.snapshot(root, drive / "PC-snapshot-20261112-043000")                  # no COPIED_FROM: unfinished copy
    assert [c.name for c in sn.external_copies(drive)] == [first.name]
    assert sn.external_drill(drive, NOW, held=OFF)["copy"] == first.name
    assert sn.external_drill(tmp_path / "nothing", NOW, held=OFF)["skipped"].endswith("is not connected")


def test_it_runs_off_market_only_and_at_most_every_n_days_after_a_pass(root, tmp_path):  # noqa: F811
    drive, _copy = drive_with_copy(root, tmp_path)
    r = sn.external_drill(drive, NOW, held=lambda now: "market hours")
    assert r == {"ok": None, "skipped": "not run: market hours"} and not (drive / sn.DRILL_RECEIPT).exists()
    assert sn.external_drill(drive, NOW, held=OFF)["ok"] is True
    later = sn.external_drill(drive, NOW + timedelta(days=3), held=OFF, every_days=7)
    assert later["ok"] is None and "next one is due" in later["skipped"]
    assert sn.external_drill(drive, NOW + timedelta(days=8), held=OFF, every_days=7)["ok"] is True
    assert sn.external_drill(drive, NOW + timedelta(days=9), held=OFF, force=True)["ok"] is True


def test_the_market_opening_mid_drill_stops_it(root, tmp_path):  # noqa: F811
    drive, _copy = drive_with_copy(root, tmp_path)
    calls = []

    def opens(now):
        calls.append(now)
        return None if len(calls) == 1 else "market hours"
    r = sn.external_drill(drive, NOW, held=opens)
    # T-3789 (19 Nov 2026): a stop for the market is a pause, never a failed restore (17 Nov: "restore drill FAILED ...
    # stopped before aiad-state: market hours" after the snapshot and 3 of 9 volumes had verified)
    assert r["ok"] is None and "in progress: 0 of 1 parts" in r["skipped"] and "stopped before" in r["skipped"]


# ── T-3789 (19 Nov 2026): the drill is done in parts over the nights it needs ─────────────────────────────────────────
def market_after(parts: int):
    """The market opens after ``parts`` parts were started (held is asked once before the run and once per part)."""
    asked = []

    def held(now):
        asked.append(now)
        return None if len(asked) <= parts + 1 else "market hours"
    return held


def counted_drill(monkeypatch):
    calls, real = [], sn.drill

    def drill(backup, scratch, **kw):
        calls.append(Path(backup).name)
        return real(backup, scratch, **kw)
    monkeypatch.setattr(sn, "drill", drill)
    return calls


def test_a_drill_the_market_stopped_continues_the_next_night_with_the_remaining_parts(root, tmp_path, monkeypatch):  # noqa: F811
    drive, snap = drive_with_copy(root, tmp_path)
    vols = volume_backup_copy(root, drive)
    calls = counted_drill(monkeypatch)
    first = sn.external_drill(drive, NOW, held=market_after(2))          # the snapshot and one volume fit the night
    assert first["ok"] is None and "in progress: 2 of 3 parts restored and verified" in first["skipped"]
    assert first["continues"]["copies"] == [snap.name, vols.name] and len(calls) == 2
    assert json.loads((drive / sn.DRILL_RECEIPT).read_text(encoding="utf-8")) == first
    assert not list(drive.glob("restore-drill-2*")), "everything restored so far verified: nothing kept"
    assert sn.drill_check(drive, NOW + timedelta(days=1)) == {"due": True}
    second = sn.external_drill(drive, NOW + timedelta(days=1), held=OFF)
    assert second["ok"] is True and len(calls) == 3, "only the remaining volume was restored"
    assert [(c["kind"], c["ok"]) for c in second["copies"]] == [("snapshot", True), ("volume-backup", True)]
    assert second["files"] == 6 and second["databases"] == 3    # the whole of both copies is accounted for
    assert sn.external_drill(drive, NOW + timedelta(days=2), held=OFF)["skipped"].startswith("the last drill passed")


def test_the_time_before_the_hold_is_a_budget_and_a_run_cut_mid_part_keeps_the_earlier_parts(root, tmp_path, monkeypatch):  # noqa: F811
    drive, snap = drive_with_copy(root, tmp_path)
    volume_backup_copy(root, drive)
    real, seen, clock = sn.drill, [], [0.0]

    def slow(backup, scratch, **kw):                             # every part takes 1000 s
        clock[0] += 1000
        return real(backup, scratch, **kw)
    monkeypatch.setattr(sn, "drill", slow)
    paused = sn.external_drill(drive, NOW, held=OFF, clock=lambda: clock[0], budget_seconds=1500)
    assert paused["ok"] is None and "the time this run had before the market-hours hold was used" in paused["skipped"]
    assert len(paused["continues"]["done"]) == 2, "no further part starts after the budget; the verified ones are kept"
    # the caller's limit ends the process while the second part restores: the first part is already on the drive
    (drive / sn.DRILL_RECEIPT).unlink()

    def cut(backup, scratch, **kw):
        seen.append(backup)
        if len(seen) == 2:
            raise KeyboardInterrupt
        return real(backup, scratch, **kw)
    monkeypatch.setattr(sn, "drill", cut)
    with pytest.raises(KeyboardInterrupt):
        sn.external_drill(drive, NOW, held=OFF)
    kept = json.loads((drive / sn.DRILL_RECEIPT).read_text(encoding="utf-8"))
    assert kept["ok"] is None and [d["copy"] for d in kept["continues"]["done"]] == [snap.name]
    monkeypatch.setattr(sn, "drill", real)
    assert sn.external_drill(drive, NOW + timedelta(days=1), held=OFF)["ok"] is True


def test_a_fault_found_after_a_pause_still_fails_and_rotated_copies_start_again(root, tmp_path, monkeypatch):  # noqa: F811
    drive, snap = drive_with_copy(root, tmp_path)
    vols = volume_backup_copy(root, drive)
    assert sn.external_drill(drive, NOW, held=market_after(1))["ok"] is None
    stored = next(p for p in (vols / "jobs-state" / "data").rglob("*") if p.is_file())
    stored.write_bytes(stored.read_bytes() + b"x")
    failed = sn.external_drill(drive, NOW + timedelta(days=1), held=OFF)
    assert failed["ok"] is False and all(p.startswith(vols.name) for p in failed["problems"])
    # a paused drill whose copy has left the drive (the newest 2 are kept) starts again with the newest copies
    stored.write_bytes(stored.read_bytes()[:-1])
    (drive / sn.DRILL_RECEIPT).unlink()
    assert sn.external_drill(drive, NOW, held=market_after(1))["ok"] is None
    (snap / "COPIED_FROM").unlink()
    newer = drive / "PC-snapshot-20261115-043000"
    sn.snapshot(root, newer, compress=True)
    (newer / "COPIED_FROM").write_text("D:\\local-data\\snapshots\\20261115-043000", encoding="utf-8")
    calls = counted_drill(monkeypatch)
    again = sn.external_drill(drive, NOW + timedelta(days=1), held=OFF)
    assert again["ok"] is True and again["copy"].startswith(newer.name) and len(calls) == 3


def test_a_scratch_inside_the_copy_is_refused(root, tmp_path):  # noqa: F811
    drive, copy = drive_with_copy(root, tmp_path)
    r = sn.external_drill(drive, NOW, held=OFF, scratch_root=copy / "data")
    assert r["ok"] is False and "inside the copy" in r["problems"][-1]
    assert not list((copy / "data").glob("restore-drill-*"))


def test_the_default_hold_is_the_one_session_rule():
    friday_session = datetime(2026, 10, 30, 10, 30, tzinfo=shared.session.IST)
    sunday = datetime(2026, 11, 1, 4, 30, tzinfo=shared.session.IST)
    assert shared.session.load().day_state(friday_session.date()) == shared.session.OPEN
    assert sn._market_hold(friday_session) is not None
    assert sn._market_hold(sunday) is None


def test_the_cli_prints_the_receipt_and_fails_on_a_failed_drill(root, tmp_path, capsys, monkeypatch):  # noqa: F811
    drive, copy = drive_with_copy(root, tmp_path)
    monkeypatch.setattr(sn, "_market_hold", lambda now: None)
    assert sn.main(["external-drill", "--target", str(drive)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    (copy / "COMPLETE").unlink()
    assert sn.main(["external-drill", "--target", str(drive), "--force"]) == 1
    with pytest.raises(SystemExit):
        sn.main(["external-drill"])                           # --target is required


def test_t3809_the_check_says_due_or_why_not_and_restores_nothing(tmp_path, capsys):
    """T-3809 review (17 Nov): the nightly script asks "is it due" before "does it fit before the hold"; old code: no
    such question, so a drill that was not due read "not started" every weekday night and raised a false alert."""
    drive = tmp_path / "drive"
    drive.mkdir()
    assert sn.drill_check(drive, NOW) == {"due": True}
    (drive / sn.DRILL_RECEIPT).write_text(json.dumps({"ok": True, "at": (NOW - timedelta(days=2)).isoformat(), "copy": "c"}),
                                          encoding="utf-8")
    assert "the next one is due after 7 days" in sn.drill_check(drive, NOW)["skipped"]
    assert sn.drill_check(drive, NOW + timedelta(days=4))["ok"] is None
    assert sn.drill_check(drive, NOW + timedelta(days=8)) == {"due": True}
    assert sn.drill_check(tmp_path / "unplugged", NOW)["skipped"].endswith("is not connected")
    assert sn.main(["external-drill", "--target", str(tmp_path / "unplugged"), "--check"]) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["skipped"].endswith("is not connected")
    assert sorted(p.name for p in drive.iterdir()) == [sn.DRILL_RECEIPT]   # nothing restored
