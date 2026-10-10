#Requires -Version 5.1
<#
.SYNOPSIS
  Check and repair a MarketMind machine: NVIDIA driver and GPU inside WSL (nvidia-smi), WSL itself, the local AI
  runtime, VS Code's WSL extension, a Windows Terminal "MarketMind (WSL)" profile, and service health.
  Fixes what it safely can, explains the rest. Asks for administrator once. Safe to run any time; it asks first
  before anything that restarts services during market hours.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Elevated, [switch]$CheckOnly,   # -CheckOnly: report, change nothing
      [switch]$Force, [string]$Reason = '', [string]$ReasonB64 = '')              # T-255: freeze override (typed reason, logged)
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')
if (Test-MmGuest) { Write-Host "`n  MarketMind on this PC is run by the Windows account '$((Get-MmOwner).Name)': repair it from that account." -ForegroundColor Yellow; [void](Read-Host 'Press Enter to close'); exit 0 }
$log = Join-Path $env:LOCALAPPDATA 'MarketMind\repair.log'
New-Item -ItemType Directory -Force (Split-Path $log) | Out-Null
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')

# T-255 change freeze: Repair restarts services and can restart WSL, so it is refused on a trading day inside the
# freeze window (deploy/ops.conf) unless -CheckOnly (changes nothing) or -Force -Reason "why" (logged as an incident).
if ($ReasonB64) { $Reason = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($ReasonB64)) }
$gate = @{ Allowed = $true; ReasonB64 = ''; Frozen = $false }
if (-not $CheckOnly) {
  $gate = Invoke-MmFreezeGate -Root $root -Action 'Repair MarketMind' -Force:$Force -Reason $Reason -SkipLog:$Elevated
  if (-not $gate.Allowed) {
    Write-Host '  Use -CheckOnly to look without changing anything, run it in the evening release window, or for a real incident: Repair-MarketMind.ps1 -Force -Reason "what is broken"' -ForegroundColor Yellow
    [void](Read-Host 'Press Enter to close'); exit 3
  }
}

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin -and -not $CheckOnly) {
  $relaunch = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Distro', $Distro, '-Elevated')
  if ($gate.ReasonB64) { $relaunch += @('-Force', '-ReasonB64', $gate.ReasonB64) }
  Start-Process powershell.exe -Verb RunAs -ArgumentList $relaunch
  exit 0
}
try { Start-Transcript -Path $log -Append | Out-Null } catch { }
$fixed = New-Object System.Collections.Generic.List[string]
$todo = New-Object System.Collections.Generic.List[string]
function Step($m) { Write-Host "`n> $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "  [OK]   $m" -ForegroundColor Green }
function Fix($m) { Write-Host "  [FIX]  $m" -ForegroundColor Yellow; $fixed.Add($m) }
function Would($m) { Write-Host "  [WOULD FIX] $m" -ForegroundColor Yellow; $todo.Add("(check-only) $m") }
function Todo($m) { Write-Host "  [TODO] $m" -ForegroundColor Red; $todo.Add($m) }
function InWsl([string]$cmd) {  # root shell inside WSL; base64 keeps quotes intact in PowerShell 5.1
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
  $out = & wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash" 2>&1
  return @{ code = $LASTEXITCODE; out = (($out | Out-String).Trim()) }
}
# Inside the freeze (same window as the gate above): no WSL update, no AIAD restart, WSL restart only on a typed answer.
$marketHours = (Get-MmFreeze $root).State -eq 'FROZEN'

Write-Host "`n  MarketMind repair  ($(Get-Date -Format 'dd MMM HH:mm'))`n" -ForegroundColor White

# ── 1. NVIDIA driver on Windows ──────────────────────────────────────────────
Step 'NVIDIA driver (Windows)'
$gpu = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match 'NVIDIA' } | Select-Object -First 1
$winSmi = Join-Path $env:WINDIR 'System32\nvidia-smi.exe'
$driver = $null
if (Test-Path $winSmi) { $driver = ((& $winSmi --query-gpu=driver_version --format=csv,noheader 2>$null) | Select-Object -First 1) }
if (-not $gpu) { Todo 'No NVIDIA GPU found by Windows. AI will run on CPU.' }
elseif (-not $driver) { Todo "NVIDIA GPU '$($gpu.Name)' found but nvidia-smi.exe is missing: install the latest NVIDIA Game Ready/Studio driver for Windows, reboot, run Repair again." }
else {
  $major = [int](($driver -split '\.')[0])
  if ($gpu.Name -match 'RTX 50' -and $major -lt 570) { Todo "Driver $driver is too old for $($gpu.Name): install NVIDIA driver 570 or newer, reboot, run Repair again." }
  else { Ok "$($gpu.Name), driver $driver" }
}

# ── 2. WSL itself ────────────────────────────────────────────────────────────
Step 'WSL'
cmd /c "wsl.exe --version >nul 2>&1"
if ($LASTEXITCODE -ne 0) { Todo 'WSL is not installed: double-click Launch-MarketMind.cmd (it installs WSL).' }
else {
  $before = ((cmd /c "wsl.exe --version 2>nul") -replace "`0", '' | Select-Object -First 1)
  # T-223: "wsl --update" can stop WSL (and every MIA server) while it installs, so never during market hours.
  if ($CheckOnly) { }
  elseif ($marketHours) { Todo 'WSL update skipped during market hours (09:00-15:35 IST): run Repair again after the close.' }
  else { cmd /c "wsl.exe --update >nul 2>&1" }
  $after = ((cmd /c "wsl.exe --version 2>nul") -replace "`0", '' | Select-Object -First 1)
  if ($before -ne $after) { Fix "WSL updated ($before -> $after); it takes effect after a WSL restart (below)" } else { Ok "$after" }
  $distros = (& wsl.exe --list --quiet) -replace "`0", '' | Where-Object { $_.Trim() } | ForEach-Object { $_.Trim() }
  if ($distros -notcontains $Distro) { Todo "$Distro is not installed: run Launch-MarketMind.cmd." }
}

# ── 3. GPU inside WSL (nvidia-smi) ───────────────────────────────────────────
Step 'GPU inside WSL'
$r = InWsl 'test -x /usr/lib/wsl/lib/nvidia-smi && /usr/lib/wsl/lib/nvidia-smi -L'
if ($r.code -ne 0 -and $fixed -match 'WSL updated') {
  if ($marketHours -and (Read-Host '  WSL must restart (servers stop ~1 min). Restart now? (y/N)') -notmatch '^[yY]') { Todo 'Restart WSL later: run Repair MarketMind again after 15:45 (it restarts WSL itself), or restart Windows.' }
  else { & wsl.exe --shutdown; Start-Sleep 5; $r = InWsl 'test -x /usr/lib/wsl/lib/nvidia-smi && /usr/lib/wsl/lib/nvidia-smi -L'; Fix 'WSL restarted' }
}
if ($r.code -eq 0) {
  Ok ($r.out -split "`n" | Select-Object -First 1)
  # Make nvidia-smi visible to every tool and service (systemd's PATH does not include /usr/lib/wsl/lib).
  if ($CheckOnly) {
    $l = InWsl '[ "$(readlink /usr/local/bin/nvidia-smi)" = /usr/lib/wsl/lib/nvidia-smi ] && echo present'
    if ($l.out -match 'present') { Ok 'nvidia-smi on the PATH' } else { Would 'link nvidia-smi into /usr/local/bin' }
  } else {
    $l = InWsl 'if [ "$(readlink /usr/local/bin/nvidia-smi)" != /usr/lib/wsl/lib/nvidia-smi ]; then ln -sfn /usr/lib/wsl/lib/nvidia-smi /usr/local/bin/nvidia-smi; echo linked; fi'
    if ($l.out -match 'linked') { Fix 'nvidia-smi linked into /usr/local/bin (visible to services)' } else { Ok 'nvidia-smi on the PATH' }
  }
} else {
  Todo ('nvidia-smi does not work inside WSL. ' + ($(if ($driver) { 'Repair already updated WSL: restart Windows (that restarts WSL), then run Repair again after 15:45; if it persists reinstall the NVIDIA driver.' } else { 'Fix the Windows driver first (step 1).' })))
}

# ── 4. Local AI runtime and models ───────────────────────────────────────────
Step 'Local AI (Ollama)'
# T-518 One Ollama (user decision 9 Oct: the WSL ollama.service serves). A Windows ollama.exe holds 127.0.0.1:11434
# under mirrored networking and makes ollama.service fail to start. Report it; never stop the user's app from here.
$winOllama = @(Get-Process -Name 'ollama', 'ollama app' -ErrorAction SilentlyContinue)
if ($winOllama.Count) {
  Todo ("A Windows Ollama is running (PID $(($winOllama | ForEach-Object { $_.Id }) -join ', ')). MarketMind uses only the WSL Ollama (T-518): " +
        'quit Ollama from the Windows tray, remove it from Windows Startup, then run Repair MarketMind again.')
}
$o = InWsl 'curl -fsS -m 5 http://127.0.0.1:11434/api/tags | jq -r ".models[].name" 2>/dev/null | tr "\n" " "'
if (-not $o.out -and -not $CheckOnly -and -not $marketHours) {
  # Repair restarts the local AI itself (never inside the market-hours freeze, never in -CheckOnly).
  # reset-failed: after 5 refused starts (T-518 start limit) systemd rejects a plain restart.
  [void](InWsl 'systemctl reset-failed ollama 2>/dev/null; systemctl restart ollama'); Start-Sleep 12
  $o = InWsl 'curl -fsS -m 5 http://127.0.0.1:11434/api/tags | jq -r ".models[].name" 2>/dev/null | tr "\n" " "'
  if ($o.out) { Fix 'restarted the local AI runtime (Ollama)' }
}
if (-not $o.out) { Todo 'Ollama is not answering on 127.0.0.1:11434: run Update MarketMind (it installs/starts Ollama); Repair retries the restart itself after 15:45.' }
else {
  Ok "models: $($o.out)"
  $g = InWsl 'journalctl -u ollama -n 400 --no-pager 2>/dev/null | grep -iE "inference compute|library=cuda|no compatible GPUs|cuda driver" | tail -2'
  if ($g.out -match 'no compatible GPUs') {
    if (-not $CheckOnly -and -not $marketHours -and $r.code -eq 0) { [void](InWsl 'systemctl restart ollama'); Fix 'restarted Ollama so it picks up the GPU' }
    else { Todo 'Ollama found no GPU: once nvidia-smi works in WSL, run Repair MarketMind again after 15:45 (it restarts Ollama itself).' }
  }
  elseif ($g.out) { Ok ($g.out -split "`n" | Select-Object -Last 1) }
  if ($o.out -notmatch 'qwen3.5:9b-q8_0' -and $driver) { Todo 'qwen3.5:9b-q8_0 is not installed: wsl -u root -- ollama pull qwen3.5:9b-q8_0' }
}
if (-not $CheckOnly -and -not $marketHours) {
  $a = InWsl 'systemctl is-active aiad-api >/dev/null && systemctl restart aiad-api && echo restarted'
  if ($a.out -match 'restarted') { Fix 'AIAD restarted so it re-detects the GPU' }
}

# ── 5. VS Code + WSL extension ───────────────────────────────────────────────
Step 'VS Code'
$code = (Get-Command code -ErrorAction SilentlyContinue).Source
foreach ($c in @("$env:LOCALAPPDATA\Programs\Microsoft VS Code\bin\code.cmd", "$env:ProgramFiles\Microsoft VS Code\bin\code.cmd")) { if (-not $code -and (Test-Path $c)) { $code = $c } }
if (-not $code) { Todo 'VS Code not found: install it from https://code.visualstudio.com (then run Repair again).' }
else {
  $user = $env:USERNAME
  $exts = & $code --list-extensions 2>$null
  if ($exts -contains 'ms-vscode-remote.remote-wsl') { Ok 'WSL extension installed' }
  elseif ($CheckOnly) { Would 'install the VS Code WSL extension' }
  else { & $code --install-extension ms-vscode-remote.remote-wsl --force 2>&1 | Out-Null; Fix 'installed the VS Code WSL extension (F1 -> "WSL: Connect to WSL")' }
}

# ── 6. Windows Terminal profile ──────────────────────────────────────────────
Step 'Windows Terminal'
$frag = Join-Path $env:LOCALAPPDATA 'Microsoft\Windows Terminal\Fragments\MarketMind\marketmind.json'
$wtProfile = @{ profiles = @(@{ name = 'MarketMind (WSL)'; commandline = "wsl.exe -d $Distro --cd ~"; icon = 'ms-appx:///ProfileIcons/{9acb9455-ca41-5af7-950f-6bca1bc9722f}.png'; startingDirectory = '~' }) } | ConvertTo-Json -Depth 4
if (-not $CheckOnly) { New-Item -ItemType Directory -Force (Split-Path $frag) | Out-Null }
if ((Test-Path $frag) -and ((Get-Content $frag -Raw).Trim() -eq $wtProfile.Trim())) { Ok '"MarketMind (WSL)" profile present' }
elseif ($CheckOnly) { Would 'add a "MarketMind (WSL)" Windows Terminal profile' }
elseif ($true) { Set-Content -Path $frag -Value $wtProfile -Encoding UTF8; Fix 'added a "MarketMind (WSL)" profile to Windows Terminal (reopen Windows Terminal to see it)' }

# ── 7. Desktop icons and health ──────────────────────────────────────────────
Step 'Desktop icons'
if (-not $CheckOnly) { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\Install-DesktopLauncher.ps1') | Out-Null }
Ok 'MarketMind, Update MarketMind, MarketMind Terminal, Repair MarketMind'
# T-215: runtime data owned by the service user and not world-writable. In place and safe while services run.
Step 'Runtime data permissions'
$p = InWsl 'command -v marketmind >/dev/null && marketmind perms check 2>&1 | tail -1'
if (-not $p.out) { Todo 'marketmind command missing: run Update MarketMind.' }
elseif ($p.code -eq 0) { Ok $p.out }
elseif ($CheckOnly) { Would "correct runtime data ownership/modes ($($p.out))" }
else {
  $f = InWsl 'marketmind perms fix --quiet 2>&1 | tail -1'
  if ($f.code -eq 0) { Fix "runtime data permissions: $($f.out)" } else { Todo "runtime data permissions: $($f.out) (Update MarketMind repeats this fix)" }
}
Step 'Health'
& wsl.exe -d $Distro -- marketmind health

Write-Host "`n  Fixed: $($fixed.Count)   Still to do: $($todo.Count)" -ForegroundColor White
foreach ($t in $todo) { Write-Host "   - $t" -ForegroundColor Red }
Write-Host "  Log: $log"
try { Stop-Transcript | Out-Null } catch { }
if (-not $CheckOnly) { [void](Read-Host "`nPress Enter to close") }
