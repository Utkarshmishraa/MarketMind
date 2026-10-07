#Requires -Version 5.1
<#
.SYNOPSIS
  Move MarketMind (the running stack and all its data) from one Windows account on this PC to another (user, 7 Oct 2026).
  WSL distributions are per Windows account, so the move is two clicks, one in each account (Move-MarketMind-Owner.cmd):

  1. In the account that runs MarketMind now (old owner): pick the new owner. Exports every database and data file
     (never /etc, .env, tokens or keys) to C:\ProgramData\MarketMind\Transfer\, stops and disables this account's copy
     (services disabled inside its WSL, its MarketMind scheduled tasks removed; nothing deleted), records the new owner.
     From then on this account is a guest: the MarketMind icon opens the owner's dashboards.
  2. In the new owner's account (the MarketMind icon does this by itself when a hand-over is waiting): installs MarketMind
     there if needed, restores the data (current data saved first inside WSL), deletes the transfer file, registers the
     logon task. Then: enter the Kite API key/secret once in Settings > Zerodha and log in to Kite as usual.

  Refused during the market-hours change freeze (scripts\MarketMind-Policy.ps1). Needs administrator (asks once).
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [string]$To = '', [switch]$Elevated, [switch]$Yes)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')

function Ok($m) { Write-Host "  [OK] $m" -ForegroundColor Green }
function Note($m) { Write-Host "  [!] $m" -ForegroundColor Yellow }
function Done([int]$code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }
function Fail($m) { Write-Host "  [FAILED] $m" -ForegroundColor Red; Done 1 }
# Commands travel base64-encoded: Windows PowerShell 5.1 mangles embedded quotes in native arguments.
function Wsl-Root([string]$cmd) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
  & wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash" | Out-Host
  return $LASTEXITCODE
}
function BashQuote([string]$s) { "'" + ($s -replace "'", "'\''") + "'" }
function Test-OwnInstall {
  $d = @((& wsl.exe --list --quiet 2>$null) -replace "`0", '' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
  if ($d -notcontains $Distro) { return $false }
  cmd /c "wsl.exe -d $Distro -u root -- systemctl cat marketmind.target mia-athena.service >nul 2>&1"
  return ($LASTEXITCODE -eq 0)
}
function Get-Sid([string]$account) {
  if ($account -notmatch '\\') { $account = "$env:COMPUTERNAME\$account" }
  try { return (New-Object Security.Principal.NTAccount($account)).Translate([Security.Principal.SecurityIdentifier]).Value } catch { return '' }
}
# MarketMind scheduled tasks are machine-wide names; only the ones that run as $Sid are touched.
$taskNames = @('MarketInteliAssist-WSL', 'MarketMind WSL Watchdog', 'MarketMind Evening Study', 'MarketMind Web Access Reapply')
function Get-TasksOf([string]$Sid) {
  @(foreach ($n in $taskNames) {
    $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
    if ($t -and (Get-Sid "$($t.Principal.UserId)") -eq $Sid) { $t }
  })
}

if (-not (Test-MmElevated)) {
  if ($Elevated) { Fail 'Administrator rights are needed.' }
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $PSCommandPath, '-Distro', $Distro, '-Elevated')
  if ($To) { $a += @('-To', $To) }
  if ($Yes) { $a += '-Yes' }
  $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList $a
  exit $p.ExitCode
}

Write-Host "`n  MarketMind: move to another Windows account`n" -ForegroundColor White
$gate = Invoke-MmFreezeGate -Root $root -Action 'move MarketMind to another account'
if (-not $gate.Allowed) { Done 1 }

$me = Get-MmMe
$transfer = Join-Path (Get-MmSharedRoot) 'Transfer'
$handFile = Join-Path $transfer 'handover.json'
$hand = $null
if (Test-Path -LiteralPath $handFile) { try { $hand = Get-Content -LiteralPath $handFile -Raw | ConvertFrom-Json } catch { } }

# -- 2. New owner: import --
if ($hand -and $hand.ToSid -eq $me.Sid) {
  $file = "$($hand.File)"
  if (-not (Test-Path -LiteralPath $file)) { Fail "The transfer file $file is missing. Run the move again in '$($hand.FromName)'." }
  Write-Host "  Hand-over from '$($hand.FromName)' ($($hand.Created)) is waiting for this account." -ForegroundColor Cyan
  Write-Host "  Its data REPLACES the data of this account's MarketMind." -ForegroundColor Yellow
  if (-not $Yes -and (Read-Host '  Type MOVE to continue') -cne 'MOVE') { Write-Host '  Cancelled; nothing was changed.'; Done 1 }
  if (-not (Test-OwnInstall)) {
    Write-Host '  Installing MarketMind in this account first...' -ForegroundColor Cyan
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'bootstrap.ps1')
    if ($LASTEXITCODE -ne 0) { Fail "The install stopped (exit $LASTEXITCODE). Fix it, then run this again; the hand-over stays waiting." }
  }
  $wslRepo = ((& wsl.exe -d $Distro -u root -- wslpath -a ($root -replace '\\', '/')) | Select-Object -First 1).Trim()
  $wslFile = ((& wsl.exe -d $Distro -u root -- wslpath -a ($file -replace '\\', '/')) | Select-Object -First 1).Trim()
  $code = Wsl-Root ('python3 ' + (BashQuote "$wslRepo/scripts/state_transfer.py") + ' import ' + (BashQuote $wslFile) + ' --yes')
  if ($code -ne 0) { Fail "The import failed (exit $code); the old copy in '$($hand.FromName)' is untouched apart from being stopped." }
  Set-MmOwner $me.Name $me.Sid "hand-over from $($hand.FromName)"
  Ok "this account ($($me.Name)) now owns MarketMind"
  # The logon task keeps the stack running after reboot; one machine-wide name, so it must run as the owner.
  if (-not (Get-TasksOf $me.Sid | Where-Object TaskName -eq 'MarketInteliAssist-WSL')) {
    $cmd = "wsl.exe -d $Distro -u root -- sh -c 'systemctl start mia.target; exec sleep infinity'"
    $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -Command `"$cmd`""
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName 'MarketInteliAssist-WSL' -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Force | Out-Null
    Start-ScheduledTask -TaskName 'MarketInteliAssist-WSL'
    Ok 'logon task registered for this account'
  }
  Remove-Item -LiteralPath $file, $handFile -Force -ErrorAction SilentlyContinue
  Ok 'transfer file deleted (a copy of the data from before the import is kept inside WSL: /var/lib/marketmind/state-backups)'
  Write-Host "`n  Next:" -ForegroundColor Cyan
  Write-Host '   1. Open http://localhost:3000 > Settings > Zerodha: enter the Kite API key and secret once, then log in to Kite.'
  Write-Host '   2. If phone/LAN or remote access was on, switch it on again from the MarketMind Tools icon.'
  Done 0
}

# -- 1. Old owner: export, stop, hand over --
$owner = Get-MmOwner
if ($owner -and $owner.Sid -ne $me.Sid) { Write-Host "  '$($owner.Name)' owns MarketMind on this PC; this account has nothing to hand over."; Done 0 }
if (-not (Test-OwnInstall)) { Write-Host "  This account has no MarketMind install ($Distro) to hand over."; Done 0 }

$others = @(Get-LocalUser | Where-Object { $_.Enabled -and $_.SID.Value -ne $me.Sid -and $_.Name -notin 'Administrator', 'DefaultAccount', 'Guest', 'WDAGUtilityAccount' })
if (-not $To) {
  if (-not $others.Count) { Fail 'There is no other Windows account on this PC to hand MarketMind to.' }
  Write-Host '  Move MarketMind to which Windows account?'
  for ($i = 0; $i -lt $others.Count; $i++) { Write-Host "    [$($i + 1)] $($others[$i].Name)" }
  $pick = Read-Host '  Number'
  if ($pick -notmatch '^\d+$' -or [int]$pick -lt 1 -or [int]$pick -gt $others.Count) { Fail 'No account picked; nothing was changed.' }
  $To = $others[[int]$pick - 1].Name
}
$toSid = Get-Sid $To
if (-not $toSid -or $toSid -eq $me.Sid) { Fail "'$To' is not another Windows account on this PC." }
Write-Host "  This exports all MarketMind data of this account, then STOPS and disables MarketMind here." -ForegroundColor Yellow
Write-Host "  '$To' then owns MarketMind and this account opens the dashboards of '$To'. Nothing is deleted." -ForegroundColor Yellow
if (-not $Yes -and (Read-Host "  Type MOVE to hand MarketMind to '$To'") -cne 'MOVE') { Write-Host '  Cancelled; nothing was changed.'; Done 1 }

New-Item -ItemType Directory -Force -Path $transfer | Out-Null
[void](Initialize-MmSharedDir 'Transfer')
$file = Join-Path $transfer ("marketmind-state-{0}-{1}.tgz" -f $env:COMPUTERNAME.ToLower(), (Get-Date -Format 'yyyyMMdd-HHmm'))
$wslRepo = ((& wsl.exe -d $Distro -u root -- wslpath -a ($root -replace '\\', '/')) | Select-Object -First 1).Trim()
$wslFile = ((& wsl.exe -d $Distro -u root -- wslpath -a ($file -replace '\\', '/')) | Select-Object -First 1).Trim()
$code = Wsl-Root ('python3 ' + (BashQuote "$wslRepo/scripts/state_transfer.py") + ' export ' + (BashQuote $wslFile))
if ($code -ne 0 -or -not (Test-Path -LiteralPath $file)) { Fail "The export failed (exit $code); nothing else was changed." }
Ok "data exported: $file ($([math]::Round((Get-Item -LiteralPath $file).Length / 1MB, 1)) MB)"

# Stop this copy for good: disable (not delete) its units so a later WSL start cannot bring it back. The list is kept
# in /var/lib/marketmind/handed-over.units; to undo: systemctl enable --now $(cat that file).
$stop = @'
set -e
f=/var/lib/marketmind/handed-over.units; mkdir -p /var/lib/marketmind
systemctl list-unit-files --plain --no-legend --state=enabled 'mia*' 'aiad-*' 'marketmind*' | awk '{print $1}' > "$f"
systemctl stop 'marketmind-*.timer' 'mia-*.timer' 'aiad-*.timer' 2>/dev/null || true
systemctl stop marketmind.target mia.target 'mia-*' 'aiad-*' 'marketmind-*' 2>/dev/null || true
[ -s "$f" ] && xargs -a "$f" systemctl disable --quiet
echo "disabled $(wc -l < "$f") units"
'@
if ((Wsl-Root $stop) -ne 0) { Note 'some services did not stop cleanly; they are disabled and stop with WSL below' }
foreach ($t in (Get-TasksOf $me.Sid)) { Unregister-ScheduledTask -TaskName $t.TaskName -Confirm:$false; Ok "removed this account's task '$($t.TaskName)'" }

$h = [ordered]@{ FromName = $me.Name; FromSid = $me.Sid; ToName = $To; ToSid = $toSid; File = $file; Created = (Get-Date).ToString('yyyy-MM-dd HH:mm') }
Set-Content -LiteralPath $handFile -Value ($h | ConvertTo-Json) -Encoding ASCII
Set-MmOwner $To $toSid "hand-over from $($me.Name) (import pending)"
& wsl.exe --shutdown
Ok "MarketMind stopped in this account; '$To' is the owner now"
Write-Host "`n  Next: switch user to '$To' and click the MarketMind icon (or Move-MarketMind-Owner.cmd). It imports the data." -ForegroundColor Cyan
Write-Host '  The transfer file holds your trades: it is deleted automatically after the import.' -ForegroundColor Gray
Done 0
