#Requires -Version 5.1
<#
.SYNOPSIS
  T-946 (owner 22 Oct 2026: "an hourly safety copy and an after-close copy to D:"): the two scheduled copies of the
  Docker data volumes (deploy\docker\data-volumes.json). Registered by Install-VolumeCopies.ps1.

  -Mode safety       hourly during the session: inside 09:00-16:00 IST on a trading day (MarketHoursHold.ps1,
                     holiday-aware; outside it exits 0 at once), a throwaway container at the lowest CPU/I/O priority
                     (nice 19, idle I/O class, at most one CPU) mounts every data volume READ-ONLY and copies each SQLite
                     database (online backup API, one step: never blocks the writers under WAL) and the live tape/bar
                     files changed today (append-safe) into the Docker volume <prefix>-safety, keeping the newest 1
                     (data-volumes.json safety.keep; owner 6 Nov 2026, T-3087: one copy, was 3).
  -Mode after-close  16:10 (one copy a day, owner 24 Oct): refused on a trading day inside the change freeze, skipped on a day without a session; per volume, the snapshot tool of the
                     running image (data_backup.snapshot: backup API for SQLite, SHA-256 manifest, COMPLETE, then
                     verify) writes local-data\volume-backup\<YYYY-MM-DD>\<volume>\. The day's folder is built as
                     <date>.partial and replaces the earlier copy of that day only when every volume verified; the newest
                     day folder is kept (owner 6 Nov 2026: 1 day, the external drive holds copies; data-volumes.json after_close.keep_days). T-3084 (12 Nov 2026: a deploy waited 30 min
                     behind this copy's verify and failed): it takes NO Run-Docker lock, like the hourly safety copy: it only
                     reads the volumes with its own docker run (no compose project change), so a deploy runs beside it. One
                     copy at a time by its own lock (RunDockerLock.ps1 Enter-MmExternalCopyLock) until the prune has run. T-1449 (owner 1 Nov 2026): plain copies, checked by verify. T-3028 (owner 6 Nov
                     2026): incremental and compressed (--base the newest verified day folder, --compress): an
                     unchanged file is a hard link to its verified copy there, so the day costs only what changed;
                     an image without those options (after a rollback) takes a full copy (full_copies in the log).

  Both run the code of the RUNNING image's commit (MARKETMIND_BUILD_SHA of the ideas container; the safety tool is
  that commit's deploy/docker/volume_copy.py, git show). One JSON line per run in local-data\volume-backup\copies.jsonl;
  a failure also appends an incident to local-data\docker\watchdog\incidents.jsonl (the watchdog's incident file) and
  exits 1. Secrets are never copied. -Force runs outside the window (a test or a manual copy); -Now tests the clock.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [ValidateSet('safety', 'after-close')] [string]$Mode,
    [switch]$Force,
    [string]$Now = '',
    [string]$Prefix = '',   # T-1575: default = production's name from deploy/docker/environments.json
    [string]$CalendarFile = '',
    [string]$BackupRoot = '',
    # tests only (deploy\docker\tests\Test-ExternalCopyGuard.ps1): their own locks, external folder and a stub copy script
    [string]$ExternalLockName = 'Global\MarketMind-ExternalCopy',
    [string]$External = '',
    [string]$CopyScript = '',
    # 16 Nov 2026: after a repair by hand, write the day's state again from what is on D: and on the external drive (new
    # rows appended, history never edited). -Day yyyy-MM-dd, default today (IST).
    [switch]$Recheck,
    [string]$IncidentFile = '',   # tests: their own incident file
    [string]$Day = ''
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $CalendarFile) { $CalendarFile = Join-Path $repoRoot 'core\config\market_calendar.json' }
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
. (Join-Path $PSScriptRoot 'Environments.ps1')
if (-not $Prefix) { $Prefix = (Get-MmEnvironment prod).name }
$settings = Get-MmVolumeSettings
if (-not $BackupRoot) { $BackupRoot = Join-Path $repoRoot $settings.AfterClose.folder }

# â”€â”€ the windows (the one hold rule, with this job's window) â”€â”€
if ($Recheck) {
    # reads only (markers on D: and on the external drive): any time of day
    if ($Mode -ne 'after-close') { Write-Host '-Recheck is for -Mode after-close only.' -ForegroundColor Red; exit 2 }
    $window = Get-ChangeFreezeHold -Now $Now -CalendarFile $CalendarFile
} elseif ($Mode -eq 'safety') {
    $window = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile -Start $settings.Safety.window_ist[0] -End $settings.Safety.window_ist[1]
    if (-not $window.Held -and -not $Force) { exit 0 }   # outside the session: nothing to do (not an error)
} else {
    $freeze = Get-ChangeFreezeHold -Now $Now -CalendarFile $CalendarFile   # T-1521: the window from deploy\ops.conf
    $window = $freeze
    if ($freeze.Held -and -not $Force) {
        Write-Host "T-946: after-close copy refused at $($freeze.Clock) IST on trading day $($freeze.Day): it runs after $($freeze.End) IST." -ForegroundColor Yellow
        exit 3
    }
    if (-not $freeze.TradingDay -and -not $Force) {
        # G9: no session today (weekend, holiday): the volumes hold the last session's copy already; a second identical
        # copy would only push the older day out of keep_days
        Write-Host "T-946: after-close copy skipped on $($freeze.Day): not a session day ($($freeze.Calendar))." -ForegroundColor Yellow
        exit 0
    }
}

New-Item -ItemType Directory -Path $BackupRoot -Force | Out-Null
$log = Join-Path $BackupRoot 'copies.jsonl'
$started = Get-Date
$entry = [ordered]@{ at = $started.ToUniversalTime().ToString('o'); at_ist = $window.ClockIst; mode = $Mode; ok = $false; seconds = $null; detail = '' }

function Write-Incident([string]$Detail) {
    $incidents = if ($IncidentFile) { $IncidentFile } else { Join-Path $repoRoot 'local-data\docker\watchdog\incidents.jsonl' }
    try {
        New-Item -ItemType Directory -Path (Split-Path $incidents) -Force | Out-Null
        $row = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ'); source = 'volume-copy'; mode = $Mode; level = 'warn'; detail = $Detail }
        Add-Content -LiteralPath $incidents -Value ($row | ConvertTo-Json -Compress) -Encoding utf8
    } catch { Write-Host "could not write the incident: $($_.Exception.Message)" -ForegroundColor Red }
}

function Finish-Waiting([string]$Detail, $Extra = $null) {
    # 19 Nov 2026: a copy that waits (a database a service had in use each time it tried) is not a failure: its row says
    # waiting (state, ok null), no incident, exit 0; the next hourly run copies it. Three waits in a row age the last
    # good copy past its limit, and the System page then says so.
    $entry.ok = $null; $entry.state = 'waiting'; $entry.detail = $Detail; $entry.seconds = [int]((Get-Date) - $started).TotalSeconds
    if ($Extra) { foreach ($k in $Extra.Keys) { $entry[$k] = $Extra[$k] } }
    Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress -Depth 6) -Encoding utf8
    Write-Host "T-946 $Mode copy waiting: $Detail" -ForegroundColor Yellow
    exit 0
}

function Finish([bool]$Ok, [string]$Detail, $Extra = $null) {
    $entry.ok = $Ok; $entry.detail = $Detail; $entry.seconds = [int]((Get-Date) - $started).TotalSeconds
    if ($Extra) { foreach ($k in $Extra.Keys) { $entry[$k] = $Extra[$k] } }
    Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress -Depth 6) -Encoding utf8
    if (-not $Ok) { Write-Incident $Detail; Write-Host "T-946 $Mode copy FAILED: $Detail" -ForegroundColor Red; exit 1 }
    Write-Host "T-946 $Mode copy ok: $Detail" -ForegroundColor Green
    exit 0
}

$RerunExternal = 'powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Kind volume-backup, then deploy\docker\Volume-Copy.ps1 -Mode after-close -Recheck'

function Write-ExternalRow([string]$Day, [string]$State, [string]$Detail, $Exit, [int]$Seconds, [bool]$Recheck = $false) {
    # 16 Nov 2026: the copy to the external drive has its own row (mode external-copy), apart from the D: backup's row
    $row = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); mode = 'external-copy'; kind = 'volume-backup'; day = $Day
                       ok = $(if ($State -eq 'ok') { $true } elseif ($State -eq 'waiting') { $null } else { $false })
                       state = $State; exit = $Exit; seconds = $Seconds; detail = $Detail; recheck = $Recheck }
    if ($State -eq 'failed') { $row.rerun = $RerunExternal }
    Add-Content -LiteralPath $log -Value ($row | ConvertTo-Json -Compress) -Encoding utf8
    if ($State -eq 'failed') { Write-Incident "External drive copy of $Day failed: $Detail. Run it again: $RerunExternal" }
    return $row
}

function Invoke-MmExternalCopyStep([string]$CopyScript, [string]$External, [string]$Day, [string]$LocalData) {
    # the child's output is shown and kept; its EXIT CODE judges it (0 copied, 2 drive not attached, else failed)
    $t0 = Get-Date
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    $lines = @(); $code = $null
    try {
        $lines = @(& powershell -NoProfile -ExecutionPolicy Bypass -File $CopyScript -Target $External -Kind volume-backup -LocalData $LocalData -LockHeldByCaller 2>&1 | ForEach-Object { "$_" })
        $code = $LASTEXITCODE
    } catch { $lines += $_.Exception.Message } finally { $ErrorActionPreference = $eap }
    $lines | Out-Host
    $last = (@($lines | Where-Object { "$_".Trim() -and "$_" -notmatch '^\s*(At line|\+|CategoryInfo|FullyQualifiedErrorId)' }) | Select-Object -Last 1) -join ''
    $secs = [int]((Get-Date) - $t0).TotalSeconds
    if ($code -eq 0) { return Write-ExternalRow $Day 'ok' "copied and verified on the external drive ($last)" $code $secs }
    if ($code -eq 2) { return Write-ExternalRow $Day 'waiting' "the external drive is not attached: the day stays on D: until a copy is made" $code $secs }
    $why = if ($last) { $last.Trim() } else { "the copy program ended with exit code $code and said nothing" }
    return Write-ExternalRow $Day 'failed' $why $code $secs
}

# BEGIN Invoke-MmVolumeSnapshot (tests/ops/test_volume_copy_rollback_fallback.py runs this block with a stub docker)
# Batch 2 review #9: T-1558 added --volume to the snapshot tool; an image older than that (after mm rollback) rejects it
# (argparse: exit 2, "unrecognized arguments: --volume ..."), which failed every after-close copy until the next deploy.
# Then the copy is taken without --volume (the old tool's whole-volume copy: refetchable caches included) and the
# result says so (VolumeArg = $false). Any other failure is returned as it is.
# T-1879: the after-close copy of Sat 24 Oct 16:10 failed with an empty reason ("failed: ;"): the tool's argparse
# refusal went to stderr and only stdout was kept. Every docker call of the copy goes through Invoke-MmDockerCapture
# (stdout and stderr kept apart) and every failure is worded by Format-MmToolFailure, which never returns an empty reason.
function Invoke-MmDockerCapture([string[]]$DockerArgs) {
    $ErrorActionPreference = 'Continue'   # stderr is read below; PowerShell 5.1 would throw on the first native stderr line
    $all = @(& docker @DockerArgs 2>&1)
    [pscustomobject]@{ Code = $LASTEXITCODE
        Out = @($all | Where-Object { $_ -isnot [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_" })
        Err = @($all | Where-Object { $_ -is [System.Management.Automation.ErrorRecord] } | ForEach-Object { "$_" }) }
}

function Format-MmToolFailure($Result) {
    $text = ((@($Result.Out) + @($Result.Err)) | Where-Object { "$_".Trim() }) -join ' '
    if ($text) { return $text }
    return "exit code $($Result.Code) with no output from the tool"
}

function Invoke-MmVolumeSnapshot([string[]]$RunArgs, [string]$Key, [string]$Dest, [string[]]$Incremental = @()) {
    $r = Invoke-MmDockerCapture (@($RunArgs) + @('snapshot', '--source', '/src', '--volume', $Key, '--dest', $Dest) + @($Incremental))
    $incrementalArg = @($Incremental).Count -gt 0
    if ($incrementalArg -and $r.Code -eq 2 -and (($r.Err -join ' ') -match 'unrecognized arguments:.*--(base|compress)')) {
        # T-3028: an image older than the incremental copy (after mm rollback) takes a full copy instead; recorded
        $r = Invoke-MmDockerCapture (@($RunArgs) + @('snapshot', '--source', '/src', '--volume', $Key, '--dest', $Dest))
        $incrementalArg = $false
    }
    $volumeArg = $true
    if ($r.Code -eq 2 -and (($r.Err -join ' ') -match 'unrecognized arguments:.*--volume')) {
        $r = Invoke-MmDockerCapture (@($RunArgs) + @('snapshot', '--source', '/src', '--dest', $Dest))
        $volumeArg = $false
    }
    [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Err = $r.Err; VolumeArg = $volumeArg; IncrementalArg = $incrementalArg }
}

function Invoke-MmVolumeVerify([string[]]$RunArgs, [string]$Backup) {
    Invoke-MmDockerCapture (@($RunArgs) + @('verify', '--backup', $Backup))
}
# END Invoke-MmVolumeSnapshot

if ($Recheck) {
    # 16 Nov 2026 (the after-close row said Failed after the day was repaired by hand): the day's state from the markers
    # the copies write only after their verify: COMPLETE in the D: day folder (every volume verified by the snapshot tool)
    # and COPIED_FROM in its external copy (every file's SHA-256 matched). Two new rows; earlier rows stay as they were.
    $checkDay = if ($Day) { $Day } else { $window.ClockIst.Substring(0, 10) }
    $entry.recheck = $true; $entry.day = $checkDay
    $folder = Join-Path $BackupRoot $checkDay
    $external = if ($External) { $External } else { [string]$settings.AfterClose.external_copy }
    $extName = "$env:COMPUTERNAME-volume-backup-$checkDay"
    if ($external -and (Test-ExternalCopy -External $external -Day $checkDay -Kind 'volume-backup')) {
        Write-ExternalRow $checkDay 'ok' "recheck: a verified copy of $checkDay is on the external drive ($extName, COPIED_FROM)" 0 0 $true | Out-Null
    } elseif ($external -and -not (Test-Path -LiteralPath "$(Split-Path -Qualifier $external)\")) {
        Write-ExternalRow $checkDay 'waiting' 'recheck: the external drive is not attached' $null 0 $true | Out-Null
    } elseif ($external) {
        Write-ExternalRow $checkDay 'failed' "recheck: no verified copy of $checkDay on the external drive ($extName has no COPIED_FROM)" $null 0 $true | Out-Null
    }
    if (-not (Test-Path -LiteralPath (Join-Path $folder 'COMPLETE'))) {
        $onlyExternal = $external -and (Test-ExternalCopy -External $external -Day $checkDay -Kind 'volume-backup')
        if ($onlyExternal) { Finish $true "recheck: $checkDay is kept on the external drive only ($extName, verified); not on D:" @{ kept_external = $true } }
        Finish $false "recheck: no finished copy of $checkDay on D: ($folder has no COMPLETE)"
    }
    $files = 0; $vols = 0
    try {
        $report = Get-Content -LiteralPath (Join-Path $folder 'report.json') -Raw | ConvertFrom-Json
        foreach ($p in $report.volumes.PSObject.Properties) { $files += [int]$p.Value.files; $vols++ }
    } catch { }
    Finish $true "$folder : recheck: $vols volumes, $files files verified when it was made (COMPLETE)" @{ files = $files }
}

try {
    # â”€â”€ the running image and its commit â”€â”€
    $ideas = "$Prefix-ideas"
    $image = (& docker inspect --format '{{.Config.Image}}' $ideas 2>$null)
    # T-1468: filter the finished output; "| Select-Object -First 1" on a native command leaves $LASTEXITCODE = -1
    $buildSha = @(@(& docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' $ideas 2>$null) | Where-Object { $_ -like 'MARKETMIND_BUILD_SHA=*' })[0]
    if (-not $image) { Finish $false "container $ideas is not there: no image to copy with" }
    $buildSha = "$buildSha".Replace('MARKETMIND_BUILD_SHA=', '').Trim()
    $volumes = @(Get-MmDataVolumes -Prefix $Prefix | Where-Object { $_.Copy })
    $existing = @(& docker volume ls -q)
    $missing = @($volumes | Where-Object { $existing -notcontains $_.Name })
    if ($missing) { Finish $false "volumes missing (has the migration run?): $(@($missing.Name) -join ', ')" }

    if ($Mode -eq 'safety') {
        if ($buildSha -notmatch '^[0-9a-f]{7,40}$') { Finish $false "the running $ideas has no MARKETMIND_BUILD_SHA" }
        $tool = ConvertTo-MmDockerPath (Get-MmVolumeTool -RepoRoot $repoRoot -Ref $buildSha)
        $safety = "$Prefix-$($settings.Safety.volume)"
        if ($existing -notcontains $safety) { & docker volume create $safety | Out-Null }
        $mounts = @()
        foreach ($v in $volumes) { $mounts += @('-v', "$($v.Name):/v/$($v.Key):ro") }
        $out = & docker run --rm --network none --user 0 --cpus 1 @mounts -v "${safety}:/safety" -v "${tool}:/tool:ro" $image `
            python /tool/volume_copy.py safety --root /v --dest /safety --keep ([int]$settings.Safety.keep)
        $code = $LASTEXITCODE
        $json = @($out) | Where-Object { "$_".StartsWith('{') } | Select-Object -Last 1
        $result = $null; try { $result = $json | ConvertFrom-Json } catch { }
        if ($code -eq 4 -and $result -and $result.waiting) {
            Finish-Waiting "waiting, not failed: $($result.waiting)" @{ stamp = $result.stamp; removed = @($result.removed) }
        }
        if ($code -ne 0 -or -not $result -or -not $result.ok) {
            $why = if ($result) { (@($result.problems) + @($result.refused) + @($result.error) | Where-Object { $_ }) -join '; ' } else { (@($out) -join ' ') }
            # T-2441: the tool prunes on a failed run too; what it removed is logged either way
            $failExtra = if ($result) { @{ stamp = $result.stamp; removed = @($result.removed) } } else { $null }
            Finish $false "safety copy into $safety failed (exit $code): $why" $failExtra
        }
        $dbs = 0; foreach ($p in $result.volumes.PSObject.Properties) { $dbs += @($p.Value.databases).Count }
        Finish $true "$safety/$($result.stamp): $dbs databases + live files in $($result.seconds) s (commit $buildSha)" @{ stamp = $result.stamp; databases = $dbs; removed = @($result.removed) }
    }

    # â”€â”€ after-close: one verified snapshot per volume into <date>.partial, then swap â”€â”€
    . (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
    # T-3084: the external-copy lock first (Enter-MmExternalCopyLock): a second copy never rebuilds the folders this one
    # is still copying to the external drive; held until the prune below has run, released when this process exits
    $externalLock = Enter-MmExternalCopyLock -Action 'after-close-copy' -WaitMinutes 20 -Name $ExternalLockName
    $day =[DateTime]::Parse($window.ClockIst.Substring(0, 10)).ToString('yyyy-MM-dd')
    $partial = Join-Path $BackupRoot "$day.partial"
    # owner 16 Nov 2026: an EARLIER day's unfinished copy (a failed run) was never removed (2026-11-11.partial stayed
    # on D:); it goes once it is BACKUP_PARTIAL_MAX_DAYS old (deploy\ops.conf), at the start of every run, failed or not
    $entry.removed_partials = @(Remove-MmStalePartials -Root $BackupRoot -Today $day -MaxDays ([int](Get-MmOpsNumber -Key 'BACKUP_PARTIAL_MAX_DAYS' -Default 1)))
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Recurse -Force }   # an earlier failed run's unfinished copy
    New-Item -ItemType Directory -Path $partial -Force | Out-Null
    # T-3028 (owner 6 Nov 2026): incremental. The backup root is mounted ONCE (a hard link cannot cross two mounts), the
    # newest verified day folder is the base: an unchanged file becomes a hard link to its verified copy there, a changed
    # one is copied (databases and text gzip-compressed); every day folder stays a full tree, verified file by file.
    $rootMount = ConvertTo-MmDockerPath $BackupRoot
    $baseDay = @(Get-ChildItem -LiteralPath $BackupRoot -Directory | Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) } | Sort-Object Name | Select-Object -Last 1)
    $entry.base = if ($baseDay) { $baseDay[0].Name } else { $null }
    $summary = [ordered]@{}
    $noVolumeArg = @(); $fullCopies = @()
    foreach ($v in $volumes) {
        # read-write mount as the nightly snapshot: the tool opens every database read-only (mode=ro) itself
        $args1 = @('run', '--rm', '--network', 'none', '--user', '0', '--cpus', '2', '-v', "$($v.Name):/src", '-v', "${rootMount}:/backup", $image,
                   'nice', '-n', '19', 'ionice', '-c', '3', 'python', '-m', 'data_backup.snapshot')
        $incremental = @('--compress')
        if ($baseDay -and (Test-Path -LiteralPath (Join-Path (Join-Path $baseDay[0].FullName $v.Key) 'COMPLETE'))) { $incremental += @('--base', "/backup/$($baseDay[0].Name)/$($v.Key)") }
        # T-1558: --volume names the one volume mounted at /src, so its refetchable caches are left out like in the nightly
        # snapshot; an older image's tool without it (after a rollback) copies the whole volume (Invoke-MmVolumeSnapshot)
        $res = Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key -Dest "/backup/$day.partial/$($v.Key)" -Incremental $incremental
        $snap = $res.Out
        if ($res.Code -ne 0) { Finish $false "after-close snapshot of $($v.Name) failed: $(Format-MmToolFailure $res); the unfinished copy is kept at $partial" }
        if (-not $res.VolumeArg) { $noVolumeArg += $v.Key }
        if (-not $res.IncrementalArg) { $fullCopies += $v.Key }
        $check = Invoke-MmVolumeVerify -RunArgs $args1 -Backup "/backup/$day.partial/$($v.Key)"
        if ($check.Code -ne 0) { Finish $false "after-close copy of $($v.Name) did not verify: $(Format-MmToolFailure $check); kept at $partial" }
        $summary[$v.Key] = (@($snap) | Select-Object -Last 1 | ConvertFrom-Json)
    }
    # batch 2 review #9: the running image's tool took no --volume (an image older than T-1558): recorded, never silent
    $entry.volume_arg_unsupported = @($noVolumeArg)
    # T-3028: what the day's copy wrote itself vs the full tree it represents (the rest are links to the base day)
    $entry.full_copies = @($fullCopies)
    $written = [int64]0; $treeBytes = [int64]0
    foreach ($p in $summary.Keys) { $written += [int64]$summary[$p].written_bytes; $treeBytes += [int64]$summary[$p].raw_bytes }
    $entry.written_bytes = $written; $entry.raw_bytes = $treeBytes
    if ($noVolumeArg) { Write-Host "after-close copy: the running image's snapshot tool has no --volume (older image); copied whole volumes: $($noVolumeArg -join ', ')" -ForegroundColor Yellow }
    $report = [ordered]@{ day = $day; at_ist = $window.ClockIst; commit = $buildSha; image = $image; volumes = $summary; volume_arg_unsupported = @($noVolumeArg) }
    $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $partial 'report.json') -Encoding utf8
    Set-Content -LiteralPath (Join-Path $partial 'COMPLETE') -Value $window.ClockIst -Encoding utf8
    # swap: the day's earlier copy is replaced only now that the new one verified
    $final = Join-Path $BackupRoot $day
    if (Test-Path -LiteralPath $final) {
        $old = Join-Path $BackupRoot "$day.replaced"
        if (Test-Path -LiteralPath $old) { Remove-Item -LiteralPath $old -Recurse -Force }
        Rename-Item -LiteralPath $final -NewName "$day.replaced"
        Rename-Item -LiteralPath $partial -NewName $day
        Remove-Item -LiteralPath $old -Recurse -Force
    } else {
        Rename-Item -LiteralPath $partial -NewName $day
    }
    # retention: the newest N verified day folders; only folders named like a day are ever removed, and (owner 6 Nov
    # 2026: "data on D drive only to be deleted once a copy is done on external drive") only when Copy-BackupToDrive.ps1
    # has a verified copy of that day on the external drive (<external_copy>\<PC>-volume-backup-<day>; that folder is
    # renamed from .partial only after every file's SHA-256 matched). No drive or no copy = the day stays on D:.
    # Owner 16 Nov 2026 (DataVolumes.ps1 Get-MmBackupKeepPlan): keep_days once the newest day has its verified copy
    # there, BACKUP_KEEP_NO_EXTERNAL (deploy\ops.conf) while it has none; an older day goes behind a verified copy of
    # it OR of a newer day (a day made while the drive was away used to stay on D: for good).
    $keep = [int]$settings.AfterClose.keep_days
    $keepNoCopy = [int](Get-MmOpsNumber -Key 'BACKUP_KEEP_NO_EXTERNAL' -Default 2)
    $external = if ($External) { $External } else { [string]$settings.AfterClose.external_copy }
    if (-not $CopyScript) { $CopyScript = Join-Path $PSScriptRoot 'Copy-BackupToDrive.ps1' }
    # copy today's verified day to the external drive first (exit 2 = drive not attached: nothing is removed below).
    # 16 Nov 2026 root cause ("After-close copy: Failed" although the day was complete on D: and later on E:): the copy's
    # rename failed on a name clash, its error line came back through `*>&1` under 'Stop', became a terminating error
    # here and failed the whole after-close row (and skipped the prune). The external step now runs under 'Continue',
    # is judged by its exit code and gets its OWN row (mode external-copy): the D: backup's row says what the D: backup did.
    if ($external) { Invoke-MmExternalCopyStep -CopyScript $CopyScript -External $external -Day $day -LocalData (Split-Path -Parent $BackupRoot) | Out-Null }
    $removed = @(); $keptNoCopy = @(); $pruneError = $null
    try {
        $days = @(Get-ChildItem -LiteralPath $BackupRoot -Directory | Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) } | Sort-Object Name)
        $plan = Get-MmBackupKeepPlan -Names @($days | ForEach-Object Name) -External $external -Kind 'volume-backup' -KeepCopied $keep -KeepNotCopied $keepNoCopy
        $keptNoCopy = @($plan.KeptNoCopy)
        foreach ($d in @($days | Where-Object { $plan.Remove -contains $_.Name })) { Remove-Item -LiteralPath $d.FullName -Recurse -Force; $removed += $d.Name }
    } catch { $pruneError = "the clean-up of older days stopped: $($_.Exception.Message)"; Write-Incident $pruneError }
    $files = 0; foreach ($p in $summary.Keys) { $files += [int]$summary[$p].files }
    Finish $true "$final : $($volumes.Count) volumes, $files files verified (commit $buildSha)" @{ day = $day; files = $files; removed = $removed; kept_no_external_copy = $keptNoCopy; prune_error = $pruneError }
} catch {
    Finish $false "$($_.Exception.Message)"
}
