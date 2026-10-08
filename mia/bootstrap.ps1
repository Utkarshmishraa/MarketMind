#Requires -Version 5.1
<#
.SYNOPSIS
  One-command setup for Market Inteli Assist on a Windows machine (WSL2 + Ubuntu 22.04 + systemd).

.DESCRIPTION
  Run from the repository root in an elevated PowerShell:
      .\bootstrap.ps1
  Safe to re-run. Steps: Windows/GPU checks -> WSL + Ubuntu-22.04 -> systemd -> .wslconfig ->
  scripts/bootstrap-wsl.sh inside WSL (packages, Node 20, Python venv, Ollama + models, client build,
  systemd services, health check) -> Windows logon task that keeps the stack running after reboot.
  It never places broker orders and never writes credentials; connect Kite in the app's Settings page.

.PARAMETER Ref
  Branch or tag the always-on machine runs (default: develop).
#>
[CmdletBinding()]
param(
  [string]$Ref = 'develop',
  [string]$Distro = 'Ubuntu-22.04',
  [string]$AppDir = '/opt/mia',
  [switch]$SkipModels,
  [switch]$SkipOllama,
  [switch]$NoAutostart,
  [switch]$ReplaceUnits
)
$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$taskName = 'MarketInteliAssist-WSL'

function Pass($m) { Write-Host "[PASS] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "[WARN] $m" -ForegroundColor Yellow }
function Info($m) { Write-Host "       $m" }
function Fail($m, $hint) { Write-Host "[FAIL] $m" -ForegroundColor Red; if ($hint) { Write-Host "       Next: $hint" }; exit 1 }

# ── 1. Windows prerequisites ─────────────────────────────────────────────────
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { Fail 'Administrator rights required.' 'Open PowerShell with "Run as administrator", cd to the repository and run .\bootstrap.ps1 again.' }
$build = [Environment]::OSVersion.Version.Build
if ($build -lt 19044) { Fail "Windows build $build is too old for WSL2 + systemd." 'Update Windows 10 to 21H2+ or use Windows 11.' }
Pass "Windows build $build, running as administrator"

$nvsmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($nvsmi) {
  $gpu = (& nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader) | Select-Object -First 1
  $name, $driver, $mem = $gpu -split ',\s*'
  Pass "GPU $name (driver $driver, $mem)"
  # RTX 50-series (Blackwell) needs a 570+ driver for CUDA in WSL.
  if ($name -match 'RTX 50\d\d' -and [double]($driver -split '\.')[0] -lt 570) {
    Fail "Driver $driver is too old for $name." 'Install the latest NVIDIA Game Ready/Studio driver for Windows, reboot, then re-run. Do not install a Linux driver inside WSL.'
  }
} else { Warn 'No NVIDIA driver found: local AI will run on CPU. Install the Windows NVIDIA driver for GPU acceleration.' }

# ── 2. WSL and the distribution ──────────────────────────────────────────────
# `wsl --version` succeeds once WSL is installed, even before any Linux distribution exists (`wsl --status`
# does not, which made fresh machines loop on "reboot"). cmd /c keeps wsl.exe's stderr away from
# PowerShell 5.1, which would otherwise turn it into a terminating error under ErrorActionPreference=Stop.
cmd /c "wsl.exe --version >nul 2>&1"
if ($LASTEXITCODE -ne 0) { cmd /c "wsl.exe --status >nul 2>&1" }
if ($LASTEXITCODE -ne 0) {
  Info 'Installing WSL (requires a reboot)...'
  & wsl.exe --install --no-distribution
  Write-Host ''
  Write-Host 'WSL was installed. Reboot Windows, then run .\bootstrap.ps1 again from an elevated PowerShell.' -ForegroundColor Yellow
  exit 3010
}
cmd /c "wsl.exe --set-default-version 2 >nul 2>&1"
$distros = (& wsl.exe --list --quiet) -replace "`0", '' | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }
if ($distros -notcontains $Distro) {
  Info "Installing $Distro. A window will ask you to create a Linux username and password;"
  Info 'after that window shows a shell prompt, type "exit" and run .\bootstrap.ps1 again.'
  & wsl.exe --install -d $Distro
  exit 0
}
Pass "WSL2 with $Distro"

# Commands travel base64-encoded: Windows PowerShell 5.1 mangles embedded quotes in native arguments.
function InWsl([string]$cmd) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
  & wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash" | Out-Host
  return $LASTEXITCODE
}
function BashQuote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }

# ── 3. systemd inside WSL ────────────────────────────────────────────────────
if ((InWsl 'grep -qE "^\s*systemd\s*=\s*true" /etc/wsl.conf 2>/dev/null') -ne 0) {
  InWsl 'printf "[boot]\nsystemd=true\n" >> /etc/wsl.conf' | Out-Null
  Info 'Enabled systemd; restarting WSL...'
  & wsl.exe --shutdown
}
if ((InWsl '[ "$(ps -p 1 -o comm=)" = systemd ]') -ne 0) { & wsl.exe --shutdown; Start-Sleep 3 }
if ((InWsl '[ "$(ps -p 1 -o comm=)" = systemd ]') -ne 0) { Fail 'systemd did not start inside WSL.' 'Run "wsl --update", then "wsl --shutdown", then re-run.' }
Pass 'systemd running inside WSL'

# ── 4. .wslconfig (created once; an existing file only gains autoMemoryReclaim, with a backup) ────────
$wslConfig = Join-Path $env:USERPROFILE '.wslconfig'
$ramGb = [math]::Floor((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB)
if (-not (Test-Path $wslConfig)) {
  $memGb = [math]::Max(4, [math]::Min(24, [math]::Floor($ramGb * 0.6)))
  $cpu = [math]::Max(2, [math]::Min(12, [Environment]::ProcessorCount - 2))
  # vmIdleTimeout=-1 keeps the VM (and the services) alive with no terminal open.
  # networkingMode=mirrored: WSL and Windows share localhost both ways (browser -> WSL services, and
  # WSL services -> a Windows Ollama if one is installed).
  "[wsl2]`nmemory=${memGb}GB`nprocessors=$cpu`nswap=4GB`nvmIdleTimeout=-1`nnetworkingMode=mirrored`n`n[experimental]`nautoMemoryReclaim=gradual`n" | Set-Content -Path $wslConfig -Encoding ascii
  Info "Created $wslConfig (memory ${memGb}GB of ${ramGb}GB, $cpu CPUs); restarting WSL..."
  & wsl.exe --shutdown; Start-Sleep 3
} else {
  $cfg = Get-Content $wslConfig -Raw
  if ($cfg -match 'memory\s*=\s*(\d+)GB' -and [int]$Matches[1] -lt 8) { Warn "$wslConfig limits WSL to $($Matches[1])GB; 8GB+ recommended for qwen3:14b." }
  if ($cfg -notmatch 'vmIdleTimeout') { Warn "Add 'vmIdleTimeout=-1' under [wsl2] in $wslConfig so WSL never idles out." }
  # User 8 Oct 2026: WSL kept the page cache of the AI model files (14 GB) and Windows had ~3.5 GB free. autoMemoryReclaim
  # returns memory WSL no longer uses to Windows. Added once (a backup is kept); it takes effect at the next WSL restart.
  if ($cfg -notmatch 'autoMemoryReclaim') {
    Copy-Item $wslConfig "$wslConfig.bak-$(Get-Date -Format 'yyyyMMdd-HHmm')"
    $add = if ($cfg -match '(?m)^\[experimental\]') { $cfg -replace '(?m)^\[experimental\]\s*$', "[experimental]`nautoMemoryReclaim=gradual" } else { $cfg.TrimEnd() + "`n`n[experimental]`nautoMemoryReclaim=gradual`n" }
    Set-Content -Path $wslConfig -Value $add -Encoding ascii -NoNewline
    Info "Added autoMemoryReclaim=gradual to $wslConfig (backup kept); it takes effect after the next WSL restart (wsl --shutdown, outside market hours)."
  }
}
Pass '.wslconfig'

# ── 4b. Internet from inside WSL ─────────────────────────────────────────────
# Mirrored networking does not work on every Windows build (7 Oct 2026, build 29680: WSL came up with only a
# loopback interface, so apt could not resolve archive.ubuntu.com). NAT always works and the suite supports it
# (LAN access uses the port-proxy path; Ollama is installed inside WSL), so fall back to NAT instead of failing.
function WslOnline { (InWsl 'for i in 1 2 3 4 5; do getent hosts archive.ubuntu.com >/dev/null 2>&1 && exit 0; sleep 2; done; exit 1') -eq 0 }
if (-not (WslOnline)) {
  $cfg = if (Test-Path $wslConfig) { Get-Content $wslConfig -Raw } else { '' }
  if ($cfg -match '(?m)^\s*networkingMode\s*=\s*mirrored\s*$') {
    Warn 'WSL has no network with networkingMode=mirrored on this PC; switching WSL to NAT networking.'
    Copy-Item $wslConfig "$wslConfig.mirrored.bak" -Force
    $cfg = $cfg -replace '(?m)^\s*networkingMode\s*=\s*mirrored\s*$', "# networkingMode=mirrored gave WSL no network here; MarketMind installer switched to NAT ($(Get-Date -Format 'yyyy-MM-dd')).`r`nnetworkingMode=nat"
    Set-Content -Path $wslConfig -Value $cfg.TrimEnd() -Encoding ascii
    & wsl.exe --shutdown; Start-Sleep 3
  }
  if (-not (WslOnline)) {
    Fail 'WSL cannot reach the internet (archive.ubuntu.com does not resolve inside Ubuntu).' 'Check that Windows is online (VPN/proxy/firewall), run "wsl --shutdown", then re-run. Test: wsl -d Ubuntu-22.04 -u root -- getent hosts archive.ubuntu.com'
  }
}
Pass 'internet reachable from WSL'

# ── 5. Bootstrap inside WSL ──────────────────────────────────────────────────
$wslRepo = (& wsl.exe -d $Distro -u root -- wslpath -a ($repo -replace '\\', '/')).Trim()
$bootArgs = @('--source', $wslRepo, '--ref', $Ref, '--app-dir', $AppDir)
if ($SkipModels) { $bootArgs += '--skip-models' }
if ($SkipOllama) { $bootArgs += '--skip-ollama' }
if ($ReplaceUnits) { $bootArgs += '--replace-units' }
Info "Running scripts/bootstrap-wsl.sh in $Distro (first run downloads packages and AI models; this can take a while)..."
$code = InWsl ('bash ' + (BashQuote "$wslRepo/scripts/bootstrap-wsl.sh") + ' ' + (($bootArgs | ForEach-Object { BashQuote $_ }) -join ' '))
if ($code -ne 0) { Fail 'WSL bootstrap failed (see the [FAIL] line above).' "Fix the reported step and re-run .\bootstrap.ps1; details: wsl -d $Distro -u root -- cat /var/log/mia-bootstrap.log" }

# ── 6. Start on Windows logon (WSL has no boot-time service of its own) ──────
if (-not $NoAutostart) {
  $cmd = "wsl.exe -d $Distro -u root -- sh -c 'systemctl start mia.target; exec sleep infinity'"
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$cmd`""
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
  $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
  Start-ScheduledTask -TaskName $taskName
  Pass "Logon task '$taskName' keeps the stack running after reboot"
}

Write-Host ''
Pass "Market Inteli Assist is ready: http://localhost:3000"
Info 'Next: open Settings and connect Zerodha (daily login before 09:15 IST).'
Info "Operate:   wsl -d $Distro -- mia status | mia health | mia logs | mia doctor"
Info "Release:   wsl -d $Distro -u root -- mia update <branch-or-tag>"
