"""Batch 2 review #9: after `mm rollback` to an image older than T-1558, the host's after-close copy
(deploy/docker/Volume-Copy.ps1) passed `--volume` to that image's snapshot tool, which rejects it (argparse exit 2), so
every after-close copy failed until the next deploy. Volume-Copy.ps1 Invoke-MmVolumeSnapshot now retries without
`--volume` only on that refusal and reports it (VolumeArg = $false); any other failure is returned unchanged.

The function block is run with a stub `docker` (a PowerShell function: no Docker, no paths) in pwsh, or in Windows
PowerShell where it is reachable (Windows, or WSL interop). The source checks run everywhere.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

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
    assert [ln for ln in text.splitlines() if re.search(r"&\s*docker\s+@\w+\s+snapshot\b", ln)] == \
        ["        $all = @(& docker @RunArgs snapshot --source /src @Extra --dest $Dest @KeyArgs 2>&1)"]
    assert "$r = & $run @('--volume', $Key)" in _block()
    assert "Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key" in text
    assert "volume_arg_unsupported" in text


def _shell():
    return shutil.which("pwsh") or shutil.which("powershell.exe") or shutil.which("powershell")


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
    if ($env:STUB_MODE -eq 'broken') { Write-Error 'disk full' -ErrorAction Continue; $global:LASTEXITCODE = 2; return }
    '{"ok": true, "files": 3}'
    $global:LASTEXITCODE = 0
}
"""

CALL = r"""
$ErrorActionPreference = 'Stop'
$r = Invoke-MmVolumeSnapshot -RunArgs @('run', '--rm', 'img', 'python', '-m', 'data_backup.snapshot') -Key 'server' -Dest '/out/server' -KeyArgs @()
[pscustomobject]@{ code = $r.Code; out = @($r.Out); volume_arg = $r.VolumeArg; calls = @($global:calls) } | ConvertTo-Json -Compress
"""


def _run(mode: str) -> dict:
    exe = _shell()
    if exe is None:
        pytest.skip("no PowerShell here; the source check still runs")
    script = f"$env:STUB_MODE = '{mode}'\n{STUB}\n{_block()}\n{CALL}"
    r = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", "-"], input=script, capture_output=True,
                       text=True, timeout=120)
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
