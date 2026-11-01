"""T-1066: the nightly snapshot copies the Kite-data archive to the external drive after the snapshot, and a missing
drive or failed copy never fails the snapshot. Mirror-Archive.ps1 removes a day from the outbox only after its checksums
match on the target. Behaviour is tested on Windows by deploy/docker/tests/Test-MirrorArchive.ps1; this checks the
wiring on any platform."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "docker" / "Nightly-Snapshot.ps1"
MIRROR = ROOT / "deploy" / "docker" / "Mirror-Archive.ps1"


def _code(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig").split("#>", 1)[1]   # without the help block


def test_the_mirror_runs_after_the_snapshot_line_and_never_fails_it():
    code = _code(NIGHTLY)
    mirror = code.index("T-1066: copy the market-data archive")
    assert code.index("Add-Content -LiteralPath $log -Value ($entry") < mirror < code.index("if (-not $entry.ok) { exit 1 }")
    block = code[mirror:code.index("if (-not $entry.ok) { exit 1 }")]
    assert "Mirror-Archive.ps1" in block and "event = 'mirror'" in block
    assert "try {" in block and "catch" in block and not re.search(r"^\s*exit\b", block, re.M)
    assert "-not $SnapshotRoot" in block            # a test run with its own snapshot root never touches the real drive


def test_a_day_leaves_the_outbox_only_after_its_checksums_match():
    code = _code(MIRROR)
    verify = code.index("Get-FileHash")
    remove = code.index("Remove-Item -LiteralPath $day.FullName")
    assert verify < remove and "if ($ok) { Remove-Item" in code
    assert "TARGET_MISSING" in code and "VERIFY_FAILED" in code
    assert code.count("Remove-Item") == 1           # nothing else is ever deleted
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-MirrorArchive.ps1").is_file()
