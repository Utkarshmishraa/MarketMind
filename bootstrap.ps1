#Requires -Version 5.1
<#
.SYNOPSIS
  Installs MarketMind (MIA + AIAD) on this Windows machine. Run as administrator; safe to re-run.
  Normally started for you by Launch-MarketMind.cmd / the desktop icon on first use.
  1. submodules on their branches  2. MIA: WSL2 + Ubuntu 22.04 + systemd + MIA services (mia\bootstrap.ps1)
  3. AIAD + watchdog + suite units inside WSL (scripts/install-suite.sh)  4. desktop icon
#>
[CmdletBinding()]
param(
  [string]$MiaRef = 'develop',
  [string]$AiadRef = 'claude/market-intelligence-1',
  [string]$Distro = 'Ubuntu-22.04',
  [switch]$SkipModels,
  [switch]$ReplaceUnits
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
function Pass($m) { Write-Host "[PASS] $m" -ForegroundColor Green }
function Fail($m) { Write-Host "[FAIL] $m" -ForegroundColor Red; exit 1 }
function BashQuote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }

# 1. Projects on real branches (a detached submodule cannot be deployed or developed on).
& git -C $root submodule update --init --recursive
if ($LASTEXITCODE -ne 0) { Fail 'git submodule update failed (check GitHub access to MIA and AIAD).' }
foreach ($pair in @(@('mia', $MiaRef), @('aiad', $AiadRef))) {
  $path = Join-Path $root $pair[0]; $branch = $pair[1]
  & git -C $path fetch --quiet origin $branch
  if (-not (& git -C $path status --porcelain)) { & git -C $path checkout --quiet -B $branch "origin/$branch"; & git -C $path branch --quiet -u "origin/$branch" }
  else { Write-Host "[WARN] $($pair[0]) has local changes; left on its current branch" -ForegroundColor Yellow }
}
Pass "MIA on $MiaRef, AIAD on $AiadRef"

# 2. MIA (also installs/verifies WSL, systemd, .wslconfig, keep-alive logon task).
$miaArgs = @{ Ref = $MiaRef; Distro = $Distro }
if ($SkipModels) { $miaArgs.SkipModels = $true }
if ($ReplaceUnits) { $miaArgs.ReplaceUnits = $true }
& (Join-Path $root 'mia\bootstrap.ps1') @miaArgs
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# MIA's bootstrap stops early (exit 0) after installing WSL/Ubuntu and asks for a re-run.
& wsl.exe -d $Distro -u root -- systemctl list-unit-files mia-athena.service *> $null
if ($LASTEXITCODE -ne 0) { Write-Host 'Finish the step above (reboot or Linux user), then run the launcher again.' -ForegroundColor Yellow; exit 3 }

# 3. AIAD + suite inside WSL.
$wslRoot = ((& wsl.exe -d $Distro -u root -- wslpath -a ($root -replace '\\', '/')) | Select-Object -First 1).Trim()
$cmd = 'bash ' + (BashQuote "$wslRoot/scripts/install-suite.sh") + ' --aiad-source ' + (BashQuote "$wslRoot/aiad") + ' --aiad-ref ' + (BashQuote $AiadRef)
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
& wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash"
if ($LASTEXITCODE -ne 0) { Fail "Suite install failed; details: wsl -d $Distro -u root -- tail -50 /var/log/marketmind-install.log" }

# 4. Desktop icon.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-DesktopLauncher.ps1')
Pass 'MarketMind installed. Use the MarketMind icon on the Desktop.'
exit 0
