#Requires -Version 5.1
<#
.SYNOPSIS
  Installs MarketMind (MIA + AIAD) on this Windows machine. Run as administrator; safe to re-run.
  Normally started for you by Launch-MarketMind.cmd / the desktop icon on first use.
  1. branch to deploy (the checkout's current branch)  2. MIA: WSL2 + Ubuntu 22.04 + systemd + MIA services (mia\bootstrap.ps1)
  3. AIAD + watchdog + suite units inside WSL (scripts/install-suite.sh)  4. desktop icon
#>
[CmdletBinding()]
param(
  [string]$Ref = '',   # branch/tag of this MarketMind checkout to deploy; default: its current branch
  [string]$Distro = 'Ubuntu-22.04',
  [switch]$SkipModels,
  [switch]$ReplaceUnits,
  [string]$AnalysisProviders = '',   # e.g. 'claude,codex,local' on the analysis machine (cloud CLIs are opt-in)
  [switch]$LocalShadow,              # local Qwen also answers cloud-answered requests, for the cut-over decision
  [switch]$InstallCloudCli           # install Claude Code + Codex CLIs for the service user (log in once afterwards)
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
function Pass($m) { Write-Host "[PASS] $m" -ForegroundColor Green }
function Fail($m) { Write-Host "[FAIL] $m" -ForegroundColor Red; exit 1 }
function BashQuote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }

# 1. MIA and AIAD are folders of this repository; production (/opt/marketmind) clones this checkout.
if (-not $Ref) { $Ref = (& git -C $root rev-parse --abbrev-ref HEAD).Trim() }
if ($Ref -eq 'HEAD' -or -not $Ref) { Fail 'This checkout is on a detached HEAD; check out a branch (main or develop) or pass -Ref.' }
& git -C $root rev-parse --verify --quiet "$Ref^{commit}" *> $null
if ($LASTEXITCODE -ne 0) { Fail "Branch or tag '$Ref' not found in this checkout (git fetch, then git checkout $Ref)." }
Pass "Deploying MarketMind $Ref"

# 2. MIA (also installs/verifies WSL, systemd, .wslconfig, keep-alive logon task).
$miaArgs = @{ Ref = $Ref; Distro = $Distro }
if ($SkipModels) { $miaArgs.SkipModels = $true }
if ($ReplaceUnits) { $miaArgs.ReplaceUnits = $true }
& (Join-Path $root 'mia\bootstrap.ps1') @miaArgs
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
# MIA's bootstrap stops early (exit 0) after installing WSL/Ubuntu and asks for a re-run.
& wsl.exe -d $Distro -u root -- systemctl list-unit-files mia-athena.service *> $null
if ($LASTEXITCODE -ne 0) { Write-Host 'Finish the step above (reboot or Linux user), then run the launcher again.' -ForegroundColor Yellow; exit 3 }

# 3. AIAD + local AI runtime (Ollama, models) + suite inside WSL.
$wslRoot = ((& wsl.exe -d $Distro -u root -- wslpath -a ($root -replace '\\', '/')) | Select-Object -First 1).Trim()
$cmd = 'bash ' + (BashQuote "$wslRoot/scripts/install-suite.sh")
if ($SkipModels) { $cmd += ' --skip-models' }
if ($AnalysisProviders) {
  if ($AnalysisProviders -notmatch '^(claude|codex|local)(,(claude|codex|local))*$') { Fail "AnalysisProviders must be a comma list of claude, codex, local" }
  $cmd += ' --analysis-providers ' + (BashQuote $AnalysisProviders)
}
if ($LocalShadow) { $cmd += ' --local-shadow' }
if ($InstallCloudCli) { $cmd += ' --install-cloud-cli' }
$b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
& wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash"
if ($LASTEXITCODE -ne 0) { Fail "Suite install failed; details: wsl -d $Distro -u root -- tail -50 /var/log/marketmind-install.log" }

# 4. Desktop icon.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-DesktopLauncher.ps1')
Pass 'MarketMind installed. Use the MarketMind icon on the Desktop.'
exit 0
