#Requires -Version 5.1
# T-1130 / T-3802 (owner 17 Nov 2026: only the collector deploy is blocked in market hours): on a trading day inside the
# session hold (08:15-15:45 IST) Run-Docker refuses a whole-stack up/build/down and the collector (no override);
# named app services (jobs too) restart with a passed gate of the commit (T-1487: a -Service with no evidence, the 23 Oct
# fee655e6 path, is refused), market-data only with the owner's reason (T-2208); -AllowInSession needs -Reason.
# Holidays and after the close are free. The evidence rules themselves are tested by Test-DeployEvidence.ps1.
# Fixed clocks via -Now; a fake -Ref stops every allowed case right after the hold, so nothing is built or deployed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerCaptureHold.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$rd = Join-Path $PSScriptRoot '..\Run-Docker.ps1'
$session = '2026-10-21T10:00:00+05:30'
$cases = @(
    @{n = 'full up in session'; p = @{Action = 'up'; Now = $session}; refused = $true},
    @{n = 'full build in session'; p = @{Action = 'build'; Now = $session}; refused = $true},
    @{n = 'down in session'; p = @{Action = 'down'; Now = $session}; refused = $true},
    @{n = 'collector in session'; p = @{Action = 'up'; Service = @('collector'); Now = $session}; refused = $true},
    @{n = 'web and jobs in session, no gate for the commit'; p = @{Action = 'up'; Service = @('web', 'jobs'); Now = $session}; refused = $true; rule = 'T-1487'},
    @{n = 'web, ideas and jobs in session with the owner override'; p = @{Action = 'up'; Service = @('web', 'ideas', 'jobs'); Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $false},
    @{n = 'market-data with the owner override (it lifts the service rule, as before)'; p = @{Action = 'up'; Service = @('market-data'); Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $false},
    @{n = 'market-data with the override and the owner reason'; p = @{Action = 'up'; Service = @('market-data'); Now = $session; AllowInSession = $true; Reason = 'owner: test'; EmergencyReason = 'owner: OI frozen'}; refused = $false},
    @{n = 'direct -Service web in session (no gate)'; p = @{Action = 'up'; Service = @('web'); Now = $session}; refused = $true},
    @{n = 'direct -Service ideas at 11:00'; p = @{Action = 'up'; Service = @('ideas'); Now = '2026-10-21T11:00:00+05:30'}; refused = $true},
    @{n = 'direct -Service ideas at 08:15 (freeze starts)'; p = @{Action = 'up'; Service = @('ideas'); Now = '2026-10-21T08:15:00+05:30'}; refused = $true},
    @{n = 'override without a reason'; p = @{Action = 'up'; Now = $session; AllowInSession = $true}; refused = $true},
    @{n = 'override with a reason'; p = @{Action = 'up'; Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $false},
    @{n = 'full up at 08:14'; p = @{Action = 'up'; Now = '2026-10-21T08:14:00+05:30'}; refused = $false},
    @{n = '-Service ideas at 08:14'; p = @{Action = 'up'; Service = @('ideas'); Now = '2026-10-21T08:14:00+05:30'}; refused = $false},
    @{n = 'full up at 15:45'; p = @{Action = 'up'; Now = '2026-10-21T15:45:00+05:30'}; refused = $false},
    @{n = 'full up on holiday 20 Oct'; p = @{Action = 'up'; Now = '2026-10-20T10:00:00+05:30'}; refused = $false},
    @{n = 'full up on Saturday'; p = @{Action = 'up'; Now = '2026-10-24T10:00:00+05:30'}; refused = $false},
    # T-2123: the collector's own project changes only off-market, with no override (deploy collector)
    @{n = 'collector (feed-up) in session'; p = @{Action = 'feed-up'; Now = $session}; refused = $true},
    @{n = 'collector (feed-up) in session with the owner override'; p = @{Action = 'feed-up'; Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $true},
    @{n = 'collector (feed-up) at 08:15'; p = @{Action = 'feed-up'; Now = '2026-10-21T08:15:00+05:30'}; refused = $true},
    @{n = 'collector (feed-up) under a test clock (second review: never), at 15:45'; p = @{Action = 'feed-up'; Now = '2026-10-21T15:45:00+05:30'}; refused = $true; rule = 'T-2123'},
    @{n = 'collector (feed-up) under a test clock (second review: never), on Saturday'; p = @{Action = 'feed-up'; Now = '2026-10-24T10:00:00+05:30'}; refused = $true; rule = 'T-2123'},
    @{n = 'collector named in an app up, off-market'; p = @{Action = 'up'; Service = @('collector'); Now = '2026-10-24T10:00:00+05:30'}; refused = $true},
    # the one dated exception (owner, 7 Nov 2026, deploy\ops.conf COLLECTOR_SESSION_DEPLOY_ON): Muhurat Sun 8 Nov only,
    # emptied after the day (T-3159), so that date is refused like any other; the allowed path is tested in Python
    # (tests/ops/test_t2123_collector_isolation.py, with the value injected)
    @{n = 'collector (feed-up) on the former exception date, now emptied'; p = @{Action = 'feed-up'; Now = '2026-11-08T14:30:00+05:30'}; refused = $true},
    @{n = 'collector (feed-up) the session day after the exception date'; p = @{Action = 'feed-up'; Now = '2026-11-09T10:00:00+05:30'}; refused = $true},
    @{n = 'collector rest (feed-down) on the exception date stays refused'; p = @{Action = 'feed-down'; Now = '2026-11-08T14:30:00+05:30'}; refused = $true},
    @{n = 'collector in an app up on the exception date stays refused'; p = @{Action = 'up'; Service = @('collector'); Now = '2026-11-08T14:30:00+05:30'}; refused = $true},
    # T-2344: the collector's own rest (feed-down) is never inside the freeze, with no override
    @{n = 'collector rest (feed-down) in session'; p = @{Action = 'feed-down'; Now = $session}; refused = $true},
    @{n = 'collector rest (feed-down) in session with the owner override'; p = @{Action = 'feed-down'; Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $true},
    @{n = 'collector rest (feed-down) at 16:30'; p = @{Action = 'feed-down'; Now = '2026-10-21T16:30:00+05:30'}; refused = $false},
    # T-2208: market-data needs the owner's reason first; with it, the gate rule still applies (the fake -Ref has no gate,
    # so those are refused by the evidence rule); never the collector
    @{n = 'market-data in session'; p = @{Action = 'up'; Service = @('market-data'); Now = $session}; refused = $true; rule = 'T-2208'},
    @{n = 'market-data + web in session, no reason'; p = @{Action = 'up'; Service = @('market-data', 'web'); Now = $session}; refused = $true; rule = 'T-2208'},
    @{n = 'market-data in session with the owner reason, no gate'; p = @{Action = 'up'; Service = @('market-data'); Now = $session; EmergencyReason = 'owner: OI frozen'}; refused = $true; rule = 'T-1487'},
    @{n = 'jobs in session with the owner reason, no gate'; p = @{Action = 'up'; Service = @('jobs'); Now = $session; EmergencyReason = 'owner: OI frozen'}; refused = $true; rule = 'T-1487'},
    @{n = 'market-data + web in session with the owner reason, no gate'; p = @{Action = 'up'; Service = @('market-data', 'web'); Now = $session; EmergencyReason = 'owner: OI frozen'}; refused = $true; rule = 'T-1487'},
    @{n = 'collector in session with the owner reason'; p = @{Action = 'up'; Service = @('collector'); Now = $session; EmergencyReason = 'owner: OI frozen'}; refused = $true; rule = 'T-2123'},
    @{n = 'collector (feed-up) in session with the owner reason'; p = @{Action = 'feed-up'; Now = $session; EmergencyReason = 'owner: OI frozen'}; refused = $true; rule = 'T-2123'}
)
# 24 Oct: an allowed case reaches the T-897 lock before the fake -Ref stops it. Without its own lock name it took the
# machine-wide one and, while the 04:30 nightly snapshot held it, waited 30 min per case (the gate's 300 s timeout cut
# the run after 'override without a reason'). Every case uses a test-only lock with a short wait instead.
$lockName = "Global\MarketMind-RunDocker-t1130-test-$PID"
if ($lockName -eq 'Global\MarketMind-RunDocker') { throw 'the test must never use the machine-wide Run-Docker lock' }
$lockArgs = @{LockName = $lockName; LockWaitMinutes = 0.02}
$bad = 0
foreach ($c in $cases) {
    $p = $c.p
    $refused = $false
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $msg = ''
    try { & $rd @p @lockArgs -Ref 'not-a-commit-t1130' *> $null } catch { $msg = $_.Exception.Message; $refused = ($msg -like 'T-1130*') -or ($msg -like 'T-1487*') -or ($msg -like 'T-2123*') -or ($msg -like 'T-2344*') -or ($msg -like 'T-2208*') -or ($msg -like 'T-3802*') }
    $ok = ($refused -eq $c.refused) -and ($sw.Elapsed.TotalSeconds -lt 20) -and (-not $c.rule -or $msg -like "$($c.rule)*")
    if (-not $ok) { $bad++ }
    Write-Output ("{0} {1}: {2} ({3:N1} s)" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $c.n, $(if ($refused) { 'refused' } else { 'allowed' }), $sw.Elapsed.TotalSeconds)
}
# T-2208: a market-data up names only market-data and leaves the collector's own project untouched
$dry = "$(& $rd -Action up -Service @('market-data') -EmergencyReason 'owner: OI frozen' -Ref HEAD -DryRun 6>&1 *>&1)"
$ok = $dry -match 'DRY RUN up [0-9a-f]{8} \(market-data\):' -and $dry -match 'untouched: collector \(project [a-z-]+-feed\)'
if (-not $ok) { $bad++ }
Write-Output ("{0} market-data up: the collector project untouched ({1})" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $dry.Trim())
# the allowed cases really go through the given lock: while another process holds it, an allowed up is refused by T-897
# within the short wait (so no case can fall back to, or wait on, the machine-wide lock)
# (a second test-only name: this process already owns the first one, a mutex is re-entrant for its owner thread)
$heldName = "$lockName-held"
$lockFile = Join-Path $PSScriptRoot '..\RunDockerLock.ps1'
$ready = Join-Path ([System.IO.Path]::GetTempPath()) "mm-t1130-lock-$PID.ready"
Remove-Item -LiteralPath $ready -Force -ErrorAction SilentlyContinue
$holder = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-Command',
    ". '$lockFile'; `$l = Enter-RunDockerLock -Action holder -WaitMinutes 0.05 -Name '$heldName'; Set-Content -LiteralPath '$ready' -Value ok; Start-Sleep -Seconds 30")
try {
    $deadline = (Get-Date).AddSeconds(20)
    while (-not (Test-Path -LiteralPath $ready) -and (Get-Date) -lt $deadline -and -not $holder.HasExited) { Start-Sleep -Milliseconds 100 }
    $msg = ''
    $rc = $null
    if (Test-Path -LiteralPath $ready) {
        # T-3796: the timed-out wait is Run-Docker's own exit code with one T-897 line (it was a thrown T-897 error)
        try { $msg = (& $rd -Action up -Now '2026-10-24T10:00:00+05:30' -LockName $heldName -LockWaitMinutes 0.02 -Ref 'not-a-commit-t1130' *>&1 | Out-String); $rc = $LASTEXITCODE } catch { $msg = $_.Exception.Message }
    } else { $msg = 'the lock holder never started' }
    $ok = ($rc -eq 75) -and ($msg -match 'LOCK WAIT TIMED OUT: T-897')
    if (-not $ok) { $bad++ }
    Write-Output ("{0} lock held by another process: {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $(if ($ok) { 'refused by T-897 (the test lock, not the machine lock)' } else { "not refused by T-897: $msg" }))
} finally {
    if (-not $holder.HasExited) { $holder.Kill() }
    $holder.WaitForExit()
    Remove-Item -LiteralPath $ready -Force -ErrorAction SilentlyContinue
}
# T-2123 (review 26 Oct #7): a production change under the test clock marker is refused before any lock or build
$env:MM_TEST_CLOCK = '1'
$msg = ''
try { & $rd -Action up -Now '2026-10-24T10:00:00+05:30' -Ref 'not-a-commit-t1130' *> $null } catch { $msg = $_.Exception.Message } finally { Remove-Item Env:\MM_TEST_CLOCK -ErrorAction SilentlyContinue }
$ok = $msg -like 'T-2123: MM_TEST_CLOCK=1*'
if (-not $ok) { $bad++ }
Write-Output ("{0} production up under MM_TEST_CLOCK=1: {1}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $(if ($ok) { 'refused' } else { "not refused: $msg" }))
# T-3802 review S1: -Now outside tests (no MM_TEST_CLOCK=1) is refused: it could lift the collector's own refusal
foreach ($act in @('feed-up', 'up')) {
    $msg = ''
    try { & $rd -Action $act -Now '2026-10-24T10:00:00+05:30' -Ref 'not-a-commit-t1130' @lockArgs *> $null } catch { $msg = $_.Exception.Message }
    $ok = $msg -like 'T-3802: -Now is a test clock*'
    if (-not $ok) { $bad++ }
    Write-Output ("{0} {1} with -Now outside tests: {2}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $act, $(if ($ok) { 'refused' } else { "not refused: $msg" }))
}
if ($bad) { Write-Output "T-1130/T-1487 market-hours hold: $bad case(s) wrong"; exit 1 }
Write-Output 'T-1130/T-1487 market-hours hold: all cases right'
