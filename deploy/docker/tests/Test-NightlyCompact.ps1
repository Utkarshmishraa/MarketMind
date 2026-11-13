# T-1649: the Operations database is compacted only right after a VERIFIED nightly snapshot, never inside market hours,
# and with the safe container shape (no network, service user, the orchestrator-state volume, the data-volumes.json
# thresholds). Stub Run-Docker and stub compaction scripts, temp folders only; no docker runs.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlyCompact.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$nightly = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$compact = Join-Path $root 'deploy\docker\Nightly-Compact.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t1649-" + [guid]::NewGuid().ToString('N'))
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }
$weekend = '2026-10-24T23:00:00Z'      # Sunday 04:30 IST: outside every hold
$session = '2026-10-23T05:00:00Z'      # Friday 10:30 IST, a trading day

function New-Stubs([string]$Dir, [bool]$Drilled) {
    $snap = Join-Path $Dir 'snapshots'
    New-Item -ItemType Directory -Path $snap -Force | Out-Null
    $drill = if ($Drilled) { "Set-Content -LiteralPath (Join-Path `$dir 'DRILL_OK') -Value '{}'" } else { '' }
    Set-Content -LiteralPath (Join-Path $Dir 'rd.ps1') -Encoding utf8 -Value @"
param([string]`$Action, [switch]`$NoBuild)
`$dir = Join-Path '$snap' '20261025-043000'
New-Item -ItemType Directory -Path `$dir -Force | Out-Null
Set-Content -LiteralPath (Join-Path `$dir 'COMPLETE') -Value 'done'
$drill
Set-Content -LiteralPath (Join-Path `$dir 'manifest.json') -Value '{"files": [{"path": "a"}], "databases": 1}'
exit 0
"@
    $marker = Join-Path $Dir 'compact-ran'
    # T-3556: the compaction and the external copy also write a stderr line first (as the drill stub below): under the old
    # 'Stop' + 2>&1 the step was cut off and logged with no exit code; now it runs on and its exit code judges it
    Set-Content -LiteralPath (Join-Path $Dir 'compact.ps1') -Encoding utf8 -Value @"
[Console]::Error.WriteLine('a warning on stderr')
Set-Content -LiteralPath '$marker' -Value 'ran'
Write-Output '{"ok": true, "action": "skip", "reason": "stub"}'
exit 0
"@
    # T-3028: the external-drive copy of the snapshot (Copy-BackupToDrive.ps1 stub): records its arguments
    $copyMarker = Join-Path $Dir 'copy-args'
    Set-Content -LiteralPath (Join-Path $Dir 'copy.ps1') -Encoding utf8 -Value @"
[Console]::Error.WriteLine('a warning on stderr')
Set-Content -LiteralPath '$copyMarker' -Value (`$args -join ' ')
Write-Output 'Copied and verified (stub)'
exit 0
"@
    # T-3541: the external restore drill's program (python stub): records its arguments, answers a receipt line.
    # 14 Nov 2026: it first writes a line to stderr, as Python's warnings and log lines do (and cmd.exe's UNC-folder
    # notice did in the gate): the drill must still run and be judged by its exit code, never stopped by that line
    $drillMarker = Join-Path $Dir 'drill-args'
    Set-Content -LiteralPath (Join-Path $Dir 'drill.cmd') -Encoding ascii -Value "@echo off`r`necho a warning on stderr 1>&2`r`necho %* > `"$drillMarker`"`r`necho {`"ok`": true, `"copy`": `"stub`"}`r`nexit /b 0"
    return $snap
}
function Invoke-Nightly([string]$Dir, [string]$Snap) {
    $null = & powershell -NoProfile -ExecutionPolicy Bypass -File $nightly -Now $weekend -SnapshotRoot $Snap -CalendarFile $calendar `
        -RunDockerScript (Join-Path $Dir 'rd.ps1') -CompactScript (Join-Path $Dir 'compact.ps1') -CopyScript (Join-Path $Dir 'copy.ps1') `
        -DrillCommand (Join-Path $Dir 'drill.cmd') 2>&1
    @(Get-Content -LiteralPath (Join-Path $Snap 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
}

try {
    # 1. a verified snapshot -> the compaction runs and its JSON line is logged as a 'compact' event
    $d = Join-Path $base 'ok'; $s = New-Stubs $d $true
    $lines = Invoke-Nightly $d $s
    $c = @($lines | Where-Object { $_.event -eq 'compact' })
    Check (Test-Path -LiteralPath (Join-Path $d 'compact-ran')) 'verified snapshot: the compaction did not run'
    # T-3556: one place runs every after-snapshot child (Invoke-NightlyChild: 'Continue', restored in finally); no step
    # captures a child's 2>&1 on its own
    $ns = Get-Content -LiteralPath $nightly -Raw
    Check (([regex]::Matches($ns, 'Invoke-NightlyChild -Row')).Count -eq 4 -and ([regex]::Matches($ns, '2>&1 \|')).Count -eq 2) 'Nightly-Snapshot: a step captures a child''s 2>&1 outside Invoke-NightlyChild'
    Check ($c.Count -eq 1 -and $c[0].exit -eq 0 -and $c[0].detail -match '"action": "skip"') "compact line: $($c | ConvertTo-Json -Compress)"
    # T-3028: a verified snapshot is copied to the external drive (-Kind snapshot) and the run logs it
    $x = @($lines | Where-Object { $_.event -eq 'external_copy' })
    $copyArgs = if (Test-Path -LiteralPath (Join-Path $d 'copy-args')) { Get-Content -LiteralPath (Join-Path $d 'copy-args') -Raw } else { '' }
    Check ($copyArgs -match '-Kind snapshot' -and $copyArgs -match '-Target') "external copy args: $copyArgs"
    Check ($x.Count -eq 1 -and $x[0].exit -eq 0) "external_copy line: $($x | ConvertTo-Json -Compress)"
    # T-3541: then the restore drill of the copy on the external drive, every EXTERNAL_DRILL_EVERY_DAYS (ops.conf), logged
    $dr = @($lines | Where-Object { $_.event -eq 'external_drill' })
    $drillArgs = if (Test-Path -LiteralPath (Join-Path $d 'drill-args')) { Get-Content -LiteralPath (Join-Path $d 'drill-args') -Raw } else { '' }
    $every = ((Get-Content -LiteralPath (Join-Path $root 'deploy\ops.conf')) -match '^EXTERNAL_DRILL_EVERY_DAYS=') -replace '^EXTERNAL_DRILL_EVERY_DAYS=', ''
    Check ($drillArgs -match '-m data_backup.snapshot external-drill --target \S+ --every-days (\d+)' -and $Matches[1] -eq "$every") "external drill args: $drillArgs (every $every)"
    Check ($dr.Count -eq 1 -and $dr[0].exit -eq 0 -and $dr[0].detail -match '"ok": true') "external_drill line: $($dr | ConvertTo-Json -Compress)"

    # 2. no DRILL_OK (snapshot not verified) -> no compaction: never rewrite the file without a fresh verified copy
    $d = Join-Path $base 'undrilled'; $s = New-Stubs $d $false
    $lines = Invoke-Nightly $d $s
    Check (-not (Test-Path -LiteralPath (Join-Path $d 'compact-ran'))) 'unverified snapshot: the compaction ran anyway'
    Check (@($lines | Where-Object { $_.event -eq 'compact' }).Count -eq 0) 'unverified snapshot: a compact line was logged'
    Check (-not (Test-Path -LiteralPath (Join-Path $d 'copy-args'))) 'unverified snapshot: it was copied to the external drive'

    # 3. Nightly-Compact refuses inside market hours and runs no docker
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $compact -Now $session -CalendarFile $calendar -Image 'stub:never' 2>&1 | ForEach-Object { "$_" }
    Check ($LASTEXITCODE -eq 0 -and (($out -join ' ') -match 'market hours')) "in session: $($out -join ' ')"

    # 4. the container shape and thresholds (dry run: the command, not docker)
    $spec = (Get-Content -LiteralPath (Join-Path $root 'deploy\docker\data-volumes.json') -Raw | ConvertFrom-Json).compaction
    $cmd = (& powershell -NoProfile -ExecutionPolicy Bypass -File $compact -Now $weekend -CalendarFile $calendar -Image 'stub:img' -Prefix 'mm-test' -DryRun 2>&1 | ForEach-Object { "$_" }) -join ' '
    foreach ($want in @('--network none', '--user 10001:10001', "-v mm-test-$($spec.volume):/v stub:img", 'nice -n 19 ionice -c 3',
                        'python -m shared.observability.compaction', "--db /v/$($spec.database)", "--tmp /v/$($spec.tmp)",
                        "--min-free-mb $($spec.min_free_mb)", "--min-free-ratio $($spec.min_free_ratio)")) {
        Check ($cmd.Contains($want)) "dry run lacks '$want': $cmd"
    }
    # T-3028: each extra database of "compaction".also gets the same container shape on its own volume
    foreach ($extra in @($spec.also)) {
        Check ($cmd.Contains("-v mm-test-$($extra.volume):/v stub:img") -and $cmd.Contains("--db /v/$($extra.database)")) "dry run lacks $($extra.database): $cmd"
    }
    Check (@($spec.also | Where-Object { $_.database -eq 'snapshots.db' -and $_.volume -eq 'insight-data-state' }).Count -eq 1) 'snapshots.db is compacted after its 5-session prune'
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the Operations database is compacted only after a verified snapshot, off-market, in the safe container shape'
exit 0
