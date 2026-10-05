#Requires -Version 5.1
<#
.SYNOPSIS
  One click: build this machine's replay and backtest data (replay universe bars, 1-minute history, backtest stats)
  from its own Kite login. This is what the readiness warning "replay universe bars / 1-minute history missing"
  asks for; you never type `marketmind data bootstrap` yourself.
  - Checks the Kite login through MarketMind's status endpoint and says plainly if you are not logged in.
  - Change freeze (deploy/ops.conf, same as Update): refused on a trading day inside the freeze window, because the
    build shares the live session's Kite limits. A real need: -Force -Reason "why" (typed, 10+ characters, logged).
  - Runs `marketmind data bootstrap --now` inside WSL (the after-close batch once; it catches up every missed
    session), shows progress while it runs, then shows what the machine has.
  Ends with one line: BUILD MARKETMIND DATA: OK|FAILED - reason. Exit 0 ok, 1 failed, 2 not logged in / not running, 3 refused.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Yes, [switch]$Force, [string]$Reason = '', [switch]$DryRun)
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  Build MarketMind data`n" -ForegroundColor White
$gate = Invoke-MmFreezeGate -Root $root -Action 'Build MarketMind Data' -Force:$Force -Reason $Reason -NonInteractive:$Yes
if (-not $gate.Allowed) {
  Write-Host '  Run it after the market closes (the evening release window), or for a real need: Build-MarketMindData.ps1 -Force -Reason "why"' -ForegroundColor Yellow
  Write-MmFinal 'BUILD MARKETMIND DATA' $false 'refused inside the market-hours freeze; run it after 15:45 IST'
  Done 3
}

Write-Host '  Checking the Kite login on this machine ...'
$login = Get-MmKiteLogin
if ($null -eq $login) {
  Write-MmFinal 'BUILD MARKETMIND DATA' $false 'MarketMind is not answering; double-click MarketMind first, then run this again'
  Done 2
}
if (-not $login) {
  Write-Host '  You are not logged in to Kite on this machine today.' -ForegroundColor Yellow
  Write-Host '  Open MIA (http://127.0.0.1:3000), Settings, Connect Zerodha, log in, then run this again.' -ForegroundColor Yellow
  Write-MmFinal 'BUILD MARKETMIND DATA' $false 'not logged in to Kite'
  Done 2
}
Write-Host '  Kite login: valid.' -ForegroundColor Green

Write-Host "`n  What this machine has now:" -ForegroundColor Cyan
Invoke-MmRoot $Distro @('data', 'status')
if ($DryRun) { Write-MmFinal 'BUILD MARKETMIND DATA' $true 'dry run: nothing was built'; Done 0 }

Write-Host "`n  Building (this can take 10 to 40 minutes; leave this window open) ..." -ForegroundColor Cyan
$job = Start-Job -ScriptBlock {
  param($d)
  & wsl.exe -d $d -u root -- marketmind data bootstrap --now 2>&1
  "EXITCODE:$LASTEXITCODE"
} -ArgumentList $Distro
$started = Get-Date
while ($job.State -eq 'Running') {
  Start-Sleep -Seconds 20
  $mins = [int]((Get-Date) - $started).TotalMinutes
  $last = (& wsl.exe -d $Distro -u root -- journalctl -u mia-batches --since '-30min' --no-pager -o cat 2>$null | Select-Object -Last 1)
  if (-not $last) { $last = 'working' }
  Write-Host ("  ... {0} min: {1}" -f $mins, ([string]$last).Trim())
}
$lines = @(Receive-Job $job)
Remove-Job $job -Force
$code = 1
foreach ($l in $lines) {
  if ("$l" -match '^EXITCODE:(\d+)$') { $code = [int]$Matches[1] } else { Write-Host "  $l" }
}
if ($code -eq 0) { Write-MmFinal 'BUILD MARKETMIND DATA' $true 'data built; the readiness warnings clear on the next Update or Morning Check' }
else { Write-MmFinal 'BUILD MARKETMIND DATA' $false "the build did not complete (exit $code); the lines above say which job failed; run it again after the next close, it resumes" }
Done $(if ($code -eq 0) { 0 } else { 1 })
