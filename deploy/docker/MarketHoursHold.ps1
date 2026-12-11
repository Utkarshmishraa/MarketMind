#Requires -Version 5.1
<#
.SYNOPSIS
  The market-hours holds of the Windows scripts: the change freeze (Get-ChangeFreezeHold: scripts\mm.ps1, Run-Docker.ps1,
  Migrate-ToVolumes.ps1, Volume-Copy.ps1 after-close) and the other jobs' windows (Get-MarketHoursHold: the nightly
  maintenance, Daily-Cleanup.ps1, Scan-Images.ps1, the hourly safety copy). Windows runs a missed task when the laptop
  wakes; started inside its window on a session day, heavy work would load the live machine, so the caller does nothing.

  G9 (time-awareness audit, 24 Oct 2026): there is ONE hold rule, scripts/mm_policy.py day_window, and this file asks it
  through scripts/market_hours_guard.py --json (the same answer the release gate and the watchdog get). The day comes
  from the session schedule (core/shared/session.py over ops.conf CALENDAR_FILE: weekends, holidays, special sessions,
  unknown days), a window is 'HH:MM' or a schedule anchor resolved for the day, widened to a special session's span
  (Muhurat Sun 8 Nov 2026: freeze 13:20-15:50). No weekday rule, holiday list, YAML parsing or UTC+05:30 arithmetic
  lives here any more. Fail safe: when no Python answers, everything is held (the note says why).
  Read-MmOpsConf stays the PowerShell twin of scripts/mm_policy.py load_conf for the other ops.conf settings.
#>

function Read-MmOpsConf {
    # deploy\ops.conf KEY=VALUE lines -> hashtable, the rules of scripts/mm_policy.py load_conf (bash `. file`): a quoted
    # value up to its closing quote, an unquoted one up to a whitespace-started '#' comment; an unreadable file -> @{}
    param([Parameter(Mandatory)] [string]$Path)
    $conf = @{}
    try { $lines = @(Get-Content -LiteralPath $Path -ErrorAction Stop) } catch { return $conf }
    foreach ($line in $lines) {
        if ("$line" -cnotmatch '^\s*([A-Z][A-Z0-9_]*)=(.*)$') { continue }
        $key = $Matches[1]; $raw = $Matches[2].Trim()
        if ($raw.Length -gt 0 -and ($raw[0] -eq '"' -or $raw[0] -eq "'")) {
            $end = $raw.IndexOf($raw[0], 1)
            $value = if ($end -gt 0) { $raw.Substring(1, $end - 1) } else { $raw.Substring(1) }
        } else { $value = ($raw -split '\s+#', 2)[0].Trim() }
        $conf[$key] = $value
    }
    return $conf
}

function Get-MmOpsNumber {
    # one number of deploy\ops.conf (owner 16 Nov 2026: the disk values live there); a missing or unreadable file or
    # a value that is not a number gives -Default. -Path / MM_OPS_CONF replace the repository's file (tests).
    param([Parameter(Mandatory)] [string]$Key, [Parameter(Mandatory)] [double]$Default, [string]$Path = '')
    if (-not $Path) { $Path = if ($env:MM_OPS_CONF) { $env:MM_OPS_CONF } else { Join-Path $PSScriptRoot '..\ops.conf' } }
    $number = [double]0
    $raw = "$((Read-MmOpsConf -Path $Path)[$Key])".Trim()
    if ([double]::TryParse($raw, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$number)) { return $number }
    return $Default
}

function Get-MmPythonCandidates {
    # the host Python that runs the repository's scripts: the repo's .venv-win (watchdog, morning check), then the py
    # launcher, then python3 / python on PATH (pwsh on Linux); the Microsoft Store stubs are never used
    # T-3809 (tests): MM_HOLD_PYTHON=none means no Python answers (the fail-safe path), a path means that one only;
    # review 17 Nov (2nd): a test hook, honoured only under the test clock (MM_TEST_CLOCK=1), as MM_NOW
    if ($env:MM_HOLD_PYTHON -and "$env:MM_TEST_CLOCK".Trim() -eq '1') { return , $(if ($env:MM_HOLD_PYTHON -eq 'none') { @() } else { @(, @($env:MM_HOLD_PYTHON)) }) }
    $repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
    $out = @()
    $venv = Join-Path $repo '.venv-win\Scripts\python.exe'
    if (Test-Path -LiteralPath $venv) { $out += , @($venv) }
    foreach ($name in @('py', 'python3', 'python')) {
        $cmd = Get-Command $name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($cmd -and $cmd.Source -notmatch '\\WindowsApps\\') { $out += , $(if ($name -eq 'py') { @($cmd.Source, '-3') } else { @($cmd.Source) }) }
    }
    return , $out
}

function Invoke-MmHoldRule {
    # one answer of scripts/market_hours_guard.py --json (the one hold rule) as a PSCustomObject, or $null when no
    # Python on this host could answer
    param([string]$Now = '', [string]$CalendarFile = '', [string]$OpsConf = '', [string]$Start = '', [string]$End = '',
          [string]$Day = '', [switch]$CollectorDeploy)
    $guard = Join-Path (Join-Path $PSScriptRoot '..\..') 'scripts\market_hours_guard.py'
    $args2 = @($guard, '--json')
    if ($Day) { $args2 += @('--day', $Day) } elseif ($Now) { $args2 += @('--now', $Now) }
    if ($CalendarFile) { $args2 += @('--calendar', $CalendarFile) }
    if ($OpsConf) { $args2 += @('--ops-conf', $OpsConf) }
    if ($Start) { $args2 += @('--start', $Start) }
    if ($End) { $args2 += @('--end', $End) }
    if ($CollectorDeploy) { $args2 += '--collector-deploy' }
    # T-3809 (17 Nov 2026): Python is started with its own hidden console (CreateNoWindow), never the caller's: once a
    # scheduled task's console host was ended (its time limit), a child that inherits that console cannot start
    # (0xC0000142) and every hold answer read "no Python could answer"
    foreach ($py in (Get-MmPythonCandidates)) {
        $exe = $py[0]; $pre = @($py | Select-Object -Skip 1)
        try {
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = $exe
            $psi.Arguments = (@($pre) + @($args2) | ForEach-Object { $v = "$_"; if ($v -ne '' -and $v -notmatch '[\s"]') { $v } else { '"' + ($v -replace '"', '\"') + '"' } }) -join ' '
            $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true
            $psi.RedirectStandardOutput = $true; $psi.RedirectStandardError = $true
            $psi.WorkingDirectory = if ($PSScriptRoot -match '^[A-Za-z]:\\') { $PSScriptRoot } else { $env:SystemRoot }
            $p = [System.Diagnostics.Process]::Start($psi)
            $err = $p.StandardError.ReadToEndAsync(); $out = $p.StandardOutput.ReadToEndAsync()
            # review 17 Nov (2nd): never wait for ever: 60 s, then this candidate is stopped and the next one asked
            if (-not $p.WaitForExit(60000)) { try { $p.Kill() } catch { }; continue }
            $p.WaitForExit(); [void]$err.Wait(5000)
            $text = if ($out.Wait(5000)) { "$($out.Result)".Trim() } else { '' }
            if ($p.ExitCode -eq 0 -and $text.StartsWith('{')) { return ($text | ConvertFrom-Json) }
        } catch { continue }   # this candidate could not start: the next one is asked
    }
    return $null
}

function ConvertTo-MmHold($Answer) {
    if ($null -eq $Answer) {
        return [pscustomobject]@{ Held = $true; TradingDay = $true; Day = ''; Clock = ''; ClockIst = (Get-Date).ToUniversalTime().ToString('o')
                                  Calendar = 'no Python on this host could answer the hold rule (scripts/market_hours_guard.py): everything is held'
                                  Start = '00:00'; End = '23:59' }
    }
    $note = if ($Answer.note) { "$($Answer.state); $($Answer.note)" } else { "$($Answer.state), calendar verified" }
    return [pscustomobject]@{
        Held       = [bool]$Answer.held
        TradingDay = [bool]$Answer.session
        Day        = "$($Answer.day)"
        Clock      = "$($Answer.clock)"
        ClockIst   = "$($Answer.clock_ist)"
        Calendar   = $note
        Start      = "$($Answer.start)"
        End        = "$($Answer.end)"
        Exception  = "$($Answer.exception)"
    }
}

function Get-ChangeFreezeHold {
    # T-1521 / G9: the change freeze (deploy\ops.conf FREEZE_START / FREEZE_END through the one rule) at -Now. Held,
    # TradingDay, Day, Clock, ClockIst, Calendar (why), Start / End (today's resolved window, so a refusal names it).
    # -CalendarFile / -OpsConf replace the repository's files (tests, the volume scripts' own -CalendarFile). Without
    # -Now, MM_NOW (an ISO time, the same test clock scripts/market_hours_guard.py reads) fixes the clock; unset = now.
    param([string]$Now = '', [string]$CalendarFile = '', [string]$OpsConf = '')
    return ConvertTo-MmHold (Invoke-MmHoldRule -Now $Now -CalendarFile $CalendarFile -OpsConf $OpsConf)
}

function Get-CollectorDeployHold {
    # T-2123: THE refusal of a collector change: the change freeze with its one dated exception (scripts/mm_policy.py
    # collector_deploy_at, deploy\ops.conf COLLECTOR_SESSION_DEPLOY_ON). Exception = the text to print and log, else empty.
    param([string]$Now = '')
    return ConvertTo-MmHold (Invoke-MmHoldRule -Now $Now -CollectorDeploy)
}

function Get-DeployHold {
    # Owner 11 Dec 2026 ("make sure there is no restriction on deployment"): with deploy\ops.conf DEPLOY_SESSION_HOLD=0 a
    # deploy, rollback or collector deploy is not held in market hours; anything else keeps the change freeze. Other
    # values hold as before. Under the test clock only a test's own MM_OPS_CONF can lift it.
    param([string]$Now = '', [switch]$Collector)
    $hold = if ($Collector) { Get-CollectorDeployHold -Now $Now } else { Get-ChangeFreezeHold -Now $Now }
    $path = if ($env:MM_OPS_CONF) { $env:MM_OPS_CONF } elseif ("$env:MM_TEST_CLOCK".Trim() -eq '1') { '' } else { Join-Path $PSScriptRoot '..\ops.conf' }
    if ($hold.Held -and $path -and "$((Read-MmOpsConf -Path $path)['DEPLOY_SESSION_HOLD'])" -eq '0') {
        $hold.Held = $false
        if ($Collector) { $hold.Exception = 'deploy in market hours (deploy\ops.conf DEPLOY_SESSION_HOLD=0): the collector restart loses the ticks of the time it is down' }
    }
    return $hold
}

function Get-MarketHoursHold {
    # another job's window through the same rule; -Start / -End are 'HH:MM' or schedule anchors. The default is the
    # nightly-maintenance hold, 30 min before the cash open to 5 min after the F&O close (08:45-15:45 on a regular day).
    param([string]$Now = '', [Parameter(Mandatory)] [string]$CalendarFile, [string]$Start = 'CM_CAS.open-30m',
          [string]$End = 'FO.close+5m')
    return ConvertTo-MmHold (Invoke-MmHoldRule -Now $Now -CalendarFile $CalendarFile -Start $Start -End $End)
}

function Get-IstZone {
    # the system's India Standard Time zone ('India Standard Time' on Windows, 'Asia/Kolkata' elsewhere), never a hand
    # +05:30 offset (G9)
    foreach ($id in @('India Standard Time', 'Asia/Kolkata')) {
        try { return [TimeZoneInfo]::FindSystemTimeZoneById($id) } catch { continue }
    }
    throw 'the system has no India Standard Time zone'
}

function ConvertTo-IstTime {
    # a UTC instant (default: now) as IST wall-clock time, for day names and stamps
    param([DateTime]$Utc = [DateTime]::UtcNow)
    return [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::SpecifyKind($Utc, [DateTimeKind]::Utc), (Get-IstZone))
}

function ConvertTo-HostTriggerTime {
    # G9: a scheduled-task time given in IST ('HH:MM') as this PC's local clock time for New-ScheduledTaskTrigger -At.
    # The live machines run on IST (then it is the same time); on a PC on another zone the trigger moves with it instead
    # of firing at the IST digits in local time. The zone is the system's ('India Standard Time' / 'Asia/Kolkata'),
    # never a hand offset. Refuses a time whose local day differs from the IST day (a weekly trigger would move a day).
    param([Parameter(Mandatory)] [string]$Clock, [switch]$SameDay)
    $tz = Get-IstZone
    $nowIst = ConvertTo-IstTime
    $ist = [DateTime]::ParseExact("$($nowIst.ToString('yyyy-MM-dd')) $Clock", 'yyyy-MM-dd HH:mm', [Globalization.CultureInfo]::InvariantCulture)
    $utc = [TimeZoneInfo]::ConvertTimeToUtc([DateTime]::SpecifyKind($ist, [DateTimeKind]::Unspecified), $tz)
    $local = $utc.ToLocalTime()
    if ($SameDay -and $local.Date -ne $ist.Date) {
        throw "$Clock IST is $($local.ToString('ddd HH:mm')) on this PC: a weekly trigger would move a day; set the PC clock to IST"
    }
    return $local
}
