#Requires -Version 5.1
<#
.SYNOPSIS
  T-304: reach MIA from a phone ANYWHERE over a private Tailscale (WireGuard) network. No public IP, no router
  port forwarding. Enable-Remote-Access.cmd runs this script; Disable-Remote-Access.cmd runs it with -Disable.

  Enable:  needs the Tailscale client installed and signed in on this PC (otherwise prints the 5 steps and changes
           nothing); adds a Windows port proxy <tailnet IP>:3000 -> 127.0.0.1:3001 (the MIA login gateway), a
           firewall rule for TCP 3000 limited to the Tailscale range 100.64.0.0/10, and allows the tailnet IP and
           MagicDNS name in the gateway. Passcode login and the read-only-until-HTTPS rule (T-290) stay in force.
           -Https additionally runs `tailscale serve` (HTTPS with a real certificate, tailnet only) and lifts the
           read-only guard only because the gateway then sees https.
  Disable: removes only what this script added (tailnet port proxies, its own firewall rule, its own hosts,
           its own `tailscale serve`). The home Wi-Fi phone access is not touched.
  Safe to run again. Nothing is ever opened to the internet.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$Disable, [switch]$Https, [switch]$LoadOnly)
$ErrorActionPreference = 'Stop'

$RuleName = 'MarketMind-RemoteAccess'
$RuleDisplay = 'MarketMind remote access (TCP 3000, Tailscale only)'
$ListenPort = 3000
$GatewayPort = 3001
$TailnetRange = '100.64.0.0/10'

# -- pure helpers (unit-tested by scripts/tests/Test-RemoteAccess.ps1) ------------------------------------------
function Test-TailnetIPv4([string]$Address) {
  if ($Address -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { return $false }
  $ip = $null
  if (-not [Net.IPAddress]::TryParse($Address, [ref]$ip) -or $ip.AddressFamily -ne 'InterNetwork') { return $false }
  $b = $ip.GetAddressBytes()
  return ($b[0] -eq 100 -and $b[1] -ge 64 -and $b[1] -le 127)
}

# `tailscale ip -4` prints one address per line.
function ConvertFrom-TailscaleIp([string[]]$Lines) {
  @($Lines | ForEach-Object { "$_".Trim() } | Where-Object { Test-TailnetIPv4 $_ }) | Select-Object -First 1
}

# `tailscale status --json`: IPv4, MagicDNS name (no trailing dot, lower case) and whether it is Running.
function ConvertFrom-TailscaleStatus([string]$Json) {
  try { $s = $Json | ConvertFrom-Json } catch { return $null }
  if (-not $s -or -not $s.Self) { return $null }
  $ip = @($s.Self.TailscaleIPs | Where-Object { Test-TailnetIPv4 "$_" }) | Select-Object -First 1
  $dns = "$($s.Self.DNSName)".Trim().TrimEnd('.').ToLowerInvariant()
  if ($dns -notmatch '^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*\.ts\.net$') { $dns = '' }
  [pscustomobject]@{ Running = ("$($s.BackendState)" -eq 'Running'); IPv4 = $ip; DnsName = $dns }
}

function Get-TailscaleExe([string[]]$Candidates = @("$env:ProgramFiles\Tailscale\tailscale.exe", "${env:ProgramFiles(x86)}\Tailscale\tailscale.exe")) {
  $cmd = Get-Command tailscale.exe -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  $Candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
}

function Get-RemoteHosts($Status) { @($Status.IPv4, $Status.DnsName | Where-Object { $_ }) }

function Get-SetupSteps {
  @(
    '  Remote access needs Tailscale (a private encrypted network between YOUR devices; free for personal use).',
    '    1. On this PC: install Tailscale from https://tailscale.com/download (Windows).',
    '    2. On the phone: install Tailscale from the App Store / Google Play.',
    '    3. Open Tailscale on the PC and sign in (any one account).',
    '    4. Open Tailscale on the phone and sign in with the SAME account.',
    '    5. Run Enable Remote Access again on this PC.',
    '  Nothing was changed.') -join "`n"
}

# `netsh interface portproxy show v4tov4` rows: language-neutral four columns.
function ConvertFrom-PortProxyTable([string[]]$Lines) {
  foreach ($line in $Lines) {
    if ($line -match '^\s*(\S+)\s+(\d+)\s+(\S+)\s+(\d+)\s*$') {
      [pscustomobject]@{ ListenAddress = $Matches[1]; ListenPort = [int]$Matches[2]; ConnectAddress = $Matches[3]; ConnectPort = [int]$Matches[4] }
    }
  }
}

# Port proxies this script owns: <tailnet address>:3000 -> 127.0.0.1:3001. The home-Wi-Fi proxy (a LAN address)
# and every other proxy are never matched.
function Select-OwnPortProxy($Entries) {
  @($Entries | Where-Object { $_.ListenPort -eq $ListenPort -and $_.ConnectAddress -eq '127.0.0.1' -and $_.ConnectPort -eq $GatewayPort -and (Test-TailnetIPv4 $_.ListenAddress) })
}

# Commands as argument arrays (tests compare them; building them runs nothing).
function Get-PortProxyAddArgs([string]$Address) { @('interface', 'portproxy', 'add', 'v4tov4', "listenaddress=$Address", "listenport=$ListenPort", 'connectaddress=127.0.0.1', "connectport=$GatewayPort") }
function Get-PortProxyDeleteArgs([string]$Address) { @('interface', 'portproxy', 'delete', 'v4tov4', "listenaddress=$Address", "listenport=$ListenPort") }
# Profile stays 'Any' on purpose: Windows often classifies the Tailscale interface as Public, so narrowing the profile
# to Private/Domain could silently block the phone. The rule is instead bound to the Tailscale interface
# (InterfaceAlias) plus the tailnet LocalAddress and the 100.64.0.0/10 RemoteAddress, so it matches nothing else.
function Get-FirewallParams([string]$Address) {
  @{ Name = $RuleName; DisplayName = $RuleDisplay; Direction = 'Inbound'; Action = 'Allow'; Protocol = 'TCP'; LocalPort = $ListenPort
     LocalAddress = $Address; RemoteAddress = $TailnetRange; Profile = 'Any'; InterfaceAlias = 'Tailscale'
     Description = 'MarketMind T-304: phone access to the MIA login page over Tailscale only. Remove with Disable-Remote-Access.cmd.' }
}
function Get-ServeArgs { @('serve', '--bg', '--https=443', "http://127.0.0.1:$GatewayPort") }
function Get-ServeOffArgs { @('serve', '--https=443', 'off') }
function Test-OwnServe([string]$StatusText) { $StatusText -match "127\.0\.0\.1:$GatewayPort" }
function Get-RemoteUrls($Status, [bool]$WithHttps) {
  $urls = @("http://$($Status.IPv4):$ListenPort")
  if ($Status.DnsName) { $urls += "http://$($Status.DnsName):$ListenPort"; if ($WithHttps) { $urls += "https://$($Status.DnsName)" } }
  $urls
}

if ($LoadOnly) { return }

# -- elevation --------------------------------------------------------------------------------------------------
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) {
  $argsList = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"", '-Distro', $Distro)
  if ($Disable) { $argsList += '-Disable' }
  if ($Https) { $argsList += '-Https' }
  try { Start-Process powershell.exe -Verb RunAs -ArgumentList $argsList } catch { Write-Host 'Administrator permission was not given; nothing changed.' -ForegroundColor Yellow; Start-Sleep 4 }
  exit 0
}

$host.UI.RawUI.WindowTitle = if ($Disable) { 'MarketMind - Disable Remote Access' } else { 'MarketMind - Enable Remote Access' }
function Step($m) { Write-Host "`n  > $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "    [OK] $m" -ForegroundColor Green }
function Note($m) { Write-Host "    [!] $m" -ForegroundColor Yellow }
function Stop-WithError($m) { Write-Host "`n  [FAILED] $m" -ForegroundColor Red; Write-Host '  Press Enter to close.'; [void](Read-Host); exit 1 }

# Same transport as Set-PhoneAccess.ps1: base64 script, stdin kept free for the passcode.
function Invoke-WslRoot([string]$Command, [string]$StdinText = $null) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Command))
  if ($null -ne $StdinText) {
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
    & netsh.exe @(Get-PortProxyDeleteArgs $p.ListenAddress) | Out-Null
    Ok "removed port proxy $($p.ListenAddress):$($p.ListenPort)"
  }
}
function Confirm-RestartDuringMarket {
  # T-454: the freeze window and trading calendar come from deploy/ops.conf (Get-MmFreeze), not fixed times.
  . (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
  try { $market = (Get-MmFreeze (Resolve-Path (Join-Path $PSScriptRoot '..')).Path).State -eq 'FROZEN' }
  catch { $market = $true }   # unreadable freeze config: ask before restarting, as in market hours
  if ($market) {
    Note 'Market hours: the MIA web page on this PC restarts for about 30 seconds (the other services keep running).'
    if ((Read-Host '    Continue? (y/N)') -notmatch '^[yY]') { Write-Host '  Nothing changed.'; Start-Sleep 3; exit 0 }
  }
}
function Get-TailscaleState([string]$Exe) {
  $json = & $Exe status --json 2>$null | Out-String
  $st = ConvertFrom-TailscaleStatus $json
  if (-not $st -or -not $st.Running) { return $null }
  if (-not $st.IPv4) { $st.IPv4 = ConvertFrom-TailscaleIp (& $Exe ip -4 2>$null) }
  if (-not $st.IPv4) { return $null }
  $st
}

Write-Host "`n  MarketMind remote access over Tailscale ($(if ($Disable) { 'disable' } else { 'enable' }))`n" -ForegroundColor White
try {
  $ts = Get-TailscaleExe
  $state = if ($ts) { Get-TailscaleState $ts } else { $null }

  if ($Disable) {
    Confirm-RestartDuringMarket
    Step 'Windows port proxy (Tailscale address only)'
    if (-not (Get-OwnPortProxies)) { Ok 'none' } else { Remove-OwnPortProxies }
    Step 'Windows Firewall'
    if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName; Ok "removed rule '$RuleDisplay'" } else { Ok 'no rule' }
    if ($ts) {
      Step 'Tailscale HTTPS (serve)'
      if (Test-OwnServe ((& $ts serve status 2>$null) | Out-String)) { & $ts @(Get-ServeOffArgs) | Out-Null; Ok 'switched off' } else { Ok 'not set by MarketMind' }
    }
    Step 'MIA (inside WSL): remove the Tailscale hosts (the home Wi-Fi host stays)'
    $hosts = @(); if ($state) { $hosts = @(Get-RemoteHosts $state) }
    if ($hosts.Count -eq 0) { Note 'Tailscale is not running, so its names cannot be read; MIA hosts left as they are (run again while Tailscale is signed in to remove them).' }
    else {
      $r = Invoke-WslRoot "$WebAccess remove-hosts $($hosts -join ' ')"
      if ($r.code -ne 0) { Note "MIA did not confirm: $($r.out)" } else { Ok ($r.out -split "`n" | Select-Object -Last 1) }
    }
    Write-Host "`n  Remote access is OFF. Home Wi-Fi phone access is unchanged.`n" -ForegroundColor Green
    Write-Host '  Press Enter to close.'; [void](Read-Host); exit 0
  }

  Step 'Tailscale'
  if (-not $ts -or -not $state) { Write-Host (Get-SetupSteps) -ForegroundColor Yellow; Write-Host "`n  Press Enter to close."; [void](Read-Host); exit 0 }
  Ok "signed in: this PC is $($state.IPv4)$(if ($state.DnsName) { " ($($state.DnsName))" })"
  # T-380: under WSL mirrored networking the host's :3000 is shared with WSL's web client, so a port proxy on
  # <tailnet IP>:3000 may never answer (5070 Ti, 7 Oct). `tailscale serve` (-Https) runs on Windows and connects to
  # 127.0.0.1:3001, which mirrored loopback reaches: that is the supported path there (docs/designs/T-380-mirrored-mode.md).
  $wslCfg = Join-Path $env:USERPROFILE '.wslconfig'
  if ((Test-Path $wslCfg) -and ((Get-Content $wslCfg -Raw) -match '(?m)^\s*networkingMode\s*=\s*mirrored')) {
    Note 'WSL uses mirrored networking: the plain http://<tailnet IP>:3000 address may not answer. Use -Https (tailscale serve) and open the https://<name>.ts.net address.'
  }

  Step 'MIA version inside WSL'
  $r = Invoke-WslRoot '. /etc/mia/mia.conf && grep -q add-hosts "$APP_DIR/scripts/web-access.sh" && test -f "$APP_DIR/deploy/systemd/mia-lan-gateway.service.in"'
  if ($r.code -ne 0) { Stop-WithError 'The installed MIA has no remote access support yet. Run "Update MarketMind" first (outside market hours), then this again.' }
  Ok 'supported'

  Step 'Passcode (the same login as phone access; asked on this PC only, at least 8 characters)'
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
    $again = $null; break
  }
  if ($null -ne $plain) {
    $r = Invoke-WslRoot '. /etc/mia/mia.conf && tr -cd "A-Za-z0-9+/=" | base64 -d | bash "$APP_DIR/scripts/web-access.sh" set-passcode' $plain
    $plain = $null; [GC]::Collect()
    if ($r.code -ne 0) { Stop-WithError "The passcode was not stored: $($r.out)" }
    Ok 'stored inside WSL as a salted hash'
  }

  Confirm-RestartDuringMarket

  Step 'Windows IP Helper service (needed by the port proxy)'
  $svc = Get-Service iphlpsvc
  if ($svc.StartType -eq 'Disabled') { Set-Service iphlpsvc -StartupType Automatic }
  if ($svc.Status -ne 'Running') { Start-Service iphlpsvc }
  Ok 'running'

  Step "Windows port proxy $($state.IPv4):$ListenPort -> 127.0.0.1:$GatewayPort (MIA login gateway)"
  Remove-OwnPortProxies
  & netsh.exe @(Get-PortProxyAddArgs $state.IPv4) | Out-Null
  if ($LASTEXITCODE -ne 0 -or -not (Get-OwnPortProxies | Where-Object ListenAddress -eq $state.IPv4)) { Stop-WithError 'netsh could not add the port proxy.' }
  Ok 'added'

  Step "Windows Firewall (TCP 3000 from $TailnetRange only, any network profile)"
  if (Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue) { Remove-NetFirewallRule -Name $RuleName }
  $fw = Get-FirewallParams $state.IPv4
  New-NetFirewallRule @fw | Out-Null
  Ok "rule '$RuleDisplay'"

  Step 'MIA (inside WSL): allow the Tailscale address and name, start the login gateway, restart the web client'
  $r = Invoke-WslRoot "$WebAccess add-hosts $((Get-RemoteHosts $state) -join ' ')"
  if ($r.code -ne 0) { Stop-WithError "MIA did not allow the Tailscale hosts: $($r.out)" }
  Ok ($r.out -split "`n" | Select-Object -Last 1)

  $httpsOn = $false
  if ($Https) {
    Step 'Tailscale HTTPS (real certificate, tailnet only)'
    & $ts @(Get-ServeArgs) 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0 -and $state.DnsName) { $httpsOn = $true; Ok 'on: phone sessions may change things only over the https address' }
    else { Note 'tailscale serve failed (enable HTTPS certificates under DNS in the Tailscale admin page, or update Tailscale). Continuing with read-only HTTP.' }
  }

  Write-Host "`n  Remote access is ON (Tailscale only, login required, no public IP)." -ForegroundColor Green
  Write-Host '  Open on the phone (Tailscale must be switched on there):' -ForegroundColor White
  foreach ($u in Get-RemoteUrls $state $httpsOn) { Write-Host "      $u" -ForegroundColor White }
  Write-Host ''
  if (-not $httpsOn) { Write-Host '  - Over plain HTTP the phone is READ-ONLY (approve and change things on the PC). Run with -Https for read/write.' }
  Write-Host '  - Running Enable Phone Access afterwards resets the allowed hosts: run this again after it.'
  Write-Host '  - Switch it off any time with Disable Remote Access.'
  Write-Host "`n  Press Enter to close."; [void](Read-Host)
} catch { Stop-WithError $_.Exception.Message }
