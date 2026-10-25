#Requires -Version 5.1
<#
.SYNOPSIS
  T-946 (owner 22 Oct 2026: "an hourly safety copy and an after-close copy to D:"): the two scheduled copies of the
  Docker data volumes (deploy\docker\data-volumes.json). Registered by Install-VolumeCopies.ps1.

  -Mode safety       hourly during the session: inside 09:00-16:00 IST on a trading day (MarketHoursHold.ps1,
                     holiday-aware; outside it exits 0 at once), a throwaway container at the lowest CPU/I/O priority
                     (nice 19, idle I/O class, at most one CPU) mounts every data volume READ-ONLY and copies each SQLite
                     database (online backup API, one step: never blocks the writers under WAL) and the live tape/bar
                     files changed today (append-safe) into the Docker volume <prefix>-safety, keeping the newest 3.
  -Mode after-close  16:10 (one copy a day, owner 24 Oct): refused on a trading day inside the change freeze, skipped on a day without a session; per volume, the snapshot tool of the
                     running image (data_backup.snapshot: backup API for SQLite, SHA-256 manifest, COMPLETE, then
                     verify) writes local-data\volume-backup\<YYYY-MM-DD>\<volume>\. The day's folder is built as
                     <date>.partial and replaces the earlier copy of that day only when every volume verified; the newest
                     2 day folders are kept (data-volumes.json after_close.keep_days). Holds the Run-Docker lock (never in parallel with a deploy or the nightly
                     snapshot). T-1449: encrypted at rest (AES-256-GCM) with the environment's backup key
                     (data-volumes.json backup_key, mounted read-only); verify decrypts and checks each file. No key
                     yet = unencrypted, recorded as encrypted:false plus a warn incident on every run.

  Both run the code of the RUNNING image's commit (MARKETMIND_BUILD_SHA of the decisions container; the safety tool is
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
    [string]$DataRoot = ''   # T-1449: where the backup key lives; default = the environment of -Prefix (environments.json data_dir)
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
if (-not $CalendarFile) { $CalendarFile = Join-Path $repoRoot 'mia\config\market_calendar.json' }
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
. (Join-Path $PSScriptRoot 'Environments.ps1')
if (-not $Prefix) { $Prefix = (Get-MmEnvironment prod).name }
$settings = Get-MmVolumeSettings
if (-not $BackupRoot) { $BackupRoot = Join-Path $repoRoot $settings.AfterClose.folder }

# ── the windows (the one hold rule, with this job's window) ──
if ($Mode -eq 'safety') {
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
    $incidents = Join-Path $repoRoot 'local-data\docker\watchdog\incidents.jsonl'
    try {
        New-Item -ItemType Directory -Path (Split-Path $incidents) -Force | Out-Null
        $row = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('yyyyMMddTHHmmssZ'); source = 'volume-copy'; mode = $Mode; level = 'warn'; detail = $Detail }
        Add-Content -LiteralPath $incidents -Value ($row | ConvertTo-Json -Compress) -Encoding utf8
    } catch { Write-Host "could not write the incident: $($_.Exception.Message)" -ForegroundColor Red }
}

function Finish([bool]$Ok, [string]$Detail, $Extra = $null) {
    $entry.ok = $Ok; $entry.detail = $Detail; $entry.seconds = [int]((Get-Date) - $started).TotalSeconds
    if ($Extra) { foreach ($k in $Extra.Keys) { $entry[$k] = $Extra[$k] } }
    Add-Content -LiteralPath $log -Value ($entry | ConvertTo-Json -Compress -Depth 6) -Encoding utf8
    if (-not $Ok) { Write-Incident $Detail; Write-Host "T-946 $Mode copy FAILED: $Detail" -ForegroundColor Red; exit 1 }
    Write-Host "T-946 $Mode copy ok: $Detail" -ForegroundColor Green
    exit 0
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

function Invoke-MmVolumeSnapshot([string[]]$RunArgs, [string]$Key, [string]$Dest, [string[]]$KeyArgs) {
    $r = Invoke-MmDockerCapture (@($RunArgs) + @('snapshot', '--source', '/src', '--volume', $Key, '--dest', $Dest) + @($KeyArgs))
    $volumeArg = $true
    if ($r.Code -eq 2 -and (($r.Err -join ' ') -match 'unrecognized arguments:.*--volume')) {
        $r = Invoke-MmDockerCapture (@($RunArgs) + @('snapshot', '--source', '/src', '--dest', $Dest) + @($KeyArgs))
        $volumeArg = $false
    }
    [pscustomobject]@{ Code = $r.Code; Out = $r.Out; Err = $r.Err; VolumeArg = $volumeArg }
}

function Invoke-MmVolumeVerify([string[]]$RunArgs, [string]$Backup, [string[]]$KeyArgs) {
    Invoke-MmDockerCapture (@($RunArgs) + @('verify', '--backup', $Backup) + @($KeyArgs))
}
# END Invoke-MmVolumeSnapshot

try {
    # ── the running image and its commit ──
    $decisions = "$Prefix-decisions"
    $image = (& docker inspect --format '{{.Config.Image}}' $decisions 2>$null)
    # T-1468: filter the finished output; "| Select-Object -First 1" on a native command leaves $LASTEXITCODE = -1
    $buildSha = @(@(& docker inspect --format '{{range .Config.Env}}{{println .}}{{end}}' $decisions 2>$null) | Where-Object { $_ -like 'MARKETMIND_BUILD_SHA=*' })[0]
    if (-not $image) { Finish $false "container $decisions is not there: no image to copy with" }
    $buildSha = "$buildSha".Replace('MARKETMIND_BUILD_SHA=', '').Trim()
    $volumes = @(Get-MmDataVolumes -Prefix $Prefix | Where-Object { $_.Copy })
    $existing = @(& docker volume ls -q)
    $missing = @($volumes | Where-Object { $existing -notcontains $_.Name })
    if ($missing) { Finish $false "volumes missing (has the migration run?): $(@($missing.Name) -join ', ')" }

    if ($Mode -eq 'safety') {
        if ($buildSha -notmatch '^[0-9a-f]{7,40}$') { Finish $false "the running $decisions has no MARKETMIND_BUILD_SHA" }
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
        if ($code -ne 0 -or -not $result -or -not $result.ok) {
            $why = if ($result) { (@($result.problems) + @($result.refused) + @($result.error) | Where-Object { $_ }) -join '; ' } else { (@($out) -join ' ') }
            Finish $false "safety copy into $safety failed (exit $code): $why"
        }
        $dbs = 0; foreach ($p in $result.volumes.PSObject.Properties) { $dbs += @($p.Value.databases).Count }
        Finish $true "$safety/$($result.stamp): $dbs databases + live files in $($result.seconds) s (commit $buildSha)" @{ stamp = $result.stamp; databases = $dbs; removed = @($result.removed) }
    }

    # ── after-close: one verified snapshot per volume into <date>.partial, then swap ──
    . (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
    $lock = Enter-RunDockerLock -Action 'after-close-copy' -WaitMinutes 20
    $day = [DateTime]::Parse($window.ClockIst.Substring(0, 10)).ToString('yyyy-MM-dd')
    $partial = Join-Path $BackupRoot "$day.partial"
    if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Recurse -Force }   # an earlier failed run's unfinished copy
    New-Item -ItemType Directory -Path $partial -Force | Out-Null
    $outMount = ConvertTo-MmDockerPath $partial
    # T-1449: encrypted at rest with the environment's backup key (outside the backup; mounted read-only, never read here)
    if (-not $DataRoot) {
        $envRow = @(@('prod', 'dev') | ForEach-Object { Get-MmEnvironment $_ } | Where-Object { $_.name -eq $Prefix })[0]
        if ($envRow) { $DataRoot = Join-Path $repoRoot ([string]$envRow.data_dir).Replace('/', '\') }
    }
    $key = if ($DataRoot) { Get-MmBackupKey -DataRoot $DataRoot } else { $null }
    $keyMount = @(); $keyArgs = @()
    if ($key) { $keyMount = $key.DockerArgs; $keyArgs = $key.ToolArgs }
    $entry.encrypted = [bool]$key
    # owner 24 Oct: key creation deferred (data-volumes.json backup_key.deferred_by_owner): record it, raise no incident
    $deferred = [string](Get-MmVolumeSettings).BackupKey.deferred_by_owner
    if (-not $key -and -not $deferred) { Write-Incident "after-close copy is NOT encrypted: no backup key under $DataRoot (create it once: data_backup.snapshot keygen; T-1449)" }
    $entry.encryption_deferred = [bool]$deferred
    $summary = [ordered]@{}
    $noVolumeArg = @()
    foreach ($v in $volumes) {
        # read-write mount as the nightly snapshot: the tool opens every database read-only (mode=ro) itself
        $args1 = @('run', '--rm', '--network', 'none', '--user', '0', '--cpus', '2', '-v', "$($v.Name):/src", '-v', "${outMount}:/out") + $keyMount + @($image,
                   'nice', '-n', '19', 'ionice', '-c', '3', 'python', '-m', 'data_backup.snapshot')
        # T-1558: --volume names the one volume mounted at /src, so its refetchable caches are left out like in the nightly
        # snapshot; an older image's tool without it (after a rollback) copies the whole volume (Invoke-MmVolumeSnapshot)
        $res = Invoke-MmVolumeSnapshot -RunArgs $args1 -Key $v.Key -Dest "/out/$($v.Key)" -KeyArgs $keyArgs
        $snap = $res.Out
        if ($res.Code -ne 0) { Finish $false "after-close snapshot of $($v.Name) failed: $(Format-MmToolFailure $res); the unfinished copy is kept at $partial" }
        if (-not $res.VolumeArg) { $noVolumeArg += $v.Key }
        $check = Invoke-MmVolumeVerify -RunArgs $args1 -Backup "/out/$($v.Key)" -KeyArgs $keyArgs
        if ($check.Code -ne 0) { Finish $false "after-close copy of $($v.Name) did not verify: $(Format-MmToolFailure $check); kept at $partial" }
        $summary[$v.Key] = (@($snap) | Select-Object -Last 1 | ConvertFrom-Json)
    }
    # batch 2 review #9: the running image's tool took no --volume (an image older than T-1558): recorded, never silent
    $entry.volume_arg_unsupported = @($noVolumeArg)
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
    # retention: the newest N verified day folders; only folders named like a day are ever removed
    $keep = [int]$settings.AfterClose.keep_days
    $days = @(Get-ChildItem -LiteralPath $BackupRoot -Directory | Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) } | Sort-Object Name)
    $removed = @()
    if ($days.Count -gt $keep) {
        foreach ($d in $days[0..($days.Count - $keep - 1)]) { Remove-Item -LiteralPath $d.FullName -Recurse -Force; $removed += $d.Name }
    }
    $files = 0; foreach ($p in $summary.Keys) { $files += [int]$summary[$p].files }
    Finish $true "$final : $($volumes.Count) volumes, $files files verified (commit $buildSha)" @{ day = $day; files = $files; removed = $removed }
} catch {
    Finish $false "$($_.Exception.Message)"
}
