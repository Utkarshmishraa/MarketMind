#Requires -Version 5.1
# T-1521: one change-freeze window, read from deploy\ops.conf (FREEZE_START / FREEZE_END) by every PowerShell gate and
# deploy entry through Get-ChangeFreezeHold (deploy\docker\MarketHoursHold.ps1), with the parsing rules of
# scripts/mm_policy.py load_conf. Fixed clocks (-Now or MM_NOW); temp ops.conf files show that editing the file moves
# the hold, and that a broken file holds the whole trading day. `mm gate` is run only at held times, where it refuses
# before WSL is started; nothing here builds, deploys or touches Docker.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-ChangeFreezeHold.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
. (Join-Path $root 'deploy\docker\MarketHoursHold.ps1')
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("mm-t1521-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp -Force | Out-Null
try {
    $env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
    # Friday 23 Oct 2026 is a trading day; Tuesday 20 Oct a listed NSE holiday; Saturday 24 Oct a weekend
    $cases = @(
        @('2026-10-23T08:14:00+05:30', $false), @('2026-10-23T08:15:00+05:30', $true), @('2026-10-23T08:20:00+05:30', $true),
        @('2026-10-23T12:00:00+05:30', $true), @('2026-10-23T15:44:00+05:30', $true), @('2026-10-23T15:45:00+05:30', $false),
        @('2026-10-23T16:00:00+05:30', $false), @('2026-10-20T12:00:00+05:30', $false), @('2026-10-24T12:00:00+05:30', $false),
        @('2026-10-23T06:30:00+00:00', $true)
    )
    foreach ($c in $cases) {
        $h = Get-ChangeFreezeHold -Now $c[0]
        Check ($h.Held -eq $c[1]) "repository ops.conf at $($c[0]): held must be $($c[1]) (got $($h.Held))"
    }
    # G9: ops.conf holds schedule anchors (CM_CAS.open-60m, FO.close+5m); the hold names the window resolved for the day
    $h = Get-ChangeFreezeHold -Now '2026-10-23T12:00:00+05:30'
    Check ($h.Start -eq '08:15' -and $h.End -eq '15:45') "a regular day's freeze is 08:15-15:45 (got $($h.Start)-$($h.End))"
    # Muhurat Sun 8 Nov 2026 (14:20 open): the same 60 min lead, 13:20, to the session's 15:50 end
    foreach ($c in @(@('2026-11-08T13:19:00+05:30', $false), @('2026-11-08T13:20:00+05:30', $true), @('2026-11-08T15:49:00+05:30', $true),
                     @('2026-11-08T15:50:00+05:30', $false), @('2026-11-07T14:30:00+05:30', $false))) {
        $h = Get-ChangeFreezeHold -Now $c[0]
        Check ($h.Held -eq $c[1]) "Muhurat weekend at $($c[0]): held must be $($c[1]) (got $($h.Held), $($h.Start)-$($h.End))"
    }

    # editing ops.conf moves the hold (no copy of the window anywhere else)
    $moved = Join-Path $tmp 'moved.conf'
    Set-Content -LiteralPath $moved -Value @('FREEZE_START=13:00', 'FREEZE_END="14:00"   # quoted', 'CALENDAR_FILE=core/config/market_calendar.json') -Encoding ascii
    Check (-not (Get-ChangeFreezeHold -Now '2026-10-23T12:00:00+05:30' -OpsConf $moved).Held) 'FREEZE_START=13:00: 12:00 must be free'
    Check ((Get-ChangeFreezeHold -Now '2026-10-23T13:30:00+05:30' -OpsConf $moved).Held) 'FREEZE_START=13:00: 13:30 must be held'
    Check (-not (Get-ChangeFreezeHold -Now '2026-10-23T14:00:00+05:30' -OpsConf $moved).Held) 'FREEZE_END="14:00": 14:00 must be free'

    # a broken or missing window holds the whole trading day (fail safe), never no day
    foreach ($bad in @(@('FREEZE_START=8:15', 'FREEZE_END=15:45'), @('FREEZE_START=15:45', 'FREEZE_END=08:15'), @('# no window'))) {
        $f = Join-Path $tmp 'bad.conf'
        Set-Content -LiteralPath $f -Value $bad -Encoding ascii
        $h = Get-ChangeFreezeHold -Now '2026-10-23T20:00:00+05:30' -OpsConf $f
        Check ($h.Held -and $h.Calendar -like '*whole trading day*') "broken window '$($bad -join ' / ')' must hold 20:00 on a trading day (got $($h.Held))"
        Check (-not (Get-ChangeFreezeHold -Now '2026-10-24T20:00:00+05:30' -OpsConf $f).Held) 'a broken window still frees a Saturday'
    }

    # the parser keeps scripts/mm_policy.py load_conf's rules (tests/ops/test_t1521_freeze_window.py checks the same lines)
    $p = Join-Path $tmp 'parse.conf'
    Set-Content -LiteralPath $p -Encoding ascii -Value @('A=plain', 'B="two words"  # c', "C='single'", 'D=x # comment', 'E=a#b', '  F= spaced ', 'lower=no', '# G=commented')
    $c = Read-MmOpsConf -Path $p
    Check ($c['A'] -eq 'plain' -and $c['B'] -eq 'two words' -and $c['C'] -eq 'single' -and $c['D'] -eq 'x' -and $c['E'] -eq 'a#b' -and $c['F'] -eq 'spaced') "Read-MmOpsConf values: $(($c.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join ', ')"
    Check (-not $c.ContainsKey('lower') -and -not $c.ContainsKey('G')) 'lower-case keys and comment lines are not settings'

    # MM_NOW is the shared test clock (scripts/market_hours_guard.py reads it too)
    $env:MM_NOW = '2026-10-23T08:20:00+05:30'
    $env:MM_TEST_CLOCK = '1'   # T-2123: MM_NOW is honoured only under tests
    try {
        Check ((Get-ChangeFreezeHold).Held) 'MM_NOW 08:20 on a trading day must hold'
        # T-2123: the full suite (mm gate -Full, the nightly run) refuses at 08:20 and 12:00 (before any WSL call) with the
        # ops.conf window in its text; the change-impact gate (plain mm gate) runs any time at low priority
        foreach ($at in @('2026-10-23T08:20:00+05:30', '2026-10-23T12:00:00+05:30')) {
            $env:MM_NOW = $at
            $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\mm.ps1') gate -Full 2>&1 | ForEach-Object { "$_" }
            Check ($LASTEXITCODE -eq 2 -and ((@($out) -join ' ') -match 'refused: no full suite 08:15-15:45 IST')) "mm gate -Full at $at must refuse with exit 2 (got $LASTEXITCODE): $(@($out) -join ' ')"
            $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\mm.ps1') nightly 2>&1 | ForEach-Object { "$_" }
            Check ($LASTEXITCODE -eq 2 -and ((@($out) -join ' ') -match 'off-market only')) "mm nightly at $at must refuse with exit 2 (got $LASTEXITCODE)"
        }
    } finally { Remove-Item Env:\MM_NOW, Env:\MM_TEST_CLOCK -ErrorAction SilentlyContinue }
    # T-2123 (review 26 Oct #7): outside tests a test clock left in the environment is ignored (the real clock decides)
    $env:MM_NOW = '2026-10-23T08:20:00+05:30'
    try {
        $real = Get-ChangeFreezeHold
        Check ($real.ClockIst -notlike '2026-10-23T08:20*') "MM_NOW without MM_TEST_CLOCK=1 must be ignored (got $($real.ClockIst))"
    } finally { Remove-Item Env:\MM_NOW -ErrorAction SilentlyContinue }
    # T-3802 review S1: -Now outside tests is ignored too (it could lift the collector's refusal in production)
    $realNow = Get-ChangeFreezeHold -Now '2026-10-24T12:00:00+05:30'
    Check ($realNow.ClockIst -notlike '2026-10-24T12:00*') "-Now without MM_TEST_CLOCK=1 must be ignored (got $($realNow.ClockIst))"
    $realFeed = Get-CollectorDeployHold -Now '2026-10-24T12:00:00+05:30'
    Check ($realFeed.ClockIst -notlike '2026-10-24T12:00*') "the collector's hold must ignore -Now without MM_TEST_CLOCK=1 (got $($realFeed.ClockIst))"

    # every gate and deploy entry asks the one hold; none carries the window as a literal any more
    $entries = @('scripts\mm.ps1', 'deploy\docker\Run-Docker.ps1', 'deploy\docker\Migrate-ToVolumes.ps1', 'deploy\docker\Volume-Copy.ps1')
    foreach ($e in $entries) {
        $text = Get-Content -LiteralPath (Join-Path $root $e) -Raw
        Check ($text -match 'Get-ChangeFreezeHold') "$e must call Get-ChangeFreezeHold"
        Check ($text -notmatch "-Start '08:15'" -and $text -notmatch "\[TimeSpan\]'08:15'") "$e must not carry the freeze start as a literal"
    }
} finally { Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue }
if ($failures) { $failures | ForEach-Object { Write-Output "FAIL $_" }; Write-Output "T-1521 change-freeze hold: $($failures.Count) check(s) wrong"; exit 1 }
Write-Output 'T-1521 change-freeze hold: all checks right'
