"""T-907 (owner 17 Oct 2026: keep ONE backup copy): a separate retention step runs after the nightly snapshot and deletes
older snapshot folders only when the newest one is verified (COMPLETE + DRILL_OK). The snapshot step itself stays
copy-only (t764/t814 in test_docker_compose_contract.py). The behaviour (temp folders, junctions, the lock) is tested on
Windows by deploy/docker/tests/Test-SnapshotRetention.ps1; this checks the wiring and the safety rules on any platform."""
import re
from pathlib import Path

DOCKER = Path(__file__).resolve().parents[2] / "deploy" / "docker"
RETENTION = DOCKER / "Snapshot-Retention.ps1"


def _code(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").split("#>", 1)[1]   # without the help block


def test_retention_step_exists_and_is_chained_after_the_nightly_snapshot():
    assert RETENTION.is_file(), "T-907 needs a separate retention step"
    installer = (DOCKER / "Install-NightlySnapshot.ps1").read_text(encoding="utf-8-sig")
    assert "Snapshot-Retention.ps1" in installer and "-Action $actions" in installer
    assert installer.index("Nightly-Snapshot.ps1") < installer.index("Snapshot-Retention.ps1")   # snapshot first
    assert "[int]$RetentionKeep = 1" in installer and "-Keep $RetentionKeep" in installer
    nightly = _code(DOCKER / "Nightly-Snapshot.ps1")
    assert "Retention" not in nightly and "Remove-Item" not in nightly   # the snapshot step stays copy-only


def test_retention_deletes_only_after_a_verified_newest_snapshot():
    code = _code(RETENTION)
    assert "[int]$Keep = 1" in code and "[switch]$DryRun" in code
    verified = code[code.index("function Test-VerifiedSnapshot"):code.index("function Get-TreeFacts")]
    assert "'COMPLETE'" in verified and "'DRILL_OK'" in verified and "-and" in verified
    main = code[code.index("if ($MyInvocation.InvocationName -eq '.')"):]
    assert main.index("Enter-RunDockerLock") < main.index("GetDirectories()")       # listed under the lock
    assert main.index("-not (Test-VerifiedSnapshot $snaps[0])") < main.index("Remove-Item")
    # owner 16 Nov 2026: the keep plan (newest -Keep with a verified external copy, else BACKUP_KEEP_NO_EXTERNAL) decides,
    # and only folders older than the kept ones go, each behind a verified external copy of it or of a newer one
    assert "Select-Object -First $plan.Keep" in main and "$_.Name -lt $cutoff" in main
    assert "-KeepCopied $Keep -KeepNotCopied $KeepNoExternal" in main and "Test-MmCoveredByExternal" in main
    assert re.search(r"\$StampPattern = '\^\\d\{8\}-\\d\{6\}\$'", code)            # never restore-drill-* or files


def test_retention_refuses_links_and_paths_outside_the_root_and_logs_every_deletion():
    code = _code(RETENTION)
    removes = [line.strip() for line in code.splitlines() if "Remove-Item" in line]
    assert removes == ["Remove-Item -LiteralPath $item.FullName -Recurse -Force"]
    block = code[code.index("foreach ($old in"):code.index("Remove-Item")]
    for guard in ("Test-IsLink $item", "Test-InsideRoot $rootPath $item.FullName", "$facts.Link", "if ($DryRun)"):
        assert guard in block, guard
    assert "Test-IsLink $rootItem" in code and "ReparsePoint" in code
    assert "retention.jsonl" in code and "Write-RetentionLog $entry" in code and "Write-RetentionLog $summary" in code
    for word in ("place_order", "Kite", ".env", "MARKETMIND_DATA_ROOT"):
        assert word not in code, word
