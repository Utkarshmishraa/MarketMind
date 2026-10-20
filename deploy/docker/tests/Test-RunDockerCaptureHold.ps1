#Requires -Version 5.1
# T-1130: Run-Docker refuses, on a trading day 08:45-15:45 IST, a full up/build/down and any rebuild of the capture
# services (signal-engine, scheduler); one other service may be hotfixed; holidays and after the close are free.
# Fixed clocks via -Now; a fake -Ref stops every allowed case right after the hold, so nothing is built or deployed.
#   powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-RunDockerCaptureHold.ps1
$rd = Join-Path $PSScriptRoot '..\Run-Docker.ps1'
$session = '2026-10-21T10:00:00+05:30'
$cases = @(
    @{n = 'full up in session'; p = @{Action = 'up'; Now = $session}; refused = $true},
    @{n = 'full build in session'; p = @{Action = 'build'; Now = $session}; refused = $true},
    @{n = 'down in session'; p = @{Action = 'down'; Now = $session}; refused = $true},
    @{n = 'signal-engine in session'; p = @{Action = 'up'; Service = @('signal-engine'); Now = $session}; refused = $true},
    @{n = 'scheduler in session'; p = @{Action = 'up'; Service = @('client', 'scheduler'); Now = $session}; refused = $true},
    @{n = 'client hotfix in session'; p = @{Action = 'up'; Service = @('client'); Now = $session}; refused = $false},
    @{n = 'override in session'; p = @{Action = 'up'; Now = $session; AllowInSession = $true}; refused = $false},
    @{n = 'full up at 08:44'; p = @{Action = 'up'; Now = '2026-10-21T08:44:00+05:30'}; refused = $false},
    @{n = 'full up at 15:45'; p = @{Action = 'up'; Now = '2026-10-21T15:45:00+05:30'}; refused = $false},
    @{n = 'full up on holiday 20 Oct'; p = @{Action = 'up'; Now = '2026-10-20T10:00:00+05:30'}; refused = $false},
    @{n = 'full up on Saturday'; p = @{Action = 'up'; Now = '2026-10-24T10:00:00+05:30'}; refused = $false}
)
$bad = 0
foreach ($c in $cases) {
    $p = $c.p
    $refused = $false
    try { & $rd @p -Ref 'not-a-commit-t1130' *> $null } catch { $refused = $_.Exception.Message -like 'T-1130*' }
    $ok = $refused -eq $c.refused
    if (-not $ok) { $bad++ }
    Write-Output ("{0} {1}: {2}" -f $(if ($ok) { 'ok  ' } else { 'FAIL' }), $c.n, $(if ($refused) { 'refused' } else { 'allowed' }))
}
if ($bad) { Write-Output "T-1130 capture hold: $bad case(s) wrong"; exit 1 }
Write-Output 'T-1130 capture hold: all cases right'
