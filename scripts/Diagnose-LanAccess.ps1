#Requires -Version 5.1
<#
.SYNOPSIS
  T-380: READ-ONLY diagnosis of MarketMind LAN access (phone / other PC on the home network). Changes nothing.
  Runs every layer check of Enable LAN Access plus DHCP change detection, port proxy table, firewall rule vs the
  adapter's network profile, third-party firewall / VPN adapters, Test-NetConnection, the gateway's last-hour
  traffic peak; prints a numbered verdict and writes everything to
  %LOCALAPPDATA%\MarketMind\lan-diagnose-<stamp>.txt (no passcodes, cookies or secrets: none are read).
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$NoPause)
$ErrorActionPreference = 'Continue'
. (Join-Path $PSScriptRoot 'Set-PhoneAccess.ps1') -LoadOnly -Distro $Distro
$ErrorActionPreference = 'Continue'   # the dot-sourced file sets Stop; diagnosis must keep going

$lines = New-Object System.Collections.ArrayList
function Out-Line([string]$Text, [string]$Color = 'Gray') { [void]$lines.Add($Text); Write-Host $Text -ForegroundColor $Color }
function Section([string]$T) { Out-Line ''; Out-Line "== $T" 'Cyan' }

$host.UI.RawUI.WindowTitle = 'MarketMind - Diagnose LAN Access'
Out-Line "MarketMind LAN access diagnosis  $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  (read-only)" 'White'

Section 'Network adapters and Windows network profile'
$cands = @(Get-LanCandidates)
foreach ($c in $cands) { Out-Line ("  {0,-28} {1,-16} profile={2,-20} metric={3} gateway={4}" -f $c.InterfaceAlias, $c.Address, $c.Category, $c.Metric, $c.HasGateway) }
$lan = Select-LanCandidate $cands
if ($lan) { Out-Line "  chosen LAN address: $($lan.Address) on $($lan.InterfaceAlias) ('$($lan.Network)', $($lan.Category))" 'White' }
else { Out-Line '  no home-network adapter found' 'Red' }
Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object { Out-Line "  Get-NetConnectionProfile: $($_.InterfaceAlias) '$($_.Name)' = $($_.NetworkCategory)" }
$virtual = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' -and ($_.InterfaceDescription -match 'VPN|TAP|WireGuard|Wintun|Fortinet|Cisco|GlobalProtect|NordLynx|Proton|OpenVPN|Tailscale|ZeroTier' -or $_.Name -match 'VPN|Tailscale|ZeroTier') })
foreach ($v in $virtual) { Out-Line "  VPN/virtual adapter UP: $($v.Name) ($($v.InterfaceDescription))" 'Yellow' }

Section 'Third-party firewall / antivirus'
$fw = @()
try { $fw = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName FirewallProduct -ErrorAction Stop | ForEach-Object { $_.displayName }) } catch { }
if ($fw.Count) { $fw | ForEach-Object { Out-Line "  firewall product: $_" 'Yellow' } } else { Out-Line '  none registered (Windows Defender Firewall only)' }

Section 'WSL networking'
$wsl = Get-WslNetworkState
Out-Line "  .wslconfig: networkingMode=$($wsl.NetworkingMode) localhostForwarding=$(if ($wsl.LocalhostForwarding) { $wsl.LocalhostForwarding } else { 'default(true)' })"
$ver = (& wsl.exe --version 2>$null | Out-String) -replace "`0", ''
$firstVer = ($ver -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 1)
Out-Line "  wsl --version: $firstVer"
$wslAll = @(Get-WslAddresses)
$wslIp = $wslAll | Select-Object -First 1
Out-Line "  WSL VM address: $wslIp   (all: $($wslAll -join ' '))"
$netMode = Resolve-WslNetMode $wsl.NetworkingMode $wslAll $(if ($lan) { $lan.Address } else { '' })
$isMirrored = $netMode.Mode -eq 'mirrored'
Out-Line "  effective mode: $($netMode.Mode) - $($netMode.Note)" $(if ($netMode.Pending) { 'Yellow' } else { 'White' })
if ($isMirrored) { Out-Line "  mirrored: phone URL is http://$($lan.Address):$MirroredPort (gateway on the LAN address itself; host :$ListenPort is shared with WSL's web client)" 'White' }

Section 'Hyper-V firewall (filters LAN traffic into WSL; Microsoft Learn: hyper-v-firewall)'
if (Test-HyperVFirewallCmdlets) {
  $hvs = Get-NetFirewallHyperVVMSetting -PolicyStore ActiveStore -Name $WslVmCreatorId -ErrorAction SilentlyContinue
  if ($hvs) { Out-Line "  WSL VM setting: enabled=$($hvs.Enabled) default-inbound=$($hvs.DefaultInboundAction) loopback=$($hvs.LoopbackEnabled)" }
  Get-NetFirewallHyperVProfile -PolicyStore ActiveStore -ErrorAction SilentlyContinue | ForEach-Object { Out-Line "  profile $($_.Profile): enabled=$($_.Enabled) default-inbound=$($_.DefaultInboundAction) allow-local-rules=$($_.AllowLocalFirewallRules)" }
  $hvRules = @(Get-NetFirewallHyperVRule -VMCreatorId $WslVmCreatorId -ErrorAction SilentlyContinue)
  foreach ($h in $hvRules) { Out-Line "  rule $($h.Name): enabled=$($h.Enabled) action=$($h.Action) dir=$($h.Direction) ports=$(@($h.LocalPorts) -join ',') local=$(@($h.LocalAddresses) -join ',') remote=$(@($h.RemoteAddresses) -join ',') profiles=$($h.Profiles)" }
  if (-not @($hvRules | Where-Object { $_.Name -eq $HyperVRuleName }).Count) { Out-Line "  no MarketMind Hyper-V rule ('$HyperVRuleName')" $(if ($isMirrored) { 'Red' } else { 'Gray' }) }
} else { Out-Line '  Hyper-V firewall cmdlets not available (Windows older than 11 22H2)' }

Section 'Listeners on 3000/3001/3010 (who really holds the port)'
foreach ($c in @(Get-NetTCPConnection -LocalPort 3000, 3001, 3010 -State Listen -ErrorAction SilentlyContinue | Sort-Object LocalPort, LocalAddress)) {
  $pn = (Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue).ProcessName
  Out-Line ("  Get-NetTCPConnection  {0,-16} :{1,-5} pid={2,-6} {3}" -f $c.LocalAddress, $c.LocalPort, $c.OwningProcess, $pn)
}
@(& netstat.exe -ano 2>$null | Select-String -Pattern ':3000\s|:3001\s|:3010\s' | Where-Object { $_ -match 'LISTEN' }) | ForEach-Object { Out-Line "  netstat $(("$_").Trim())" }
$wslListen = Invoke-WslRoot 'ss -ltnH 2>/dev/null | awk ''{print $4}'' | grep -E ":(3000|3001|3010)$" || true'
Out-Line "  inside WSL (ss -ltn): $(($wslListen.out -split "`n" | Where-Object { $_ }) -join '  ')"

Section 'MIA inside WSL'
$status = Invoke-WslRoot "$WebAccess status"
Out-Line ($status.out -split "`n" | ForEach-Object { "  $_" } | Out-String).TrimEnd()
$st = Invoke-WslRoot "$WebAccess selftest"
if ($st.code -eq 0) { Out-Line ($st.out -split "`n" | ForEach-Object { "  $_" } | Out-String).TrimEnd() }
else { Out-Line '  the installed MIA is older than T-380 (no selftest/lan-host): run Update MarketMind outside market hours' 'Yellow' }
$accessOn = $status.out -match 'access:\s+on'
$hostR = Invoke-WslRoot "$WebAccess lan-host"
$stored = if ($hostR.code -eq 0 -and $hostR.out.Trim() -match '^\d{1,3}(\.\d{1,3}){3}$') { $hostR.out.Trim() } else { '' }
if (-not $stored -and $status.out -match 'hosts:\s+(\d{1,3}(\.\d{1,3}){3})') { $stored = $Matches[1] }
$bind = if ($st.out -match 'gateway-bind:\s*(\d\S*)') { $Matches[1] } else { '' }
if ($lan -and $stored -and $stored -ne $lan.Address) { Out-Line "  DHCP CHANGE: MIA allows $stored but this PC is now $($lan.Address)" 'Red' }
elseif ($stored) { Out-Line "  stored LAN host $stored matches this PC" }
$peak = Invoke-WslRoot "$WebAccess traffic-peak"
if ($peak.code -eq 0) { Out-Line "  last hour through the gateway: $(($peak.out -split "`n") -join '; ')" }

Section 'Windows port proxy (netsh interface portproxy show v4tov4)'
$table = & netsh.exe interface portproxy show v4tov4
$table | Where-Object { $_.Trim() } | ForEach-Object { Out-Line "  $_" }
$own = @(Get-OwnPortProxies)
if ($isMirrored -and $own.Count) { Out-Line "  MIRRORED CONFLICT: port proxy rows on the LAN address compete with WSL for the host port; Enable LAN Access removes them" 'Red' }
$connect = if ($own.Count) { $own[0].ConnectAddress } else { '127.0.0.1' }
if ($bind -and $connect -ne $bind -and $connect -ne '127.0.0.1') { Out-Line "  proxy forwards to $connect but the gateway listens on $bind" 'Red' }
if ($connect -ne '127.0.0.1' -and $wslIp -and $connect -ne $wslIp) { Out-Line "  WSL ADDRESS CHANGED: proxy -> $connect, WSL is now $wslIp (run Enable LAN Access again)" 'Red' }
$svc = Get-Service iphlpsvc -ErrorAction SilentlyContinue
Out-Line "  IP Helper (iphlpsvc): $($svc.Status) / $($svc.StartType)"

Section 'Windows Firewall rule'
$rule = Get-NetFirewallRule -Name $RuleName -ErrorAction SilentlyContinue
if ($rule) {
  $af = $rule | Get-NetFirewallAddressFilter; $pf = $rule | Get-NetFirewallPortFilter
  Out-Line "  $RuleName enabled=$($rule.Enabled) action=$($rule.Action) rule-profile=$($rule.Profile) port=$($pf.LocalPort) local=$($af.LocalAddress -join ',') remote=$($af.RemoteAddress -join ',')"
  if ($lan) { Out-Line "  adapter profile: $($lan.Category)  (must be Private and the rule profile must include Private)" }
} else { Out-Line '  no MarketMind LAN rule' 'Yellow' }
Get-NetFirewallProfile -ErrorAction SilentlyContinue | ForEach-Object { Out-Line "  profile $($_.Name): enabled=$($_.Enabled) inbound-default=$($_.DefaultInboundAction) allow-local-rules=$($_.AllowLocalFirewallRules)" }
Out-Line "  devices list: $((Read-DeviceList) -join ', ')$(if (-not (Read-DeviceList)) { '(none: local subnet)' })"

Section 'Reachability from this PC'
if ($lan) {
  foreach ($port in @($ListenPort) + @($(if ($isMirrored) { $MirroredPort }))) {
    $tnc = Test-NetConnection -ComputerName $lan.Address -Port $port -WarningAction SilentlyContinue
    Out-Line "  Test-NetConnection $($lan.Address):$port -> TcpTestSucceeded=$($tnc.TcpTestSucceeded)$(if ($isMirrored) { ' (mirrored: this PC reaching its own LAN address needs hostAddressLoopback; False here is not proof)' })"
  }
}
$wslCurl = Invoke-WslRoot 'curl -s -o /dev/null -m 5 -w "%{http_code}" http://127.0.0.1:3001/login || true'
Out-Line "  WSL curl 127.0.0.1:3001/login -> HTTP $($wslCurl.out)"

Section 'Layer checks'
$results = @()
if ($lan) {
  $results = Invoke-LanSelfTest $lan.Address $connect -Mirrored:$isMirrored
  foreach ($r in $results) {
    $tag = if ($null -eq $r.Pass) { 'SKIP' } elseif ($r.Pass) { 'PASS' } else { 'FAIL' }
    Out-Line ("  [{0}] ({1}) {2} - {3}" -f $tag, $r.Id, $r.Name, $r.Detail) $(if ($tag -eq 'PASS') { 'Green' } elseif ($tag -eq 'SKIP') { 'Yellow' } else { 'Red' })
  }
}

Section 'Verdict'
$verdict = @()
if (-not $lan) { $verdict += '1. No home-network adapter: connect this PC to the home Wi-Fi.' }
elseif ($lan.Category -ne 'Private') { $verdict += "1. The Wi-Fi '$($lan.Network)' is $($lan.Category): set it to Private, then Enable LAN Access." }
elseif (-not $accessOn) { $verdict += '1. LAN access is switched OFF in MIA: run Enable LAN Access (MarketMind Tools > lan-on).' }
else {
  if ($stored -and $stored -ne $lan.Address) { $verdict += "0. The PC's address changed ($stored -> $($lan.Address)): run Enable LAN Access again." }
  $verdict += @(Get-LanVerdict $results)
  if ($fw.Count) { $verdict += "Note: a third-party firewall ($($fw -join ', ')) may block TCP $ListenPort even when Windows allows it: allow 'svchost/IP Helper' TCP $ListenPort on the home network in that product." }
  if ($virtual.Count) { $verdict += 'Note: a VPN adapter is up; some VPNs block LAN traffic ("kill switch" / "LAN access off"). Disconnect it and test again.' }
}
$verdict | ForEach-Object { Out-Line "  $_" 'White' }
if ($lan) {
  Out-Line '  (g) Run on the other device:' 'Cyan'
  Get-OtherDeviceTest $lan.Address $(if ($isMirrored) { $MirroredPort } else { $ListenPort }) | ForEach-Object { Out-Line "    $_" }
}

$dir = Join-Path $env:LOCALAPPDATA 'MarketMind'
if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Force $dir | Out-Null }
$file = Join-Path $dir ("lan-diagnose-{0}.txt" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
[IO.File]::WriteAllLines($file, [string[]]$lines, (New-Object Text.UTF8Encoding $false))
Write-Host "`n  Saved: $file" -ForegroundColor Green
if (-not $NoPause) { Write-Host '  Press Enter to close.'; [void](Read-Host) }
