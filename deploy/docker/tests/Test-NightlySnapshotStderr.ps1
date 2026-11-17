# T-1073: docker compose writes progress ("Container ... Creating") to stderr. Run from the 04:30 task, Nightly-Snapshot
# captures the child's output with 2>&1 under $ErrorActionPreference = 'Stop', so that first progress line became a
# terminating error: the task stopped before the restore drill, logged ok:false with the progress line as its detail,
# and no snapshot since 17 Oct got DRILL_OK. A stub Run-Docker that writes progress to stderr and then finishes a
# complete, drilled snapshot must be logged ok:true. Weekend clock (no market-hours hold), temp folders only.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlySnapshotStderr.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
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
    # T-3788 (c): a step that hangs (here the compaction, with a child of its own) is stopped after its limit, with its
    # children, and reported plainly; the night goes on. Fails on the old code: the wait had no limit.
    Remove-Item -LiteralPath (Join-Path $snap '20261024-043000') -Recurse -Force
    $pidFile = Join-Path $base 'grandchild.pid'
    $hang = Join-Path $base 'Compact-hang-stub.ps1'
    Set-Content -LiteralPath $hang -Encoding utf8 -Value @"
Write-Output 'compacting the Operations database'
`$g = Start-Process -FilePath (Join-Path `$env:SystemRoot 'System32\PING.EXE') -ArgumentList '-n 600 127.0.0.1' -WindowStyle Hidden -PassThru
Set-Content -LiteralPath '$pidFile' -Value `$g.Id
Start-Sleep -Seconds 600
"@
    $t0 = Get-Date
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Now '2026-10-24T23:00:00Z' -SnapshotRoot $snap `
        -CalendarFile $calendar -RunDockerScript $stub -CompactScript $hang -StepMaxSeconds 8 2>&1 | ForEach-Object { "$_" }
    $took = ((Get-Date) - $t0).TotalSeconds
    $rows = @(Get-Content -LiteralPath (Join-Path $snap 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
    $compact = $rows | Where-Object { $_.event -eq 'compact' } | Select-Object -Last 1
    if ($took -gt 120) { $failures += "a hung step held the nightly run for $([int]$took) s (limit 8 s)" }
    if (-not $compact) { $failures += 'no compact row after a hung compaction' }
    elseif ("$($compact.detail)" -notmatch 'the step hung: Compact-hang-stub\.ps1 had not finished after 8 s, so it was stopped') {
        $failures += "the hung step was not reported plainly: '$($compact.detail)'"
    } elseif ($null -ne $compact.exit) { $failures += "a stopped step recorded exit $($compact.exit)" }
    if ($rows[-2].ok -ne $true) { $failures += "the snapshot before the hung step was logged ok=$($rows[-2].ok)" }
    if (Test-Path -LiteralPath $pidFile) {
        $gp = [int](Get-Content -LiteralPath $pidFile | Select-Object -First 1)
        if (Get-Process -Id $gp -ErrorAction SilentlyContinue) {
            Stop-Process -Id $gp -Force -ErrorAction SilentlyContinue
            $failures += "the hung step's own child process $gp was left running"
        }
    } else { $failures += 'the hang stub never started its child' }
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" }; exit 1 }
Write-Host 'PASS: docker progress on stderr no longer stops the nightly snapshot before its restore drill; a hung step is stopped after its limit and reported'
