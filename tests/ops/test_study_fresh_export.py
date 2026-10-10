"""T-476 (PMO L7): the evening study uses a fresh export. On a trading day after 15:50 IST an export written before the
cut-off (the 8 Oct study used a 02:03 pre-session export) is superseded and a new one is made; -File still wins.

Static checks of scripts/Study-MarketMindSession.ps1 always run; the behaviour of Get-MmFreshSession
(scripts/MarketMind-Shared.ps1) runs through powershell.exe when it is reachable (Windows or WSL interop) on a temp
folder only."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
STUDY = (ROOT / "scripts" / "Study-MarketMindSession.ps1").read_text(encoding="utf-8")
SHARED = (ROOT / "scripts" / "MarketMind-Shared.ps1").read_text(encoding="utf-8")


def test_shared_defines_one_cutoff_function():
    assert re.search(r"function Get-MmFreshSession\(", SHARED)
    assert "'15:50'" in SHARED


def test_study_uses_fresh_session_and_supersedes_stale_exports():
    i = STUDY.index("# 1. The session file")
    block = STUDY[i:STUDY.index("# 2. Import")]
    assert "Get-MmFreshSession $folder $today $ist" in block
    assert ".superseded-" in block and "$pick.Stale" in block
    # -File wins: the whole lookup sits under `if (-not $File)`
    assert block.index("if (-not $File) {") < block.index("Get-MmFreshSession $folder")
    # the first lookup is no longer the plain newest-file pick
    first = block[: block.index("Export-MarketMindSession.ps1")]
    assert "Get-MmNewestSession" not in first


def _powershell() -> str | None:
    return shutil.which("powershell.exe") or shutil.which("powershell")


def _win(path: Path) -> str:
    s = str(path)
    if shutil.which("wslpath"):
        result = subprocess.run(["wslpath", "-w", s], capture_output=True, text=True, check=False)
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
    m = re.match(r"^/mnt/([a-z])/(.*)$", s)
    return f"{m.group(1).upper()}:\\{m.group(2).replace('/', chr(92))}" if m else s


PS = r"""
$ErrorActionPreference = 'Stop'
. '__SHARED__'
$dir = Join-Path ([IO.Path]::GetTempPath()) ('mm-t476-' + [guid]::NewGuid())
New-Item -ItemType Directory -Path $dir | Out-Null
try {
  function Mk($name, $istText) {
    $p = Join-Path $dir $name; Set-Content -Path $p -Value 'x' -Encoding ASCII
    $ist = [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time')
    $utc = [TimeZoneInfo]::ConvertTimeToUtc([datetime]::ParseExact($istText, 'yyyy-MM-dd HH:mm', $null), $ist)
    (Get-Item $p).LastWriteTimeUtc = $utc
  }
  Mk 'mia-laptop-2026-10-08-0203.tgz' '2026-10-08 02:03'
  $r = Get-MmFreshSession $dir '2026-10-08' ([datetime]'2026-10-08 19:45')
  "A|$([bool]$r.File)|$(@($r.Stale).Count)|$(@($r.Stale)[0].Name)"
  $r = Get-MmFreshSession $dir '2026-10-08' ([datetime]'2026-10-08 12:00')
  "B|$($r.File.Name)|$(@($r.Stale).Count)"
  Mk 'mia-laptop-2026-10-08-1930.tgz' '2026-10-08 19:30'
  $r = Get-MmFreshSession $dir '2026-10-08' ([datetime]'2026-10-08 19:45')
  "C|$($r.File.Name)|$(@($r.Stale).Count)"
  Mk 'mia-laptop-2026-10-10-0900.tgz' '2026-10-10 09:00'
  $r = Get-MmFreshSession $dir '2026-10-10' ([datetime]'2026-10-10 19:45')
  "D|$($r.File.Name)|$(@($r.Stale).Count)"
} finally { Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue }
"""


def test_fresh_session_behaviour():
    ps = _powershell()
    if not ps:
        pytest.skip("powershell not reachable")
    # Windows cannot traverse the release gate's mode-0700 /tmp checkout via \wsl$; the same behavior test runs
    # from the mounted Windows checkout, while this clean-copy run retains the static assertions above.
    if ps.lower().endswith("powershell.exe") and str(ROOT).startswith("/tmp/"):
        pytest.skip("Windows PowerShell cannot access the private WSL /tmp release-gate checkout")
    script = PS.replace("__SHARED__", _win(ROOT / "scripts" / "MarketMind-Shared.ps1"))
    # WSL interop cannot launch Windows PowerShell with a Linux-only current directory (the clean release gate runs
    # from /tmp). Keep the fixture source in its original location but use a Windows-visible cwd for the process.
    cwd = "/mnt/c" if Path("/mnt/c").is_dir() else None
    res = subprocess.run([ps, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                         capture_output=True, text=True, timeout=120, cwd=cwd)
    lines = {l.split("|")[0]: l.strip().split("|")[1:] for l in res.stdout.splitlines() if "|" in l}
    assert set(lines) == {"A", "B", "C", "D"}, (res.stdout, res.stderr)
    # A: trading day after 15:50, only a 02:03 export -> no file, it is stale (superseded, a new export is made)
    assert lines["A"] == ["False", "1", "mia-laptop-2026-10-08-0203.tgz"]
    # B: before the cut-off the newest export is used as before
    assert lines["B"] == ["mia-laptop-2026-10-08-0203.tgz", "0"]
    # C: a post-close export exists -> it is used; the pre-session one is still listed as stale
    assert lines["C"] == ["mia-laptop-2026-10-08-1930.tgz", "1"]
    # D: Saturday -> no cut-off
    assert lines["D"] == ["mia-laptop-2026-10-10-0900.tgz", "0"]
