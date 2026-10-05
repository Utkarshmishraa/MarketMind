#Requires -Version 5.1
<#
.SYNOPSIS
  One click: get today's/tomorrow's NSE F&O ban list into MarketMind.
  1. Tries NSE once (`marketmind ban-list fetch`: the same attempt as the retry timer).
  2. If NSE does not answer, opens Notepad on a temporary file: paste NSE's list (the whole csv text or just the
     symbols; write NONE if NSE lists no stocks in ban), save, close Notepad.
  3. Loads it with `marketmind ban-list load` (same validation as the Batch-page panel: A-Z 0-9 & - only, max 500,
     trade date from NSE's header or the next trading day), through the Orchestrator over loopback.
  Until a list is loaded, STOCK F&O ideas stay blocked; index ideas are unaffected.
  -File <path> loads a file you already have (no Notepad). -Date YYYY-MM-DD overrides the trade date.
  Ends with one line: F&O BAN LIST: LOADED|NOT LOADED ... Exit 0 loaded, 1 not loaded.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [string]$File = '', [string]$Date = '', [switch]$SkipFetch, [switch]$Yes, [switch]$DryRun)
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }

Write-Host "`n  Load the F&O ban list`n" -ForegroundColor White
if (-not (Test-MmCommand $Distro 'ban-list')) {
  Write-MmFinal 'F&O BAN LIST' $false 'the MarketMind release deployed on this machine is older than this icon; double-click Update MarketMind first'
  Done 2
}
$loadArgs = @('ban-list', 'load')
if ($Date) { $loadArgs += @('--date', $Date) }
if ($DryRun) { $loadArgs += '--dry-run' }

if ($File -eq '') {
  if (-not $SkipFetch) {
    Invoke-MmRoot $Distro @('ban-list', 'fetch')
    if ($global:MmExit -eq 0) { Write-MmFinal 'F&O BAN LIST' $true 'loaded from NSE'; Done 0 }
    Write-Host '  NSE did not answer; you can paste the list by hand.' -ForegroundColor Yellow
  }
  $tmp = Join-Path ([IO.Path]::GetTempPath()) ('MarketMind-ban-list-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.txt')
  $header = @(
    '# MarketMind: F&O ban list. Paste NSE''s list BELOW these comment lines.',
    '# NSE page: nseindia.com -> Market Data -> F&O -> Securities in ban period (or the csv "fo_secban").',
    '# You can paste the whole csv text, or just the symbols (one per line, or separated by commas/spaces).',
    '# If NSE lists NO stocks in ban, write the single word NONE.',
    '# Lines starting with # are ignored. Save (Ctrl+S) and close Notepad to load it.',
    '')
  Set-Content -Path $tmp -Value $header -Encoding UTF8
  if ($Yes) { Write-MmFinal 'F&O BAN LIST' $false 'NSE did not answer and this run is unattended; run the icon by hand'; Done 1 }
  Write-Host '  Opening Notepad: paste the list, save, close.' -ForegroundColor Cyan
  Start-Process notepad.exe -ArgumentList "`"$tmp`"" -Wait
  $File = $tmp
}
if (-not (Test-Path $File)) { Write-MmFinal 'F&O BAN LIST' $false "file not found: $File"; Done 1 }
$wslFile = Convert-ToWslPath $Distro $File
Invoke-MmRoot $Distro ($loadArgs + @('--file', $wslFile))
$code = $global:MmExit
if ($code -ne 0 -and -not $Yes -and $File -like '*MarketMind-ban-list-*') {
  $again = Read-Host '  Open Notepad again to fix it? (Y/n)'
  if ($again -notmatch '^[nN]') {
    Start-Process notepad.exe -ArgumentList "`"$File`"" -Wait
    Invoke-MmRoot $Distro ($loadArgs + @('--file', $wslFile))
    $code = $global:MmExit
  }
}
if ($File -like '*MarketMind-ban-list-*') { Remove-Item $File -Force -ErrorAction SilentlyContinue }
if ($code -eq 0) { Write-MmFinal 'F&O BAN LIST' $true 'loaded' } else { Write-MmFinal 'F&O BAN LIST' $false 'NOT LOADED; stock F&O ideas stay blocked until a list is loaded' }
Done $(if ($code -eq 0) { 0 } else { 1 })
