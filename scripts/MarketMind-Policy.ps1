#Requires -Version 5.1
<#
  Shared operations policy for the Windows tools (T-255): change freeze, machine role. Dot-source it:
      . (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
  Reads the SAME config as scripts/mm_policy.py (deploy/ops.conf and the exchange calendar), so the freeze window
  is defined in one place. Nothing here changes a service; it only decides and records.
#>
$script:MmDefaults = @{
  FREEZE_TZ = 'India Standard Time'; FREEZE_START = '08:30'; FREEZE_END = '15:45'; EVE_WARN_START = '20:00'; OUTSIDE_FREEZE_WARN = 'true'
  CALENDAR_FILE = 'mia/config/market_calendar.json'; LIVE_MACHINES_FILE = 'deploy/live-machines.txt'
  WIN_WATCHDOG_INTERVAL_MINUTES = '2'; WIN_WATCHDOG_START_WAIT_SECONDS = '150'
}

function Get-MmConf([string]$Root) {
  $conf = @{} + $script:MmDefaults
  $file = Join-Path $Root 'deploy\ops.conf'
  if (Test-Path $file) {
    foreach ($line in Get-Content $file) {
      if ($line -match '^\s*([A-Z][A-Z0-9_]*)=(.*?)\s*$') { $conf[$Matches[1]] = $Matches[2].Trim('"').Trim("'") }
    }
  }
  # The shared file names the IANA zone; Windows needs its own id.
  if ($conf.FREEZE_TZ -eq 'Asia/Kolkata') { $conf.FREEZE_TZ = 'India Standard Time' }
  return $conf
}

function Test-MmTradingDay([datetime]$Day, [hashtable]$Conf, [string]$Root) {
  if ($Day.DayOfWeek -in 'Saturday', 'Sunday') { return $false }
  $cal = Join-Path $Root ($Conf.CALENDAR_FILE -replace '/', '\')
  if (Test-Path $cal) {
    try { if (@((Get-Content $cal -Raw | ConvertFrom-Json).holidays) -contains $Day.ToString('yyyy-MM-dd')) { return $false } } catch { }
  }
  return $true
}

function Get-MmFreeze([string]$Root, [datetime]$NowUtc = [DateTime]::MinValue) {
  $conf = Get-MmConf $Root
  if ($NowUtc -eq [DateTime]::MinValue) { $NowUtc = [DateTime]::UtcNow }
  $ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::SpecifyKind($NowUtc, 'Utc'), $conf.FREEZE_TZ)
  $t = [TimeSpan]::new($ist.Hour, $ist.Minute, 0)
  $start = [TimeSpan]$conf.FREEZE_START; $end = [TimeSpan]$conf.FREEZE_END; $eve = [TimeSpan]$conf.EVE_WARN_START
  $trading = Test-MmTradingDay $ist.Date $conf $Root
  $stamp = $ist.ToString('ddd dd MMM HH:mm') + ' IST'
  $state = 'OPEN'; $msg = 'No freeze applies now.'
  if ($trading -and $t -ge $start -and $t -le $end) {
    $state = 'FROZEN'
    $msg = "CHANGE FREEZE: $($conf.FREEZE_START)-$($conf.FREEZE_END) IST on a trading day (now $stamp). Deploys and repairs that restart services wait until $($conf.FREEZE_END); a real incident needs -Force with a typed reason."
  } elseif (@('false','0','no','off') -contains ([string]$conf.OUTSIDE_FREEZE_WARN).Trim().ToLower()) {
    # user 8 Oct 2026: outside the freeze a release is simply allowed (no night / early-morning warning)
    if ($trading) { $state = 'RELEASE'; $msg = "Release allowed (outside the $($conf.FREEZE_START)-$($conf.FREEZE_END) IST freeze)." }
  } elseif ($trading -and $t -lt $start) { $state = 'WARN'; $msg = "Trading day, before the open ($stamp): release now only as a rollback." }
  elseif ($t -ge $eve -and (Test-MmTradingDay $ist.Date.AddDays(1) $conf $Root)) { $state = 'WARN'; $msg = "After $($conf.EVE_WARN_START) on the evening before a trading day ($stamp): release only if the user can accept it in the next session." }
  elseif ($trading -and $t -gt $end -and $t -lt $eve) { $state = 'RELEASE'; $msg = "Release window ($($conf.FREEZE_END)-$($conf.EVE_WARN_START) IST)." }
  return [pscustomobject]@{ State = $state; Message = $msg; Now = $stamp; Conf = $conf }
}

function Test-MmLiveMachine([string]$Root) {
  $conf = Get-MmConf $Root
  $file = Join-Path $Root ($conf.LIVE_MACHINES_FILE -replace '/', '\')
  $live = @(Get-Content $file -ErrorAction SilentlyContinue | Where-Object { $_ -and -not $_.StartsWith('#') } | ForEach-Object { $_.Trim().ToUpper() })
  return ($live -contains $env:COMPUTERNAME.ToUpper())
}

# Returns @{ Allowed; Reason; ReasonB64; Frozen }. Frozen without -Force: refused. With -Force a typed reason of at
# least 10 characters is required (prompted when interactive) and the override is written as an incident.
function Invoke-MmFreezeGate([string]$Root, [string]$Action, [switch]$Force, [string]$Reason = '', [switch]$NonInteractive, [switch]$SkipLog) {
  $f = Get-MmFreeze $Root
  $out = @{ Allowed = $true; Reason = ''; ReasonB64 = ''; Frozen = ($f.State -eq 'FROZEN'); State = $f.State }
  if ($f.State -eq 'WARN') { Write-Host "  $($f.Message)" -ForegroundColor Yellow }
  if ($f.State -ne 'FROZEN') { return $out }
  Write-Host "  $($f.Message)" -ForegroundColor Red
  if (-not $Force) { $out.Allowed = $false; Write-Host '  Refused. Nothing was changed.' -ForegroundColor Red; return $out }
  if ($Reason.Trim().Length -lt 10 -and -not $NonInteractive) { $Reason = Read-Host '  Type the reason for this change during market hours (min 10 characters)' }
  if ($Reason.Trim().Length -lt 10) { $out.Allowed = $false; Write-Host '  Refused: a forced change needs a typed reason of at least 10 characters.' -ForegroundColor Red; return $out }
  $out.Reason = $Reason.Trim()
  $out.ReasonB64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($out.Reason))
  if (-not $SkipLog) {
    $dir = Join-Path $env:LOCALAPPDATA 'MarketMind\incidents'
    New-Item -ItemType Directory -Force $dir | Out-Null
    $file = Join-Path $dir ((Get-Date -Format 'yyyyMMdd-HHmmss') + '-freeze-force.md')
    @("# Incident: change freeze overridden - $Action", '', "- When: $($f.Now)", "- Who: $env:USERNAME on $env:COMPUTERNAME", "- Action: $Action",
      "- Reason typed by the operator: $($out.Reason)", '', 'Rule: no deploy, restart or config change inside the freeze except a declared incident, rollback first (docs/PROCESS.md).') |
      Set-Content -Path $file -Encoding UTF8
    Write-Host "  FORCED inside the freeze - logged as an incident: $file" -ForegroundColor Yellow
  }
  return $out
}
