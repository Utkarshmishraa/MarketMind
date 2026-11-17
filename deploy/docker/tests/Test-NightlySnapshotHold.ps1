# T-989: a nightly snapshot started inside 08:45-15:45 IST on a trading day (Windows runs a missed 04:30 task on wake)
# takes no snapshot, logs a "skipped" line to nightly.jsonl and exits 0; outside that window, on weekends and on NSE
# holidays (core\config\market_calendar.json) it runs. Fixed clock (-Now), a fresh temp folder and a stub in place of
# Run-Docker.ps1: it never touches local-data\snapshots or Docker, and existing snapshot folders stay as they were.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-NightlySnapshotHold.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Nightly-Snapshot.ps1'
$calendar = Join-Path $root 'core\config\market_calendar.json'
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t989-" + [guid]::NewGuid().ToString('N'))
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

New-Item -ItemType Directory -Path $base -Force | Out-Null
$stub = Join-Path $base 'Run-Docker-stub.ps1'
$marker = Join-Path $base 'stub-called.txt'
Set-Content -LiteralPath $stub -Encoding utf8 -Value @"
param([string]`$Action, [switch]`$NoBuild)
Add-Content -LiteralPath '$marker' -Value "`$Action `$NoBuild"
exit 0
"@
$otherYear = Join-Path $base 'calendar-2025.json'
Set-Content -LiteralPath $otherYear -Encoding utf8 -Value '{"schema_version": 1, "year": 2025, "holidays": []}'

function Invoke-Nightly([string]$Name, [string]$NowIso, [string]$Calendar = $calendar) {
    $snap = Join-Path $base "$Name\snapshots"
    New-Item -ItemType Directory -Path (Join-Path $snap '20261018-043000') -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $snap '20261018-043000\COMPLETE') -Value 'done'
    if (Test-Path -LiteralPath $marker) { Remove-Item -LiteralPath $marker }   # the test's own stub marker only
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Now $NowIso -SnapshotRoot $snap `
        -CalendarFile $Calendar -RunDockerScript $stub 2>&1 | ForEach-Object { "$_" }
    $exit = $LASTEXITCODE
    $lines = @(Get-Content -LiteralPath (Join-Path $snap 'nightly.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
    $kept = (Test-Path -LiteralPath (Join-Path $snap '20261018-043000\COMPLETE')) -and
            ((Get-Content -LiteralPath (Join-Path $snap '20261018-043000\COMPLETE') -Raw).Trim() -eq 'done')
    return @{ Exit = $exit; Out = ($out -join ' | '); Last = $lines[-1]; Count = $lines.Count
              Ran = (Test-Path -LiteralPath $marker); Kept = $kept }
}

try {
    # 1. Monday 19 Oct 2026 10:00 IST (a trading day): skipped, logged, exit 0, Run-Docker never started
    $r = Invoke-Nightly 'monday-10' '2026-10-19T04:30:00Z'
    Check ($r.Exit -eq 0) "monday 10:00: exit $($r.Exit) $($r.Out)"
    Check (-not $r.Ran) 'monday 10:00: the snapshot ran inside market hours'
    Check ($r.Count -eq 1 -and $r.Last.event -eq 'skipped') "monday 10:00: log line is not 'skipped': $($r.Last | ConvertTo-Json -Compress)"
    Check ($r.Last.reason -match '10:00 IST on trading day 2026-10-19') "monday 10:00: reason '$($r.Last.reason)'"
    Check ($r.Last.clock_ist -eq '2026-10-19T10:00:00+05:30') "monday 10:00: clock_ist '$($r.Last.clock_ist)'"
    Check $r.Kept 'monday 10:00: an existing snapshot was changed'

    # 2. the window edges: 08:45 and 15:44 skip; 08:44 and 15:45 run
    foreach ($case in @(@('0845', '2026-10-19T03:15:00Z', $false), @('1544', '2026-10-19T10:14:00Z', $false),
                        @('0844', '2026-10-19T03:14:00Z', $true), @('1545', '2026-10-19T10:15:00Z', $true))) {
        $r = Invoke-Nightly "edge-$($case[0])" $case[1]
        Check ($r.Ran -eq $case[2]) "edge $($case[0]) IST: ran=$($r.Ran), expected $($case[2]) ($($r.Out))"
        if (-not $case[2]) { Check ($r.Exit -eq 0 -and $r.Last.event -eq 'skipped') "edge $($case[0]): not a logged skip" }
        else { Check ($null -eq $r.Last.event -and $r.Last.ok -eq $false) "edge $($case[0]): no normal result line" }
        Check $r.Kept "edge $($case[0]): an existing snapshot was changed"
    }

    # 3. an NSE holiday (Tue 20 Oct 2026, Diwali Laxmi Pujan in market_calendar.json) and a Saturday: it runs
    $r = Invoke-Nightly 'holiday' '2026-10-20T04:30:00Z'
    Check $r.Ran "holiday 10:00: the snapshot did not run ($($r.Out))"
    $r = Invoke-Nightly 'saturday' '2026-10-17T04:30:00Z'
    Check $r.Ran "saturday 10:00: the snapshot did not run ($($r.Out))"

    # 4. the normal 04:30 IST start on a trading day runs
    $r = Invoke-Nightly 'night' '2026-10-18T23:00:00Z'
    Check $r.Ran "monday 04:30: the snapshot did not run ($($r.Out))"

    # 5. a calendar for another year (or none): fail safe, every weekday that may be a session is held
    $r = Invoke-Nightly 'other-year' '2026-10-20T04:30:00Z' $otherYear
    Check (-not $r.Ran -and $r.Last.event -eq 'skipped') 'other-year calendar: the holiday was trusted, snapshot ran in market hours'
    # G9: the one hold rule names the day UNKNOWN (not verified) and holds it as a session when it may be one
    Check ($r.Last.calendar -match 'UNKNOWN') "other-year calendar: note '$($r.Last.calendar)'"
    $r = Invoke-Nightly 'no-calendar' '2026-10-20T04:30:00Z' (Join-Path $base 'missing.json')
    Check (-not $r.Ran -and $r.Last.event -eq 'skipped') 'missing calendar: snapshot ran in market hours'
} finally {
    Remove-Item -LiteralPath $base -Recurse -Force -ErrorAction SilentlyContinue   # this test's own temp folder only
}

if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the nightly snapshot skips (and logs) inside 08:45-15:45 IST on trading days and runs otherwise' -ForegroundColor Green
