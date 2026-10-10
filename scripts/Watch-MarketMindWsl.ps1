#Requires -Version 5.1
<#
.SYNOPSIS
  Windows-side watchdog for WSL (T-255, ADR-13). The WSL watchdog lives inside the VM it would have to restart, so
  this scheduled task (live machines only, every WIN_WATCHDOG_INTERVAL_MINUTES, see deploy/ops.conf) checks from
  Windows, in market hours only, that WSL and the Orchestrator's /health answer. If WSL or the distro is not
  running, or the services are down, it starts WSL (the launcher's keep-alive) and the MarketMind services, logs
  an incident and shows a Windows notification.
  HARD RULES: never `wsl --shutdown`, never `wsl --update`, never a WSL restart. It only STARTS things, and only
  inside the freeze window (trading day 08:30-15:45 IST); outside it does nothing. It never logs in to Kite.
  -DryRun prints the decision and changes nothing.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$DryRun, [switch]$AnyMachine,
  [switch]$WebAccessOnly)   # T-383: used by the elevated on-demand task "MarketMind Web Access Reapply": only re-applies LAN/Tailscale access
$ErrorActionPreference = 'Continue'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')

# Pure decision (unit-tested): what to do given the facts. Never returns a shutdown/restart/update action.
function Get-MmWslAction([bool]$MarketHours, [bool]$IsLive, [bool]$WslRunning, [bool]$HealthOk) {
  if (-not $IsLive) { return 'none-not-live' }
  if (-not $MarketHours) { return 'none-outside-market-hours' }
  if (-not $WslRunning) { return 'start-wsl-and-services' }
  if (-not $HealthOk) { return 'start-services' }
  return 'none-healthy'
}

function Test-MmHealth {
  try {
    $r = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8001/health' -TimeoutSec 8
    if ($r.StatusCode -ne 200) { return $false }
    try { $j = $r.Content | ConvertFrom-Json; if ($j.PSObject.Properties.Name -contains 'ready' -and $j.ready -eq $false) { return $false } } catch { }
    return $true
  } catch { return $false }
}

function Test-MmWslRunning([string]$Distro) {
  $running = @((& wsl.exe --list --running --quiet 2>$null) -replace "`0", '' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
  return ($running -contains $Distro)
}

# T-549 (9 Oct 13:52-14:41): the keep-alive this watchdog started with Start-Process was a child of the scheduled task
# and died when the task ended, so Ubuntu terminated ~13 s after every start and the next run started it again (26
# instance restarts in market hours). Start the owner's persistent keep-alive logon task instead (either name, T-507);
# without a startable one, create the keep-alive through WMI so it is not part of this task's process tree.
function Start-MmKeepAlive([string]$Distro) {
  $task = @('MarketMind-WSL-KeepAlive', 'MarketInteliAssist-WSL' | ForEach-Object { Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue } | Where-Object { $_ })[0]
  if ($task -and $task.State -ne 'Running') {
    try { Start-ScheduledTask -TaskName $task.TaskName -ErrorAction Stop; return "started logon task $($task.TaskName)" } catch { }
  }
  $cmd = "wsl.exe -d $Distro -u root -- sh -c ""exec sleep infinity"""
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd }
  $why = if ($task) { "logon task $($task.TaskName) is $($task.State)" } else { 'no keep-alive logon task registered (T-507)' }
  return "WMI keep-alive pid $($r.ProcessId) ($why)"
}

function Write-MmWatchLog([string]$Message) {
  $dir = Join-Path $env:LOCALAPPDATA 'MarketMind'
  New-Item -ItemType Directory -Force $dir | Out-Null
  $line = "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $Message"
  Add-Content -Path (Join-Path $dir 'wsl-watchdog.log') -Value $line -Encoding UTF8
  Write-Host $line
}

function Show-MmNotice([string]$Text) {
  try {
    Add-Type -AssemblyName System.Windows.Forms
    $n = New-Object System.Windows.Forms.NotifyIcon
    $n.Icon = [System.Drawing.SystemIcons]::Warning; $n.Visible = $true
    $n.ShowBalloonTip(15000, 'MarketMind', $Text, [System.Windows.Forms.ToolTipIcon]::Warning)
    Start-Sleep 3; $n.Dispose()
  } catch { }
}

function Invoke-MmWatchdog {
  # Another Windows account owns MarketMind: never start this account's copy (two copies = two Kite sessions).
  . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')
  if (Test-MmGuest) { if ($DryRun) { Write-Host 'decision: none-guest-account' }; return 'none-guest-account' }
  $isLive = $AnyMachine -or (Test-MmLiveMachine $root)
  $frozen = (Get-MmFreeze $root).State -eq 'FROZEN'     # trading day, FREEZE_START..FREEZE_END = market hours
  $wsl = Test-MmWslRunning $Distro
  $health = if ($wsl) { Test-MmHealth } else { $false }
  $action = Get-MmWslAction -MarketHours $frozen -IsLive $isLive -WslRunning $wsl -HealthOk $health
  if ($action -like 'none-*') { if ($DryRun) { Write-Host "decision: $action" }; return $action }
  Write-MmWatchLog "WSL watchdog: $action (wsl running=$wsl, health ok=$health)"
  if ($DryRun) { Write-Host "decision: $action (dry run: nothing changed)"; return $action }
  $conf = Get-MmConf $root
  if ($action -eq 'start-wsl-and-services') {
    # T-549: never a child process of this task for the keep-alive (see Start-MmKeepAlive).
    Write-MmWatchLog "keep-alive: $(Start-MmKeepAlive -Distro $Distro)"
    Start-Sleep 8
  }
  & wsl.exe -d $Distro -u root -- systemctl start marketmind.target mia-athena mia-orchestrator mia-tracker mia-client mia-insight-data marketmind-watchdog.timer 2>&1 | Out-Null
  $deadline = (Get-Date).AddSeconds([int]$conf.WIN_WATCHDOG_START_WAIT_SECONDS)
  $ok = $false
  while ((Get-Date) -lt $deadline -and -not $ok) { Start-Sleep 5; $ok = Test-MmHealth }
  $dir = Join-Path $env:LOCALAPPDATA 'MarketMind\incidents'
  New-Item -ItemType Directory -Force $dir | Out-Null
  $result = if ($ok) { 'services answered again' } else { 'services still not answering - the user must look (double-click Status MarketMind)' }
  @("# Incident: Windows watchdog - $action", '', "- When: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ($env:COMPUTERNAME)", "- WSL running: $wsl; Orchestrator /health ok: $health",
    "- Action: $action (no wsl --shutdown / update / restart is ever run here)", "- Result: $result") |
    Set-Content -Path (Join-Path $dir ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-wsl-watchdog.md')) -Encoding UTF8
  Write-MmWatchLog "WSL watchdog result: $result"
  # T-383: WSL was (re)started, so the WSL VM address (LAN fallback) and the gateway can have changed: re-apply web access silently.
  if ($ok) { try { $w = Invoke-MmEnsureWebAccess -Root $root -Distro $Distro -Quiet; Write-MmWatchLog "web access: $($w.Lan); $($w.Tail)" } catch { Write-MmWatchLog "web access re-apply skipped: $($_.Exception.Message)" } }
  Show-MmNotice "WSL/services were not running during market hours: $result"
  return $action
}

if ($MyInvocation.InvocationName -ne '.') {
  if ($WebAccessOnly) {
    # Elevated helper (scheduled task, highest privileges): never prompts; -NoTask so it does not start itself.
    try { $w = Invoke-MmEnsureWebAccess -Root $root -Distro $Distro -Quiet -NoTask; Write-MmWatchLog "web access (helper): $($w.Lan); $($w.Tail)" } catch { Write-MmWatchLog "web access helper failed: $($_.Exception.Message)" }
  } else { [void](Invoke-MmWatchdog) }
}
