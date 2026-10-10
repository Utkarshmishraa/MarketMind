<#
T-506 (D-34): READ-ONLY check that the previous owner account's WSL copy of MarketMind is retired.
Since 7 Oct 2026 the stack runs in the 'Utkarsh Mishra' account (C:\ProgramData\MarketMind\owner.json); 'vasun' handed
it over (T-384) but its own Ubuntu-22.04 instance may still exist. Two copies would mean two databases and, if ever
started, a second Kite session. This script changes nothing: it only reads scheduled tasks, files and the registry.

  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\Test-VasunWslCopy.ps1 [-Account vasun]

Run it once from the vasun account itself (sees its WSL registry and disk) and once from the owner account (sees the
machine-wide scheduled tasks). From another account the vasun profile is not readable without administrator rights;
that part is then reported UNKNOWN, never CLEAN.
Ends with ONE line and exit code:  VASUN-WSL: CLEAN (0)  |  VASUN-WSL: NOT CLEAN (1)  |  VASUN-WSL: UNKNOWN (2)
The removal itself (export backup, then unregister) is done by the user: docs/handoffs/T-506-retire-insight-copy-and-vasun-wsl.md
#>
param([string]$Account = 'vasun', [string]$Distro = 'Ubuntu-22.04')
$ErrorActionPreference = 'Stop'
$found = New-Object System.Collections.Generic.List[string]
$unknown = New-Object System.Collections.Generic.List[string]
function Ok($m) { Write-Host "  [OK] $m" }
function Found($m) { $found.Add($m); Write-Host "  [FOUND] $m" }
function Unknown($m) { $unknown.Add($m); Write-Host "  [UNKNOWN] $m" }

# Same list as Move-MarketMindOwner.ps1 / Install-WslWatchdog.ps1 (machine-wide task names).
$taskNames = @('MarketInteliAssist-WSL', 'MarketMind WSL Watchdog', 'MarketMind Evening Study',
  'MarketMind Web Access Reapply', 'MarketMind-WSL-KeepAlive')

function Get-Sid([string]$name) {
  $n = $name; if ($n -notmatch '\\') { $n = "$env:COMPUTERNAME\$n" }
  try { return (New-Object Security.Principal.NTAccount($n)).Translate([Security.Principal.SecurityIdentifier]).Value } catch { return '' }
}

Write-Host "T-506 vasun WSL copy check (read-only): account '$Account', distro '$Distro', run by '$env:USERNAME'"
$sid = Get-Sid $Account
if (-not $sid) { Write-Host "  [OK] account '$Account' does not exist on this PC"; Write-Host 'VASUN-WSL: CLEAN'; exit 0 }
$isSelf = ($env:USERNAME -eq $Account)

# 1. owner record: the stack must be owned by someone else.
$ownerFile = Join-Path $env:ProgramData 'MarketMind\owner.json'
try {
  $owner = Get-Content $ownerFile -Raw | ConvertFrom-Json
  if ($owner.Sid -eq $sid) { Found "owner.json still names '$Account' as the stack owner" } else { Ok "owner.json names $($owner.Name), not '$Account'" }
} catch { Unknown "owner.json not readable ($ownerFile)" }

# 2. scheduled tasks that would start WSL / MarketMind as this account.
try {
  $tasks = @(Get-ScheduledTask -ErrorAction Stop | Where-Object { (Get-Sid "$($_.Principal.UserId)") -eq $sid })
  $mm = @($tasks | Where-Object {
      $argsText = (@($_.Actions | ForEach-Object { "$($_.Execute) $($_.Arguments)" }) -join ' ')
      ($taskNames -contains $_.TaskName) -or ($argsText -match '(?i)wsl|MarketMind|MarketInteli')
    })
  if ($mm.Count) { foreach ($t in $mm) { Found "scheduled task '$($t.TaskPath)$($t.TaskName)' runs as '$Account' ($($t.State))" } }
  else { Ok "no WSL/MarketMind scheduled task runs as '$Account' ($($tasks.Count) other task(s) of that account ignored)" }
} catch { Unknown "scheduled tasks not readable: $($_.Exception.Message)" }

# 3. the WSL instance itself: registry (only from the account itself) and the ext4.vhdx disk files.
if ($isSelf) {
  $lxss = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
  $regs = @(Get-ChildItem $lxss -ErrorAction SilentlyContinue | ForEach-Object { Get-ItemProperty $_.PSPath } |
      Where-Object { $_.DistributionName })
  $hit = @($regs | Where-Object { $_.DistributionName -eq $Distro })
  if ($hit.Count) { foreach ($r in $hit) { Found "WSL distro '$($r.DistributionName)' registered for '$Account' at $($r.BasePath)" } }
  else { Ok "no '$Distro' registered for '$Account' ($($regs.Count) other distro(s))" }
}
$profileDir = Join-Path (Split-Path $env:USERPROFILE -Parent) $Account
$roots = @((Join-Path $profileDir 'AppData\Local\Packages'), (Join-Path $profileDir 'AppData\Local\wsl'))
$denied = $false; $disks = @()
foreach ($r in $roots) {
  try {
    if (-not (Test-Path -LiteralPath $r -ErrorAction Stop)) { continue }
    $disks += @(Get-ChildItem -LiteralPath $r -Filter 'ext4.vhdx' -Recurse -Depth 3 -File -ErrorAction Stop)
  } catch [System.UnauthorizedAccessException] { $denied = $true } catch { if ("$_" -match '(?i)denied') { $denied = $true } else { throw } }
}
if ($disks.Count) {
  foreach ($d in $disks) { Found ("WSL disk {0} ({1:N1} GB, last written {2:yyyy-MM-dd HH:mm})" -f $d.FullName, ($d.Length / 1GB), $d.LastWriteTime) }
} elseif ($denied) {
  Unknown "'$Account' profile not readable from '$env:USERNAME' (run this script as '$Account', or elevated)"
} else { Ok "no ext4.vhdx under '$Account' profile" }

if ($found.Count) { Write-Host "VASUN-WSL: NOT CLEAN ($($found.Count) item(s); removal steps: docs/handoffs/T-506-retire-insight-copy-and-vasun-wsl.md)"; exit 1 }
if ($unknown.Count) { Write-Host "VASUN-WSL: UNKNOWN ($($unknown.Count) check(s) could not be read)"; exit 2 }
Write-Host 'VASUN-WSL: CLEAN'
exit 0
