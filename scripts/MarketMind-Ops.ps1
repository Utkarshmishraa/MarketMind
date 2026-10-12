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

# ---- T-343 one launcher: the ONE implementation of "make every Windows-side registration exist and be current" ----
# Called by Start-MarketMind.ps1 (every launch) and Update-MarketMind.ps1. Idempotent, never throws, never blocks: each step is
# try/caught and reported as one line (console + C:\ProgramData\MarketMind\Logs\launch.log, T-382). Needs MarketMind-Policy.ps1 dot-sourced first.
$script:MmIconSetVersion = 'T343-1'

function Get-MmStateDir { $d = Join-Path $env:LOCALAPPDATA 'MarketMind'; if (-not (Test-Path $d)) { New-Item -ItemType Directory -Force -Path $d | Out-Null }; return $d }

# T-382: launch.log lives in the shared folder (C:\ProgramData\MarketMind\Logs) so both Windows accounts read the same log;
# falls back to %LOCALAPPDATA%\MarketMind when the shared folder is not writable. The per-user stamp files stay in LOCALAPPDATA.
function Get-MmLaunchLogPath {
  try {
    if (-not (Get-Command Get-MmSharedDir -ErrorAction SilentlyContinue)) { . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1') }
    return (Join-Path (Get-MmSharedDir 'Logs' -Quiet) 'launch.log')
  } catch { return (Join-Path (Get-MmStateDir) 'launch.log') }
}
function Write-MmLaunchLog([string]$Step, [string]$State, [string]$Detail = '') {
  try { Add-Content -Path (Get-MmLaunchLogPath) -Value ("{0:s} {1}: {2} - {3}" -f (Get-Date), $Step, $State, $Detail) -Encoding UTF8 } catch { }
}

function Get-MmFileHash([string[]]$Paths) {
  $sb = New-Object Text.StringBuilder
  foreach ($p in $Paths) { if (Test-Path $p) { [void]$sb.Append((Get-FileHash -Algorithm SHA256 -Path $p).Hash) } }
  return $sb.ToString()
}

# Desktop shortcuts that point into THIS checkout but are no longer part of the desktop set are removed; nothing else is touched.
function Remove-MmStaleShortcuts([string]$Root, [string]$Destination, [string[]]$Keep) {
  $removed = @()
  if (-not (Test-Path $Destination)) { return $removed }
  $shell = New-Object -ComObject WScript.Shell
  $rootFull = ([IO.Path]::GetFullPath($Root)).TrimEnd('\') + '\'
  foreach ($f in Get-ChildItem -Path $Destination -Filter '*.lnk' -ErrorAction SilentlyContinue) {
    if ($Keep -contains $f.Name) { continue }
    try {
      $target = $shell.CreateShortcut($f.FullName).TargetPath
      if ($target -and ([IO.Path]::GetFullPath($target)).StartsWith($rootFull, [StringComparison]::OrdinalIgnoreCase)) { Remove-Item -LiteralPath $f.FullName -Force; $removed += $f.Name }
    } catch { }
  }
  return $removed
}

function Invoke-MmEnsureRegistrations([string]$Root, [string]$Distro = 'Ubuntu-22.04', [string]$Destination = [Environment]::GetFolderPath('Desktop'),
                                       [switch]$Force, [switch]$SkipTasks, [switch]$SkipWsl, [switch]$Quiet) {
  $results = New-Object System.Collections.ArrayList
  $emit = {
    param($step, $state, $detail)
    [void]$results.Add([pscustomobject]@{ Step = $step; State = $state; Detail = $detail })
    Write-MmLaunchLog $step $state $detail
    if (-not $Quiet) { $c = 'Green'; if ($state -eq 'WARN') { $c = 'Yellow' } elseif ($state -eq 'SKIP') { $c = 'Gray' }; Write-Host "    [$state] ${step}: $detail" -ForegroundColor $c }
  }
  $frozen = $false
  try { if (Get-Command Get-MmFreeze -ErrorAction SilentlyContinue) { $frozen = ((Get-MmFreeze $Root).State -eq 'FROZEN') } } catch { }
  $ps = 'powershell.exe'; $common = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File')
  $stateDir = Get-MmStateDir

  # 1. Desktop icons (registration only; cannot change the running release, so allowed in the freeze window). Refreshed when the stamp,
  #    the installer script or the destination changed or an icon is missing; otherwise a cheap "current".
  try {
    $inst = Join-Path $Root 'scripts\Install-DesktopLauncher.ps1'
    $stampFile = Join-Path $stateDir 'desktop-icons.stamp'
    $want = "$script:MmIconSetVersion|$Destination|$(Get-MmFileHash @($inst))"
    $have = ''; if (Test-Path $stampFile) { $have = (Get-Content $stampFile -Raw).Trim() }
    $missing = -not ((Test-Path (Join-Path $Destination 'MarketMind.exe')) -and (Test-Path (Join-Path $Destination 'MarketMind Tools.lnk')))
    if ($Force -or $missing -or $have -ne $want) {
      & $ps @common $inst -Destination $Destination 2>&1 | Out-Null
      if ($LASTEXITCODE -eq 0) { Set-Content -Path $stampFile -Value $want -Encoding ASCII; & $emit 'desktop icons' 'DONE' 'MarketMind, Update, Repair, Tools registered' }
      else { & $emit 'desktop icons' 'WARN' "installer exit $LASTEXITCODE (run Repair MarketMind)" }
    } else { & $emit 'desktop icons' 'OK' 'current' }
  } catch { & $emit 'desktop icons' 'WARN' $_.Exception.Message }

  # 2 + 3. Scheduled tasks: evening study + WSL watchdog (live machines only; the installers remove them elsewhere).
  if ($SkipTasks) { & $emit 'scheduled tasks' 'SKIP' 'not requested' }
  else {
    try {
      $live = Test-MmLiveMachine $Root
      $stampFile = Join-Path $stateDir 'tasks.stamp'
      $scripts = @('Install-StudySchedule.ps1', 'Install-WslWatchdog.ps1') | ForEach-Object { Join-Path $Root "scripts\$_" }
      $want = "live=$live|$(Get-MmFileHash $scripts)"
      $have = ''; if (Test-Path $stampFile) { $have = (Get-Content $stampFile -Raw).Trim() }
      $tasks = 'MarketMind Evening Study', 'MarketMind WSL Watchdog'
      $present = @($tasks | Where-Object { Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue })
      $inSync = ($live -and $present.Count -eq 2) -or (-not $live -and $present.Count -eq 0)
      if ($Force -or $have -ne $want -or -not $inSync) {
        foreach ($s in $scripts) { & $ps @common $s 2>&1 | Out-Null }
        Set-Content -Path $stampFile -Value $want -Encoding ASCII
        & $emit 'scheduled tasks' 'DONE' $(if ($live) { 'evening study + WSL watchdog registered' } else { 'not a live machine: none registered' })
      } else { & $emit 'scheduled tasks' 'OK' $(if ($live) { 'evening study + WSL watchdog current' } else { 'not a live machine: none needed' }) }
    } catch { & $emit 'scheduled tasks' 'WARN' $_.Exception.Message }
  }

  # 4. WSL side (timers: preopen-check, disk-guard, bundle, recorder, ban-list ...): read-only check first; fix via post-update only outside the freeze.
  if ($SkipWsl) { & $emit 'WSL timers/units' 'SKIP' 'not requested' }
  else {
    try {
      if (-not (Test-MmCommand $Distro 'post-update')) { & $emit 'WSL timers/units' 'WARN' 'deployed release has no post-update yet: run MarketMind Update' }
      else {
        & wsl.exe -d $Distro -u root -- marketmind post-update --check 2>&1 | Out-Null
        if ($LASTEXITCODE -eq 0) { & $emit 'WSL timers/units' 'OK' 'all timers enabled and running' }
        elseif ($frozen) { & $emit 'WSL timers/units' 'WARN' 'something needs attention; fixing waits until after 15:45 (freeze window), read-only now' }
        else {
          & wsl.exe -d $Distro -u root -- marketmind post-update 2>&1 | Out-Null
          if ($LASTEXITCODE -eq 0) { & $emit 'WSL timers/units' 'DONE' 'post-update applied' } else { & $emit 'WSL timers/units' 'WARN' 'post-update reports attention: run MarketMind Update' }
        }
      }
    } catch { & $emit 'WSL timers/units' 'WARN' $_.Exception.Message }
  }
    return , $results.ToArray()
}
