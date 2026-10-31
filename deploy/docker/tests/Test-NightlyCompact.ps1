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
    Set-Content -LiteralPath (Join-Path $Dir 'compact.ps1') -Encoding utf8 -Value @"
Set-Content -LiteralPath '$marker' -Value 'ran'
Write-Output '{"ok": true, "action": "skip", "reason": "stub"}'
exit 0
"@
    return $snap
}
function Invoke-Nightly([string]$Dir, [string]$Snap) {
    $null = & powershell -NoProfile -ExecutionPolicy Bypass -File $nightly -Now $weekend -SnapshotRoot $Snap -CalendarFile $calendar `
        -RunDockerScript (Join-Path $Dir 'rd.ps1') -CompactScript (Join-Path $Dir 'compact.ps1') 2>&1
    @(Get-Content -LiteralPath (Join-Path $Snap 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
}

try {
    # 1. a verified snapshot -> the compaction runs and its JSON line is logged as a 'compact' event
    $d = Join-Path $base 'ok'; $s = New-Stubs $d $true
    $lines = Invoke-Nightly $d $s
    $c = @($lines | Where-Object { $_.event -eq 'compact' })
    Check (Test-Path -LiteralPath (Join-Path $d 'compact-ran')) 'verified snapshot: the compaction did not run'
    Check ($c.Count -eq 1 -and $c[0].exit -eq 0 -and $c[0].detail -match '"action": "skip"') "compact line: $($c | ConvertTo-Json -Compress)"

    # 2. no DRILL_OK (snapshot not verified) -> no compaction: never rewrite the file without a fresh verified copy
    $d = Join-Path $base 'undrilled'; $s = New-Stubs $d $false
    $lines = Invoke-Nightly $d $s
    Check (-not (Test-Path -LiteralPath (Join-Path $d 'compact-ran'))) 'unverified snapshot: the compaction ran anyway'
    Check (@($lines | Where-Object { $_.event -eq 'compact' }).Count -eq 0) 'unverified snapshot: a compact line was logged'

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
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the Operations database is compacted only after a verified snapshot, off-market, in the safe container shape'
exit 0
