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
  # 5. Web access re-apply helper task (T-383): netsh/firewall/IP Helper need administrator, the launcher and the Windows watchdog
  #    are not elevated and must never prompt, so an on-demand task with highest privileges does that part. It can only be
  #    registered from an elevated run (Update/Repair/Enable LAN Access); a non-elevated run just reports whether it exists.
  if ($SkipTasks) { & $emit 'web access task' 'SKIP' 'not requested' }
  else {
    try {
      $r = Register-MmWebAccessTask -Root $Root -Distro $Distro
      & $emit 'web access task' $r.State $r.Detail
    } catch { & $emit 'web access task' 'WARN' $_.Exception.Message }
  }
  return , $results.ToArray()
}

# ---- T-383: LAN access (T-231/T-380) and Tailscale remote access (T-304) survive restarts ---------------------------------
# Every launch (Start-MarketMind.ps1) and the Windows WSL watchdog (after it started WSL again) call Invoke-MmEnsureWebAccess:
# when /etc/mia/web-access.env says MIA_WEB_ACCESS=on it re-applies silently what a restart or DHCP can have changed (port
# proxy, gateway bind address, IP Helper, firewall rule, gateway unit, tailnet proxy), runs the same layer self-test as Enable
# LAN Access and prints ONE summary line per access kind. Never prompts, never touches the passcode. The web client restart
# (needed when the allowed host list changes) is not done during the market session (09:15-15:30 IST): it is reported.
# The decision ("needs reapply?") is the pure function Get-MmWebAccessPlan (unit-tested in scripts/tests/Test-OpsScripts.ps1).
$script:MmWebAccessTask = 'MarketMind Web Access Reapply'
$script:MmLanRuleName = 'MarketMind-PhoneAccess'
$script:MmTailRuleName = 'MarketMind-RemoteAccess'

function Test-MmPrivateIPv4([string]$Address) {
  if ("$Address" -notmatch '^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$') { return $false }
  $a = [int]$Matches[1]; $b = [int]$Matches[2]
  foreach ($o in 1..4) { if ([int]$Matches[$o] -gt 255) { return $false } }
  return ($a -eq 10) -or ($a -eq 172 -and $b -ge 16 -and $b -le 31) -or ($a -eq 192 -and $b -eq 168)
}
function Test-MmTailnetHost([string]$Address) {
  if ("$Address" -match '^100\.(\d{1,3})\.\d{1,3}\.\d{1,3}$') { return ([int]$Matches[1] -ge 64 -and [int]$Matches[1] -le 127) }
  return ("$Address" -match '\.ts\.net$')
}

# Market session (web client restarts are reported, not done): trading day, 09:15-15:30 in the policy time zone.
function Test-MmMarketSession([string]$Root, [datetime]$NowUtc = [DateTime]::MinValue) {
  if (-not (Get-Command Get-MmConf -ErrorAction SilentlyContinue)) { . (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1') }
  $conf = Get-MmConf $Root
  if ($NowUtc -eq [DateTime]::MinValue) { $NowUtc = [DateTime]::UtcNow }
  $ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::SpecifyKind($NowUtc, 'Utc'), $conf.FREEZE_TZ)
  $t = [TimeSpan]::new($ist.Hour, $ist.Minute, 0)
  return ((Test-MmTradingDay $ist.Date $conf $Root) -and $t -ge [TimeSpan]'09:15' -and $t -le [TimeSpan]'15:30')
}

# `web-access.sh status` + `selftest` text -> facts (pure).
function ConvertFrom-MmWebAccessStatus([string]$StatusText, [string]$SelfTestText) {
  $hosts = @()
  if ("$StatusText" -match '(?m)^hosts:\s*(\S+)\s*$') { $hosts = @($Matches[1] -split ',' | Where-Object { $_ }) }
  [pscustomobject]@{
    On = ("$StatusText" -match '(?m)^access:\s+on\s*$')
    Hosts = $hosts
    LanHost = @($hosts | Where-Object { Test-MmPrivateIPv4 $_ } | Select-Object -First 1) -join ''
    TailHosts = @($hosts | Where-Object { Test-MmTailnetHost $_ })
    GatewayActive = ("$SelfTestText" -match 'gateway-unit:\s*active')
    GatewayBind = $(if ("$SelfTestText" -match '(?m)^gateway-bind:[ \t]*(\d\S*)') { $Matches[1] } else { '' })
    GatewayBindPort = $(if ("$SelfTestText" -match 'gateway-bind-port:\s*(\d+)') { [int]$Matches[1] } else { 3001 })
    WslAddresses = $(if ("$SelfTestText" -match '(?m)^wsl-addresses:[ \t]*(.*)$') { @($Matches[1].Trim() -split '\s+' | Where-Object { $_ }) } else { @() })
    WslAddress = $(if ("$SelfTestText" -match 'wsl-address:\s*(\d{1,3}(\.\d{1,3}){3})') { $Matches[1] } else { '' })
  }
}

# PURE decision. $S (all plain values): LanOn, LanHost, PcAddress, LoopbackOk, WslAddress, GatewayBind, GatewayActive,
# LanProxies (objects ListenAddress/ConnectAddress for :3000 -> :3001 rows with a private listen address), IpHelperRunning,
# LanRuleAddress ('' = no enabled rule), TailOn, TailIp, TailHosts, TailProxies (tailnet listen addresses), TailRuleAddress,
# ClientRestartAllowed; T-380: Mirrored (WSL holds PcAddress), GatewayBindPort, HyperVRuleAddress ('' = no rule).
# Mirrored: the gateway listens on PcAddress:3010 itself, NO LAN port proxy (lan-proxy-remove), Hyper-V rule (lan-hyperv).
# Returns actions: Id, Needs (wsl | admin | none), Why, Deferred (true = restarts the web client, not now).
function Get-MmWebAccessPlan($S) {
  $plan = New-Object System.Collections.ArrayList
  $add = { param($id, $needs, $why, $client, $extra)
    [void]$plan.Add([pscustomobject]@{ Id = $id; Needs = $needs; Why = $why; Deferred = [bool]($client -and -not $S.ClientRestartAllowed); Value = "$extra" }) }
  if (-not $S.LanOn -and -not $S.TailOn) { return @() }
  if (-not $S.GatewayActive) { & $add 'gateway-start' 'wsl' 'mia-lan-gateway is not active' $false '' }
  $wantBind = "$($S.GatewayBind)"
  if ($S.LanOn) {
    if (-not $S.PcAddress) { & $add 'lan-no-address' 'none' 'no home-network (Private) address on this PC' $false '' }
    else {
      if ($S.Mirrored) {
        if ("$($S.GatewayBind)" -ne $S.PcAddress -or [int]$S.GatewayBindPort -ne 3010) { [void]$plan.Add([pscustomobject]@{ Id = 'gateway-bind'; Needs = 'wsl'; Why = "mirrored networking: gateway '$($S.GatewayBind):$($S.GatewayBindPort)' -> '$($S.PcAddress):3010'"; Deferred = $false; Value = "$($S.PcAddress)" }) }
        if ($S.PcAddress -ne $S.LanHost) { & $add 'lan-host' 'wsl' "this PC is now $($S.PcAddress), MIA allows '$($S.LanHost)' (web client restart)" $true $S.PcAddress }
        if (@($S.LanProxies).Count) { & $add 'lan-proxy-remove' 'admin' "mirrored networking: remove the LAN port proxy ($(@($S.LanProxies | ForEach-Object { $_.ListenAddress }) -join ', '))" $false '' }
        if ("$($S.LanRuleAddress)" -ne $S.PcAddress -or ($S.LanRulePort -and "$($S.LanRulePort)" -ne '3010')) { & $add 'lan-firewall' 'admin' "firewall rule for $($S.PcAddress):3010" $false $S.PcAddress }
        if ("$($S.HyperVRuleAddress)" -ne $S.PcAddress) { & $add 'lan-hyperv' 'admin' "Hyper-V firewall rule for $($S.PcAddress):3010 (WSL)" $false $S.PcAddress }
      } else {
      $privWsl = Test-MmPrivateIPv4 $S.WslAddress
      if ($S.LoopbackOk) { if ($wantBind -and $wantBind -ne $S.WslAddress) { $wantBind = '' } }
      else { if ($privWsl) { $wantBind = $S.WslAddress } else { $wantBind = '' } }
      if ($wantBind -ne "$($S.GatewayBind)") { & $add 'gateway-bind' 'wsl' "gateway bind address '$($S.GatewayBind)' -> '$wantBind' (WSL address changed)" $false $wantBind }
      if ($S.PcAddress -ne $S.LanHost) { & $add 'lan-host' 'wsl' "this PC is now $($S.PcAddress), MIA allows '$($S.LanHost)' (web client restart)" $true $S.PcAddress }
      $connects = @(); if ($S.LoopbackOk) { $connects += '127.0.0.1' }; if ($wantBind) { $connects += $wantBind }
      if ($connects.Count -eq 0) { & $add 'lan-unreachable' 'none' 'Windows reaches neither 127.0.0.1:3001 nor a private WSL address' $false '' }
      else {
        $good = @($S.LanProxies | Where-Object { $_.ListenAddress -eq $S.PcAddress -and $connects -contains $_.ConnectAddress })
        if ($good.Count -eq 0) { & $add 'lan-proxy' 'admin' "port proxy $($S.PcAddress):3000 -> $($connects[0]):3001" $false $connects[0] }
        if ("$($S.LanRuleAddress)" -ne $S.PcAddress) { & $add 'lan-firewall' 'admin' "firewall rule for $($S.PcAddress)" $false $S.PcAddress }
      }
      if ($S.GatewayBindPort -and [int]$S.GatewayBindPort -eq 3010 -and -not @($plan | Where-Object { $_.Id -eq 'gateway-bind' }).Count) { & $add 'gateway-bind' 'wsl' 'NAT networking: gateway back to port 3001' $false $wantBind }
      if ($S.HyperVRuleAddress) { & $add 'lan-hyperv-remove' 'admin' 'NAT networking: Hyper-V rule not needed' $false '' }
      }
    }
  }
  if ($S.TailOn) {
    if (-not $S.TailIp) { & $add 'tail-not-running' 'none' 'Tailscale is not running or not signed in on this PC' $false '' }
    else {
      if (@($S.TailHosts) -notcontains $S.TailIp) { & $add 'tail-hosts' 'wsl' "tailnet address is now $($S.TailIp) (web client restart)" $true $S.TailIp }
      if (@($S.TailProxies) -notcontains $S.TailIp) { & $add 'tail-proxy' 'admin' "port proxy $($S.TailIp):3000 -> 127.0.0.1:3001" $false $S.TailIp }
      if ("$($S.TailRuleAddress)" -ne $S.TailIp) { & $add 'tail-firewall' 'admin' "firewall rule for $($S.TailIp)" $false $S.TailIp }
    }
  }
  $needsProxy = (($S.LanOn -and [bool]$S.PcAddress -and -not $S.Mirrored) -or ($S.TailOn -and [bool]$S.TailIp))
  if ((-not $S.IpHelperRunning) -and $needsProxy) {
    & $add 'iphelper' 'admin' 'IP Helper service (iphlpsvc) is not running' $false ''
  }
  return $plan.ToArray()    # callers wrap the result in @()
}

# One summary line per access kind (pure). $Lan/$Tail: On, Url, SelfTest (array of Id/Name/Pass or $null), Deferred (text), Pending (text).
function Get-MmWebAccessSummary([string]$Kind, $Info) {
  if (-not $Info.On) { return "${Kind}: OFF" }
  $line = "${Kind}: ON $($Info.Url)"
  if ($null -eq $Info.SelfTest) { $line += ' (self-test unavailable)' }
  else {
    $failed = @($Info.SelfTest | Where-Object { $_.Pass -eq $false })
    $unjudged = @($Info.SelfTest | Where-Object { $null -eq $_.Pass })
    if ($failed.Count -eq 0 -and $unjudged.Count -gt 0) { $line += " (self-test PASS; layer $($unjudged[0].Id) cannot be judged from this PC: test from another device)" }
    elseif ($failed.Count -eq 0) { $line += ' (self-test PASS)' } else { $line += " (self-test FAIL at layer $($failed[0].Id): $($failed[0].Name))" }
  }
  if ($Info.Pending) { $line += " - $($Info.Pending)" }
  if ($Info.Deferred) { $line += " - $($Info.Deferred)" }
  return $line
}

function Invoke-MmWslRootText([string]$Distro, [string]$Command) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Command))
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try { $out = & wsl.exe -d $Distro -u root -- bash -c "source <(echo $b64 | base64 -d)" 2>&1 } finally { $ErrorActionPreference = $prev }
  return @{ code = $LASTEXITCODE; out = (($out | Out-String).Trim()) }
}
$script:MmWebAccessSh = 'set -e; . /etc/mia/mia.conf; bash "$APP_DIR/scripts/web-access.sh"'

function Get-MmPortProxyRows {
  foreach ($line in @(& netsh.exe interface portproxy show v4tov4 2>$null)) {
    if ($line -match '^\s*(\S+)\s+(\d+)\s+(\S+)\s+(\d+)\s*$') { [pscustomobject]@{ ListenAddress = $Matches[1]; ListenPort = [int]$Matches[2]; ConnectAddress = $Matches[3]; ConnectPort = [int]$Matches[4] } }
  }
}
function Get-MmFirewallLocalAddress([string]$Name) {
  $rule = Get-NetFirewallRule -Name $Name -ErrorAction SilentlyContinue
  if (-not $rule -or "$($rule.Enabled)" -ne 'True') { return '' }
  return (@(($rule | Get-NetFirewallAddressFilter -ErrorAction SilentlyContinue).LocalAddress) -join ',')
}

function Get-MmFirewallLocalPort([string]$Name) {
  $rule = Get-NetFirewallRule -Name $Name -ErrorAction SilentlyContinue
  if (-not $rule) { return '' }
  return (@(($rule | Get-NetFirewallPortFilter -ErrorAction SilentlyContinue).LocalPort) -join ',')
}

# The LAN side of the picture, read with the helpers of Set-PhoneAccess.ps1 (dot-sourced -LoadOnly into THIS scope only).
function Get-MmLanFacts([string]$Distro, [string[]]$WslAddresses = @()) {
  . (Join-Path $PSScriptRoot 'Set-PhoneAccess.ps1') -LoadOnly -Distro $Distro
  $ErrorActionPreference = 'Continue'
  $lan = Select-LanCandidate (Get-LanCandidates)
  $pc = ''; if ($lan -and $lan.Category -eq 'Private') { $pc = $lan.Address }
  $loop = (Get-HttpStatus "http://127.0.0.1:${GatewayPort}/login").Code -gt 0
  $rows = @(Get-MmPortProxyRows | Where-Object { $_.ListenPort -eq $ListenPort -and $_.ConnectPort -eq $GatewayPort -and (Test-PrivateIPv4 $_.ListenAddress) })
  $mode = Resolve-WslNetMode (Get-WslNetworkState).NetworkingMode $WslAddresses $pc
  $hvAddr = ''
  if (Test-HyperVFirewallCmdlets) { $hv = Get-NetFirewallHyperVRule -Name $HyperVRuleName -ErrorAction SilentlyContinue | Select-Object -First 1; if ($hv -and "$($hv.Enabled)" -eq 'True') { $hvAddr = (@($hv.LocalAddresses) -join ',') } }
  [pscustomobject]@{ PcAddress = $pc; PcAdapter = $(if ($lan) { "$($lan.InterfaceAlias) ($($lan.Category))" } else { 'none' }); LoopbackOk = $loop; LanProxies = $rows
    Mirrored = ($mode.Mode -eq 'mirrored'); ModeNote = $mode.Note; HyperVRuleAddress = $hvAddr }
}
function Invoke-MmLanAdminActions([string]$Distro, $Actions) {
  . (Join-Path $PSScriptRoot 'Set-PhoneAccess.ps1') -LoadOnly -Distro $Distro
  $ErrorActionPreference = 'Stop'
  $done = @()
  foreach ($a in $Actions) {
    if ($a.Id -eq 'lan-proxy-remove') {
      $gone = @(Remove-OwnLanPortProxies); $done += "removed LAN port proxy $($gone -join ', ')"
    } elseif ($a.Id -eq 'lan-hyperv') {
      Assert-SafeBindAddress $a.Value
      $lanNow = @(Get-LanCandidates | Where-Object { $_.Address -eq $a.Value }) | Select-Object -First 1
      $subnet = ''; if ($lanNow) { $subnet = Get-LanSubnet $a.Value $lanNow.PrefixLength }
      $remote = @(Get-HyperVRemoteAddress (Read-DeviceList) $subnet)
      if ($remote.Count -eq 0) { $done += 'Hyper-V rule NOT added: the LAN subnet could not be read (run Enable LAN Access)' } else { $done += (Set-OwnHyperVRule $a.Value $remote) }
    } elseif ($a.Id -eq 'lan-hyperv-remove') {
      $done += (Remove-OwnHyperVRule)
    } elseif ($a.Id -eq 'lan-proxy') {
      $pc = $a.Why -replace '^port proxy (\S+):3000.*$', '$1'
      Assert-SafeBindAddress $pc; Assert-SafeBindAddress $a.Value -AllowLoopback
      foreach ($p in @(Get-OwnPortProxies)) { & netsh.exe interface portproxy delete v4tov4 listenaddress=$($p.ListenAddress) listenport=$($p.ListenPort) | Out-Null }
      & netsh.exe interface portproxy add v4tov4 listenaddress=$pc listenport=$ListenPort connectaddress=$($a.Value) connectport=$GatewayPort | Out-Null
      $done += "proxy $pc -> $($a.Value)"
    } elseif ($a.Id -eq 'lan-firewall') {
      Assert-SafeBindAddress $a.Value
      $remote = Get-FirewallRemoteAddress (Read-DeviceList)
      if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName }
      $fwPort = $ListenPort; if ($a.Why -match ':3010$') { $fwPort = $MirroredPort }
      New-NetFirewallRule -Name $RuleName -DisplayName $RuleDisplay -Description 'MarketMind T-231/T-380: LAN access to the MIA login page from the home network. Remove with Disable-LAN-Access.cmd.' `
        -Direction Inbound -Action Allow -Protocol TCP -LocalPort $fwPort -LocalAddress $a.Value -RemoteAddress $remote -Profile Private | Out-Null
      $done += "firewall rule for $($a.Value)"
    }
  }
  return $done
}
function Invoke-MmLanSelfTest([string]$Distro, [string]$PcAddress, [string]$ConnectAddress, [switch]$Mirrored) {
  . (Join-Path $PSScriptRoot 'Set-PhoneAccess.ps1') -LoadOnly -Distro $Distro
  $ErrorActionPreference = 'Continue'
  if (-not (Get-Command Invoke-LanSelfTest -ErrorAction SilentlyContinue)) { return $null }
  return @(Invoke-LanSelfTest $PcAddress $ConnectAddress -Mirrored:$Mirrored)
}

# The Tailscale side, with the helpers of Set-RemoteAccess.ps1 (dot-sourced -LoadOnly into THIS scope only; its own
# Select-OwnPortProxy matches tailnet proxies only).
function Get-MmTailFacts {
  . (Join-Path $PSScriptRoot 'Set-RemoteAccess.ps1') -LoadOnly
  $ErrorActionPreference = 'Continue'
  $ip = ''; $dns = ''
  $ts = Get-TailscaleExe
  if ($ts) {
    $st = ConvertFrom-TailscaleStatus ((& $ts status --json 2>$null) | Out-String)
    if ($st -and $st.Running) { $ip = "$($st.IPv4)"; $dns = "$($st.DnsName)"; if (-not $ip) { $ip = "$(ConvertFrom-TailscaleIp (& $ts ip -4 2>$null))" } }
  }
  $rows = @(Select-OwnPortProxy (Get-MmPortProxyRows) | ForEach-Object { $_.ListenAddress })
  [pscustomobject]@{ TailIp = $ip; TailDns = $dns; TailProxies = $rows; Installed = [bool]$ts }
}
function Invoke-MmTailAdminActions($Actions) {
  . (Join-Path $PSScriptRoot 'Set-RemoteAccess.ps1') -LoadOnly
  $ErrorActionPreference = 'Stop'
  $done = @()
  foreach ($a in $Actions) {
    if (-not (Test-TailnetIPv4 $a.Value)) { throw "refusing '$($a.Value)': not a Tailscale address" }
    if ($a.Id -eq 'tail-proxy') {
      foreach ($p in @(Select-OwnPortProxy (Get-MmPortProxyRows))) { & netsh.exe @(Get-PortProxyDeleteArgs $p.ListenAddress) | Out-Null }
      & netsh.exe @(Get-PortProxyAddArgs $a.Value) | Out-Null
      $done += "tailnet proxy $($a.Value)"
    } elseif ($a.Id -eq 'tail-firewall') {
      if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName }
      $fw = Get-FirewallParams $a.Value
      New-NetFirewallRule @fw | Out-Null
      $done += "tailnet firewall rule for $($a.Value)"
    }
  }
  return $done
}

# Registers (elevated runs only) the on-demand task that performs the administrator part of the re-apply. Returns State/Detail.
function Register-MmWebAccessTask([string]$Root, [string]$Distro = 'Ubuntu-22.04') {
  if (-not (Get-Command Test-MmElevated -ErrorAction SilentlyContinue)) { . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1') }
  $script = Join-Path $Root 'scripts\Watch-MarketMindWsl.ps1'
  $existing = Get-ScheduledTask -TaskName $script:MmWebAccessTask -ErrorAction SilentlyContinue
  $argument = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -WebAccessOnly -Distro $Distro"
  if (-not (Test-MmElevated)) {
    if ($existing) { return @{ State = 'OK'; Detail = 'registered (administrator part of the LAN/remote re-apply runs through it)' } }
    return @{ State = 'WARN'; Detail = 'not registered yet: needs one administrator run (Repair MarketMind or Enable LAN Access); until then a changed address needs Enable LAN Access' }
  }
  if ($existing -and "$($existing.Actions[0].Arguments)" -eq $argument -and "$($existing.Principal.RunLevel)" -eq 'Highest') { return @{ State = 'OK'; Detail = 'current' } }
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $Root -Argument $argument
  $settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
  Register-ScheduledTask -TaskName $script:MmWebAccessTask -Action $action -Settings $settings -Principal $principal -Force `
    -Description 'On demand (no trigger): re-applies the MarketMind LAN/Tailscale port proxy, firewall rule and IP Helper after a restart or address change (T-383). Started by the launcher and the WSL watchdog; never prompts.' | Out-Null
  return @{ State = 'DONE'; Detail = 'registered with highest privileges (on demand, no trigger)' }
}

# Runs the elevated helper task and waits for it. $true when it ran to completion.
function Start-MmWebAccessTask([int]$TimeoutSeconds = 90) {
  $t = Get-ScheduledTask -TaskName $script:MmWebAccessTask -ErrorAction SilentlyContinue
  if (-not $t) { return $false }
  Start-ScheduledTask -TaskName $script:MmWebAccessTask -ErrorAction Stop
  $deadline = (Get-Date).AddSeconds($TimeoutSeconds); $seen = $false
  while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 1500
    $state = "$((Get-ScheduledTask -TaskName $script:MmWebAccessTask -ErrorAction SilentlyContinue).State)"
    if ($state -eq 'Running' -or $state -eq 'Queued') { $seen = $true; continue }
    if ($seen -or ((Get-Date) -gt $deadline.AddSeconds(-$TimeoutSeconds + 6))) { return $true }
  }
  return $false
}

# The entry point. Returns an object with Lan/Tail summary lines (also printed unless -Quiet) and the actions taken/deferred.
# -NoTask: never start the helper task (the elevated helper itself runs with this). Never throws.
function Invoke-MmEnsureWebAccess([string]$Root, [string]$Distro = 'Ubuntu-22.04', [switch]$Quiet, [switch]$NoTask) {
  $out = [pscustomobject]@{ Lan = ''; Tail = ''; Actions = @(); Deferred = @(); Pending = @(); Error = '' }
  $say = { param($text, $color) if (-not $Quiet) { Write-Host "    $text" -ForegroundColor $color } }
  try {
    if (-not (Get-Command Test-MmElevated -ErrorAction SilentlyContinue)) { . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1') }
    $status = Invoke-MmWslRootText $Distro "$script:MmWebAccessSh status"
    if ($status.code -ne 0 -or $status.out -notmatch 'access:') {
      $out.Lan = 'LAN access: unknown (MIA inside WSL did not answer web-access.sh status)'; $out.Tail = 'Remote access: unknown'
      & $say $out.Lan 'Yellow'; Write-MmLaunchLog 'web access' 'WARN' $out.Lan; return $out
    }
    $self = Invoke-MmWslRootText $Distro "$script:MmWebAccessSh selftest"
    $wa = ConvertFrom-MmWebAccessStatus $status.out $self.out
    $lanOn = $wa.On -and [bool]$wa.LanHost
    $tailOn = $wa.On -and (@($wa.TailHosts).Count -gt 0)
    if (-not $lanOn -and -not $tailOn) {
      $out.Lan = 'LAN access: OFF'; $out.Tail = 'Remote access: OFF'
      & $say "$($out.Lan); $($out.Tail)" 'Gray'; Write-MmLaunchLog 'web access' 'OK' 'off'; return $out
    }
    $lan = Get-MmLanFacts $Distro $wa.WslAddresses
    $tail = Get-MmTailFacts
    $svc = Get-Service iphlpsvc -ErrorAction SilentlyContinue
    $S = [pscustomobject]@{
      LanOn = $lanOn; LanHost = $wa.LanHost; PcAddress = $lan.PcAddress; LoopbackOk = $lan.LoopbackOk; WslAddress = $wa.WslAddress
      GatewayBind = $wa.GatewayBind; GatewayActive = $wa.GatewayActive; LanProxies = $lan.LanProxies
      Mirrored = $lan.Mirrored; GatewayBindPort = $wa.GatewayBindPort; HyperVRuleAddress = $lan.HyperVRuleAddress
      IpHelperRunning = [bool]($svc -and $svc.Status -eq 'Running'); LanRuleAddress = (Get-MmFirewallLocalAddress $script:MmLanRuleName); LanRulePort = (Get-MmFirewallLocalPort $script:MmLanRuleName)
      TailOn = $tailOn; TailIp = $tail.TailIp; TailHosts = $wa.TailHosts; TailProxies = $tail.TailProxies
      TailRuleAddress = (Get-MmFirewallLocalAddress $script:MmTailRuleName); ClientRestartAllowed = -not (Test-MmMarketSession $Root)
    }
    $plan = @(Get-MmWebAccessPlan $S)
    $out.Actions = $plan
    $wsl = @($plan | Where-Object { $_.Needs -eq 'wsl' -and -not $_.Deferred })
    $deferred = @($plan | Where-Object { $_.Deferred })
    $admin = @($plan | Where-Object { $_.Needs -eq 'admin' })
    $notes = @($plan | Where-Object { $_.Needs -eq 'none' })
    foreach ($d in $deferred) { $out.Deferred += $d.Why }
    foreach ($n in $notes) { $out.Pending += $n.Why }

    # 1. WSL side (root inside WSL needs no Windows administrator). Gateway restarts are allowed at any time.
    $lanHostAct = @($wsl | Where-Object { $_.Id -eq 'lan-host' })
    $bindAct = @($wsl | Where-Object { $_.Id -eq 'gateway-bind' })
    $wantBind = "$($S.GatewayBind)"; if ($bindAct.Count) { $wantBind = $bindAct[0].Value }
    $wantPort = ''; if ($S.Mirrored) { $wantPort = '3010' }
    if ($wantBind -and -not (Test-MmPrivateIPv4 $wantBind)) { $wantBind = '' }
    if ($lanHostAct.Count) {
      $cmd = "$script:MmWebAccessSh enable $($lanHostAct[0].Value)"; if ($wantBind) { $cmd += " --bind $wantBind" }; if ($wantBind -and $wantPort) { $cmd += " --bind-port $wantPort" }
      $r = Invoke-MmWslRootText $Distro $cmd
      if ($r.code -eq 0) { & $say "[DONE] MIA allows $($lanHostAct[0].Value) (web client restarted)" 'Green'; $S.LanHost = $lanHostAct[0].Value } else { $out.Pending += "MIA did not accept the new address: $($r.out -split "`n" | Select-Object -Last 1)" }
    } elseif ($bindAct.Count) {
      $b = $wantBind
      $cmd = 'f=/etc/mia/lan-gateway.env; if [ ! -f "$f" ]; then printf "MIA_LAN_GATEWAY_BIND=\n" > "$f"; fi; ' +
             "if grep -q '^MIA_LAN_GATEWAY_BIND=' `"`$f`"; then sed -i 's/^MIA_LAN_GATEWAY_BIND=.*/MIA_LAN_GATEWAY_BIND=$b/' `"`$f`"; else printf 'MIA_LAN_GATEWAY_BIND=%s\n' '$b' >> `"`$f`"; fi; " +
             "if grep -q '^MIA_LAN_GATEWAY_BIND_PORT=' `"`$f`"; then sed -i 's/^MIA_LAN_GATEWAY_BIND_PORT=.*/MIA_LAN_GATEWAY_BIND_PORT=$wantPort/' `"`$f`"; else printf 'MIA_LAN_GATEWAY_BIND_PORT=%s\n' '$wantPort' >> `"`$f`"; fi; " +
             'if systemctl restart mia-lan-gateway.service; then sleep 2; systemctl is-active mia-lan-gateway.service; else exit 1; fi'
      $r = Invoke-MmWslRootText $Distro $cmd
      if ($r.code -eq 0) { & $say "[DONE] gateway bind address -> '$b' (gateway restarted)" 'Green' } else { $out.Pending += "gateway bind change failed: $($r.out -split "`n" | Select-Object -Last 1)" }
    }
    if (@($wsl | Where-Object { $_.Id -eq 'gateway-start' }).Count -and -not $lanHostAct.Count) {
      $r = Invoke-MmWslRootText $Distro 'if systemctl start mia-lan-gateway.service; then sleep 2; systemctl is-active mia-lan-gateway.service; else exit 1; fi'
      if ($r.code -eq 0) { & $say '[DONE] mia-lan-gateway started' 'Green' } else { $out.Pending += 'mia-lan-gateway did not start (journalctl -u mia-lan-gateway)' }
    }
    $tailHostAct = @($wsl | Where-Object { $_.Id -eq 'tail-hosts' })
    if ($tailHostAct.Count) {
      $hosts = @($tailHostAct[0].Value); if ($tail.TailDns) { $hosts += $tail.TailDns }
      $r = Invoke-MmWslRootText $Distro "$script:MmWebAccessSh add-hosts $($hosts -join ' ')"
      if ($r.code -eq 0) { & $say "[DONE] MIA allows the tailnet address $($tailHostAct[0].Value) (web client restarted)" 'Green' } else { $out.Pending += "MIA did not accept the tailnet address: $($r.out -split "`n" | Select-Object -Last 1)" }
    }

    # 2. Windows side: directly when elevated, else through the helper task (never a UAC prompt).
    if ($admin.Count) {
      if (Test-MmElevated) {
        $lanAdm = @($admin | Where-Object { $_.Id -in 'lan-proxy', 'lan-firewall', 'lan-proxy-remove', 'lan-hyperv', 'lan-hyperv-remove' }); $tailAdm = @($admin | Where-Object { $_.Id -in 'tail-proxy', 'tail-firewall' })
        if (@($admin | Where-Object { $_.Id -eq 'iphelper' }).Count) {
          if ($svc -and $svc.StartType -eq 'Disabled') { Set-Service iphlpsvc -StartupType Automatic }
          Start-Service iphlpsvc -ErrorAction SilentlyContinue; & $say '[DONE] IP Helper started' 'Green'
        }
        if ($lanAdm.Count) { foreach ($d in (Invoke-MmLanAdminActions $Distro $lanAdm)) { & $say "[DONE] $d" 'Green' } }
        if ($tailAdm.Count) { foreach ($d in (Invoke-MmTailAdminActions $tailAdm)) { & $say "[DONE] $d" 'Green' } }
      } elseif ($NoTask) { $out.Pending += "needs administrator: $(($admin | ForEach-Object { $_.Why }) -join '; ')" }
      else {
        $ran = $false
        try { $ran = Start-MmWebAccessTask } catch { $ran = $false }
        if ($ran) { & $say "[DONE] administrator part applied through the task '$script:MmWebAccessTask': $(($admin | ForEach-Object { $_.Why }) -join '; ')" 'Green' }
        else { $out.Pending += "needs administrator once (task '$script:MmWebAccessTask' missing: run Repair MarketMind or Enable LAN Access): $(($admin | ForEach-Object { $_.Why }) -join '; ')" }
      }
    }

    # 3. Self-test (same layers as Enable LAN Access) and the summary lines.
    $lanInfo = [pscustomobject]@{ On = $lanOn; Url = ''; SelfTest = $null; Deferred = (($out.Deferred | Where-Object { $_ -notmatch 'tailnet' }) -join '; '); Pending = (($out.Pending | Where-Object { $_ -notmatch 'tailnet' }) -join '; ') }
    if ($lanOn -and $S.PcAddress) {
      $lanInfo.Url = "http://$($S.PcAddress):$(if ($S.Mirrored) { 3010 } else { 3000 })"
      $connect = '127.0.0.1'; if (-not $S.LoopbackOk -and $wantBind -and -not $S.Mirrored) { $connect = $wantBind }
      $rows = @(Get-MmPortProxyRows | Where-Object { $_.ListenAddress -eq $S.PcAddress -and $_.ListenPort -eq 3000 })
      if ($rows.Count -and -not $S.Mirrored) { $connect = $rows[0].ConnectAddress }
      $lanInfo.SelfTest = Invoke-MmLanSelfTest $Distro $S.PcAddress $connect -Mirrored:([bool]$S.Mirrored)
      if ($lanInfo.SelfTest -and -not $Quiet) { foreach ($r in $lanInfo.SelfTest) { $tag = 'FAIL'; $c = 'Red'; if ($r.Pass) { $tag = 'PASS'; $c = 'Green' } elseif ($null -eq $r.Pass) { $tag = 'SKIP'; $c = 'Yellow' }; Write-Host ("      [{0}] ({1}) {2} - {3}" -f $tag, $r.Id, $r.Name, $r.Detail) -ForegroundColor $c } }
    } elseif ($lanOn) { $lanInfo.Url = "(MIA allows $($S.LanHost))" }
    if ($lanInfo.Deferred) { $lanInfo.Deferred = "waits until after 15:30 IST (web client restart): $($lanInfo.Deferred)" }
    $out.Lan = Get-MmWebAccessSummary 'LAN access' $lanInfo
    $tailInfo = [pscustomobject]@{ On = $tailOn; Url = ''; SelfTest = $null; Deferred = (($out.Deferred | Where-Object { $_ -match 'tailnet' }) -join '; '); Pending = (($out.Pending | Where-Object { $_ -match 'tailnet|Tailscale' }) -join '; ') }
    if ($tailOn -and $S.TailIp) {
      $tailInfo.Url = "http://$($S.TailIp):3000"
      $code = 0; try { $code = [int](Invoke-WebRequest -UseBasicParsing -Uri "$($tailInfo.Url)/login" -MaximumRedirection 0 -TimeoutSec 8 -ErrorAction Stop).StatusCode } catch { if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode } }
      $tailInfo.SelfTest = @([pscustomobject]@{ Id = 't'; Name = "this PC opens $($tailInfo.Url)/login"; Pass = ($code -eq 200); Detail = "HTTP $code" })
    } elseif ($tailOn) { $tailInfo.Url = "(MIA allows $(@($S.TailHosts) -join ', '))" }
    if ($tailInfo.Deferred) { $tailInfo.Deferred = "waits until after 15:30 IST (web client restart): $($tailInfo.Deferred)" }
    $out.Tail = Get-MmWebAccessSummary 'Remote access' $tailInfo
    $lanColor = 'Green'; if ($out.Lan -match 'FAIL|waits|needs|unavailable') { $lanColor = 'Yellow' }
    $tailColor = 'Green'; if ($out.Tail -match 'FAIL|waits|needs|unavailable|not running') { $tailColor = 'Yellow' }
    & $say $out.Lan $lanColor
    if ($tailOn) { & $say $out.Tail $tailColor }
    Write-MmLaunchLog 'web access' $(if ($lanColor -eq 'Green' -and $tailColor -eq 'Green') { 'OK' } else { 'WARN' }) "$($out.Lan); $($out.Tail)"
  } catch {
    $out.Error = $_.Exception.Message
    if (-not $out.Lan) { $out.Lan = "LAN access: check skipped ($($out.Error))" }
    & $say $out.Lan 'Yellow'; Write-MmLaunchLog 'web access' 'WARN' $out.Error
  }
  return $out
}
