"""T-769: on-demand backup of local-data to an external disk. The functional cases run the real PowerShell script on
Windows against temporary folders (a project name with no containers, so no running stack is touched); the static
cases run everywhere, including the Linux release gate."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "Backup-MarketMindData.ps1"
LAUNCHER = ROOT / "Backup-MarketMind-Data.cmd"
POWERSHELL = shutil.which("powershell.exe") or shutil.which("powershell")
# Native Windows only: under WSL, interop finds powershell.exe but it cannot open Linux paths.
windows_only = pytest.mark.skipif(os.name != "nt" or POWERSHELL is None, reason="needs Windows PowerShell on Windows")
NO_STACK = "marketmind-test-no-such-project"


def backup(*args):
    return subprocess.run([POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), *args],
                          capture_output=True, text=True, timeout=300)


@pytest.fixture
def data(tmp_path):
    source = tmp_path / "local-data"
    (source / "docker" / "tracker-state").mkdir(parents=True)
    (source / "docker" / "server-state").mkdir(parents=True)
    (source / "docker" / "insight-session").mkdir(parents=True)
    (source / "docker" / "client-cache").mkdir(parents=True)
    (source / "docker" / "tracker-state" / "tracker.sqlite3").write_bytes(b"SQLite format 3\x00" + b"x" * 4096)
    (source / "docker" / "server-state" / ".env.local").write_text("ZERODHA_API_SECRET=dummy-not-real\n")
    (source / "docker" / "insight-session" / "session.env").write_text("ZERODHA_ACCESS_TOKEN=dummy\n")
    (source / "docker" / "client-cache" / "build.bin").write_bytes(b"cache")
    (source / "docker" / "kite-redirect-url").write_text("https://vm.example.ts.net/kite-callback")
    dest = tmp_path / "external"
    dest.mkdir()
    return source, dest


def only_backup(dest: Path) -> Path:
    runs = list((dest / "MarketMind-Backups").iterdir())
    assert len(runs) == 1
    return runs[0]


@windows_only
def test_backup_copies_verifies_and_leaves_secrets_and_cache_behind(data):
    source, dest = data
    result = backup("-Destination", str(dest), "-Source", str(source), "-AllowSameDrive", "-ProjectName", NO_STACK,
                    "-Yes")
    assert result.returncode == 0, result.stdout + result.stderr
    run = only_backup(dest)
    assert (run / "COMPLETE").exists() and not (run / "FAILED").exists()
    copied = run / "local-data" / "docker"
    assert (copied / "tracker-state" / "tracker.sqlite3").read_bytes() == (source / "docker" / "tracker-state" / "tracker.sqlite3").read_bytes()
    assert (copied / "kite-redirect-url").exists()
    assert not (copied / "server-state" / ".env.local").exists()
    assert not (copied / "insight-session" / "session.env").exists()
    assert not (copied / "client-cache").exists()
    manifest = json.loads((run / "MANIFEST.json").read_text(encoding="utf-8-sig"))
    assert manifest["includes_secrets"] is False
    assert sorted(entry["path"] for entry in manifest["files"]) == [
        "docker\\kite-redirect-url", "docker\\tracker-state\\tracker.sqlite3"]
    assert "dummy" not in (run / "MANIFEST.json").read_text(encoding="utf-8-sig")


@windows_only
def test_include_secrets_is_explicit(data):
    source, dest = data
    result = backup("-Destination", str(dest), "-Source", str(source), "-AllowSameDrive", "-ProjectName", NO_STACK,
                    "-IncludeSecrets", "-Yes")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (only_backup(dest) / "local-data" / "docker" / "server-state" / ".env.local").exists()


@windows_only
def test_verify_detects_a_changed_copy(data):
    source, dest = data
    assert backup("-Destination", str(dest), "-Source", str(source), "-AllowSameDrive", "-ProjectName", NO_STACK,
                  "-Yes").returncode == 0
    run = only_backup(dest)
    assert backup("-Verify", str(run)).returncode == 0
    (run / "local-data" / "docker" / "tracker-state" / "tracker.sqlite3").write_bytes(b"corrupted")
    result = backup("-Verify", str(run))
    assert result.returncode != 0 and "changed" in result.stdout


@windows_only
def test_each_run_is_a_new_folder_and_nothing_is_deleted(data):
    source, dest = data
    for _ in range(2):
        assert backup("-Destination", str(dest), "-Source", str(source), "-AllowSameDrive", "-ProjectName", NO_STACK,
                      "-Yes").returncode == 0
        subprocess.run([POWERSHELL, "-NoProfile", "-Command", "Start-Sleep -Seconds 1"], check=True)
    assert len(list((dest / "MarketMind-Backups").iterdir())) == 2


@windows_only
def test_refuses_the_source_drive_and_a_folder_inside_the_data(data):
    source, dest = data
    same_drive = backup("-Destination", str(dest), "-Source", str(source), "-ProjectName", NO_STACK, "-Yes")
    assert same_drive.returncode != 0 and "same drive" in same_drive.stdout
    inside = backup("-Destination", str(source / "docker"), "-Source", str(source), "-AllowSameDrive",
                    "-ProjectName", NO_STACK, "-Yes")
    assert inside.returncode != 0 and "inside the data folder" in inside.stdout
    assert not (dest / "MarketMind-Backups").exists()


@windows_only
def test_refuses_a_missing_destination(data, tmp_path):
    source, _ = data
    result = backup("-Destination", str(tmp_path / "not-attached"), "-Source", str(source), "-AllowSameDrive",
                    "-ProjectName", NO_STACK, "-Yes")
    assert result.returncode != 0 and "not reachable" in result.stdout


def test_script_never_mirrors_deletes_or_stops_the_stack_in_market_hours():
    text = SCRIPT.read_text(encoding="utf-8")
    for forbidden in ("/MIR", "/PURGE", "Remove-Item", "docker rm", "docker compose down", "--volumes"):
        assert forbidden not in text, forbidden
    # T-1521: the one holiday-aware change-freeze hold (deploy/ops.conf window), not a weekday-only copy of it
    assert "$freeze = Get-ChangeFreezeHold" in text and "if ($freeze.Held) { Fail" in text
    assert "'08:15'" not in text and "Test-MarketHours" not in text
    assert text.index("Set-Content -LiteralPath (Join-Path $backupDir 'COMPLETE')") > text.index("Test-Backup $backupDir")
    assert "docker start @stopped" in text.split("} finally {", 1)[1]


def test_launcher_runs_the_backup_script():
    text = LAUNCHER.read_text(encoding="utf-8")
    assert "scripts\\Backup-MarketMindData.ps1" in text and "-Destination" in text
