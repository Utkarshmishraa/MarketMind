#Requires -Version 5.1
<#
.SYNOPSIS
  One click: choose how the signal engine behaves on this machine - observe or submit - with a small chooser.
    observe  the engine records and shows signals only (default, safe).
    submit   each signal becomes an UNPROVEN idea you approve. Needs the typed word SUBMIT and shows the replay
             evidence warning first (about 28 signals a day, no edge shown: docs/reviews/2026-10/08-signal-engine-replay.md).
  Runs `marketmind engine mode ...` inside WSL; the mode is stored OUTSIDE git (/etc/mia/signal_engine.override.yaml) so
  updates never change it, and only mia-collector restarts. Change freeze (deploy/ops.conf): refused on a trading day
  08:30-15:45 IST unless -Force -Reason "why" (typed, 10+ characters, logged as an incident).
  -Mode observe|submit|status skips the chooser. Ends with one line: SIGNAL ENGINE MODE: ...
  Exit 0 ok, 2 not confirmed/usage, 3 refused by the freeze, 1 failed.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [ValidateSet('', 'observe', 'submit', 'status')][string]$Mode = '', [string]$Confirm = '',
      [switch]$Yes, [switch]$Force, [string]$Reason = '', [switch]$DryRun)
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  Signal engine mode`n" -ForegroundColor White
if (-not (Test-MmCommand $Distro 'engine mode')) {
  Write-MmFinal 'SIGNAL ENGINE MODE' $false 'the MarketMind release deployed on this machine is older than this icon; double-click Update MarketMind first'
  Done 2
}
Invoke-MmRoot $Distro @('engine', 'mode', 'status')
if ($Mode -eq '') {
  if ($Yes) { $Mode = 'status' }
  else {
    Write-Host "`n  What do you want?   [1] observe (safe)   [2] submit (ideas for you to approve)   [3] just show the state (default)" -ForegroundColor Cyan
    $choice = Read-Host '  Type 1, 2 or 3'
    $Mode = switch ($choice.Trim()) { '1' { 'observe' } '2' { 'submit' } default { 'status' } }
  }
}
if ($Mode -eq 'status') { Write-MmFinal 'SIGNAL ENGINE MODE' $true 'status shown, nothing changed'; Done 0 }

$gate = Invoke-MmFreezeGate -Root $root -Action "Signal Engine Mode $Mode" -Force:$Force -Reason $Reason -NonInteractive:$Yes -SkipLog
if (-not $gate.Allowed) {
  Write-MmFinal 'SIGNAL ENGINE MODE' $false 'refused inside the market-hours freeze; change it after 15:45 IST (nothing was changed)'
  Done 3
}
$mmArgs = @('engine', 'mode', $Mode)
if ($DryRun) { $mmArgs += '--dry-run' }
if ($gate.ReasonB64) { $mmArgs += @('--force-reason-b64', $gate.ReasonB64) }

if ($Mode -eq 'submit') {
  # The engine prints the replay evidence warning itself; show it, then ask for the word.
  Invoke-MmRoot $Distro @('engine', 'mode', 'submit', '--dry-run')
  if ($Confirm -eq '') {
    if ($Yes) { Write-MmFinal 'SIGNAL ENGINE MODE' $false 'submit needs the word SUBMIT typed; nothing was changed'; Done 2 }
    $Confirm = Read-Host "`n  Type SUBMIT (capitals) to switch to submit, anything else cancels"
  }
  if ($Confirm -cne 'SUBMIT') { Write-MmFinal 'SIGNAL ENGINE MODE' $false 'cancelled: the word SUBMIT was not typed; mode unchanged'; Done 2 }
  $mmArgs += @('--confirm', 'SUBMIT')
}
Invoke-MmRoot $Distro $mmArgs
$code = $global:MmExit
if ($code -eq 0) { Write-MmFinal 'SIGNAL ENGINE MODE' $true "$($Mode.ToUpper()) (see the lines above for the engine state)" }
elseif ($code -eq 3) { Write-MmFinal 'SIGNAL ENGINE MODE' $false 'refused inside the market-hours freeze; nothing was changed' }
else { Write-MmFinal 'SIGNAL ENGINE MODE' $false "not changed (exit $code); the lines above say why" }
Done $(if ($code -eq 0) { 0 } else { 1 })
