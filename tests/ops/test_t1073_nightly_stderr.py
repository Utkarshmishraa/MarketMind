"""T-1073: docker compose progress on stderr ("Container ... Creating") stopped the 04:30 nightly snapshot before its
restore drill (ok:false on 17, 18 and 19 Oct), because the child's output was captured with 2>&1 under
$ErrorActionPreference = 'Stop'. The capture now runs under 'Continue' and success is judged from the files.
Behaviour is tested on Windows by deploy/docker/tests/Test-NightlySnapshotStderr.ps1; this checks the wiring."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "docker" / "Nightly-Snapshot.ps1"


def test_the_child_capture_runs_under_continue_and_restores_the_preference():
    code = NIGHTLY.read_text(encoding="utf-8-sig").split("#>", 1)[1]
    call = code.index("-Action snapshot -NoBuild")
    assert code.rindex("$ErrorActionPreference = 'Continue'", 0, call) < call
    assert "$ErrorActionPreference = $eap" in code[call:code.index("$new = @(Get-ChildItem")]
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-NightlySnapshotStderr.ps1").is_file()
