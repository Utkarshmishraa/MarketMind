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

# -- T-380 mirrored networking -----------------------------------------------------------------------------------
$m = Resolve-WslNetMode 'mirrored' @('192.168.1.14', '100.96.191.4') '192.168.1.14'
Check 'mode: mirrored when WSL holds the LAN address' "$($m.Mode)/$($m.Pending)" 'mirrored/False'
$m = Resolve-WslNetMode 'mirrored' @('172.26.210.5') '192.168.1.14'
Check 'mode: configured mirrored but not active = pending, NAT path' "$($m.Mode)/$($m.Pending)" 'nat/True'
Check 'mode: default NAT' (Resolve-WslNetMode '' @('172.26.210.5') '192.168.1.14').Mode 'nat'
Check 'mode: no LAN address never mirrored' (Resolve-WslNetMode 'mirrored' @('') '').Mode 'nat'
Check 'wsl --version parse (UTF-16 NULs)' (ConvertFrom-WslVersion ("W`0S`0L`0 version: 3.0.2.0`r`nKernel version: 6.6.87.2")) '3.0.2.0'
Check 'wsl --version parse empty' (ConvertFrom-WslVersion '') ''
Check 'subnet /24' (Get-LanSubnet '192.168.1.14' 24) '192.168.1.0/24'
Check 'subnet /20' (Get-LanSubnet '10.0.37.9' 20) '10.0.32.0/20'
Check 'subnet refuses public' (Get-LanSubnet '8.8.8.8' 24) ''
Check 'hyper-v remote: device list wins' ((Get-HyperVRemoteAddress @('192.168.1.5', '8.8.8.8') '192.168.1.0/24') -join ',') '192.168.1.5'
Check 'hyper-v remote: subnet when no devices' ((Get-HyperVRemoteAddress @() '192.168.1.0/24') -join ',') '192.168.1.0/24'
Check 'hyper-v remote: never a wide/public scope' (@(Get-HyperVRemoteAddress @() '8.8.0.0/16').Count + @(Get-HyperVRemoteAddress @() '10.0.0.0/8').Count) 0
$hp = Get-HyperVRuleParams '192.168.1.14' @('192.168.1.0/24')
Check 'hyper-v rule: WSL creator, TCP 3010 (mirrored port), Private, LAN address' "$($hp.VMCreatorId)|$($hp.Protocol)|$($hp.LocalPorts)|$($hp.Profiles)|$($hp.LocalAddresses)|$($hp.Direction)|$($hp.Action)" '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}|TCP|3010|Private|192.168.1.14|Inbound|Allow'
foreach ($bad in '0.0.0.0', '8.8.8.8') { $threw = $false; try { Get-HyperVRuleParams $bad @('192.168.1.0/24') | Out-Null } catch { $threw = $true }; Check "hyper-v rule refuses '$bad'" $threw $true }
$threw = $false; try { Get-HyperVRuleParams '192.168.1.14' @() | Out-Null } catch { $threw = $true }
Check 'hyper-v rule refuses an unscoped remote' $threw $true
$g = @(Get-OtherDeviceTest '192.168.1.14' 3010)
Check 'layer g: Test-NetConnection line' ($g -match 'Test-NetConnection 192\.168\.1\.14 -Port 3010').Count 1
Check 'layer g: curl line' ($g -match 'curl -I http://192\.168\.1\.14:3010/login').Count 1
Check 'layer g: 3 causes (isolation, Hyper-V, Public)' (($g -match 'isolation').Count + ($g -match 'Hyper-V').Count + ($g -match 'Public').Count) 3
Check 'layer g: NAT default port 3000' ((@(Get-OtherDeviceTest '192.168.1.14') -match ':3000/login').Count) 2
Check 'mirrored phone URL uses 3010' (Get-PhoneUrl '192.168.1.14' $MirroredPort) 'http://192.168.1.14:3010'
$gv = @(Get-LanVerdict @([pscustomobject]@{ Id = 'a'; Name = 'u'; Pass = $true; Fix = '' }, [pscustomobject]@{ Id = 'g'; Name = 'g'; Pass = $null; Fix = '' }))
Check 'layer g (unjudged) is not a blocker' ($gv -match 'All layers PASS').Count 1

if ($failures) { Write-Host "$failures check(s) failed" -ForegroundColor Red; exit 1 }
Write-Host 'All phone-access helper checks passed.' -ForegroundColor Green
