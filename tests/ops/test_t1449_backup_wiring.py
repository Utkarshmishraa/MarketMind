"""T-1449: encrypted backups, the host wiring. The encryption itself is tested in
core/data_backup/tests/test_t1449_encrypted_backups.py; Get-MmBackupKey by deploy/docker/tests/Test-BackupKey.ps1 (the
release gate runs every Test-*.ps1)."""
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


def test_the_two_secret_lists_are_equal_and_skip_the_service_token_and_the_backup_key():
    snap = _patterns(ROOT / "core" / "data_backup" / "snapshot.py")
    copy = _patterns(DOCKER / "volume_copy.py")
    assert snap == copy
    for name in ("service-token", "backup-key", ".env.local", "session.env", "client-token", "session_token"):
        assert any(fnmatch.fnmatch(name, p) for p in snap), name


def test_the_backup_key_lives_in_a_kept_secret_bind_outside_every_backup():
    spec = json.loads((DOCKER / "data-volumes.json").read_text(encoding="utf-8"))
    key = spec["backup_key"]
    folder, name = key["file"].split("/")
    assert folder in {b["host_dir"] for b in spec["kept_binds"]}            # never inside a data volume
    assert folder not in {v["host_dir"] for v in spec["volumes"]}
    assert key["mount"].startswith("/run/") and not key["mount"].startswith(("/data", "/out", "/snapshots", "/src"))
    assert name == "backup-key"


def test_the_after_close_copy_encrypts_and_verifies_with_the_key():
    text = (DOCKER / "Volume-Copy.ps1").read_text(encoding="utf-8-sig")
    after = text[text.index("# T-1449: encrypted at rest"):]
    assert "Get-MmBackupKey -DataRoot $DataRoot" in after
    assert '"${outMount}:/out") + $keyMount + @($image' in after                # the key mount, read-only (helper)
    # the snapshot goes through Invoke-MmVolumeSnapshot (batch 2 review #9), which passes the key arguments on
    assert 'Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key -Dest "/out/$($v.Key)" -KeyArgs $keyArgs' in after
    assert "'snapshot', '--source', '/src', '--volume', $Key, '--dest', $Dest) + @($KeyArgs)" in text
    assert 'Invoke-MmVolumeVerify -RunArgs $args1 -Backup "/out/$($v.Key)" -KeyArgs $keyArgs' in after
    assert "'verify', '--backup', $Backup) + @($KeyArgs)" in text
    assert "$entry.encrypted = [bool]$key" in after and "NOT encrypted" in after  # never silent when unencrypted
    # owner 24 Oct deferred the key: the record says so (encryption_deferred) and the daily incident is not raised
    assert "$entry.encryption_deferred = [bool]$deferred" in after and "-not $key -and -not $deferred" in after
    import json
    spec = json.loads((DOCKER / "data-volumes.json").read_text(encoding="utf-8"))["backup_key"]
    assert spec.get("deferred_by_owner")
    helper = (DOCKER / "DataVolumes.ps1").read_text(encoding="utf-8-sig")
    start = helper.index("function Get-MmBackupKey")
    fn = helper[start:helper.index("\nfunction ", start + 1)]
    assert ":${mount}:ro" in fn and "Get-Content" not in fn and "ReadAll" not in fn   # passes the path, never reads the key
    assert (DOCKER / "tests" / "Test-BackupKey.ps1").is_file()
