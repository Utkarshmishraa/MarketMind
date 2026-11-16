"""Owner 24 Oct 2026 ("everything old should be removed"; one backup copy): the external-disk backup copies the newest
VERIFIED backup the machine already made (nightly snapshot with a passed restore drill, or the after-close volume copy)
with deploy/docker/Copy-BackupToDrive.ps1. The old scripts/Backup-MarketMindData.ps1 (local-data robocopy with the
stack stopped; it missed the Docker named volumes, T-946) is gone. Behaviour is tested on Windows by
deploy/docker/tests/Test-CopyBackupToDrive.ps1 (the release gate runs every Test-*.ps1); this checks the wiring."""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy" / "docker" / "Copy-BackupToDrive.ps1"


def test_the_old_local_data_backup_is_gone():
    assert not (ROOT / "scripts" / "Backup-MarketMindData.ps1").exists()
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-CopyBackupToDrive.ps1").is_file()


def test_only_verified_sources_and_never_the_live_stack():
    text = SCRIPT.read_text(encoding="utf-8-sig")
    assert "'DRILL_OK'" in text and "'COMPLETE'" in text             # a snapshot needs its passed restore drill
    for forbidden in ("& docker", "docker stop", "/MIR", "/PURGE", "Get-ChangeFreezeHold"):
        assert forbidden not in text, forbidden                      # reads finished copies only: nothing stopped
    # the copy is finished (renamed from .partial) only after every file matched its manifest
    # (16 Nov 2026: the rename is Complete-CopyName, which also settles a name clash; tested in Test-CopyBackupToDrive.ps1)
    assert text.index("Test-Copy $partial") < text.index("Complete-CopyName -Partial $partial")
    # retention touches only this script's own verified copies
    assert "COPIED_FROM" in text.split("# retention:", 1)[1]


def test_launcher_runs_the_copy_script():
    text = (ROOT / "Backup-MarketMind-Data.cmd").read_text(encoding="utf-8")
    assert "deploy\\docker\\Copy-BackupToDrive.ps1" in text and "Backup-MarketMindData" not in text
