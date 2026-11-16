"""T-1073: docker compose progress on stderr ("Container ... Creating") stopped the 04:30 nightly snapshot before its
restore drill (ok:false on 17, 18 and 19 Oct), because the child's output was captured with 2>&1 under
$ErrorActionPreference = 'Stop'. The capture now runs under 'Continue' and success is judged from the files.
Behaviour is tested on Windows by deploy/docker/tests/Test-NightlySnapshotStderr.ps1; this checks the wiring."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NIGHTLY = ROOT / "deploy" / "docker" / "Nightly-Snapshot.ps1"


def test_the_child_output_never_becomes_an_error_of_the_task():
    # 16 Nov 2026: the child is started by Invoke-MmHiddenChild (its own hidden console, stdout and stderr read from
    # pipes): no 2>&1 capture is left, so no stderr line can become a terminating error under 'Stop'
    code = NIGHTLY.read_text(encoding="utf-8-sig").split("#>", 1)[1]
    call = code.index("-Action snapshot -NoBuild")
    attempt = code[code.index("function Invoke-SnapshotAttempt"):call]
    assert "Invoke-MmHiddenChild -Exe 'powershell'" in attempt and "2>&1" not in code
    helper = code[code.index("function Invoke-MmHiddenChild"):code.index("function Get-MmExitWords")]
    assert "RedirectStandardError = $true" in helper and "CreateNoWindow = $true" in helper and "UseShellExecute = $false" in helper
    assert (ROOT / "deploy" / "docker" / "tests" / "Test-NightlySnapshotStderr.ps1").is_file()
