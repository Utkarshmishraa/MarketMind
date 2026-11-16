#Requires -Version 5.1
<#
.SYNOPSIS
  T-907 (owner 17 Oct 2026: keep ONE backup copy; it later moves to the owner's hard disk): snapshot retention, a
  separate step that runs after Nightly-Snapshot.ps1 (second action of the 'MarketMind nightly snapshot' task,
  Install-NightlySnapshot.ps1). The snapshot step itself stays copy-only (tests/ops t764/t814).

  Rules:
  * Only direct sub-folders of the snapshot root named like a snapshot stamp (yyyyMMdd-HHmmss) are considered;
    restore-drill-* copies, nightly.jsonl and anything else are never touched.
  * Nothing is deleted unless the NEWEST snapshot is verified: it has COMPLETE (snapshot finished) and DRILL_OK
    (Run-Docker.ps1 writes it only after the restore drill passed).
  * T-3028 (owner 6 Nov 2026: "data on D drive only to be deleted once a copy is done on external drive"): nothing is
    deleted either until the newest verified snapshot has its verified copy on the external drive
    (Test-ExternalCopy -Kind snapshot: <External>\<PC>-snapshot-<stamp>\COPIED_FROM, written by Copy-BackupToDrive.ps1,
    which Nightly-Snapshot.ps1 runs right after the snapshot); the summary names the kept ones (kept_no_external_copy).
    Snapshots are incremental (data_backup.snapshot --base): an unchanged file is a hard link shared with the previous
    snapshot, so deleting an older folder frees only its own changed files (freed_bytes counts every file it listed).
  * The newest -Keep verified snapshots (default 1) are kept; only folders older than the oldest kept one are deleted.
  * Owner 16 Nov 2026 (D: must keep 150 GB free; DataVolumes.ps1 Get-MmBackupKeepPlan): while the newest verified
    snapshot has no verified external copy, the newest -KeepNoExternal stay (deploy\ops.conf BACKUP_KEEP_NO_EXTERNAL,
    2) and an older folder is deleted only when the drive holds a verified copy of it or of a newer snapshot. Until
    then nothing at all was deleted in that state, so one failed copy kept every night's snapshot on D:.
  * A symlink or junction (the root, a snapshot folder, or anything inside one) is refused, never followed; a path
    that does not resolve to a direct child of the root is refused.
  * Holds the machine-wide Run-Docker lock (RunDockerLock.ps1), so it never races a snapshot or a deploy.
  * Every deletion (or would-be deletion with -DryRun) and a summary line go to <root>\retention.jsonl.
  Never touches Kite, orders, secrets or the data root.
.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Snapshot-Retention.ps1 -DryRun
#>
[CmdletBinding()]
param(
    [string]$SnapshotRoot = '',
    [ValidateRange(1, 365)] [int]$Keep = 1,
    [ValidateRange(0, 365)] [int]$KeepNoExternal = 0,   # 0 = deploy\ops.conf BACKUP_KEEP_NO_EXTERNAL (2)
    [switch]$DryRun,
    [double]$LockWaitMinutes = 20,
    [string]$LockName = 'Global\MarketMind-RunDocker',
    [string]$Now = '',            # T-1003: fixed clock for tests (ISO 8601); empty = now
    [string]$CalendarFile = '',
    # T-3028 (owner 6 Nov 2026: "data on D drive only to be deleted once a copy is done on external drive"): the external
    # copy folder (default: data-volumes.json after_close.external_copy); 'none' only in tests that check other rules
    [string]$External = ''
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')
if (-not $External) { $External = [string](Get-MmVolumeSettings).AfterClose.external_copy }
if ($KeepNoExternal -le 0) {
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    $KeepNoExternal = [int](Get-MmOpsNumber -Key 'BACKUP_KEEP_NO_EXTERNAL' -Default 2)
}
$StampPattern = '^\d{8}-\d{6}$'

function Test-IsLink([System.IO.FileSystemInfo]$Item) {
    return [bool]($Item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
}

function Test-InsideRoot([string]$Root, [string]$Path) {
    # true only when $Path resolves to a DIRECT child of $Root (no '..' escapes, not the root itself)
    $r = [System.IO.Path]::GetFullPath($Root).TrimEnd('\') + '\'
    $p = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
    if (-not $p.StartsWith($r, [System.StringComparison]::OrdinalIgnoreCase)) { return $false }
    $parent = [System.IO.Path]::GetDirectoryName($p)
    return ($parent.TrimEnd('\') + '\') -ieq $r
}

function Test-VerifiedSnapshot([System.IO.DirectoryInfo]$Dir) {
    if (Test-IsLink $Dir) { return $false }
    return (Test-Path -LiteralPath (Join-Path $Dir.FullName 'COMPLETE') -PathType Leaf) -and
           (Test-Path -LiteralPath (Join-Path $Dir.FullName 'DRILL_OK') -PathType Leaf)
}

function Get-TreeFacts([string]$Path) {
    # walks the tree without following links; returns the first link found (if any) and the byte total
    $bytes = [int64]0
    $stack = New-Object System.Collections.Stack
    $stack.Push((New-Object System.IO.DirectoryInfo $Path))
    while ($stack.Count -gt 0) {
        $dir = $stack.Pop()
        foreach ($entry in $dir.GetFileSystemInfos()) {
            if (Test-IsLink $entry) { return @{ Link = $entry.FullName; Bytes = $bytes } }
            if ($entry -is [System.IO.DirectoryInfo]) { $stack.Push($entry) } else { $bytes += $entry.Length }
        }
    }
    return @{ Link = $null; Bytes = $bytes }
}

# dot-sourced (tests): functions only
if ($MyInvocation.InvocationName -eq '.') { return }

if (-not $SnapshotRoot) { $SnapshotRoot = Join-Path (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path 'local-data\snapshots' }
$started = Get-Date
$log = $null
$deleted = @(); $refused = @(); $kept = @(); $keptNoCopy = @(); $keptExternal = @(); $freed = [int64]0
$newest = $null; $detail = ''; $failed = $false

function Write-RetentionLog([System.Collections.IDictionary]$Entry) {
    if ($log) { Add-Content -LiteralPath $log -Value ($Entry | ConvertTo-Json -Compress) -Encoding utf8 }
}

try {
    $rootItem = Get-Item -LiteralPath $SnapshotRoot -Force
    if (-not $rootItem.PSIsContainer) { throw "T-907: the snapshot root $SnapshotRoot is not a folder" }
    if (Test-IsLink $rootItem) { throw "T-907: the snapshot root $SnapshotRoot is a symlink or junction; retention refuses to work through it" }
    $rootPath = $rootItem.FullName
    $log = Join-Path $rootPath 'retention.jsonl'
    # T-1003: the same market-hours hold as the snapshot (one rule, MarketHoursHold.ps1): a late wake never deletes
    # during the session; the next night's run cleans up
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')
    if (-not $CalendarFile) { $CalendarFile = Join-Path $PSScriptRoot '..\..\core\config\market_calendar.json' }
    $hold = Get-MarketHoursHold -Now $Now -CalendarFile $CalendarFile
    if ($hold.Held) {
        $reason = "started at $($hold.Clock) IST on trading day $($hold.Day), inside the $($hold.Start)-$($hold.End) hold; nothing deleted, the next night's run cleans up"
        Add-Content -LiteralPath $log -Value ([ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = 'skipped'; reason = $reason; clock_ist = $hold.ClockIst; calendar = $hold.Calendar } | ConvertTo-Json -Compress) -Encoding utf8
        Write-Host "Snapshot retention skipped: $reason"
        exit 0
    }
    $lock = Enter-RunDockerLock -Action 'snapshot-retention' -WaitMinutes $LockWaitMinutes -Name $LockName
    try {
        # listed only after the lock is held: no snapshot can be half-written now
        $snaps = @((New-Object System.IO.DirectoryInfo $rootPath).GetDirectories() |
                   Where-Object { $_.Name -match $StampPattern } | Sort-Object Name -Descending)
        if ($snaps.Count -eq 0) {
            $detail = 'no snapshot folders; nothing deleted'
        } elseif (-not (Test-VerifiedSnapshot $snaps[0])) {
            $newest = $snaps[0].Name
            $kept = @($snaps | ForEach-Object Name)
            $detail = "newest snapshot $newest has no COMPLETE + DRILL_OK (not verified); nothing deleted"
        } else {
            # owner 16 Nov 2026: the newest 1 once the newest verified snapshot has its verified external copy, the newest
            # -KeepNoExternal while it has none; an older folder goes only behind a verified external copy of it or of a
            # newer snapshot (T-3028, owner 6 Nov: no drive or no copy = it stays on D:)
            $newest = $snaps[0].Name
            $verified = @($snaps | Where-Object { Test-VerifiedSnapshot $_ })
            $plan = Get-MmBackupKeepPlan -Names @($verified | ForEach-Object Name) -External $External -Kind snapshot -KeepCopied $Keep -KeepNotCopied $KeepNoExternal
            $keepSet = @($verified | Select-Object -First $plan.Keep)
            $cutoff = $keepSet[-1].Name
            $kept = @($snaps | Where-Object { $_.Name -ge $cutoff } | ForEach-Object Name)
            foreach ($uncovered in @($snaps | Where-Object { $_.Name -lt $cutoff -and -not (Test-MmCoveredByExternal -Name $_.Name -CoveredThrough $plan.CoveredThrough) })) {
                $kept += $uncovered.Name
            }
            if (-not $plan.NewestCopied) { $keptNoCopy = @($kept | Where-Object { $_ -ne $newest }) }
            else { $keptNoCopy = @($kept | Where-Object { $_ -lt $cutoff }) }
            foreach ($old in @($snaps | Where-Object { $_.Name -lt $cutoff -and $kept -notcontains $_.Name })) {
                $entry = [ordered]@{ at = (Get-Date).ToUniversalTime().ToString('o'); event = ''; snapshot = $old.Name
                                     path = $old.FullName; bytes = $null; dry_run = [bool]$DryRun; reason = '' }
                try {
                    $item = Get-Item -LiteralPath $old.FullName -Force
                    if (Test-IsLink $item) { throw 'is a symlink or junction; not followed' }
                    if (-not (Test-InsideRoot $rootPath $item.FullName)) { throw "does not resolve inside $rootPath" }
                    $facts = Get-TreeFacts $item.FullName
                    if ($facts.Link) { throw "contains a symlink or junction ($($facts.Link)); not followed" }
                    $entry.bytes = $facts.Bytes
                    $entry.reason = "older than the kept verified snapshot $cutoff (keep $Keep)"
                    if ($DryRun) {
                        $entry.event = 'would_delete'
                        Write-Host "T-907 dry run: would delete $($item.FullName) ($($facts.Bytes) bytes)"
                    } else {
                        Remove-Item -LiteralPath $item.FullName -Recurse -Force
                        $entry.event = 'delete'
                        $freed += $facts.Bytes
                        Write-Host "T-907: deleted $($item.FullName) ($($facts.Bytes) bytes)"
                    }
                    $deleted += $old.Name
                } catch {
                    $entry.event = 'refuse'; $entry.reason = $_.Exception.Message
                    $refused += $old.Name
                    Write-Host "T-907: refused $($old.FullName): $($_.Exception.Message)" -ForegroundColor Yellow
                }
                Write-RetentionLog $entry
            }
            foreach ($name in $kept) {
                if (-not (Test-Path -LiteralPath (Join-Path $rootPath $name))) { throw "kept snapshot $name is missing after retention" }
            }
            $detail = "kept $($kept -join ', ')"
            if (-not $plan.NewestCopied) { $detail = "newest snapshot $newest has no verified copy on the external drive ($External): the newest $($plan.Keep) stay, older ones only go behind a verified copy there; $detail" }
        }
    } finally {
        $lock.ReleaseMutex(); $lock.Dispose()
    }
    # 16 Nov 2026: a snapshot that is only on the external drive (finished, with its receipt) is kept there, not missing
    $onD = @((New-Object System.IO.DirectoryInfo $rootPath).GetDirectories() | ForEach-Object Name)
    $keptExternal = @(Get-MmExternalKeptSnapshots -External $External | Where-Object { $onD -notcontains $_ })
    if ($keptExternal.Count) { $detail = "$detail; kept on the external drive only: $($keptExternal[-1])$(if ($keptExternal.Count -gt 1) { " and $($keptExternal.Count - 1) older" })" }
} catch {
    $failed = $true
    $detail = $_.Exception.Message
    Write-Host "T-907: retention failed: $detail" -ForegroundColor Red
}
$summary = [ordered]@{
    at = $started.ToUniversalTime().ToString('o'); event = 'summary'; seconds = [int]((Get-Date) - $started).TotalSeconds
    ok = (-not $failed) -and ($refused.Count -eq 0); dry_run = [bool]$DryRun; keep = $Keep; newest = $newest
    kept = @($kept); deleted = @($deleted); refused = @($refused); kept_no_external_copy = @($keptNoCopy); kept_external = @($keptExternal)
    freed_bytes = $freed; detail = $detail
}
Write-RetentionLog $summary
Write-Host "T-907 retention: $detail"
if (-not $summary.ok) { exit 1 }
exit 0
