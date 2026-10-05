#Requires -Version 5.1
<#
.SYNOPSIS
  One click: run the fault drills (T-224) - kill, stop and freeze each required service, a database write-lock on a
  COPY, and the invalid-Kite check - and print PASS/FAIL with timings. Wraps scripts/fault-drill.sh inside WSL.
  Safety (no override for the first rule):
  - Refused on a trading day before FREEZE_END (15:45 IST, deploy/ops.conf): the drills stop and kill real services.
  - On a machine listed in deploy\live-machines.txt you must type the word DRILL first.
  The report is written to the incidents folder (%LOCALAPPDATA%\MarketMind\incidents, and /var/log/marketmind/incidents
  inside WSL; the drill's own copy stays in /var/log/marketmind/drills).
  Ends with one line: FAULT DRILLS: OK - ALL PASS, or FAILED - FAILURES / REFUSED ... Exit 0 all pass, 1 failures, 3 refused.
  -DryRun shows what would run and changes nothing.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Yes, [switch]$DryRun, [string]$Word = '', [string]$Only = '')
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  MarketMind fault drills`n" -ForegroundColor White
$conf = Get-MmConf $root
$ist = Get-MmIstNow $root
$trading = Test-MmTradingDay $ist.Date $conf $root
if ($trading -and $ist.TimeOfDay -lt [TimeSpan]$conf.FREEZE_END) {
  Write-Host "  Today is a trading day and it is $($ist.ToString('HH:mm')) IST. The drills stop real services, so they wait until after $($conf.FREEZE_END) IST." -ForegroundColor Red
  Write-MmFinal 'FAULT DRILLS' $false "REFUSED - trading day before $($conf.FREEZE_END) IST; run it this evening"
  Done 3
}
$live = Test-MmLiveMachine $root
$extra = @()
if ($live) {
  Write-Host "  This is the LIVE machine ($env:COMPUTERNAME). The drills restart real services; the watchdog heals them, but do this only if tomorrow's session is not at risk." -ForegroundColor Yellow
  if ($Word -eq '') { if ($Yes) { Write-MmFinal 'FAULT DRILLS' $false 'REFUSED - an unattended run on the live machine is not allowed'; Done 3 }; $Word = Read-Host '  Type DRILL to go on, anything else cancels' }
  if ($Word -cne 'DRILL') { Write-MmFinal 'FAULT DRILLS' $false 'REFUSED - the word DRILL was not typed; nothing was changed'; Done 3 }
  $extra += '--i-know'
}
if ($Only) { $extra += @('--only', $Only) }
if ($DryRun) { $extra += '--dry-run' }

if (-not (Test-MmCommand $Distro 'drill')) {
  Write-MmFinal 'FAULT DRILLS' $false 'the MarketMind release deployed on this machine is older than this icon; double-click Update MarketMind first'
  Done 2
}
Write-Host "  Running the drills (about 10 to 20 minutes; leave this window open) ...`n" -ForegroundColor Cyan
$out = & wsl.exe -d $Distro -u root -- marketmind drill @extra
$code = $LASTEXITCODE
$text = ($out | ForEach-Object { "$_" }) -join "`n"
$out | ForEach-Object { Write-Host "  $_" }

if (-not $DryRun -and $code -ne 3) {
  try {
    $dir = Join-Path $env:LOCALAPPDATA 'MarketMind\incidents'
    New-Item -ItemType Directory -Force $dir | Out-Null
    $file = Join-Path $dir ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-fault-drill.md')
    Set-Content -Path $file -Value $text -Encoding UTF8
    Write-Host "`n  Report saved: $file" -ForegroundColor Gray
    & wsl.exe -d $Distro -u root -- bash -c 'f=$(ls -1t /var/log/marketmind/drills/drill-*.md 2>/dev/null | head -1); if [ -n "$f" ]; then install -d /var/log/marketmind/incidents; cp "$f" /var/log/marketmind/incidents/$(date +%Y%m%d-%H%M%S)-fault-drill.md; fi' | Out-Null
  } catch { Write-Host "  Could not save the report copy: $($_.Exception.Message)" -ForegroundColor Yellow }
}
if ($code -eq 3) { Write-MmFinal 'FAULT DRILLS' $false 'REFUSED by the drill itself (market hours or live machine); nothing was changed'; Done 3 }
if ($DryRun) { Write-MmFinal 'FAULT DRILLS' $true 'dry run: nothing was changed'; Done 0 }
if ($code -eq 0) { Write-MmFinal 'FAULT DRILLS' $true 'ALL PASS' } else { Write-MmFinal 'FAULT DRILLS' $false 'FAILURES - see the FAIL rows above; the report names each timing' }
Done $(if ($code -eq 0) { 0 } else { 1 })
