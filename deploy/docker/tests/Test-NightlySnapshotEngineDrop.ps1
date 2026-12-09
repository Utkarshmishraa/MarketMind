# T-2147: the 28 Oct nightly snapshot (a missed 04:30 run started on wake at 07:01) died at 07:18:30 when the Docker
# engine restarted: "Error waiting for container: ... the client connection is closing: context canceled", ok:false and
# no second try, so the last good snapshot stayed 27 Oct. A run whose output shows the engine connection dropped must wait
# until the engine answers, take the snapshot once more and judge the newest folder (the dropped try's folder is kept and
# named); an engine that never answers gives ok:false with a plain reason and no second try. Weekend clock (no
# market-hours hold), stub Run-Docker and engine probe, temp folders only (never local-data\snapshots or Docker).
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlySnapshotEngineDrop.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t2147-" + [guid]::NewGuid().ToString('N'))
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

$canceled = 'time="2026-10-28T07:18:35+05:30" level=error msg="Error waiting for container: Canceled: grpc: the client connection is closing: context canceled"'
function New-Case([string]$Name, [int]$ProbeExit, [string]$Dropped = $canceled) {
    $dir = Join-Path $base $Name
    $snap = Join-Path $dir 'snapshots'
    New-Item -ItemType Directory -Path $snap -Force | Out-Null
    $calls = Join-Path $dir 'calls.txt'
    $stub = Join-Path $dir 'Run-Docker-stub.ps1'
    # first call: the engine drops mid-run (incomplete folder, docker's error line, exit 1); second call: a full snapshot
    Set-Content -LiteralPath $stub -Encoding utf8 -Value @"
param([string]`$Action, [switch]`$NoBuild)
Add-Content -LiteralPath '$calls' -Value `$Action
`$n = @(Get-Content -LiteralPath '$calls').Count
if (`$n -eq 1) {
    New-Item -ItemType Directory -Path (Join-Path '$snap' '20261028-070135') -Force | Out-Null
    [Console]::Error.WriteLine('$Dropped')
    exit 1
}
`$d = Join-Path '$snap' '20261028-072000'
New-Item -ItemType Directory -Path `$d -Force | Out-Null
Set-Content -LiteralPath (Join-Path `$d 'COMPLETE') -Value 'done'
Set-Content -LiteralPath (Join-Path `$d 'DRILL_OK') -Value '{"ok": true}'
Set-Content -LiteralPath (Join-Path `$d 'manifest.json') -Value '{"files": [{"path": "a"}, {"path": "b"}], "databases": 2}'
exit 0
"@
    $probe = Join-Path $dir 'probe.ps1'
    Set-Content -LiteralPath $probe -Encoding utf8 -Value "exit $ProbeExit"
    return @{ snap = $snap; calls = $calls; stub = $stub; probe = $probe }
}

function Invoke-Case($c) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Now '2026-10-24T23:00:00Z' -SnapshotRoot $c.snap `
        -CalendarFile $calendar -RunDockerScript $c.stub -EngineProbe $c.probe -EngineWaitMinutes 0 2>&1 | Out-Null
    $code = $LASTEXITCODE
    $line = Get-Content -LiteralPath (Join-Path $c.snap 'nightly.jsonl') | Select-Object -Last 1 | ConvertFrom-Json
    return @{ exit = $code; line = $line; calls = @(Get-Content -LiteralPath $c.calls).Count }
}

try {
    New-Item -ItemType Directory -Path $base -Force | Out-Null
    $r = Invoke-Case (New-Case 'engine-back' 0)
    Check ($r.calls -eq 2) "engine dropped and answered again: Run-Docker called $($r.calls) time(s), expected 2"
    Check ($r.line.ok -eq $true) "engine dropped and answered again: logged ok=$($r.line.ok) ($($r.line.detail))"
    Check ($r.line.snapshot -eq '20261028-072000') "the newest try's folder must be the snapshot, got '$($r.line.snapshot)'"
    Check ((@($r.line.kept) -join ',') -eq '20261028-070135') "the dropped try's folder must be named as kept, got '$(@($r.line.kept) -join ',')'"
    Check ($r.line.attempts -eq 2) "attempts recorded as $($r.line.attempts), expected 2"
    Check ($r.line.files -eq 2) "manifest of the newest folder not read (files=$($r.line.files))"
    Check ($r.line.detail -match 'engine connection dropped') "the detail must say the engine connection dropped: $($r.line.detail)"
    Check ($r.exit -eq 0) "a verified second try must exit 0, got $($r.exit)"

    # 10 Dec 2026 04:57: the engine was killed under the run and the CLI said only 'unexpected EOF'
    $r = Invoke-Case (New-Case 'engine-killed' 0 'time="2026-12-10T04:57:31+05:30" level=error msg="error waiting for container: unexpected EOF"')
    Check ($r.calls -eq 2 -and $r.line.ok -eq $true) "unexpected EOF: expected a second try, got $($r.calls) call(s), ok=$($r.line.ok)"

    $r = Invoke-Case (New-Case 'engine-gone' 1)
    Check ($r.calls -eq 1) "engine never answered: Run-Docker called $($r.calls) time(s), expected 1"
    Check ($r.line.ok -eq $false) "engine never answered: logged ok=$($r.line.ok)"
    Check ($r.line.detail -match 'did not answer') "engine never answered: the detail must say so: $($r.line.detail)"
    Check ($r.exit -ne 0) "engine never answered: the task must exit non-zero"
} finally {
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }   # this test's own temp folder
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" }; exit 1 }
Write-Host 'PASS: a Docker engine restart during the nightly snapshot gets one more try once the engine answers'
