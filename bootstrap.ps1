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
  [switch]$InstallCloudCli,          # install Claude Code + Codex CLIs for the service user (log in once afterwards)
  [switch]$PauseOnExit               # keep the window open on failure (the launcher passes this)
)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
# Everything shown is also written to %LOCALAPPDATA%\MarketMind\install.log, so a failure can be read afterwards.
$logDir = Join-Path $env:LOCALAPPDATA 'MarketMind'; New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir 'install.log'
try { Start-Transcript -Path $log -Append | Out-Null } catch { }
function Finish([int]$code) {
  try { Stop-Transcript | Out-Null } catch { }
  if ($PauseOnExit -and $code -ne 0) { Write-Host "`nFull log: $log"; [void](Read-Host 'Press Enter to close') }
  exit $code
}
trap { Write-Host "[FAIL] Unexpected error: $_" -ForegroundColor Red; Write-Host "       at: $($_.InvocationInfo.PositionMessage)"; Finish 1 }
function Pass($m) { Write-Host "[PASS] $m" -ForegroundColor Green }
function Fail($m) { Write-Host "[FAIL] $m" -ForegroundColor Red; Finish 1 }
function BashQuote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }

# 1. MIA and AIAD are folders of this repository; production (/opt/marketmind) clones this checkout.
if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail 'Git is not installed or not on PATH: install Git for Windows (https://git-scm.com), then click the launcher again.' }
# PS 5.1 turns a native command's stderr into a terminating error under 'Stop', even with 2>$null.
function CurrentBranch { $ErrorActionPreference = 'Continue'; "$(& git -C $root rev-parse --abbrev-ref HEAD 2>$null)".Trim() }
if (-not $Ref) {
  $Ref = CurrentBranch
  # An elevated shell can see the checkout as owned by someone else ("dubious ownership"): trust it and retry.
  if (-not $Ref) { & { $ErrorActionPreference = 'Continue'; & git config --global --add safe.directory ($root -replace '\\', '/') 2>$null }; $Ref = CurrentBranch }
  if (-not $Ref) { Fail "git cannot read this checkout ($root). Test it with: git -C `"$root`" status" }
}
if ($Ref -eq 'HEAD' -or -not $Ref) { Fail 'This checkout is on a detached HEAD; check out a branch (main or develop) or pass -Ref.' }
& git -C $root rev-parse --verify --quiet "$Ref^{commit}" *> $null
if ($LASTEXITCODE -ne 0) { Fail "Branch or tag '$Ref' not found in this checkout (git fetch, then git checkout $Ref)." }
Pass "Deploying MarketMind $Ref"

# 2. MIA (also installs/verifies WSL, systemd, .wslconfig, keep-alive logon task).
$miaArgs = @{ Ref = $Ref; Distro = $Distro }
if ($SkipModels) { $miaArgs.SkipModels = $true }
if ($ReplaceUnits) { $miaArgs.ReplaceUnits = $true }
& (Join-Path $root 'mia\bootstrap.ps1') @miaArgs
if ($LASTEXITCODE -eq 3010) { Write-Host 'WSL was installed: reboot Windows, then click the MarketMind launcher again.' -ForegroundColor Yellow; Finish 3010 }
if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { Finish $LASTEXITCODE }
# MIA's bootstrap stops early (exit 0) after installing WSL/Ubuntu and asks for a re-run.
cmd /c "wsl.exe -d $Distro -u root -- systemctl cat mia-athena.service >nul 2>&1"
if ($LASTEXITCODE -ne 0) { Write-Host 'Finish the step above (create the Linux user in the Ubuntu window, or reboot), then run the launcher again.' -ForegroundColor Yellow; Finish 3 }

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

# Owner: the first account that installs MarketMind runs it; other Windows accounts on the PC open its dashboards.
try {
  . (Join-Path $root 'scripts\MarketMind-Shared.ps1')
  if (-not (Get-MmOwner)) { $me = Get-MmMe; Set-MmOwner $me.Name $me.Sid 'first install'; Pass "Owner: $($me.Name) (other Windows accounts on this PC open this copy)" }
} catch { Write-Host "[WARN] owner not recorded: $($_.Exception.Message)" -ForegroundColor Yellow }

# 4. Desktop icon.
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-DesktopLauncher.ps1')
Pass 'MarketMind installed. Use the MarketMind icon on the Desktop.'
Finish 0
