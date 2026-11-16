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
    assert not re.search(r"^\s*exit\b", block, re.M)
    # T-3556: the child runs through Invoke-NightlyChild, whose try/catch records a failure and never ends the script
    assert "Invoke-NightlyChild -Row $mirror" in block
    child = code[code.index("function Invoke-NightlyChild"):]
    child = child[:child.index("\n}\n") + 3]
    assert "try {" in child and "catch" in child and not re.search(r"^\s*(exit|throw)\b", child, re.M)
    assert "-not $SnapshotRoot" in block            # a test run with its own snapshot root never touches the real drive


def test_a_day_gets_its_receipt_only_after_both_copies_match_and_stays_in_the_outbox():
    """T-3028 (owner 6 Nov 2026): the outbox keeps its days as the D: compressed archive; a day's receipt is written
    only after its D: and external copies match their checksums. Only this script's own unfinished copy is removed."""
    code = _code(MIRROR)
    verify = code.index("Get-FileHash")
    receipt = code.index("Write-Receipt $day.FullName $dest")
    assert verify < receipt and "if ($same -and (Test-ArchiveFolder $dest -WithExternalOnly)) { Write-Receipt" in code   # review 17 Nov (A1)
    assert "TARGET_MISSING" in code and "VERIFY_FAILED" in code
    assert "Remove-Item -LiteralPath $day.FullName" not in code
    # nothing else is ever deleted, except (storage audit 16 Nov 2026, P14) the raw originals of a day older than the
    # kept sessions on the external drive, behind the checks tested by Test-MirrorRawRetention.ps1
    assert code.count("Remove-Item") == 2 and "Remove-Item -LiteralPath $tmp" in code
    p14 = code[code.index("$prunedRaw = @()"):code.index("$left = Get-Waiting")]
    assert "Remove-Item -LiteralPath $file.FullName" in p14 and "raw-pruned.json" in p14 and "Test-Mirrored" in p14
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-MirrorRawRetention.ps1").is_file()
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-MirrorArchive.ps1").is_file()
