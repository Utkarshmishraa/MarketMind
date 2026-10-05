#Requires -Version 5.1
# T-231: unit checks for the pure helpers of scripts/Set-PhoneAccess.ps1 (changes nothing on the machine).
#   powershell -NoProfile -ExecutionPolicy Bypass -File scripts\tests\Test-PhoneAccess.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\Set-PhoneAccess.ps1') -LoadOnly
$failures = 0
function Check([string]$Name, $Actual, $Expected) {
  if ("$Actual" -ceq "$Expected") { Write-Host "[PASS] $Name" }
  else { Write-Host "[FAIL] $Name - expected '$Expected', got '$Actual'" -ForegroundColor Red; $script:failures++ }
}

Check 'private 192.168' (Test-PrivateIPv4 '192.168.1.20') $true
Check 'private 10/8' (Test-PrivateIPv4 '10.0.0.7') $true
Check 'private 172.16/12' (Test-PrivateIPv4 '172.31.255.1') $true
Check 'not private 172.32' (Test-PrivateIPv4 '172.32.0.1') $false
Check 'public address' (Test-PrivateIPv4 '8.8.8.8') $false
Check 'link-local' (Test-PrivateIPv4 '169.254.10.1') $false
Check 'loopback' (Test-PrivateIPv4 '127.0.0.1') $false
Check 'not an address' (Test-PrivateIPv4 '192.168.1') $false
Check 'IPv6' (Test-PrivateIPv4 'fe80::1') $false

$candidates = @(
  [pscustomobject]@{ InterfaceAlias = 'vEthernet (WSL)'; Address = '172.20.0.1'; Category = 'Public'; Metric = 5; HasGateway = $true },
  [pscustomobject]@{ InterfaceAlias = 'Ethernet'; Address = '192.168.1.30'; Category = 'Private'; Metric = 25; HasGateway = $true },
  [pscustomobject]@{ InterfaceAlias = 'Wi-Fi'; Address = '192.168.1.20'; Category = 'Private'; Metric = 35; HasGateway = $true },
  [pscustomobject]@{ InterfaceAlias = 'Ethernet 2'; Address = '10.5.0.2'; Category = 'Private'; Metric = 1; HasGateway = $false },
  [pscustomobject]@{ InterfaceAlias = 'Tailscale'; Address = '100.64.0.1'; Category = 'Public'; Metric = 1; HasGateway = $true }
)
Check 'picks the lowest-metric real adapter with a gateway' (Select-LanCandidate $candidates).Address '192.168.1.30'
Check 'ignores virtual adapters only' ((Select-LanCandidate @($candidates[0], $candidates[4])) -eq $null) $true
$public = [pscustomobject]@{ InterfaceAlias = 'Wi-Fi'; Address = '192.168.0.5'; Category = 'Public'; Metric = 10; HasGateway = $true }
Check 'keeps the network category for the Public refusal' (Select-LanCandidate @($public)).Category 'Public'

$table = @('', 'Listen on ipv4:             Connect to ipv4:', '', 'Address         Port        Address         Port',
  '--------------- ----------  --------------- ----------', '192.168.1.20    3000        127.0.0.1       3001',
  '0.0.0.0         8080        172.20.0.2      8080', '192.168.1.9     3000        127.0.0.1       3001')
$rows = @(ConvertFrom-PortProxyTable $table)
Check 'parses port proxy rows' $rows.Count 3
$own = @(Select-OwnPortProxy $rows)
Check 'only own proxies (:3000 -> 127.0.0.1:3001)' ($own.ListenAddress -join ',') '192.168.1.20,192.168.1.9'
Check 'phone URL' (Get-PhoneUrl '192.168.1.20') 'http://192.168.1.20:3000'

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All phone-access helper checks passed.' -ForegroundColor Green
