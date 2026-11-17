# T-907: snapshot retention keeps the newest verified copy and deletes older ones only after a verified run. Works only
# in a fresh temp folder and with a test-only lock name: it never touches local-data\snapshots or blocks a real deploy.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-SnapshotRetention.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
$script = (Resolve-Path (Join-Path $PSScriptRoot '..\Snapshot-Retention.ps1')).Path
. (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')
$lockName = "Global\MarketMind-RunDocker-t907-test-$PID"
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t907-" + [guid]::NewGuid().ToString('N'))
$failures = @()
$clock = '2026-10-18T16:30:00Z'   # T-1003: Sunday 22:00 IST, outside any hold, so the cases below do not depend on the real clock
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

function New-Case([string]$Name) {
    $root = Join-Path $base "$Name\snapshots"
    New-Item -ItemType Directory -Path $root -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $root 'nightly.jsonl') -Value '{"ok":true}'
    New-Item -ItemType Directory -Path (Join-Path $root 'restore-drill-20261001-220000') -Force | Out-Null
    return $root
}
function New-Snap([string]$Root, [string]$Stamp, [switch]$Complete, [switch]$Drill) {
    $dir = Join-Path $Root $Stamp
    New-Item -ItemType Directory -Path (Join-Path $dir 'data') -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $dir 'data\orchestrator.sqlite3') -Value ('x' * 100)
    if ($Complete) { Set-Content -LiteralPath (Join-Path $dir 'COMPLETE') -Value 'done' }
    if ($Drill) { Set-Content -LiteralPath (Join-Path $dir 'DRILL_OK') -Value '{"ok": true}' }
}
function Invoke-Retention([string]$Root, [string[]]$Extra = @(), [switch]$NoExternalCopy) {
    if ($Extra -notcontains '-Now') { $Extra = @('-Now', $script:clock) + $Extra }
    # T-3028: a temp external drive folder; unless -NoExternalCopy every snapshot has its verified copy there
    $ext = Join-Path (Split-Path -Parent $Root) 'external'
    New-Item -ItemType Directory -Path $ext -Force | Out-Null
    if (-not $NoExternalCopy) {
        foreach ($s in @(Get-Stamps $Root)) {
            $copy = Join-Path $ext "$env:COMPUTERNAME-snapshot-$s"
            New-Item -ItemType Directory -Path $copy -Force | Out-Null
            Set-Content -LiteralPath (Join-Path $copy 'COPIED_FROM') -Value (Join-Path $Root $s)
        }
    }
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File $script -SnapshotRoot $Root -LockName $lockName -LockWaitMinutes 0.02 -External $ext @Extra 2>&1 | ForEach-Object { "$_" }
    return @{ Exit = $LASTEXITCODE; Out = ($out -join "`n") }
}
function Get-Stamps([string]$Root) { @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object Name -match '^\d{8}-\d{6}$' | ForEach-Object Name | Sort-Object) }
function Get-Log([string]$Root) { @(Get-Content -LiteralPath (Join-Path $Root 'retention.jsonl') | ForEach-Object { $_ | ConvertFrom-Json }) }

try {
    # 1. newest not verified (COMPLETE but no DRILL_OK) -> nothing deleted
    $r = New-Case 'unverified'
    New-Snap $r '20261015-220003' -Complete -Drill
    New-Snap $r '20261016-220001' -Complete -Drill
    New-Snap $r '20261017-220002' -Complete
    $res = Invoke-Retention $r
    Check ($res.Exit -eq 0) "unverified newest: exit $($res.Exit) $($res.Out)"
    Check ((Get-Stamps $r).Count -eq 3) 'unverified newest: a snapshot was deleted'
    Check ((Get-Log $r)[-1].detail -match 'not verified') 'unverified newest: the summary does not say why nothing was deleted'

    # 2. newest verified, keep=1 (default) -> exactly one left: the newest; other entries untouched
    $r = New-Case 'keep1'
    New-Snap $r '20261014-220000' -Complete              # an older partial run
    New-Snap $r '20261015-220003' -Complete -Drill
    New-Snap $r '20261016-220001'                        # an older unfinished run
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r
    Check ($res.Exit -eq 0) "keep=1: exit $($res.Exit) $($res.Out)"
    $left = @(Get-Stamps $r)
    Check (($left.Count -eq 1) -and ($left[0] -eq '20261017-220002')) "keep=1: left $($left -join ',')"
    Check (Test-Path -LiteralPath (Join-Path $r 'nightly.jsonl')) 'keep=1: nightly.jsonl was touched'
    Check (Test-Path -LiteralPath (Join-Path $r 'restore-drill-20261001-220000')) 'keep=1: a restore-drill folder was touched'
    $log = Get-Log $r
    Check (@($log | Where-Object event -eq 'delete').Count -eq 3) 'keep=1: not every deletion was logged'
    Check ($log[-1].ok -eq $true -and $log[-1].freed_bytes -gt 0) 'keep=1: the summary is not ok or freed nothing'

    # 2b. T-3028: the newest verified snapshot has no verified copy on the external drive -> nothing deleted, said why
    $r = New-Case 'no-external-copy'
    New-Snap $r '20261016-220001' -Complete -Drill
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r -NoExternalCopy
    $last = (Get-Log $r)[-1]
    Check (($res.Exit -eq 0) -and ((Get-Stamps $r).Count -eq 2)) "no external copy: deleted on D: (exit $($res.Exit))"
    Check ($last.detail -match 'external drive' -and @($last.kept_no_external_copy) -contains '20261016-220001') "no external copy: $($last | ConvertTo-Json -Compress)"

    # 2c. owner 16 Nov 2026: the newest has no copy but an older one has: the newest 2 stay (BACKUP_KEEP_NO_EXTERNAL) and
    # a snapshot at or before the copied one goes (until then nothing at all was deleted in this state)
    $r = New-Case 'older-copy'
    foreach ($s in @('20261014-220000', '20261015-220000', '20261016-220001', '20261017-220002')) { New-Snap $r $s -Complete -Drill }
    $ext = Join-Path (Split-Path -Parent $r) 'external'
    New-Item -ItemType Directory -Path (Join-Path $ext "$env:COMPUTERNAME-snapshot-20261015-220000") -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $ext "$env:COMPUTERNAME-snapshot-20261015-220000\COPIED_FROM") -Value 'x'
    $res = Invoke-Retention $r -NoExternalCopy
    Check (($res.Exit -eq 0) -and ((Get-Stamps $r) -join ',') -eq '20261016-220001,20261017-220002') "older copy: the newest 2 stay, the covered ones go ($((Get-Stamps $r) -join ','), exit $($res.Exit))"

    # 2d. 16 Nov 2026: the snapshots were moved to the external drive by hand: none left on D:. A finished one with its
    # receipt (DRILL_OK or COPIED_FROM) is "kept on the external drive"; one without a receipt is not counted
    $r = New-Case 'external-only'
    $ext = Join-Path (Split-Path -Parent $r) 'external'
    foreach ($s in @(@('20261115-043005', 'DRILL_OK'), @('20261116-043003', ''), @('20261114-043004', 'COPIED_FROM'))) {
        $dir = Join-Path $ext "$env:COMPUTERNAME-snapshot-$($s[0])"; New-Item -ItemType Directory -Path $dir -Force | Out-Null
        Set-Content -LiteralPath (Join-Path $dir 'COMPLETE') -Value 'done'
        if ($s[1]) { Set-Content -LiteralPath (Join-Path $dir $s[1]) -Value 'x' }
    }
    $res = Invoke-Retention $r -NoExternalCopy
    $sum = @(Get-Log $r | Where-Object { $_.event -eq 'summary' })[-1]
    Check ($res.Exit -eq 0 -and $sum.ok -eq $true -and (@($sum.kept_external) -join ',') -eq '20261114-043004,20261115-043005' -and $sum.detail -match 'kept on the external drive only: 20261115-043005 and 1 older') "a snapshot only on the external drive reads as kept there ($($sum | ConvertTo-Json -Compress))"

    # 3. keep=2 -> the two newest verified copies stay (and the unverified folder between them)
    $r = New-Case 'keep2'
    New-Snap $r '20261014-220000' -Complete -Drill
    New-Snap $r '20261015-220003' -Complete -Drill
    New-Snap $r '20261016-220001' -Complete
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r @('-Keep', '2')
    $left = @(Get-Stamps $r)
    Check (($res.Exit -eq 0) -and (($left -join ',') -eq '20261015-220003,20261016-220001,20261017-220002')) "keep=2: left $($left -join ',') exit $($res.Exit)"

    # 4. dry run -> nothing deleted, would_delete logged
    $r = New-Case 'dryrun'
    New-Snap $r '20261016-220001' -Complete -Drill
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r @('-DryRun')
    Check (($res.Exit -eq 0) -and ((Get-Stamps $r).Count -eq 2)) 'dry run: something was deleted'
    Check (@(Get-Log $r | Where-Object event -eq 'would_delete').Count -eq 1) 'dry run: the would-be deletion was not logged'

    # 5. links: a snapshot-named junction to a folder outside the root, and an old snapshot holding a junction to it
    $r = New-Case 'links'
    $outside = Join-Path $base 'links\outside'
    New-Item -ItemType Directory -Path $outside -Force | Out-Null
    Set-Content -LiteralPath (Join-Path $outside 'precious.txt') -Value 'keep me'
    New-Item -ItemType Junction -Path (Join-Path $r '20200101-000000') -Target $outside | Out-Null
    New-Snap $r '20200102-000000' -Complete -Drill
    New-Item -ItemType Junction -Path (Join-Path $r '20200102-000000\data\link') -Target $outside | Out-Null
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r
    Check ($res.Exit -ne 0) 'links: a refusal did not fail the run'
    Check (Test-Path -LiteralPath (Join-Path $outside 'precious.txt')) 'links: a file OUTSIDE the snapshot root was deleted'
    Check (Test-Path -LiteralPath (Join-Path $r '20200101-000000')) 'links: the junction itself was removed'
    Check (Test-Path -LiteralPath (Join-Path $r '20200102-000000\data\orchestrator.sqlite3')) 'links: a folder holding a junction was deleted'
    Check (@(Get-Log $r | Where-Object event -eq 'refuse').Count -eq 2) 'links: the refusals were not logged'

    # 6. path check: only a direct child of the root counts as inside. Dot-sourced in a child scope: dot-sourcing the
    # script binds its param defaults into the caller's scope, and $LockName = 'Global\MarketMind-RunDocker' replaced
    # this test's $lockName (PowerShell names ignore case), so case 7 took the machine-wide lock and failed whenever a
    # real snapshot or deploy held it (24 Oct, the 04:30 nightly snapshot during the release gate).
    & {
        . $script
        $r = Join-Path $base 'paths\snapshots'
        Check (Test-InsideRoot $r (Join-Path $r '20261017-220002')) 'paths: a direct child was refused'
        Check (-not (Test-InsideRoot $r (Join-Path $r '..\outside'))) 'paths: ..\outside counted as inside'
        Check (-not (Test-InsideRoot $r (Join-Path $r '..\snapshots-evil\20261017-220002'))) 'paths: a sibling with the same prefix counted as inside'
        Check (-not (Test-InsideRoot $r $r)) 'paths: the root itself counted as inside'
        Check (-not (Test-InsideRoot $r (Join-Path $r '20261017-220002\data'))) 'paths: a grandchild counted as a snapshot folder'
    }
    if ($lockName -ne "Global\MarketMind-RunDocker-t907-test-$PID") { throw "the test lock name changed to '$lockName'; the test must never use the machine-wide Run-Docker lock" }

    # 7. the Run-Docker lock is held (a snapshot or deploy is running) -> refuses, nothing deleted
    $r = New-Case 'locked'
    New-Snap $r '20261016-220001' -Complete -Drill
    New-Snap $r '20261017-220002' -Complete -Drill
    $held = Enter-RunDockerLock -Action 'test-holder' -WaitMinutes 0.05 -Name $lockName
    try { $res = Invoke-Retention $r } finally { $held.ReleaseMutex(); $held.Dispose() }
    Check (($res.Exit -ne 0) -and ((Get-Stamps $r).Count -eq 2)) "locked: ran in parallel with the lock holder (exit $($res.Exit))"
    Check ((Get-Log $r)[-1].detail -match 'T-897') 'locked: the summary does not name the lock'

    # 8. T-1003: started on a trading day inside 08:45-15:45 IST (late wake) -> skipped, nothing deleted, logged
    $r = New-Case 'market-hours'
    New-Snap $r '20261016-220001' -Complete -Drill
    New-Snap $r '20261017-220002' -Complete -Drill
    $res = Invoke-Retention $r @('-Now', '2026-10-19T04:30:00Z')   # Monday 10:00 IST (a trading day)
    Check (($res.Exit -eq 0) -and ((Get-Stamps $r).Count -eq 2)) "market-hours: deleted during the session (exit $($res.Exit))"
    Check ((Get-Log $r)[-1].event -eq 'skipped') 'market-hours: no skipped line in retention.jsonl'
    # the same files after the close: the older copy goes
    $res = Invoke-Retention $r @('-Now', '2026-10-19T10:30:00Z')   # Monday 16:00 IST
    Check ((Get-Stamps $r).Count -eq 1) "market-hours: after the close the older copy was not deleted (exit $($res.Exit))"
} finally {
    # remove the test's own junctions first (link only), then its temp folder
    Get-ChildItem -LiteralPath $base -Recurse -Force -Attributes ReparsePoint -ErrorAction SilentlyContinue |
        ForEach-Object { [System.IO.Directory]::Delete($_.FullName) }
    if (Test-Path -LiteralPath $base) { Remove-Item -LiteralPath $base -Recurse -Force }
}
if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: retention deletes only after a verified newest snapshot, keeps -Keep copies, refuses links and outside paths, logs, dry-runs and waits for the lock' -ForegroundColor Green
