#Requires -Version 5.1
# T-1130: Run-Docker refuses, on a trading day in the change freeze (08:15-15:45 IST, T-1487), a full up/build/down and
# any rebuild of the capture services (live-signals, jobs); holidays and after the close are free.
# T-1487: one other service only through scripts\mm.ps1 hotfix (its PASSED evidence for this SHA and service) or as a
# reuse rollback to a smoke-passed commit; a direct -Service (the 23 Oct fee655e6 path) is refused; -AllowInSession needs
# -Reason. The evidence rules themselves are tested by Test-DeployEvidence.ps1.
# Fixed clocks via -Now; a fake -Ref stops every allowed case right after the hold, so nothing is built or deployed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerCaptureHold.ps1
$rd = Join-Path $PSScriptRoot '..\Run-Docker.ps1'
$session = '2026-10-21T10:00:00+05:30'
$cases = @(
    @{n = 'full up in session'; p = @{Action = 'up'; Now = $session}; refused = $true},
    @{n = 'full build in session'; p = @{Action = 'build'; Now = $session}; refused = $true},
    @{n = 'down in session'; p = @{Action = 'down'; Now = $session}; refused = $true},
    @{n = 'live-signals in session'; p = @{Action = 'up'; Service = @('live-signals'); Now = $session}; refused = $true},
    @{n = 'jobs in session'; p = @{Action = 'up'; Service = @('web', 'jobs'); Now = $session}; refused = $true},
    @{n = 'direct -Service web in session (no hotfix evidence)'; p = @{Action = 'up'; Service = @('web'); Now = $session}; refused = $true},
    @{n = 'direct -Service decisions at 11:00'; p = @{Action = 'up'; Service = @('decisions'); Now = '2026-10-21T11:00:00+05:30'}; refused = $true},
    @{n = 'direct -Service decisions at 08:15 (freeze starts)'; p = @{Action = 'up'; Service = @('decisions'); Now = '2026-10-21T08:15:00+05:30'}; refused = $true},
    @{n = 'override without a reason'; p = @{Action = 'up'; Now = $session; AllowInSession = $true}; refused = $true},
    @{n = 'override with a reason'; p = @{Action = 'up'; Now = $session; AllowInSession = $true; Reason = 'owner: test'}; refused = $false},
    @{n = 'full up at 08:14'; p = @{Action = 'up'; Now = '2026-10-21T08:14:00+05:30'}; refused = $false},
    @{n = '-Service decisions at 08:14'; p = @{Action = 'up'; Service = @('decisions'); Now = '2026-10-21T08:14:00+05:30'}; refused = $false},
    @{n = 'full up at 15:45'; p = @{Action = 'up'; Now = '2026-10-21T15:45:00+05:30'}; refused = $false},
    @{n = 'full up on holiday 20 Oct'; p = @{Action = 'up'; Now = '2026-10-20T10:00:00+05:30'}; refused = $false},
    @{n = 'full up on Saturday'; p = @{Action = 'up'; Now = '2026-10-24T10:00:00+05:30'}; refused = $false}
)
$bad = 0
foreach ($c in $cases) {
    $p = $c.p
    $refused = $false
    try { & $rd @p -Ref 'not-a-commit-t1130' *> $null } catch { $refused = ($_.Exception.Message -like 'T-1130*') -or ($_.Exception.Message -like 'T-1487*') }
    $ok = $refused -eq $c.refused
    if (-not $ok) { $bad++ }
    Write-Output ("{0} {1}: {2}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $c.n, $(if ($refused) { 'refused' } else { 'allowed' }))
}
if ($bad) { Write-Output "T-1130/T-1487 market-hours hold: $bad case(s) wrong"; exit 1 }
Write-Output 'T-1130/T-1487 market-hours hold: all cases right'
