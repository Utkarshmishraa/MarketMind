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

# -- T-380 -------------------------------------------------------------------------------------------------------
$t380 = @('192.168.1.14    3000        172.24.80.5     3001', '100.101.1.2     3000        127.0.0.1       3001',
  '192.168.1.14    3000        8.8.8.8         3001')
$own2 = @(Select-OwnPortProxy (ConvertFrom-PortProxyTable $t380))
Check 'own proxy incl. WSL VM target, never Tailscale or public target' ($own2 | ForEach-Object { "$($_.ListenAddress)>$($_.ConnectAddress)" }) '192.168.1.14>172.24.80.5'
Check 'tailnet listen detected' (Test-TailnetListen '100.101.1.2') $true

$vpn = [pscustomobject]@{ InterfaceAlias = 'NordLynx'; Address = '10.5.0.2'; Category = 'Public'; Metric = 1; HasGateway = $true }
$wifi = [pscustomobject]@{ InterfaceAlias = 'Wi-Fi'; Address = '192.168.1.14'; Category = 'Private'; Metric = 40; HasGateway = $true }
Check 'candidate: VPN adapter never chosen' (Select-LanCandidate @($vpn, $wifi)).Address '192.168.1.14'

foreach ($bad in '0.0.0.0', '8.8.8.8', '100.64.0.1', '') {
  $threw = $false; try { Assert-SafeBindAddress $bad } catch { $threw = $true }
  Check "never binds '$bad'" $threw $true
}
$threw = $false; try { Assert-SafeBindAddress '127.0.0.1' -AllowLoopback } catch { $threw = $true }
Check 'loopback connect target allowed' $threw $false
$threw = $false; try { Assert-SafeBindAddress '127.0.0.1' } catch { $threw = $true }
Check 'loopback not a listen address' $threw $true

Check 'wslconfig default' (ConvertFrom-WslConfig '').NetworkingMode 'nat'
$wc = ConvertFrom-WslConfig "[wsl2]`r`nnetworkingMode=mirrored`r`nlocalhostForwarding=false"
Check 'wslconfig mirrored' "$($wc.NetworkingMode)/$($wc.LocalhostForwarding)" 'mirrored/false'

Check 'fallback: loopback works' (Select-ConnectTarget ([pscustomobject]@{ Mirrored = $false; LoopbackOk = $true; WslAddress = '172.24.80.5' })).Address '127.0.0.1'
Check 'fallback: loopback broken -> WSL VM' (Select-ConnectTarget ([pscustomobject]@{ Mirrored = $false; LoopbackOk = $false; WslAddress = '172.24.80.5' })).Mode 'wsl-vm'
Check 'fallback: mirrored keeps loopback' (Select-ConnectTarget ([pscustomobject]@{ Mirrored = $true; LoopbackOk = $true; WslAddress = '' })).Mode 'loopback'
Check 'fallback: public WSL address refused' (Select-ConnectTarget ([pscustomobject]@{ Mirrored = $false; LoopbackOk = $false; WslAddress = '8.8.8.8' })).Mode 'none'

Check 'devices merge (sorted, unique, private only)' ((Merge-DeviceList @('192.168.1.20') @('192.168.1.5', '192.168.1.20', '8.8.8.8', '0.0.0.0') @()) -join ',') '192.168.1.5,192.168.1.20'
Check 'devices revoke' ((Merge-DeviceList @('192.168.1.5', '192.168.1.20') @() @('192.168.1.5')) -join ',') '192.168.1.20'
Check 'firewall: empty list = LocalSubnet' ((Get-FirewallRemoteAddress @()) -join ',') 'LocalSubnet'
Check 'firewall: listed devices only' ((Get-FirewallRemoteAddress @('192.168.1.5', '192.168.1.20')) -join ',') '192.168.1.5,192.168.1.20'

$fake = @(
  [pscustomobject]@{ Id = 'a'; Name = 'unit'; Pass = $true; Fix = 'x' },
  [pscustomobject]@{ Id = 'c'; Name = 'win->wsl'; Pass = $false; Fix = 're-run Enable' },
  [pscustomobject]@{ Id = 'e'; Name = 'firewall'; Pass = $false; Fix = 'set Private' })
$v = @(Get-LanVerdict $fake)
Check 'verdict lists failed layers in order' ($v -join '|') '1. Blocked at layer c (win->wsl): re-run Enable|2. Blocked at layer e (firewall): set Private'
Check 'layer f: passes stay PASS' (Resolve-LanLayerF $true $true) $true
Check 'layer f: fails with a-e passing = cannot judge (null), not FAIL' ($null -eq (Resolve-LanLayerF $false $true)) $true
Check 'layer f: fails with an earlier layer failing stays FAIL' (Resolve-LanLayerF $false $false) $false
Check 'verdict: unjudged layer f is not a blocker' ((Get-LanVerdict @([pscustomobject]@{ Id = 'a'; Name = 'u'; Pass = $true; Fix = '' }, [pscustomobject]@{ Id = 'f'; Name = 'f'; Pass = $null; Fix = '' })) -match 'All layers PASS') $true
Check 'verdict all pass mentions AP isolation' ((Get-LanVerdict @($fake[0])) -match 'isolation') $true

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All phone-access helper checks passed.' -ForegroundColor Green
