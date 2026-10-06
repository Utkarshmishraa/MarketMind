#Requires -Version 5.1
<#
.SYNOPSIS
  T-231 / R-075: open MIA from a phone or another computer on the HOME Wi-Fi only, behind a login screen.
  Enable-Phone-Access.cmd runs this script; Disable-Phone-Access.cmd runs it with -Disable.

  Enable:  asks for a passcode (twice, hidden) and stores only its salted hash inside WSL; finds this PC's
           Wi-Fi/Ethernet address (refuses unless Windows calls that network "Private"); adds a Windows port proxy
           <LAN IP>:3000 -> 127.0.0.1:3001 (the MIA LAN gateway, which enforces the login) and a firewall rule for
           TCP 3000 limited to the Private profile and the local subnet; switches the LAN host on in MIA and
           restarts the web client; prints the address to open on the phone.
  Disable: removes the port proxy and the firewall rule and switches LAN access off in MIA.

  Both are safe to run again. Every MIA service keeps listening on 127.0.0.1 only; nothing is opened to the
  internet. Traffic on the home Wi-Fi is plain HTTP (see docs/OPERATIONS.md, "Phone access").
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Disable, [switch]$LoadOnly)
$ErrorActionPreference = 'Stop'

$RuleName = 'MarketMind-PhoneAccess'
$RuleDisplay = 'MarketMind phone access (TCP 3000, home Wi-Fi only)'
$ListenPort = 3000
$GatewayPort = 3001

# -- pure helpers (unit-tested by scripts/tests/Test-PhoneAccess.ps1) ------------------------------------------
function Test-PrivateIPv4([string]$Address) {
  $ip = $null
  if (-not [Net.IPAddress]::TryParse($Address, [ref]$ip) -or $ip.AddressFamily -ne 'InterNetwork') { return $false }
  if ($Address -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { return $false }
  $b = $ip.GetAddressBytes()
  return ($b[0] -eq 10) -or ($b[0] -eq 172 -and $b[1] -ge 16 -and $b[1] -le 31) -or ($b[0] -eq 192 -and $b[1] -eq 168)
}

# Candidates: objects with InterfaceAlias, Address, Category (Private/Public/DomainAuthenticated), Metric, HasGateway.
# Virtual adapters (WSL, Hyper-V, VPN, VirtualBox, VMware, loopback) are never chosen.
function Select-LanCandidate($Candidates) {
  $virtual = 'vEthernet|WSL|Hyper-V|Loopback|VirtualBox|VMware|VPN|TAP|Tailscale|ZeroTier|WireGuard|Bluetooth'
  @($Candidates | Where-Object {
      $_.HasGateway -and (Test-PrivateIPv4 $_.Address) -and ($_.InterfaceAlias -notmatch $virtual)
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

# Port proxies this script owns: <any>:3000 -> 127.0.0.1:3001.
function Select-OwnPortProxy($Entries) {
  # Tailscale remote-access proxies (listen address 100.64.0.0/10, owned by Set-RemoteAccess.ps1) are not ours to remove.
  @($Entries | Where-Object { $_.ListenPort -eq $ListenPort -and $_.ConnectAddress -eq '127.0.0.1' -and $_.ConnectPort -eq $GatewayPort -and $_.ListenAddress -notmatch '^100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.' })
}

function Get-PhoneUrl([string]$Address) { "http://${Address}:$ListenPort" }

if ($LoadOnly) { return }

# -- elevation --------------------------------------------------------------------------------------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  $argsList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Distro', $Distro)
  if ($Disable) { $argsList += '-Disable' }
  try { Start-Process powershell.exe -Verb RunAs -ArgumentList $argsList } catch { Write-Host 'Administrator permission was not given; nothing changed.' -ForegroundColor Yellow; Start-Sleep 4 }
  exit 0
}

$host.UI.RawUI.WindowTitle = if ($Disable) { 'MarketMind - Disable Phone Access' } else { 'MarketMind - Enable Phone Access' }
function Step($m) { Write-Host "`n  > $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "    [OK] $m" -ForegroundColor Green }
function Note($m) { Write-Host "    [!] $m" -ForegroundColor Yellow }
function Stop-WithError($m) { Write-Host "`n  [FAILED] $m" -ForegroundColor Red; Write-Host '  Press Enter to close.'; [void](Read-Host); exit 1 }

# Root command inside WSL. The script travels base64-encoded (quotes survive PowerShell 5.1) and is sourced
# through process substitution, so stdin stays free: the passcode is piped there (base64) and never appears on
# a command line.
function Invoke-WslRoot([string]$Command, [string]$StdinText = $null) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Command))
  if ($null -ne $StdinText) {
    # Sent base64-encoded (ASCII): PowerShell 5.1 re-encodes piped text and may prepend a BOM; the receiving
    # side keeps only base64 characters and decodes the exact UTF-8 bytes.
    $payload = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($StdinText))
    $out = $payload | & wsl.exe -d $Distro -u root -- bash -c "source <(echo $b64 | base64 -d)" 2>&1
    $payload = $null
  } else {
    $out = & wsl.exe -d $Distro -u root -- bash -c "source <(echo $b64 | base64 -d)" 2>&1
  }
  return @{ code = $LASTEXITCODE; out = (($out | Out-String).Trim()) }
}
function ConvertTo-PlainText([Security.SecureString]$Secure) {
  $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($Secure)
  try { [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) } finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}
$WebAccess = '. /etc/mia/mia.conf && bash "$APP_DIR/scripts/web-access.sh"'

function Get-OwnPortProxies { Select-OwnPortProxy (ConvertFrom-PortProxyTable (& netsh.exe interface portproxy show v4tov4)) }
function Remove-OwnPortProxies {
  foreach ($p in Get-OwnPortProxies) {
    & netsh.exe interface portproxy delete v4tov4 listenaddress=$($p.ListenAddress) listenport=$($p.ListenPort) | Out-Null
    Ok "removed port proxy $($p.ListenAddress):$($p.ListenPort)"
  }
}

function Confirm-RestartDuringMarket {
  $ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
  $market = $ist.DayOfWeek -notin 'Saturday', 'Sunday' -and $ist.TimeOfDay -ge [TimeSpan]'09:00' -and $ist.TimeOfDay -le [TimeSpan]'15:35'
  if ($market) {
    Note 'Market hours: the MIA web page on this PC restarts for about 30 seconds (the other services keep running).'
    if ((Read-Host '    Continue? (y/N)') -notmatch '^[yY]') { Write-Host '  Nothing changed.'; Start-Sleep 3; exit 0 }
  }
}

Write-Host "`n  MarketMind phone access ($(if ($Disable) { 'disable' } else { 'enable' }))`n" -ForegroundColor White
try {
  if ($Disable) {
    Confirm-RestartDuringMarket
    Step 'Windows port proxy'
    if (-not (Get-OwnPortProxies)) { Ok 'none' } else { Remove-OwnPortProxies }
    Step 'Windows Firewall'
    if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName; Ok "removed rule '$RuleDisplay'" } else { Ok 'no rule' }
    Step 'MIA (inside WSL)'
    $r = Invoke-WslRoot "$WebAccess disable"
    if ($r.code -ne 0) { Note "MIA did not confirm: $($r.out)" } else { Ok ($r.out -split "`n" | Select-Object -Last 1) }
    Write-Host "`n  Phone access is OFF. Nothing on this PC is reachable from the Wi-Fi.`n" -ForegroundColor Green
    Write-Host '  Press Enter to close.'; [void](Read-Host); exit 0
  }

  Step 'Home network'
  $candidates = foreach ($cfg in Get-NetIPConfiguration -ErrorAction SilentlyContinue) {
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
  $lan = Select-LanCandidate $candidates
  if (-not $lan) { Stop-WithError 'No Wi-Fi/Ethernet connection with a home-network address (192.168.x, 10.x, 172.16-31.x) was found. Connect this PC to the home Wi-Fi and run this again.' }
  if ($lan.Category -ne 'Private') {
    Stop-WithError "Windows treats '$($lan.Network)' ($($lan.InterfaceAlias)) as a $($lan.Category) network. Phone access is only allowed on a Private (home) network: Settings > Network & internet > $($lan.InterfaceAlias) > Properties > Private network. Then run this again. Nothing was changed."
  }
  Ok "$($lan.InterfaceAlias) '$($lan.Network)' (Private) - this PC is $($lan.Address)"

  Step 'MIA version inside WSL'
  $r = Invoke-WslRoot '. /etc/mia/mia.conf && test -f "$APP_DIR/scripts/web-access.sh" && test -f "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in"'
  if ($r.code -ne 0) { Stop-WithError 'The installed MIA has no phone access yet. Run "Update MarketMind" first (outside market hours), then this again.' }
  Ok 'phone access supported'

  Step 'Passcode (asked on this PC only; at least 8 characters)'
  $status = Invoke-WslRoot "$WebAccess status"
  $haveCode = $status.out -match 'passcode:\s+set'
  $plain = $null
  while ($true) {
    $prompt = if ($haveCode) { '    New passcode (press Enter to keep the current one)' } else { '    New passcode' }
    $first = Read-Host $prompt -AsSecureString
    $plain = ConvertTo-PlainText $first
    if ($haveCode -and $plain.Length -eq 0) { $plain = $null; Ok 'keeping the current passcode'; break }
    if ($plain.Length -lt 8) { Note 'Too short: use at least 8 characters.'; continue }
    $second = Read-Host '    Type it again' -AsSecureString
    $again = ConvertTo-PlainText $second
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

  Step 'Windows IP Helper service (needed by the port proxy)'
  $svc = Get-Service iphlpsvc
  if ($svc.StartType -eq 'Disabled') { Set-Service iphlpsvc -StartupType Automatic }
  if ($svc.Status -ne 'Running') { Start-Service iphlpsvc }
  Ok 'running'

  Step "Windows port proxy $($lan.Address):$ListenPort -> 127.0.0.1:$GatewayPort (MIA login gateway)"
  Remove-OwnPortProxies   # an old address after a DHCP change, or this one: recreate cleanly
  & netsh.exe interface portproxy add v4tov4 listenaddress=$($lan.Address) listenport=$ListenPort connectaddress=127.0.0.1 connectport=$GatewayPort | Out-Null
  if ($LASTEXITCODE -ne 0 -or -not (Get-OwnPortProxies | Where-Object ListenAddress -eq $lan.Address)) { Stop-WithError 'netsh could not add the port proxy.' }
  Ok 'added'

  Step 'Windows Firewall (Private profile, local subnet, TCP 3000 only)'
  if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName }
  New-NetFirewallRule -Name $RuleName -DisplayName $RuleDisplay -Description 'MarketMind T-231: phone access to the MIA login page from the home Wi-Fi. Remove with Disable-Phone-Access.cmd.' `
    -Direction Inbound -Action Allow -Protocol TCP -LocalPort $ListenPort -LocalAddress $lan.Address -RemoteAddress LocalSubnet -Profile Private | Out-Null
  Ok "rule '$RuleDisplay'"

  Step 'MIA (inside WSL): allow this address, start the login gateway, restart the web client'
  $r = Invoke-WslRoot "$WebAccess enable $($lan.Address)"
  if ($r.code -ne 0) { Stop-WithError "MIA did not switch phone access on: $($r.out)" }
  Ok ($r.out -split "`n" | Select-Object -Last 1)

  $url = Get-PhoneUrl $lan.Address
  Write-Host "`n  Phone access is ON (home Wi-Fi only, login required)." -ForegroundColor Green
  Write-Host "`n      Open on the phone:   $url`n" -ForegroundColor White
  Write-Host '  - The phone must be on the same Wi-Fi. Traffic on the Wi-Fi is not encrypted (plain HTTP).'
  Write-Host '  - If the router gives this PC a new address, run Enable Phone Access again (or reserve the'
  Write-Host "    address $($lan.Address) for this PC in the router's DHCP settings)."
  Write-Host '  - Switch it off any time with Disable Phone Access.'
  Write-Host "`n  Press Enter to close."; [void](Read-Host)
} catch { Stop-WithError $_.Exception.Message }
