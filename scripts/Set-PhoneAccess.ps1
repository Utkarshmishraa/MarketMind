#Requires -Version 5.1
<#
.SYNOPSIS
  T-231 / R-075 / T-380 "LAN access": open MIA READ-ONLY from a phone or another computer on the HOME network
  only, behind a login screen. Enable-LAN-Access.cmd (= Enable-Phone-Access.cmd) runs this script;
  Disable-LAN-Access.cmd (= Disable-Phone-Access.cmd) runs it with -Disable.

  Enable:  passcode (stored only as a salted hash inside WSL); this PC's Wi-Fi/Ethernet address (Private network
           only); MIA LAN gateway on; Windows port proxy <LAN IP>:3000 -> gateway :3001; firewall rule TCP 3000,
           Private profile, local subnet (or only the devices listed with -AllowDevice). Then it TESTS every layer
           from this PC and prints PASS/FAIL per layer. If Windows cannot reach WSL's 127.0.0.1 it falls back to the
           WSL VM address (changes when WSL restarts: run Enable again).
  Disable: removes the port proxy, the firewall rule, switches LAN access off in MIA and verifies it is closed.
  Devices: -ListDevices / -AllowDevice <ip> / -RevokeDevice <ip> / -ManageDevices (menu). The list lives in
           %ProgramData%\MarketMind\lan-devices.json. Empty list = whole local subnet (passcode still required).

  Rules: never binds or forwards 0.0.0.0 or a public address; never the Public firewall profile; every MIA service
  keeps listening on 127.0.0.1; Tailscale proxies (100.64.0.0/10, Set-RemoteAccess.ps1) are never touched.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Disable, [switch]$LoadOnly,
  [string]$AllowDevice = '', [string]$RevokeDevice = '', [switch]$ListDevices, [switch]$ManageDevices)
$ErrorActionPreference = 'Stop'

$RuleName = 'MarketMind-PhoneAccess'
$RuleDisplay = 'MarketMind LAN access (TCP 3000, home network only)'
$ListenPort = 3000
$GatewayPort = 3001
$DeviceFile = Join-Path $env:ProgramData 'MarketMind\lan-devices.json'
$ReadOnlyLine = 'READ-ONLY: viewing only; approve/skip/settings writes are refused (HTTP 403) until HTTPS exists.'

# -- pure helpers (unit-tested by scripts/tests/Test-PhoneAccess.ps1) ------------------------------------------
function Test-PrivateIPv4([string]$Address) {
  $ip = $null
  if (-not [Net.IPAddress]::TryParse($Address, [ref]$ip) -or $ip.AddressFamily -ne 'InterNetwork') { return $false }
  if ($Address -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { return $false }
  $b = $ip.GetAddressBytes()
  return ($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168)
}

function Test-TailnetListen([string]$Address) { $Address -match '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.' }

# RULE (T-380): the firewall rule and the port proxy never use 0.0.0.0 / "any" or a public address.
function Assert-SafeBindAddress([string]$Address, [switch]$AllowLoopback) {
  if ($AllowLoopback -and $Address -eq '127.0.0.1') { return }
  if (-not (Test-PrivateIPv4 $Address)) { throw "Refusing to use '$Address': only a private home-network address (10.x, 172.16-31.x, 192.168.x) is allowed, never 0.0.0.0 or a public address." }
}

# Candidates: objects with InterfaceAlias, Address, Category (Private/Public/DomainAuthenticated), Metric, HasGateway.
# Virtual adapters (WSL, Hyper-V, VPN, VirtualBox, VMware, loopback) are never chosen.
$VirtualAdapterPattern = 'vEthernet|WSL|Hyper-V|Loopback|VirtualBox|VMware|VPN|TAP|Tailscale|ZeroTier|WireGuard|Bluetooth|Cisco|Fortinet|GlobalProtect|NordLynx|Proton|Wintun|OpenVPN'
function Select-LanCandidate($Candidates) {
  @($Candidates | Where-Object {
      $_.HasGateway -and (Test-PrivateIPv4 $_.Address) -and ($_.InterfaceAlias -notmatch $VirtualAdapterPattern)
    } | Sort-Object Metric, InterfaceAlias) | Select-Object -First 1
}

# Parses `netsh interface portproxy show v4tov4` (language-neutral: rows of four columns).
function ConvertFrom-PortProxyTable([string[]]$Lines) {
  foreach ($line in $Lines) {
    if ($line -match '^\s*(\S+)\s+(\d+)\s+(\S+)\s+(\d+)\s*$') {
      [pscustomobject]@{ ListenAddress = $Matches[1]; ListenPort = [int]$Matches[2]; ConnectAddress = $Matches[3]; ConnectPort = [int]$Matches[4] }
    }
  }
}

# Port proxies this script owns: <LAN>:3000 -> 127.0.0.1:3001 or -> <WSL VM address>:3001 (T-380 fallback).
# Tailscale remote-access proxies (listen address 100.64.0.0/10, owned by Set-RemoteAccess.ps1) are not ours.
function Select-OwnPortProxy($Entries) {
  @($Entries | Where-Object {
      $_.ListenPort -eq $ListenPort -and $_.ConnectPort -eq $GatewayPort -and
      ($_.ConnectAddress -eq '127.0.0.1' -or (Test-PrivateIPv4 $_.ConnectAddress)) -and -not (Test-TailnetListen $_.ListenAddress)
    })
}

function Get-PhoneUrl([string]$Address) { "http://${Address}:$ListenPort" }

# .wslconfig text -> networkingMode (nat|mirrored|...) and localhostForwarding (true/false/'' = default true).
function ConvertFrom-WslConfig([string]$Text) {
  $mode = 'nat'; $fwd = ''
  foreach ($line in ("$Text" -split "`r?`n")) {
    if ($line -match '^\s*networkingMode\s*=\s*(\w+)') { $mode = $Matches[1].ToLower() }
    if ($line -match '^\s*localhostForwarding\s*=\s*(\w+)') { $fwd = $Matches[1].ToLower() }
  }
  [pscustomobject]@{ NetworkingMode = $mode; LocalhostForwarding = $fwd }
}

# Fallback decision. Input: Mirrored (bool), LoopbackOk (Windows reached 127.0.0.1:3001), WslAddress (first token
# of `hostname -I`). Output: Mode loopback|wsl-vm|none and the connect address for the port proxy.
function Select-ConnectTarget($State) {
  if ($State.LoopbackOk) {
    $note = if ($State.Mirrored) { 'mirrored networking: Windows reaches WSL on 127.0.0.1' } else { 'WSL localhost forwarding works' }
    return [pscustomobject]@{ Mode = 'loopback'; Address = '127.0.0.1'; Note = $note }
  }
  if ($State.WslAddress -and (Test-PrivateIPv4 $State.WslAddress)) {
    return [pscustomobject]@{ Mode = 'wsl-vm'; Address = $State.WslAddress
      Note = "Windows cannot reach WSL's 127.0.0.1; using the WSL VM address $($State.WslAddress) (it changes when WSL restarts: run Enable LAN Access again)" }
  }
  [pscustomobject]@{ Mode = 'none'; Address = ''; Note = 'neither 127.0.0.1 nor a WSL VM address reaches the gateway' }
}

# Device list merge: private IPv4 only, unique, sorted; Remove wins.
function Merge-DeviceList([string[]]$Existing, [string[]]$Add, [string[]]$Remove) {
  $set = @{}
  foreach ($d in @($Existing) + @($Add)) { if ($d -and (Test-PrivateIPv4 $d.Trim())) { $set[$d.Trim()] = $true } }
  foreach ($d in @($Remove)) { if ($d) { $set.Remove($d.Trim()) } }
  @($set.Keys | Sort-Object { [version]$_ })
}

function Get-FirewallRemoteAddress([string[]]$Devices) {
  $list = @($Devices | Where-Object { $_ -and (Test-PrivateIPv4 $_) })
  if ($list.Count -eq 0) { return @('LocalSubnet') }
  $list
}

# Layer f (this PC opens its own LAN address) can fail only because a host connecting to its own IP is not what a phone does.
# When layers a-e all pass, a failing f is "cannot judge" ($null = SKIP), never FAIL. A passing f stays PASS.
function Resolve-LanLayerF([bool]$FPassed, [bool]$AllOthersPass) {
  if ($FPassed) { return $true }
  if ($AllOthersPass) { return $null }
  return $false
}

# Ordered layer results -> plain-language verdict lines. Each result: Id, Name, Pass ($true/$false/$null=skipped), Fix.
function Get-LanVerdict($Results) {
  $failed = @($Results | Where-Object { $_.Pass -eq $false })
  if ($failed.Count -eq 0) {
    return @('All layers PASS on this PC. If the phone/other PC still cannot open the page: it must be on the SAME Wi-Fi (not a guest network, not mobile data), and the router must not use "AP/client isolation".')
  }
  $i = 1
  foreach ($f in $failed) { "$i. Blocked at layer $($f.Id) ($($f.Name)): $($f.Fix)"; $i++ }
}

# -- shared helpers (no side effects until called; Diagnose-LanAccess.ps1 dot-sources this file with -LoadOnly) --
# Root command inside WSL. The script travels base64-encoded (quotes survive PowerShell 5.1) and is sourced
# through process substitution, so stdin stays free for the passcode (base64), never on a command line.
function Invoke-WslRoot([string]$Command, [string]$StdinText = $null) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Command))
  $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
  try {
    if ($null -ne $StdinText) {
      $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($StdinText))
      $out = $payload | & wsl.exe -d $Distro -u root -- bash -c "source <(echo $b64 | base64 -d)" 2>&1
      $payload = $null
    } else {
      $out = & wsl.exe -d $Distro -u root -- bash -c "source <(echo $b64 | base64 -d)" 2>&1
    }
  } finally { $ErrorActionPreference = $prev }
  return @{ code = $LASTEXITCODE; out = (($out | Out-String).Trim()) }
}
$WebAccess = '. /etc/mia/mia.conf && bash "$APP_DIR/scripts/web-access.sh"'

function Get-OwnPortProxies { Select-OwnPortProxy (ConvertFrom-PortProxyTable (& netsh.exe interface portproxy show v4tov4)) }

function Get-LanCandidates {
  foreach ($cfg in Get-NetIPConfiguration -ErrorAction SilentlyContinue) {
    if (-not $cfg.NetAdapter -or $cfg.NetAdapter.Status -ne 'Up') { continue }
    $netProfile = Get-NetConnectionProfile -InterfaceIndex $cfg.InterfaceIndex -ErrorAction SilentlyContinue | Select-Object -First 1
    foreach ($addr in @($cfg.IPv4Address)) {
      [pscustomobject]@{
        InterfaceAlias = $cfg.InterfaceAlias; Address = $addr.IPAddress; Category = "$($netProfile.NetworkCategory)"
        Metric = [int]((Get-NetIPInterface -InterfaceIndex $cfg.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue).InterfaceMetric)
        HasGateway = [bool]$cfg.IPv4DefaultGateway; Network = "$($netProfile.Name)"
      }
    }
  }
}

function Get-WslNetworkState {
  $cfgPath = Join-Path $env:USERPROFILE '.wslconfig'
  $text = if (Test-Path $cfgPath) { Get-Content $cfgPath -Raw } else { '' }
  ConvertFrom-WslConfig $text
}

# HTTP status from Windows (0 = no connection). Redirects are not followed; 3xx/4xx count as "answered".
function Get-HttpStatus([string]$Url) {
  try {
    $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -MaximumRedirection 0 -TimeoutSec 8 -ErrorAction Stop
    return [pscustomobject]@{ Code = [int]$r.StatusCode; Access = "$($r.Headers['X-MIA-Access'])"; Body = "$($r.Content)" }
  } catch {
    $resp = $_.Exception.Response
    if ($resp) { return [pscustomobject]@{ Code = [int]$resp.StatusCode; Access = "$($resp.Headers['X-MIA-Access'])"; Body = '' } }
    return [pscustomobject]@{ Code = 0; Access = ''; Body = "$($_.Exception.Message)" }
  }
}

function Read-DeviceList {
  if (-not (Test-Path $DeviceFile)) { return @() }
  try { $j = Get-Content $DeviceFile -Raw | ConvertFrom-Json; return @($j.devices | ForEach-Object { "$_" }) } catch { return @() }
}
function Write-DeviceList([string[]]$Devices) {
  $dir = Split-Path $DeviceFile
  if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
  $json = @{ devices = @($Devices); updated = (Get-Date).ToString('s'); note = 'T-380 LAN access: firewall RemoteAddress. Empty = local subnet.' } | ConvertTo-Json
  [IO.File]::WriteAllText($DeviceFile, $json, (New-Object Text.UTF8Encoding $false))
}

# Every layer of the path, tested from this PC. Read-only. Returns ordered results (Id, Name, Pass, Detail, Fix).
function Invoke-LanSelfTest([string]$LanAddress, [string]$ConnectAddress = '127.0.0.1') {
  $res = New-Object System.Collections.ArrayList
  function Add-R($id, $name, $pass, $detail, $fix) { [void]$res.Add([pscustomobject]@{ Id = $id; Name = $name; Pass = $pass; Detail = $detail; Fix = $fix }) }
  $st = Invoke-WslRoot "$WebAccess selftest"
  $unit = if ($st.out -match 'gateway-unit:\s*(\S+)') { $Matches[1] } else { 'unknown' }
  $gw = if ($st.out -match 'gateway-http:\s*(\d+)') { [int]$Matches[1] } else { 0 }
  Add-R 'a' 'mia-lan-gateway service inside WSL' ($unit -eq 'active') "systemctl is-active: $unit" 'run Enable LAN Access again; if it repeats: wsl -u root journalctl -u mia-lan-gateway -n 50'
  Add-R 'b' 'gateway answers on 127.0.0.1:3001 inside WSL' ($gw -gt 0) "HTTP $gw" 'the gateway is not listening: Repair MarketMind, or check journalctl -u mia-lan-gateway / mia-client'
  $c = Get-HttpStatus "http://${ConnectAddress}:$GatewayPort/login"
  Add-R 'c' "Windows reaches the gateway at ${ConnectAddress}:$GatewayPort" ($c.Code -gt 0) "HTTP $($c.Code) (403 'not an allowed LAN host' is fine here)" 'run Enable LAN Access again: it switches to the WSL VM address automatically'
  $proxy = @(Get-OwnPortProxies | Where-Object { $_.ListenAddress -eq $LanAddress -and $_.ConnectAddress -eq $ConnectAddress })
  $svc = Get-Service iphlpsvc -ErrorAction SilentlyContinue
  $dOk = ($proxy.Count -gt 0) -and $svc -and $svc.Status -eq 'Running'
  Add-R 'd' 'Windows port proxy + IP Helper service' $dOk "proxy rows: $($proxy.Count); IP Helper: $(if ($svc) { $svc.Status } else { 'missing' })" 'run Enable LAN Access again (it re-creates the proxy and starts IP Helper)'
  $rule = Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue
  $eOk = $false; $eDetail = 'no rule'
  if ($rule) {
    $netProfile = (Get-LanCandidates | Where-Object Address -eq $LanAddress | Select-Object -First 1).Category
    $addr = ($rule | Get-NetFirewallAddressFilter).RemoteAddress -join ','
    $eOk = ("$($rule.Enabled)" -eq 'True') -and ("$($rule.Profile)" -match 'Private') -and ($netProfile -eq 'Private')
    $eDetail = "enabled: $($rule.Enabled); rule profile: $($rule.Profile); network profile: $netProfile; allowed: $addr"
  }
  Add-R 'e' 'Windows Firewall rule (Private profile)' $eOk $eDetail 'set the Wi-Fi to Private (Settings > Network & internet > Wi-Fi > Private network) and run Enable LAN Access again'
  $f = Get-HttpStatus "http://${LanAddress}:$ListenPort/login"
  $fOk = ($f.Code -eq 200)
  $api = Get-HttpStatus "http://${LanAddress}:$ListenPort/api/orchestrator/health"
  $apiOk = $api.Code -in 303, 307, 401, 403
  $fPass = Resolve-LanLayerF ([bool]($fOk -and $apiOk)) (@($res | Where-Object { $_.Pass -ne $true }).Count -eq 0)
  $fNote = ''; if ($null -eq $fPass) { $fNote = '; cannot judge from this PC (a PC often cannot open its own LAN address): test from another device' }
  Add-R 'f' "this PC opens http://${LanAddress}:$ListenPort/login" $fPass "login: HTTP $($f.Code); /api without login: HTTP $($api.Code) (expect 303/401/403); X-MIA-Access: $($f.Access)$fNote" 'layers a-e decide this one: fix the first failed layer above'
  return $res
}

function Write-SelfTest($Results) {
  foreach ($r in $Results) {
    $tag = if ($null -eq $r.Pass) { 'SKIP' } elseif ($r.Pass) { 'PASS' } else { 'FAIL' }
    $color = if ($tag -eq 'PASS') { 'Green' } elseif ($tag -eq 'FAIL') { 'Red' } else { 'Yellow' }
    Write-Host ("    [{0}] ({1}) {2} - {3}" -f $tag, $r.Id, $r.Name, $r.Detail) -ForegroundColor $color
  }
}

if ($LoadOnly) { return }

# -- elevation --------------------------------------------------------------------------------------------------
$needsAdmin = -not $ListDevices
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($needsAdmin -and -not $isAdmin) {
  $argsList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Distro', $Distro)
  if ($Disable) { $argsList += '-Disable' }
  if ($AllowDevice) { $argsList += @('-AllowDevice', $AllowDevice) }
  if ($RevokeDevice) { $argsList += @('-RevokeDevice', $RevokeDevice) }
  if ($ManageDevices) { $argsList += '-ManageDevices' }
  try { Start-Process powershell.exe -Verb RunAs -ArgumentList $argsList } catch { Write-Host 'Administrator permission was not given; nothing changed.' -ForegroundColor Yellow; Start-Sleep 4 }
  exit 0
}

function Step($m) { Write-Host "`n  > $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "    [OK] $m" -ForegroundColor Green }
function Note($m) { Write-Host "    [!] $m" -ForegroundColor Yellow }
function Stop-WithError($m) { Write-Host "`n  [FAILED] $m" -ForegroundColor Red; Write-Host '  Press Enter to close.'; [void](Read-Host); exit 1 }
function ConvertTo-PlainText([Security.SecureString]$Secure) {
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
  try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

function Update-FirewallDevices([string[]]$Devices) {
  $remote = Get-FirewallRemoteAddress $Devices
  if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) {
    Set-NetFirewallRule -Name $RuleName -RemoteAddress $remote
    Ok "firewall rule now allows: $($remote -join ', ')"
  } else { Ok "saved; applied the next time LAN access is switched on (allowed: $($remote -join ', '))" }
}

# -- devices (T-380) ---------------------------------------------------------------------------------------------
if ($ListDevices -or $AllowDevice -or $RevokeDevice -or $ManageDevices) {
  $host.UI.RawUI.WindowTitle = 'MarketMind - LAN devices'
  $devices = Read-DeviceList
  if ($AllowDevice) {
    if (-not (Test-PrivateIPv4 $AllowDevice)) { Stop-WithError "'$AllowDevice' is not a home-network address (192.168.x, 10.x, 172.16-31.x)." }
    $devices = Merge-DeviceList $devices @($AllowDevice) @(); Write-DeviceList $devices; Update-FirewallDevices $devices
  }
  if ($RevokeDevice) { $devices = Merge-DeviceList $devices @() @($RevokeDevice); Write-DeviceList $devices; Update-FirewallDevices $devices }
  while ($ManageDevices) {
    Write-Host "`n  Allowed devices ($DeviceFile):" -ForegroundColor White
    if ($devices.Count -eq 0) { Write-Host '    (none listed: every device on the home network may open the login page)' } else { $devices | ForEach-Object { Write-Host "    $_" } }
    Write-Host "`n  Find a device's address: phone Wi-Fi settings > (i) > IP address; Windows PC: ipconfig."
    $a = (Read-Host '  A = allow an address, R = revoke one, Enter = done').Trim().ToUpper()
    if ($a -eq 'A') { $ip = (Read-Host '    Address').Trim(); if (Test-PrivateIPv4 $ip) { $devices = Merge-DeviceList $devices @($ip) @(); Write-DeviceList $devices; Update-FirewallDevices $devices } else { Note 'not a home-network address' } }
    elseif ($a -eq 'R') { $ip = (Read-Host '    Address').Trim(); $devices = Merge-DeviceList $devices @() @($ip); Write-DeviceList $devices; Update-FirewallDevices $devices }
    else { break }
  }
  if ($ListDevices) {
    if ($devices.Count -eq 0) { 'No devices listed: the firewall allows the whole local subnet (passcode still required).' } else { $devices }
  }
  exit 0
}

function Confirm-RestartDuringMarket {
  $ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
  $market = $ist.DayOfWeek -notin 'Saturday', 'Sunday' -and $ist.TimeOfDay -ge [TimeSpan]'09:00' -and $ist.TimeOfDay -le [TimeSpan]'15:35'
  if ($market) {
    Note 'Market hours: the MIA web page on this PC restarts for about 30 seconds (the other services keep running).'
    if ((Read-Host '    Continue? (y/N)') -notmatch '^[yY]') { Write-Host '  Nothing changed.'; Start-Sleep 3; exit 0 }
  }
}

$host.UI.RawUI.WindowTitle = if ($Disable) { 'MarketMind - Disable LAN Access' } else { 'MarketMind - Enable LAN Access' }
Write-Host "`n  MarketMind LAN access ($(if ($Disable) { 'disable' } else { 'enable' }))`n" -ForegroundColor White
try {
  if ($Disable) {
    Confirm-RestartDuringMarket
    Step 'Windows port proxy'
    $own = @(Get-OwnPortProxies)
    if ($own.Count -eq 0) { Ok 'none' } else { foreach ($p in $own) { & netsh.exe interface portproxy delete v4tov4 listenaddress=$($p.ListenAddress) listenport=$($p.ListenPort) | Out-Null; Ok "removed $($p.ListenAddress):$($p.ListenPort)" } }
    Step 'Windows Firewall'
    if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName; Ok "removed rule '$RuleName'" } else { Ok 'no rule' }
    Step 'MIA (inside WSL)'
    $r = Invoke-WslRoot "$WebAccess disable"
    if ($r.code -ne 0) { Note "MIA did not confirm: $($r.out)" } else { Ok ($r.out -split "`n" | Select-Object -Last 1) }
    Step 'Verify it is closed'
    $left = @(Get-OwnPortProxies).Count; $ruleLeft = [bool](Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue)
    $lan = Select-LanCandidate (Get-LanCandidates)
    $code = if ($lan) { (Get-HttpStatus "http://$($lan.Address):$ListenPort/login").Code } else { 0 }
    $st = Invoke-WslRoot "$WebAccess selftest"
    $unitOff = $st.out -notmatch 'gateway-unit:\s*active'
    if ($left -eq 0) { Ok 'no port proxy' } else { Note "$left port proxy row(s) left" }
    if (-not $ruleLeft) { Ok 'no firewall rule' } else { Note 'firewall rule still present' }
    if ($code -eq 0) { Ok "LAN address :$ListenPort does not answer" } else { Note "LAN address :$ListenPort still answers (HTTP $code)" }
    if ($unitOff) { Ok 'gateway stopped' } else { Note 'gateway still active' }
    if ($left -eq 0 -and -not $ruleLeft -and $code -eq 0 -and $unitOff) { Write-Host "`n  [PASS] LAN access is OFF. Nothing on this PC is reachable from the Wi-Fi.`n" -ForegroundColor Green }
    else { Write-Host "`n  [FAIL] Something is still open: run Diagnose LAN Access and send the file it writes.`n" -ForegroundColor Red }
    Write-Host '  Press Enter to close.'; [void](Read-Host); exit 0
  }

  Step 'Home network'
  $lan = Select-LanCandidate (Get-LanCandidates)
  if (-not $lan) { Stop-WithError 'No Wi-Fi/Ethernet connection with a home-network address (192.168.x, 10.x, 172.16-31.x) was found. Connect this PC to the home Wi-Fi and run this again.' }
  if ($lan.Category -ne 'Private') {
    Stop-WithError "Windows treats '$($lan.Network)' ($($lan.InterfaceAlias)) as a $($lan.Category) network. LAN access is only allowed on a Private (home) network: Settings > Network & internet > $($lan.InterfaceAlias) > Properties > Private network. Then run this again. Nothing was changed."
  }
  Assert-SafeBindAddress $lan.Address
  Ok "$($lan.InterfaceAlias) '$($lan.Network)' (Private) - this PC is $($lan.Address)"

  Step 'MIA version inside WSL'
  $r = Invoke-WslRoot '. /etc/mia/mia.conf && test -f "$APP_DIR/scripts/web-access.sh" && test -f "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in"'
  if ($r.code -ne 0) { Stop-WithError 'The installed MIA has no LAN access yet. Run "Update MarketMind" first (outside market hours), then this again.' }
  $hasFallback = (Invoke-WslRoot '. /etc/mia/mia.conf && grep -q -- "--bind" "$APP_DIR/scripts/web-access.sh"').code -eq 0
  Ok "LAN access supported$(if (-not $hasFallback) { ' (older version: no WSL-address fallback; Update MarketMind adds it)' })"

  Step 'Passcode (asked on this PC only; at least 8 characters)'
  $status = Invoke-WslRoot "$WebAccess status"
  $haveCode = $status.out -match 'passcode:\s+set'
  $plain = $null
  while ($true) {
    $prompt = if ($haveCode) { '    New passcode (press Enter to keep the current one)' } else { '    New passcode' }
    $plain = ConvertTo-PlainText (Read-Host $prompt -AsSecureString)
    if ($haveCode -and $plain.Length -eq 0) { $plain = $null; Ok 'keeping the current passcode'; break }
    if ($plain.Length -lt 8) { Note 'Too short: use at least 8 characters.'; continue }
    $again = ConvertTo-PlainText (Read-Host '    Type it again' -AsSecureString)
    if ($again -ne $plain) { $again = $null; Note 'The two entries differ. Try again.'; continue }
    $again = $null
    break
  }
  if ($null -ne $plain) {
    $r = Invoke-WslRoot '. /etc/mia/mia.conf && tr -cd "A-Za-z0-9+/=" | base64 -d | bash "$APP_DIR/scripts/web-access.sh" set-passcode' $plain
    $plain = $null; [GC]::Collect()
    if ($r.code -ne 0) { Stop-WithError "The passcode was not stored: $($r.out)" }
    Ok 'stored inside WSL as a salted hash (the passcode itself is not saved anywhere)'
  }

  Confirm-RestartDuringMarket

  Step 'MIA (inside WSL): allow this address, start the login gateway, restart the web client'
  $r = Invoke-WslRoot "$WebAccess enable $($lan.Address)"
  if ($r.code -ne 0) { Stop-WithError "MIA did not switch LAN access on: $($r.out)" }
  Ok ($r.out -split "`n" | Select-Object -Last 1)

  Step 'How Windows reaches WSL'
  $wslNet = Get-WslNetworkState
  $mirrored = $wslNet.NetworkingMode -eq 'mirrored'
  Ok "WSL networking: $($wslNet.NetworkingMode)$(if ($wslNet.LocalhostForwarding) { ", localhostForwarding=$($wslNet.LocalhostForwarding)" })"
  $loopOk = (Get-HttpStatus "http://127.0.0.1:$GatewayPort/login").Code -gt 0
  $wslIp = ''
  if (-not $loopOk) {
    $wslIp = ((& wsl.exe -d $Distro -- hostname -I) -split '\s+' | Where-Object { $_ } | Select-Object -First 1)
  }
  $target = Select-ConnectTarget ([pscustomobject]@{ Mirrored = $mirrored; LoopbackOk = $loopOk; WslAddress = $wslIp })
  if ($target.Mode -eq 'wsl-vm') {
    if (-not $hasFallback) { Stop-WithError "Windows cannot reach WSL's 127.0.0.1:$GatewayPort and this MIA version has no fallback. Run Update MarketMind (outside market hours), then this again." }
    Note $target.Note
    Assert-SafeBindAddress $target.Address
    $r = Invoke-WslRoot "$WebAccess enable $($lan.Address) --bind $($target.Address)"
    if ($r.code -ne 0) { Stop-WithError "MIA could not listen on the WSL address: $($r.out)" }
    Start-Sleep 2
    if ((Get-HttpStatus "http://$($target.Address):$GatewayPort/login").Code -eq 0) { Stop-WithError "Windows cannot reach the gateway on $($target.Address):$GatewayPort either. Run Diagnose LAN Access and send the file." }
  } elseif ($target.Mode -eq 'none') {
    Stop-WithError "Windows cannot reach the MIA gateway inside WSL ($($target.Note)). Run Diagnose LAN Access and send the file."
  }
  Ok $target.Note

  Step 'Windows IP Helper service (needed by the port proxy)'
  $svc = Get-Service iphlpsvc
  if ($svc.StartType -eq 'Disabled') { Set-Service iphlpsvc -StartupType Automatic }
  if ($svc.Status -ne 'Running') { Start-Service iphlpsvc }
  Ok 'running'

  Step "Windows port proxy $($lan.Address):$ListenPort -> $($target.Address):$GatewayPort (MIA login gateway)"
  Assert-SafeBindAddress $lan.Address
  Assert-SafeBindAddress $target.Address -AllowLoopback
  foreach ($p in @(Get-OwnPortProxies)) { & netsh.exe interface portproxy delete v4tov4 listenaddress=$($p.ListenAddress) listenport=$($p.ListenPort) | Out-Null }
  & netsh.exe interface portproxy add v4tov4 listenaddress=$($lan.Address) listenport=$ListenPort connectaddress=$($target.Address) connectport=$GatewayPort | Out-Null
  if ($LASTEXITCODE -ne 0 -or -not (Get-OwnPortProxies | Where-Object ListenAddress -eq $lan.Address)) { Stop-WithError 'netsh could not add the port proxy.' }
  Ok 'added'

  $devices = Read-DeviceList
  $remote = Get-FirewallRemoteAddress $devices
  Step "Windows Firewall (Private profile, TCP $ListenPort, allowed: $($remote -join ', '))"
  if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName }
  New-NetFirewallRule -Name $RuleName -DisplayName $RuleDisplay -Description 'MarketMind T-231/T-380: LAN access to the MIA login page from the home network. Remove with Disable-LAN-Access.cmd.' `
    -Direction Inbound -Action Allow -Protocol TCP -LocalPort $ListenPort -LocalAddress $lan.Address -RemoteAddress $remote -Profile Private | Out-Null
  Ok "rule '$RuleDisplay'"

  Step 'Self-test from this PC (every layer)'
  Start-Sleep 2
  $results = Invoke-LanSelfTest $lan.Address $target.Address
  Write-SelfTest $results
  $verdict = @(Get-LanVerdict $results)
  $allPass = -not ($results | Where-Object { $_.Pass -eq $false })

  $url = Get-PhoneUrl $lan.Address
  if ($allPass) { Write-Host "`n  [PASS] LAN access is ON (home network only, login required)." -ForegroundColor Green }
  else { Write-Host "`n  [FAIL] LAN access is switched on but a layer failed:" -ForegroundColor Red }
  $verdict | ForEach-Object { Write-Host "    $_" }
  Write-Host "`n      Open on the phone / other PC:   $url`n" -ForegroundColor White
  Write-Host "  $ReadOnlyLine" -ForegroundColor Yellow
  Write-Host '  - The device must be on the same Wi-Fi/LAN. Traffic is not encrypted (plain HTTP).'
  Write-Host "  - Limit it to your devices: MarketMind Tools > lan-devices (now: $($remote -join ', '))."
  Write-Host "  - If the router gives this PC a new address, run Enable LAN Access again (or reserve $($lan.Address) in the router)."
  if ($target.Mode -eq 'wsl-vm') { Write-Host '  - WSL-address fallback in use: after a WSL/PC restart run Enable LAN Access again.' -ForegroundColor Yellow }
  Write-Host '  - Problems: Diagnose LAN Access. Switch off: Disable LAN Access.'
  Write-Host "`n  Press Enter to close."; [void](Read-Host)
} catch { Stop-WithError $_.Exception.Message }
