#Requires -Version 5.1
<#
  Small shared helpers for the one-click operation scripts (Build MarketMind Data, Run Fault Drills, Signal Engine
  Mode, Load F&O Ban List, Status MarketMind). Dot-source it (after MarketMind-Policy.ps1 when the freeze helpers are needed):
      . (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
  Nothing here changes a service. wsl.exe drops backslashes, so every Windows path goes through wslpath first.
  Thresholds and windows are NOT defined here: they come from deploy/ops.conf through MarketMind-Policy.ps1.
#>

# Windows path -> WSL path (wsl.exe drops backslashes, so convert with forward slashes).
function Convert-ToWslPath([string]$Distro, [string]$Path) {
  return (& wsl.exe -d $Distro wslpath -a ($Path -replace '\\', '/') | Select-Object -First 1).Trim()
}

# Runs `marketmind <args>` as root inside WSL. Output goes straight to the console (colours kept); the exit code is
# left in $global:MmExit so the caller can decide. FORCE_COLOR keeps the ANSI colours of the Linux tools.
function Invoke-MmRoot([string]$Distro, [string[]]$MmArgs) {
  & wsl.exe -d $Distro -u root -- env FORCE_COLOR=1 marketmind @MmArgs
  $global:MmExit = $LASTEXITCODE
}

# $true / $false / $null (MarketMind not answering): is there a valid Kite login on this machine today?
# Reads only the status endpoint (never a token).
function Get-MmKiteLogin {
  try {
    $r = Invoke-RestMethod -UseBasicParsing 'http://127.0.0.1:8000/broker/kite/status' -TimeoutSec 10
    return ($r.tokenValid -eq $true)
  } catch { return $null }
}

# The one status line every operation script ends with (plain, greppable): "<NAME>: <state> - <detail>".
function Write-MmFinal([string]$Name, [bool]$Ok, [string]$Detail = '') {
  $color = 'Red'; $state = 'FAILED'
  if ($Ok) { $color = 'Green'; $state = 'OK' }
  $text = "${Name}: $state"
  if ($Detail) { $text += " - $Detail" }
  Write-Host ''
  Write-Host $text -ForegroundColor $color
}

# IST now (uses the zone named in deploy/ops.conf via the policy helper when loaded).
function Get-MmIstNow([string]$Root) {
  $tz = 'India Standard Time'
  if (Get-Command Get-MmConf -ErrorAction SilentlyContinue) { $tz = (Get-MmConf $Root).FREEZE_TZ }
  return [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, $tz)
}

# $true when the marketmind command inside WSL knows this sub-command (an older deployed release does not: the icons are
# installed by the checkout, the command by the deploy, so a half-updated machine must say "run Update MarketMind").
function Test-MmCommand([string]$Distro, [string]$Name) {
  $usage = (& wsl.exe -d $Distro -- marketmind help) -join ' '
  return ($usage -match [regex]::Escape($Name))
}
