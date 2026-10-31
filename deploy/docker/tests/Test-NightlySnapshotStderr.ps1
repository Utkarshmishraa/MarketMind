# T-1073: docker compose writes progress ("Container ... Creating") to stderr. Run from the 04:30 task, Nightly-Snapshot
# captures the child's output with 2>&1 under $ErrorActionPreference = 'Stop', so that first progress line became a
# terminating error: the task stopped before the restore drill, logged ok:false with the progress line as its detail,
# and no snapshot since 17 Oct got DRILL_OK. A stub Run-Docker that writes progress to stderr and then finishes a
# complete, drilled snapshot must be logged ok:true. Weekend clock (no market-hours hold), temp folders only.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlySnapshotStderr.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t1073-" + [guid]::NewGuid().ToString('N'))
$snap = Join-Path $base 'snapshots'
New-Item -ItemType Directory -Path $snap -Force | Out-Null
$stub = Join-Path $base 'Run-Docker-stub.ps1'
Set-Content -LiteralPath $stub -Encoding utf8 -Value @"
param([string]`$Action, [switch]`$NoBuild)
[Console]::Error.WriteLine(' Container marketmind-local-orchestrator-run-0000 Creating ')
`$dir = Join-Path '$snap' '20261024-043000'
New-Item -ItemType Directory -Path `$dir -Force | Out-Null
Set-Content -LiteralPath (Join-Path `$dir 'COMPLETE') -Value 'done'
Set-Content -LiteralPath (Join-Path `$dir 'DRILL_OK') -Value '{"ok": true}'
Set-Content -LiteralPath (Join-Path `$dir 'manifest.json') -Value '{"files": [{"path": "a"}], "databases": 1}'
[Console]::Error.WriteLine(' Container marketmind-local-orchestrator-run-0001 Creating ')
exit 0
"@
$failures = @()
try {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Now '2026-10-24T23:00:00Z' -SnapshotRoot $snap `
        -CalendarFile $calendar -RunDockerScript $stub 2>&1 | ForEach-Object { "$_" }
    $last = Get-Content -LiteralPath (Join-Path $snap 'nightly.jsonl') | Select-Object -Last 1 | ConvertFrom-Json
    if ($last.ok -ne $true) { $failures += "a drilled snapshot with docker progress on stderr was logged ok=$($last.ok): $($last.detail)" }
    if ($last.snapshot -ne '20261024-043000') { $failures += "snapshot name not recorded: '$($last.snapshot)'" }
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" }; exit 1 }
Write-Host 'PASS: docker progress on stderr no longer stops the nightly snapshot before its restore drill'
