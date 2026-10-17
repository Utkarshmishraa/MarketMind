#Requires -Version 5.1
<#
.SYNOPSIS
  T-350: ONE-CLICK, READ-ONLY crash report. Run it right after MarketMind "crashed" and paste the screen back.
  Prints a short plain-words summary and writes the full details to C:\ProgramData\MarketMind\CrashReports\crash-report-<time>.txt
  (shared by every Windows account on this PC, T-382; falls back to %LOCALAPPDATA%\MarketMind).
  Changes NOTHING: no restart, no setting, no Kite, no .env. Secrets are redacted. Every step is try/catch.
  Runs WITHOUT administrator: admin-only commands (powercfg /requests) are skipped with a one-line note.
  -Date YYYY-MM-DD (default today): the session whose market hours the restart sections classify. T-906: the window is the
  F&O session of that day from mia/config/session_schedule.yaml, read inside WSL (crash_report_wsl.sh "window" line).
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [int]$Hours = 24, [string]$Date = '', [switch]$LoadOnly)
$ErrorActionPreference = 'Continue'

# -- pure helpers (unit-tested by scripts/tests/Test-CrashReport.ps1) -------------------------------------------
function Protect-Secrets([string]$Text) {
  if (-not $Text) { return '' }
  $t = [regex]::Replace($Text, '(?i)((?:token|secret|password|passwd|api[_-]?key|authorization)\w*\s*[=:]\s*)(?:bearer\s+)?\S+', '$1[REDACTED]')
  $t = [regex]::Replace($t, '(?i)(bearer\s+)\S+', '$1[REDACTED]')
  return [regex]::Replace($t, '\b[A-Za-z0-9_\-]{32,}\b', '[REDACTED-LONG]')
}

# events: objects with Id, Provider, Time (datetime), Message. Returns the rows that matter, newest first.
function Select-CrashEvents($Events) {
  $apps = 'vmmem|wslservice|ollama|node|python'
  @($Events | Where-Object {
      $id = [int]$_.Id; $p = "$($_.Provider)"
      ($p -match 'Kernel-Power' -and ($id -eq 41 -or $id -eq 42)) -or
      ($id -eq 6008) -or ($id -eq 1074) -or
      ($id -eq 1001 -and $p -match 'BugCheck|SystemErrorReporting') -or
      ($p -match 'WHEA') -or
      (($id -eq 4101 -or $id -eq 4116) -and ($p -match 'nvlddmkm|Display')) -or
      (($id -eq 19 -or $id -eq 20 -or $id -eq 43) -and $p -match 'WindowsUpdateClient') -or
      (($id -eq 1000 -or $id -eq 1001) -and $p -match 'Application Error|Windows Error Reporting' -and "$($_.Message)" -match $apps)
    } | Sort-Object Time -Descending)
}

function Get-WslSection([string]$Text, [string]$Name) {
  if (-not $Text) { return '' }
  $m = [regex]::Match($Text, "(?ms)^## $([regex]::Escape($Name))\s*\r?\n(.*?)(?=^## |\z)")
  if ($m.Success) { return $m.Groups[1].Value.Trim() } else { return '' }
}

# Lines "UNIT x.service NRestarts=2 ExecMainStatus=0 ActiveState=active ..." -> objects
function ConvertFrom-WslUnits([string]$Text) {
  @(($Text -split "`r?`n") | ForEach-Object {
      if ($_ -match '^UNIT\s+(\S+)\s+(.*)$') {
        $u = $Matches[1]; $rest = $Matches[2]
        $n = 0; $s = 0
        if ($rest -match 'NRestarts=(\d+)') { $n = [int]$Matches[1] }
        if ($rest -match 'ExecMainStatus=(\d+)') { $s = [int]$Matches[1] }
        [pscustomobject]@{ Unit = $u; NRestarts = $n; ExitStatus = $s; Failed = ($rest -match 'ActiveState=failed') }
      }
    })
}

function Get-WslOomLines([string]$Text) {
  @(($Text -split "`r?`n") | Where-Object { $_ -match '(?i)out of memory|oom-kill|oom_reaper|killed process' })
}

function Format-Hm($t) { if ($t -is [datetime]) { return $t.ToString('HH:mm') } else { return "$t" } }

# ---- T-382: market-hours classification (so an in-session "crash" can be told apart from an evening update) --------
# T-906 (SSOT-07): the window is the one crash_report_wsl.sh read from the session schedule (its "window A .. B" line);
# no clock literal here. Without it (WSL silent, schedule unreadable) the window is UNKNOWN and the whole day is checked.
function Get-MarketHoursWindow([string]$Day, [string]$WslText = '') {
  $d = [datetime]::ParseExact($Day, 'yyyy-MM-dd', $null)
  $sect = Get-WslSection $WslText 'restarts_market_hours'
  if ($sect -match 'window (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \.\. (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})(?! \(session schedule unreadable)') {
    $s = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', $null); $e = [datetime]::ParseExact($Matches[2], 'yyyy-MM-dd HH:mm:ss', $null)
    return @{ Start = $s; End = $e; Day = $Day; Known = $true; Text = "$($s.ToString('HH:mm'))-$($e.ToString('HH:mm'))" }
  }
  return @{ Start = $d; End = $d.AddDays(1).AddSeconds(-1); Day = $Day; Known = $false; Text = 'whole day, session window UNKNOWN' }
}

# "RESTART <unit> <ISO time> <text>" lines (crash_report_wsl.sh, section restarts_market_hours) -> objects, oldest first.
function ConvertFrom-WslRestarts([string]$Text) {
  @(($Text -split "`r?`n") | ForEach-Object {
      if ($_ -match '^RESTART\s+(\S+)\s+(\S+)\s*(.*)$') {
        $t = $null; $raw = $Matches[2]
        try { $t = [datetime]::Parse(($raw -replace '([+-]\d{2})(\d{2})$', '$1:$2'), [Globalization.CultureInfo]::InvariantCulture) } catch { }
        [pscustomobject]@{ Unit = $Matches[1]; Time = $t; Text = ($Matches[3] -replace '^\S+\.(service|timer):\s*', ''); Raw = $raw }
      }
    } | Sort-Object Time)
}

# Windows crash-type events whose time lies inside the market hours of $Day.
function Get-MarketHoursEvents($Events, [string]$Day, [string]$WslText = '') {
  $w = Get-MarketHoursWindow $Day $WslText
  @(Select-CrashEvents $Events | Where-Object { $_.Time -is [datetime] -and $_.Time -ge $w.Start -and $_.Time -le $w.End })
}

# Plain-words block for the summary: service restarts per unit inside market hours, WSL restarts, Windows crashes, each with
# an explicit "none" when nothing happened. $Info: WslBootEpoch (from the wsl_boot section), WindowsBootTime (datetime).
function Get-MarketHoursReport($Events, [string]$WslText, $Info, [string]$Day) {
  $w = Get-MarketHoursWindow $Day $WslText
  $lines = New-Object System.Collections.ArrayList
  if ($w.Known) { [void]$lines.Add("MARKET HOURS $Day $($w.Text) (F&O session from the session schedule, so an in-session crash is not confused with an evening restart)") }
  else { [void]$lines.Add("MARKET HOURS ${Day}: session window UNKNOWN (WSL did not read the session schedule), Windows events are checked over the whole day") }
  # 1. service restarts per unit
  $sect = Get-WslSection $WslText 'restarts_market_hours'
  $rs = @(ConvertFrom-WslRestarts $sect)
  if (-not $sect) { [void]$lines.Add('- Service restarts during market hours: UNKNOWN (WSL did not answer; the journal was not read)') }
  elseif (-not $rs.Count) { [void]$lines.Add('- Service restarts during market hours: none (no mia-*/aiad-*/marketmind-* unit started, stopped or failed in the window)') }
  else {
    [void]$lines.Add("- Service restarts during market hours: YES, $($rs.Count) event(s)")
    foreach ($g in ($rs | Group-Object Unit | Sort-Object Name)) {
      $times = ($g.Group | ForEach-Object { if ($_.Time) { $_.Time.ToString('HH:mm:ss') } else { $_.Raw } }) -join ', '
      $kinds = ($g.Group | ForEach-Object { ($_.Text -split '\s+')[0] } | Select-Object -Unique) -join '/'
      [void]$lines.Add("    $($g.Name): $($g.Count) x ($kinds) at $times")
    }
  }
  # 2. WSL restarts: the VM's boot time inside the window means WSL itself went down during the session
  $boot = Get-WslSection $WslText 'wsl_boot'
  $wslBoot = $null
  if ($boot -match 'boot_local (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})') { try { $wslBoot = [datetime]::ParseExact($Matches[1], 'yyyy-MM-dd HH:mm:ss', $null) } catch { } }
  elseif ($Info.WslBootTime -is [datetime]) { $wslBoot = $Info.WslBootTime }
  $winBoot = $null; if ($Info.WindowsBootTime -is [datetime]) { $winBoot = $Info.WindowsBootTime }
  if ($wslBoot -eq $null) { [void]$lines.Add('- WSL restarts: UNKNOWN (WSL boot time not read)') }
  else {
    $wb = $wslBoot.ToString('yyyy-MM-dd HH:mm'); $ww = if ($winBoot) { $winBoot.ToString('yyyy-MM-dd HH:mm') } else { '?' }
    if ($wslBoot -ge $w.Start -and $wslBoot -le $w.End) { [void]$lines.Add("- WSL restarts: YES, the WSL VM booted at $wb (inside market hours; Windows booted $ww). Every service started again then.") }
    elseif ($winBoot -and ($wslBoot - $winBoot).TotalMinutes -gt 30) { [void]$lines.Add("- WSL restarts: WSL booted at $wb, $([int]($wslBoot - $winBoot).TotalMinutes) min after Windows ($ww): outside market hours.") }
    else { [void]$lines.Add("- WSL restarts: none since Windows started (WSL booted $wb, Windows $ww).") }
  }
  # 3. Windows crashes in the window
  $mh = @(Get-MarketHoursEvents $Events $Day $WslText)
  if (-not $mh.Count) { [void]$lines.Add("- No Windows crash in market hours ($Day $($w.Text)): no reboot, BugCheck, GPU reset, WHEA, update restart or sleep event in the window.") }
  else { foreach ($e in $mh) { [void]$lines.Add("- Windows event in market hours: $($e.Time.ToString('HH:mm')) id=$($e.Id) $($e.Provider)") } }
  return @($lines)
}

# Input: $Events, $WslText (crash_report_wsl.sh output or ''), $Info hashtable: WslUptimeSeconds, WindowsUptimeSeconds.
# Output: list of {Finding; Next}
function Get-CrashVerdict($Events, [string]$WslText = '', $Info = @{}) {
  $v = New-Object System.Collections.ArrayList
  $ev = @(Select-CrashEvents $Events)
  $add = { param($f, $n) [void]$v.Add([pscustomobject]@{ Finding = $f; Next = $n }) }
  $k41 = @($ev | Where-Object { ([int]$_.Id -eq 41 -and "$($_.Provider)" -match 'Kernel-Power') -or [int]$_.Id -eq 6008 })
  if ($k41.Count) {
    & $add "Windows rebooted unexpectedly at $(Format-Hm $k41[0].Time) (event 41/6008): power loss, a hard freeze or a driver crash." 'Update the NVIDIA driver (clean install), check the power cable/adapter, and read the BugCheck/GPU lines in the full report.'
  }
  $bc = @($ev | Where-Object { [int]$_.Id -eq 1001 -and "$($_.Provider)" -match 'BugCheck|SystemErrorReporting' })
  if ($bc.Count) { & $add "Windows blue-screened (BugCheck) at $(Format-Hm $bc[0].Time)." 'Send the crash-report file; the bugcheck code in it names the driver.' }
  $tdr = @($ev | Where-Object { [int]$_.Id -eq 4101 -or [int]$_.Id -eq 4116 })
  if ($tdr.Count) { & $add "GPU driver reset (TDR) at $(Format-Hm $tdr[0].Time): the graphics driver stopped responding and was restarted." 'Update the NVIDIA driver; keep VRAM headroom (unload the Ollama model when idle); check GPU temperature.' }
  $whea = @($ev | Where-Object { "$($_.Provider)" -match 'WHEA' })
  if ($whea.Count) { & $add "Hardware error reported (WHEA) at $(Format-Hm $whea[0].Time): CPU, memory or PCIe fault." 'Check temperatures and power; this can mean failing hardware or an unstable overclock.' }
  $wu = @($ev | Where-Object { [int]$_.Id -eq 19 -or [int]$_.Id -eq 20 -or [int]$_.Id -eq 43 -or [int]$_.Id -eq 1074 })
  if ($wu.Count) { & $add "Windows restarted or installed updates at $(Format-Hm $wu[0].Time) (event $([int]$wu[0].Id))." 'Set Active hours to cover the session (Settings > Windows Update > Advanced) and pause updates on trading days.' }
  $app = @($ev | Where-Object { ([int]$_.Id -eq 1000 -or [int]$_.Id -eq 1001) -and "$($_.Provider)" -match 'Application Error|Windows Error Reporting' })
  if ($app.Count) { & $add "A program crashed at $(Format-Hm $app[0].Time) (vmmem/wsl/ollama/node/python in the Application log)." 'Check the full report for which program; vmmem or wslservice points at WSL memory.' }
  $sleep = @($ev | Where-Object { "$($_.Provider)" -match 'Kernel-Power' -and [int]$_.Id -eq 42 })
  if ($sleep.Count) { & $add "Machine slept/hibernated at $(Format-Hm $sleep[0].Time)." 'Set Sleep and Hibernate to Never while plugged in (Settings > System > Power).' }

  $oom = @(Get-WslOomLines (Get-WslSection $WslText 'oom'))
  if ($oom.Count) { & $add "WSL was killed by memory pressure (OOM): $($oom.Count) kill line(s)." 'Cap WSL memory in .wslconfig so Windows keeps 8 GB, and lower the Ollama keep-alive (proposal only: docs/designs/T-350-crash-diagnostics.md).' }
  $units = @(ConvertFrom-WslUnits (Get-WslSection $WslText 'units') | Where-Object { $_.NRestarts -gt 0 -or $_.Failed })
  if ($units.Count) {
    $names = ($units | ForEach-Object { "$($_.Unit) x$($_.NRestarts)" }) -join ', '
    $total = ($units | Measure-Object NRestarts -Sum).Sum
    & $add "MIA services restarted $total times: $names." 'Read journal_errors in the full report for the first failing unit and send it back.'
  }
  if ($Info.WslUptimeSeconds -ne $null -and $Info.WindowsUptimeSeconds -ne $null -and
      [double]$Info.WslUptimeSeconds -lt 3600 -and [double]$Info.WindowsUptimeSeconds -gt ([double]$Info.WslUptimeSeconds + 1800)) {
    & $add "WSL itself restarted recently (up only $([int]([double]$Info.WslUptimeSeconds / 60)) min while Windows has been up much longer)." 'Look for OOM lines, a manual WSL restart or a WSL update; cap WSL memory.'
  }
  if (-not $v.Count) { & $add 'No crash evidence found: the page/browser probably closed (or the app window was closed by hand).' 'Reopen http://localhost:3000; if it recurs, run this report again within minutes of it happening.' }
  return @($v)
}
if ($LoadOnly) { return }

# -- collection (each step guarded; never throws) ---------------------------------------------------------------
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
if (-not $Date) { $Date = (Get-Date).ToString('yyyy-MM-dd') }
try { [void][datetime]::ParseExact($Date, 'yyyy-MM-dd', $null) } catch { Write-Host "  -Date must be YYYY-MM-DD (got '$Date'); using today." -ForegroundColor Yellow; $Date = (Get-Date).ToString('yyyy-MM-dd') }
# T-382: shared folder for both Windows accounts; falls back to %LOCALAPPDATA%\MarketMind with a warning.
$dir = $null
try { . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1'); $dir = Get-MmSharedDir 'CrashReports' } catch { }
if (-not $dir) { $dir = Join-Path $env:LOCALAPPDATA 'MarketMind' }
New-Item -ItemType Directory -Force $dir -ErrorAction SilentlyContinue | Out-Null
$file = Join-Path $dir "crash-report-$stamp.txt"
$isAdmin = $false
try { $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) } catch { }
$full = New-Object System.Text.StringBuilder
function Add-Full([string]$Title, [string]$Body) { [void]$full.AppendLine(''); [void]$full.AppendLine("=== $Title ==="); [void]$full.AppendLine((Protect-Secrets $Body)) }
function Step([string]$Title, [scriptblock]$Do) {
  try { $r = & $Do; Add-Full $Title (($r | Out-String).TrimEnd()); return $r }
  catch { Add-Full $Title "(could not collect: $($_.Exception.Message))"; return $null }
}
function Wsl-Run([string]$Cmd) { (& wsl.exe -d $Distro -u root -- bash -c $Cmd 2>&1) -replace "`0", '' }

$since = (Get-Date).AddHours(-$Hours)
$info = @{}
$events = New-Object System.Collections.ArrayList
$script:wslText = ''
Write-Host 'Collecting (read-only, about 20-60 seconds)...'
Step 'Windows boot times' {
  $os = Get-CimInstance Win32_OperatingSystem
  $info.WindowsUptimeSeconds = ((Get-Date) - $os.LastBootUpTime).TotalSeconds
  $info.WindowsBootTime = $os.LastBootUpTime
  $prev = Get-WinEvent -FilterHashtable @{ LogName = 'System'; Id = 6005 } -MaxEvents 3 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty TimeCreated
  "Last boot: $($os.LastBootUpTime)"; "Event-log starts (6005, newest first): $(($prev | ForEach-Object { $_.ToString('yyyy-MM-dd HH:mm') }) -join ' | ')"
} | Out-Null
Step 'Windows event log (crash-related, last 24h)' {
  $ids = @(41, 42, 6008, 1001, 1074, 4101, 4116, 19, 20, 43)
  $rows = @(Get-WinEvent -FilterHashtable @{ LogName = 'System'; StartTime = $since } -ErrorAction SilentlyContinue |
    Where-Object { $ids -contains $_.Id -or $_.ProviderName -match 'WHEA' })
  $rows += @(Get-WinEvent -FilterHashtable @{ LogName = 'Application'; StartTime = $since; Id = 1000, 1001 } -ErrorAction SilentlyContinue)
  foreach ($r in $rows) { [void]$events.Add([pscustomobject]@{ Id = $r.Id; Provider = $r.ProviderName; Time = $r.TimeCreated; Message = "$($r.Message)" }) }
  $sel = @(Select-CrashEvents $events)
  if (-not $sel.Count) { 'none found' } else { $sel | ForEach-Object { $m = ("$($_.Message)" -replace '\s+', ' '); '{0:yyyy-MM-dd HH:mm:ss} id={1} {2}: {3}' -f $_.Time, $_.Id, $_.Provider, $m.Substring(0, [Math]::Min(200, $m.Length)) } }
} | Out-Null
Step 'Reliability records (last 24h, by source)' {
  Get-CimInstance Win32_ReliabilityRecords -ErrorAction Stop | Where-Object { $_.TimeGenerated -gt $since } | Group-Object SourceName | Sort-Object Count -Descending | Select-Object -First 10 | ForEach-Object { "$($_.Count) x $($_.Name)" }
} | Out-Null
Step 'Memory, page file, disk' {
  $os = Get-CimInstance Win32_OperatingSystem
  'RAM total/free GB: {0:N1} / {1:N1}' -f ($os.TotalVisibleMemorySize / 1MB), ($os.FreePhysicalMemory / 1MB)
  Get-CimInstance Win32_PageFileUsage | ForEach-Object { "Page file $($_.Name): $($_.CurrentUsage) / $($_.AllocatedBaseSize) MB" }
  Get-CimInstance Win32_LogicalDisk -Filter 'DriveType=3' | ForEach-Object { 'Disk {0} free {1:N0} GB of {2:N0} GB' -f $_.DeviceID, ($_.FreeSpace / 1GB), ($_.Size / 1GB) }
} | Out-Null
Step 'Top 8 processes by memory' {
  Get-Process | Sort-Object WorkingSet64 -Descending | Select-Object -First 8 | ForEach-Object { '{0,-18} {1,8:N0} MB' -f $_.ProcessName, ($_.WorkingSet64 / 1MB) }
} | Out-Null
$gpuTxt = Step 'GPU (nvidia-smi, once)' {
  & nvidia-smi --query-gpu=name,temperature.gpu,memory.used,memory.total,power.draw,utilization.gpu,clocks.sm,clocks_throttle_reasons.active --format=csv 2>&1
}
Step 'Power plan and sleep' {
  # Each powercfg call on its own: an admin-only one (/requests) is skipped with a note instead of failing the report.
  foreach ($arg in '/getactivescheme', '/lastwake', '/requests', '/a') {
    if ($arg -eq '/requests' -and -not $isAdmin) { "powercfg $arg skipped (needs administrator; run Crash-Report.cmd as administrator to see which process keeps the PC awake)"; continue }
    try {
      $o = (& powercfg $arg 2>&1 | Out-String)
      if ($o -match 'requires administrator|elevated command prompt|administrator privileges') { "powercfg $arg skipped (needs administrator)" } else { "--- powercfg $arg"; $o.TrimEnd() }
    } catch { "powercfg $arg skipped ($($_.Exception.Message))" }
  }
} | Out-Null
Step '.wslconfig and wsl --status' {
  $c = Join-Path $env:USERPROFILE '.wslconfig'
  if (Test-Path $c) { "--- $c"; Get-Content $c } else { '.wslconfig: none (WSL defaults apply: about half of RAM)' }
  (& wsl.exe --status 2>&1) -replace "`0", ''
} | Out-Null
Step 'Inside WSL' {
  $sh = Join-Path $PSScriptRoot 'crash_report_wsl.sh'
  $body = ((Get-Content $sh -Raw) -replace "`r`n", "`n")
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($body))
  $script:wslText = (Wsl-Run "echo $b64 | base64 -d | REPORT_DATE=$Date bash") -join "`n"
  if ((Get-WslSection $script:wslText 'uptime') -match 'uptime_seconds (\d+)') { $info.WslUptimeSeconds = [double]$Matches[1]; $info.WslBootTime = (Get-Date).AddSeconds(-$info.WslUptimeSeconds) }
  $script:wslText
} | Out-Null

$wslText = $script:wslText
$verdict = @(Get-CrashVerdict $events $wslText $info)
$wslMin = if ($info.WslUptimeSeconds -ne $null) { [int]($info.WslUptimeSeconds / 60) } else { '?' }
$winMin = if ($info.WindowsUptimeSeconds -ne $null) { [int]($info.WindowsUptimeSeconds / 60) } else { '?' }
$summary = New-Object System.Collections.ArrayList
[void]$summary.Add('CRASH REPORT  (read-only, nothing was changed)')
[void]$summary.Add("Made $(Get-Date -Format 'yyyy-MM-dd HH:mm') | Windows up $winMin min | WSL up $wslMin min")
[void]$summary.Add('')
[void]$summary.Add('WHAT LIKELY HAPPENED')
foreach ($x in $verdict) { [void]$summary.Add("- $($x.Finding)"); [void]$summary.Add("    Next: $($x.Next)") }
[void]$summary.Add('')
foreach ($l in @(Get-MarketHoursReport $events $wslText $info $Date)) { [void]$summary.Add($l) }
[void]$summary.Add('')
$mem = Get-WslSection $wslText 'free'
if ($mem) { [void]$summary.Add('WSL memory (MB):'); ($mem -split "`n" | Select-Object -First 3) | ForEach-Object { [void]$summary.Add("  $_") } }
if ($gpuTxt) { [void]$summary.Add("GPU: $((@($gpuTxt) | Select-Object -Last 1))") }
[void]$summary.Add("OOM kill lines in WSL: $(@(Get-WslOomLines (Get-WslSection $wslText 'oom')).Count)")
[void]$summary.Add('')
[void]$summary.Add("Full details: $file")
[void]$summary.Add('Paste this summary back. The file has no passwords or tokens (redacted); glance at it before sharing.')

$out = ((@('MARKETMIND CRASH REPORT', "Generated $(Get-Date -Format s)", '') + @($summary)) -join "`r`n") + "`r`n" + $full.ToString()
try { Set-Content -Path $file -Value (Protect-Secrets $out) -Encoding UTF8 } catch { Write-Host "Could not write $file : $($_.Exception.Message)" -ForegroundColor Yellow }
Write-Host ''
$summary | ForEach-Object { Write-Host (Protect-Secrets "$_") }
exit 0
