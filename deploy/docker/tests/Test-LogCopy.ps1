#Requires -Version 5.1
# T-3477: Invoke-MmLogCopy (deploy/docker/LogCopy.ps1) runs `watchdog.py --copy-logs` before a recreate and returns its
# one line; a failing or missing Python is one plain line, never a stop of the deploy or the rest. Stub Pythons only.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-LogCopy.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\LogCopy.ps1')
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$tmp = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t3477-$PID"
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
$bad = 0
function Check([string]$name, [bool]$ok, [string]$got) {
    if ($ok) { Write-Host "PASS $name" } else { Write-Host "FAIL $name -> $got" -ForegroundColor Red; $script:bad++ }
}
try {
    $good = Join-Path $tmp 'good.cmd'
    Set-Content -LiteralPath $good -Encoding ascii -Value "@echo off`r`necho args %2`r`necho Whole-day logs: 12 new lines copied`r`nexit /b 0"
    $line = Invoke-MmLogCopy -RepoRoot $repo -Python $good
    Check 'the copy line is returned' ($line -eq 'Whole-day logs: 12 new lines copied') $line

    $fails = Join-Path $tmp 'fails.cmd'
    Set-Content -LiteralPath $fails -Encoding ascii -Value "@echo off`r`necho Traceback 1>&2`r`nexit /b 1"
    $line = Invoke-MmLogCopy -RepoRoot $repo -Python $fails
    Check 'a failed copy is one line, no stop' ($line -like 'Whole-day logs: not copied before this step (exit 1)*') $line

    $line = Invoke-MmLogCopy -RepoRoot $repo -Python (Join-Path $tmp 'no-such-python.exe')
    Check 'a missing Python is one line, no stop' ($line -like 'Whole-day logs: not copied before this step (*') $line

    $runner = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Run-Docker.ps1') -Raw
    $at = $runner.IndexOf('Invoke-MmLogCopy -RepoRoot')
    Check 'Run-Docker copies before the compose step' ($at -gt 0 -and $at -lt $runner.IndexOf('if (-not $skipCompose) { & docker @dockerArgs')) "$at"
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Host "$bad FAILED" -ForegroundColor Red; exit 1 }
Write-Host 'Test-LogCopy: all passed' -ForegroundColor Green
exit 0
