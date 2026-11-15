# Owner 6 Nov 2026: a weekly compact that was missed or refused is tried again when the PC is back. -IfDue does nothing once a
# compact succeeded within data-volumes.json compact.every_days, and goes on to the usual checks after that or with no record.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-CompactDue.ps1
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $env:TEMP
$work = Join-Path ([IO.Path]::GetTempPath()) ("compact-due-" + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $work
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
$savedPath = $env:PATH
try {
    Set-Content -LiteralPath (Join-Path $work 'docker.cmd') -Encoding ascii -Value @('@echo off', 'if "%~1"=="ps" ( echo abc123 & exit /b 0 )', 'exit /b 0')
    $env:PATH = "$work;$env:PATH"
    $last = Join-Path $work 'last.txt'
    $compact = Join-Path $PSScriptRoot '..\Compact-Disks.ps1'
    $now = '2026-11-14T10:00:00+05:30'
    function Run { $script:out = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -IfDue -LastFile $last -Now $now -ExternalLockName "Global\MarketMind-ExternalCopy-due-$PID" *>&1); $script:code = $LASTEXITCODE }
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-12T04:00:00.0000000Z'
    Run; Check ($code -eq 0 -and -not "$out") 'a compact two days ago: not due, nothing said, nothing done'
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-01T04:00:00.0000000Z'
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'a compact 13 days ago: due, goes on to its checks (the stub docker reports a container)'
    Remove-Item -LiteralPath $last
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'no record yet: due'
    Check (-not (Test-Path -LiteralPath $last)) 'a refused run writes no record, so it is tried again'
    # T-3648: a failed attempt 2 hours ago (old record) is not retried hourly; one 25 hours ago is
    Set-Content -LiteralPath $last -Encoding ascii -Value '2026-11-01T04:00:00.0000000Z'
    Set-Content -LiteralPath "$last.attempt" -Encoding ascii -Value '2026-11-14T02:30:00.0000000Z'
    Run; Check ($code -eq 0 -and -not "$out") 'a failed attempt 2 hours ago: not due, nothing done (no hourly WSL shutdown)'
    Set-Content -LiteralPath "$last.attempt" -Encoding ascii -Value '2026-11-13T03:00:00.0000000Z'
    Run; Check ($code -eq 2 -and "$out" -match 'container') 'a failed attempt 25 hours ago: due again'
    Check ((Get-Content -LiteralPath "$last.attempt" -Raw).Trim() -eq '2026-11-13T03:00:00.0000000Z') 'a refused run does not move the attempt record'
} finally {
    $env:PATH = $savedPath
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 } else { Write-Host 'Test-CompactDue: all checks passed'; exit 0 }
