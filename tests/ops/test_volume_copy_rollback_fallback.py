"""Batch 2 review #9: after `mm rollback` to an image older than T-1558, the host's after-close copy
(deploy/docker/Volume-Copy.ps1) passed `--volume` to that image's snapshot tool, which rejects it (argparse exit 2), so
every after-close copy failed until the next deploy. Volume-Copy.ps1 Invoke-MmVolumeSnapshot now retries without
`--volume` only on that refusal and reports it (VolumeArg = $false); any other failure is returned unchanged.

The function block is run with a stub `docker` (a PowerShell function: no Docker, no paths) in pwsh, or in Windows
PowerShell (Windows, or WSL interop on the gate's WSL lane). The source checks run everywhere.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PS = ROOT / "deploy" / "docker" / "Volume-Copy.ps1"


def _block() -> str:
    text = PS.read_text(encoding="utf-8-sig")
    m = re.search(r"# BEGIN Invoke-MmVolumeSnapshot.*?# END Invoke-MmVolumeSnapshot", text, re.S)
    assert m, "Volume-Copy.ps1 has no Invoke-MmVolumeSnapshot block"
    return m.group(0)


def test_every_after_close_snapshot_goes_through_the_fallback():
    text = PS.read_text(encoding="utf-8-sig")
    # the one snapshot call is inside the function and names the volume first; the after-close loop calls the function
    # T-1879: the copy runs docker in exactly one place (Invoke-MmDockerCapture: stdout and stderr both kept) for the
    # snapshot and the verify step; the after-close loop never calls docker snapshot / verify itself
    loop = text[text.index("# T-1558: --volume names the one volume mounted at /src"):]
    assert not re.search(r"&\s*docker\b", loop[:loop.index("$entry.volume_arg_unsupported")])
    assert [ln.strip() for ln in _block().splitlines() if re.search(r"&\s*docker\b", ln)] == \
        ["$all = @(& docker @DockerArgs 2>&1)"]
    assert "'--volume', $Key" in _block()
    assert "Invoke-MmVolumeVerify -RunArgs $args1" in text
    assert "failed: $(Format-MmToolFailure $res)" in text and "did not verify: $(Format-MmToolFailure $check)" in text
    assert "Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key" in text
    assert "volume_arg_unsupported" in text


# the gate's WSL lane reaches Windows PowerShell through interop, the path scripts/win-script-tests.sh uses
WIN_PS = Path(os.environ.get("GATE_POWERSHELL", "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"))


def _shell():
    exe = (shutil.which("pwsh") or shutil.which("powershell.exe") or shutil.which("powershell")
           or (str(WIN_PS) if WIN_PS.exists() else None))
    assert exe, f"no PowerShell: pwsh, powershell.exe or WSL interop ({WIN_PS}) is needed"
    return exe


STUB = r"""
$global:calls = @()
function docker {
    $line = ($args | ForEach-Object { "$_" }) -join ' '
    $global:calls += $line
    if ($env:STUB_MODE -eq 'old' -and $line -match '--volume') {
        Write-Error 'usage: snapshot.py snapshot [-h] --source SOURCE --dest DEST' -ErrorAction Continue
        Write-Error 'snapshot.py snapshot: error: unrecognized arguments: --volume server' -ErrorAction Continue
        $global:LASTEXITCODE = 2; return
    }
    if ($env:STUB_MODE -eq 'noincr' -and $line -match '--compress') {
        Write-Error 'snapshot.py snapshot: error: unrecognized arguments: --compress --base /backup/2026-11-05/server' -ErrorAction Continue
        $global:LASTEXITCODE = 2; return
    }
    if ($env:STUB_MODE -eq 'broken') { Write-Error 'disk full' -ErrorAction Continue; $global:LASTEXITCODE = 2; return }
    if ($env:STUB_MODE -eq 'silent') { $global:LASTEXITCODE = 2; return }
    if ($env:STUB_MODE -eq 'badverify' -and $line -match ' verify ') {
        Write-Error 'manifest mismatch: orchestrator.sqlite3' -ErrorAction Continue; $global:LASTEXITCODE = 1; return
    }
    '{"ok": true, "files": 3}'
    $global:LASTEXITCODE = 0
}
"""

CALL = r"""
$ErrorActionPreference = 'Stop'
$incr = if ($env:STUB_MODE -eq 'noincr' -or $env:STUB_MODE -eq 'incr') { @('--compress', '--base', '/backup/2026-11-05/server') } else { @() }
$r = Invoke-MmVolumeSnapshot -RunArgs @('run', '--rm', 'img', 'python', '-m', 'data_backup.snapshot') -Key 'server' -Dest '/out/server' -Incremental $incr
$snapshotCalls = @($global:calls)
$v = Invoke-MmVolumeVerify -RunArgs @('run', '--rm', 'img', 'python', '-m', 'data_backup.snapshot') -Backup '/out/server'
[pscustomobject]@{ code = $r.Code; out = @($r.Out); volume_arg = $r.VolumeArg; incremental_arg = $r.IncrementalArg; calls = $snapshotCalls; verify_call = $global:calls[-1]; why = (Format-MmToolFailure $r); verify_code = $v.Code; verify_why = (Format-MmToolFailure $v) } | ConvertTo-Json -Compress
"""


def _start_folder(exe: str) -> str | None:
    """T-3712 (nightly suite 16 Nov 2026: 7 tests here failed with "powershell.exe: Invalid argument"). A Windows program
    started through WSL interop gets the caller's folder as its own; a Linux folder (the gate's copy in /var/tmp) reaches
    it as \\\\wsl.localhost\\<distro>\\..., and when that share does not answer (since the WSL crash of that day, COMMANDS
    known problems 28 and 29) no Windows program starts from any Linux folder. The block under test reads no folder, so
    the child starts from the program's own Windows folder; a native shell (pwsh, Windows) keeps the caller's."""
    if os.name != "nt" and exe.lower().endswith(".exe") and Path(exe).is_absolute():
        return str(Path(exe).parent)
    return None


def test_t3712_the_windows_shell_never_starts_from_a_linux_folder():
    assert _start_folder(str(WIN_PS)) == (None if os.name == "nt" else str(WIN_PS.parent))
    assert _start_folder("/usr/bin/pwsh") is None and _start_folder("powershell.exe") is None


def _run(mode: str) -> dict:
    exe = _shell()
    script = f"$env:STUB_MODE = '{mode}'\n{STUB}\n{_block()}\n{CALL}"
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", "-"], input=script, capture_output=True,
                       text=True, timeout=120, cwd=_start_folder(exe))
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
    assert line, (r.stdout, r.stderr)
    return json.loads(line[-1])


def test_a_current_image_takes_the_volume_once():
    out = _run("new")
    assert out["code"] == 0 and out["volume_arg"] is True
    assert len(out["calls"]) == 1 and "--source /src --volume server --dest /out/server" in out["calls"][0]


def test_an_older_image_without_volume_is_copied_whole_instead_of_failing():
    out = _run("old")
    assert out["code"] == 0 and out["volume_arg"] is False
    assert len(out["calls"]) == 2 and "--volume" not in out["calls"][1]
    assert "--source /src --dest /out/server" in out["calls"][1]
    assert out["out"][-1] == '{"ok": true, "files": 3}'


def test_any_other_failure_is_not_retried():
    out = _run("broken")
    assert out["code"] == 2 and out["volume_arg"] is True and len(out["calls"]) == 1
    assert out["why"] == "disk full"   # T-1879: the tool's stderr is the failure reason


def test_a_failure_without_any_output_still_has_a_reason():
    # T-1879: 24 Oct 16:10 the copy failed with "failed: ;" (the refusal was on stderr, only stdout was kept)
    out = _run("silent")
    assert out["code"] == 2 and out["why"] == "exit code 2 with no output from the tool"


def test_a_verify_failure_names_the_tools_reason():
    out = _run("badverify")
    assert out["code"] == 0 and out["verify_code"] == 1
    assert out["verify_why"] == "manifest mismatch: orchestrator.sqlite3"
    assert out["verify_call"].endswith("verify --backup /out/server")


def test_the_after_close_copy_skips_a_day_without_a_session():
    # T-1879: Sat 24 Oct (no session) the 16:10 copy still ran; the hold rule's session answer now skips such a day
    text = PS.read_text(encoding="utf-8-sig")
    after = text[text.index("$freeze = Get-ChangeFreezeHold"):text.index("New-Item -ItemType Directory -Path $BackupRoot")]
    assert "if (-not $freeze.TradingDay -and -not $Force) {" in after and "exit 0" in after


def test_t3028_the_incremental_copy_passes_its_base_and_compress_after_the_volume():
    out = _run("incr")
    assert out["code"] == 0 and out["incremental_arg"] is True and len(out["calls"]) == 1
    assert "--volume server --dest /out/server --compress --base /backup/2026-11-05/server" in out["calls"][0]


def test_t3028_an_image_without_the_incremental_copy_takes_a_full_copy_instead_of_failing():
    out = _run("noincr")
    assert out["code"] == 0 and out["incremental_arg"] is False and out["volume_arg"] is True
    assert len(out["calls"]) == 2 and "--compress" not in out["calls"][1] and "--volume server" in out["calls"][1]


def test_t3028_the_after_close_copy_mounts_the_backup_root_once_with_the_newest_verified_day_as_base():
    text = PS.read_text(encoding="utf-8-sig")
    assert '"${rootMount}:/backup"' in text and "-Incremental $incremental" in text
    assert "'--base', \"/backup/$($baseDay[0].Name)/$($v.Key)\"" in text and "$incremental = @('--compress')" in text
