#Requires -Version 5.1
# T-3477: Invoke-MmLogCopy (deploy/docker/LogCopy.ps1) runs `watchdog.py --copy-logs` before a recreate and returns its
# one line; a failing or missing Python never stops the deploy or the rest. T-3537: a failed copy is tried once more,
# and Write-MmLogCopy (the call site form) prints a loud WARNING when both tries failed. Stub Pythons only.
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
    $copy = Invoke-MmLogCopy -RepoRoot $repo -Python $good
    Check 'the copy line is returned' ($copy.Ok -and $copy.Line -eq 'Whole-day logs: 12 new lines copied' -and $copy.Attempts -eq 1) "$($copy.Line) / $($copy.Attempts)"

    $fails = Join-Path $tmp 'fails.cmd'
    Set-Content -LiteralPath $fails -Encoding ascii -Value "@echo off`r`necho Traceback 1>&2`r`nexit /b 1"
    $copy = Invoke-MmLogCopy -RepoRoot $repo -Python $fails
    Check 'a failed copy is tried twice, then reported, no stop' (-not $copy.Ok -and $copy.Attempts -eq 2 -and $copy.Line -like 'Whole-day logs: not copied before this step (exit 1)*') "$($copy.Line) / $($copy.Attempts)"

    # T-3537: the first try fails (another copy holds the lock), the second succeeds: one retry is enough
    $flag = Join-Path $tmp 'tried-once'
    $flaky = Join-Path $tmp 'flaky.cmd'
    Set-Content -LiteralPath $flaky -Encoding ascii -Value "@echo off`r`nif exist `"$flag`" (echo Whole-day logs: 3 new lines copied& exit /b 0)`r`necho.> `"$flag`"`r`necho Whole-day logs: another copy is running`r`nexit /b 1"
    $copy = Invoke-MmLogCopy -RepoRoot $repo -Python $flaky
    Check 'a copy that fails once is tried again (old code: one try)' ($copy.Ok -and $copy.Attempts -eq 2 -and $copy.Line -eq 'Whole-day logs: 3 new lines copied') "$($copy.Line) / $($copy.Attempts)"

    $copy = Invoke-MmLogCopy -RepoRoot $repo -Python (Join-Path $tmp 'no-such-python.exe')
    Check 'a missing Python is reported, no stop' (-not $copy.Ok -and $copy.Line -like 'Whole-day logs: not copied before this step (*') $copy.Line

    $said = @(Write-MmLogCopy -RepoRoot $repo -Python $fails 6>&1 | ForEach-Object { "$_" })
    Check 'two failed tries print one loud WARNING line and return nothing' ($said.Count -eq 1 -and $said[0] -like 'WARNING: Whole-day logs: not copied*tried 2 times*') ($said -join ' | ')

    # T-3522: the jobs CPU target goes through the same runner with its own flag, one try; a failure is one loud line
    $echo = Join-Path $tmp 'echo-flag.cmd'
    Set-Content -LiteralPath $echo -Encoding ascii -Value "@echo off`r`necho Jobs CPU: off-market: 18 CPUs -^> changed (flag %2)`r`nexit /b 0"
    $said = @(Write-MmJobsCpuTarget -RepoRoot $repo -Python $echo 6>&1 | ForEach-Object { "$_" })
    Check 'jobs CPU: the watchdog runs with --jobs-cpus and its line is printed' ($said.Count -eq 1 -and $said[0] -eq 'Jobs CPU: off-market: 18 CPUs -> changed (flag --jobs-cpus)') ($said -join ' | ')
    $said = @(Write-MmJobsCpuTarget -RepoRoot $repo -Python $fails 6>&1 | ForEach-Object { "$_" })
    Check 'jobs CPU: a failure is one loud WARNING line, no stop' ($said.Count -eq 1 -and $said[0] -like 'WARNING: Jobs CPU: not set after the deploy (exit 1)*') ($said -join ' | ')

    $runner = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Run-Docker.ps1') -Raw
    $at = $runner.IndexOf('Write-MmLogCopy -RepoRoot')
    Check 'Run-Docker copies before the compose step' ($at -gt 0 -and $at -lt $runner.IndexOf('if (-not $skipCompose) { & docker @dockerArgs')) "$at"
    Check 'Run-Docker uses only the loud form' (-not $runner.Contains('(Invoke-MmLogCopy')) 'Invoke-MmLogCopy still called directly'
} finally {
    Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
if ($bad) { Write-Host "$bad FAILED" -ForegroundColor Red; exit 1 }
Write-Host 'Test-LogCopy: all passed' -ForegroundColor Green
exit 0
