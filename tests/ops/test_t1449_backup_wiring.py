"""T-1449 (owner 1 Nov 2026): backups stay unencrypted, verified plain copies; the unused encryption path is deleted.
The host wiring: the secret lists of the two copy tools stay equal, no backup key is looked up, mounted or passed, and
the after-close copy and the nightly snapshot still verify (verify step, restore drill)."""
import ast
import fnmatch
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCKER = ROOT / "deploy" / "docker"


def _patterns(path: Path) -> tuple:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SECRET_PATTERNS" for t in node.targets):
            return ast.literal_eval(node.value)
    raise AssertionError(f"no SECRET_PATTERNS in {path}")


def test_the_two_secret_lists_are_equal_and_skip_the_service_token():
    snap = _patterns(ROOT / "core" / "data_backup" / "snapshot.py")
    copy = _patterns(DOCKER / "volume_copy.py")
    assert snap == copy
    for name in ("service-token", "telemetry-token", ".env.local", "session.env", "client-token", "session_token"):
        assert any(fnmatch.fnmatch(name, p) for p in snap), name


def test_no_backup_key_is_looked_up_mounted_or_passed():
    """Fails on the old wiring: data-volumes.json backup_key, Get-MmBackupKey, the key mount and --key-file."""
    assert "backup_key" not in json.loads((DOCKER / "data-volumes.json").read_text(encoding="utf-8"))
    for name in ("Run-Docker.ps1", "Volume-Copy.ps1", "DataVolumes.ps1"):
        text = (DOCKER / name).read_text(encoding="utf-8-sig")
        for word in ("BackupKey", "backup-key", "--key-file", "KeyArgs", "NOT encrypted", "encryption_deferred"):
            assert word not in text, (name, word)
    assert not (DOCKER / "tests" / "Test-BackupKey.ps1").exists()


def test_the_copies_still_verify_and_the_nightly_snapshot_still_drills():
    copy = (DOCKER / "Volume-Copy.ps1").read_text(encoding="utf-8-sig")
    assert "'snapshot', '--source', '/src', '--volume', $Key, '--dest', $Dest)" in copy
    assert 'Invoke-MmVolumeVerify -RunArgs $args1 -Backup "/backup/$day.partial/$($v.Key)"' in copy   # T-3028: one root mount
    assert "did not verify" in copy
    run = (ROOT / "deploy" / "docker" / "Run-Docker.ps1").read_text(encoding="utf-8-sig")
    assert '@run snapshot --source /data --dest "/snapshots/$stamp"' in run
    assert '@run drill --backup "/snapshots/$stamp" --scratch "/snapshots/restore-drill-$stamp"' in run
    assert "restore drill FAILED" in run and "DRILL_OK" in run


def test_the_ai_off_marker_never_counts_as_unmigrated_data():
    # 10 Dec 2026: `mm ai off` wrote its marker into local-data/docker/aiad-state and every deploy and start then refused
    # (T-946: "the D: folders aiad-state hold data and no verified migration is recorded")
    import json
    import re
    from pathlib import Path
    docker = Path(__file__).resolve().parents[2] / "deploy" / "docker"
    marker = re.search(r"AiManualOffName = '([^']+)'", (docker / "AiMode.ps1").read_text(encoding="utf-8")).group(1)
    volumes = json.loads((docker / "data-volumes.json").read_text(encoding="utf-8"))["volumes"]
    assert marker in next(v for v in volumes if v["key"] == "aiad-state")["exclude"]
