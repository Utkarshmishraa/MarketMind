#Requires -Version 5.1
# T-304: unit checks for the pure helpers of scripts/Set-RemoteAccess.ps1 (changes nothing on the machine).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\tests\Test-RemoteAccess.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\Set-RemoteAccess.ps1') -LoadOnly
$failures = 0
function Check([string]$Name, $Actual, $Expected) {
  if ("$Actual" -ceq "$Expected") { Write-Host "[PASS] $Name" }
  else { Write-Host "[FAIL] $Name - expected '$Expected', got '$Actual'" -ForegroundColor Red; $script:failures++ }
}

Check 'tailnet low edge' (Test-TailnetIPv4 '100.64.0.1') $true
Check 'tailnet high edge' (Test-TailnetIPv4 '100.127.255.254') $true
Check 'below range' (Test-TailnetIPv4 '100.63.0.1') $false
Check 'above range' (Test-TailnetIPv4 '100.128.0.1') $false
Check 'home LAN is not tailnet' (Test-TailnetIPv4 '192.168.1.20') $false
Check 'public address refused' (Test-TailnetIPv4 '8.8.8.8') $false
Check 'garbage refused' (Test-TailnetIPv4 '100.100.1') $false
Check 'IPv6 refused' (Test-TailnetIPv4 'fd7a:115c:a1e0::1') $false

Check 'tailscale ip -4 output' (ConvertFrom-TailscaleIp @('100.101.102.103', '')) '100.101.102.103'
Check 'tailscale ip ignores non-tailnet lines' (ConvertFrom-TailscaleIp @('192.168.1.5', 'fd7a::1')) ''

$json = '{"BackendState":"Running","Self":{"DNSName":"Gaming-PC.tail1a2b3.ts.net.","TailscaleIPs":["100.101.102.103","fd7a:115c:a1e0::1"]}}'
$st = ConvertFrom-TailscaleStatus $json
Check 'status running' $st.Running $true
Check 'status ipv4' $st.IPv4 '100.101.102.103'
Check 'status dns lower-cased, no trailing dot' $st.DnsName 'gaming-pc.tail1a2b3.ts.net'
Check 'hosts to allow' ((Get-RemoteHosts $st) -join ',') '100.101.102.103,gaming-pc.tail1a2b3.ts.net'
$out = ConvertFrom-TailscaleStatus '{"BackendState":"NeedsLogin","Self":{"DNSName":"","TailscaleIPs":[]}}'
Check 'logged out is not Running' $out.Running $false
Check 'logged out has no address' ($null -eq $out.IPv4) $true
Check 'not json' ($null -eq (ConvertFrom-TailscaleStatus 'not json')) $true
Check 'foreign DNS name dropped' (ConvertFrom-TailscaleStatus '{"BackendState":"Running","Self":{"DNSName":"evil.example.com.","TailscaleIPs":["100.90.0.1"]}}').DnsName ''

Check 'tailscale missing: no executable found' ($null -eq (Get-TailscaleExe -Candidates @('C:\definitely\missing\tailscale.exe'))) ($null -eq (Get-Command tailscale.exe -ErrorAction SilentlyContinue))
$steps = Get-SetupSteps
Check 'setup steps are the 5 plain steps' (@($steps -split "`n" | Where-Object { $_ -match '^\s+[1-5]\. ' }).Count) 5
Check 'setup steps say nothing changed' ($steps -match 'Nothing was changed') $true

$table = @('Address         Port        Address         Port', '--------------- ----------  --------------- ----------',
  '192.168.1.20    3000        127.0.0.1       3001',
  '100.101.102.103 3000        127.0.0.1       3001',
  '100.101.102.9   3000        127.0.0.1       3001',
  '100.101.102.103 8080        127.0.0.1       3001',
  '100.101.102.103 3000        172.20.0.2      3001',
  '0.0.0.0         8080        172.20.0.2      8080')
$own = @(Select-OwnPortProxy (ConvertFrom-PortProxyTable $table))
Check 'only tailnet :3000 -> 127.0.0.1:3001 proxies are own' ($own.ListenAddress -join ',') '100.101.102.103,100.101.102.9'
Check 'home Wi-Fi phone proxy is never touched' (@($own | Where-Object ListenAddress -eq '192.168.1.20').Count) 0
Check 'second pass over the same table finds the same set (idempotent)' (@(Select-OwnPortProxy (ConvertFrom-PortProxyTable $table)).Count) $own.Count

Check 'add args' ((Get-PortProxyAddArgs '100.101.102.103') -join ' ') 'interface portproxy add v4tov4 listenaddress=100.101.102.103 listenport=3000 connectaddress=127.0.0.1 connectport=3001'
Check 'delete args' ((Get-PortProxyDeleteArgs '100.101.102.103') -join ' ') 'interface portproxy delete v4tov4 listenaddress=100.101.102.103 listenport=3000'
$fw = Get-FirewallParams '100.101.102.103'
Check 'firewall remote range is the Tailscale range only' $fw.RemoteAddress '100.64.0.0/10'
Check 'firewall local address is the tailnet IP' $fw.LocalAddress '100.101.102.103'
Check 'firewall port' $fw.LocalPort 3000
Check 'firewall profile stays Any (Tailscale is often Public)' $fw.Profile 'Any'
Check 'firewall bound to the Tailscale interface' $fw.InterfaceAlias 'Tailscale'
Check 'firewall rule has its own MarketMind name (not the phone rule)' $fw.Name 'MarketMind-RemoteAccess'
Check 'serve args' ((Get-ServeArgs) -join ' ') 'serve --bg --https=443 http://127.0.0.1:3001'
Check 'serve off args' ((Get-ServeOffArgs) -join ' ') 'serve --https=443 off'
Check 'own serve detected' (Test-OwnServe 'https://pc.tail1.ts.net (tailnet only) |-- / proxy http://127.0.0.1:3001') $true
Check 'foreign serve not touched' (Test-OwnServe 'https://pc.tail1.ts.net |-- / proxy http://127.0.0.1:9000') $false
Check 'urls http only' ((Get-RemoteUrls $st $false) -join ' ') 'http://100.101.102.103:3000 http://gaming-pc.tail1a2b3.ts.net:3000'
Check 'urls with https' ((Get-RemoteUrls $st $true) -join ' ') 'http://100.101.102.103:3000 http://gaming-pc.tail1a2b3.ts.net:3000 https://gaming-pc.tail1a2b3.ts.net'

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All remote-access helper checks passed.' -ForegroundColor Green
