# Owner 16 Nov 2026 (D: must hold 150 GB free; stop the build-up at the source): the backup keep plan (newest 1 once the
# newest has a verified external copy, newest 2 otherwise, an older one only behind a verified copy of it or a newer one),
# the stale .partial clean-up, the deploy\ops.conf numbers and the post-deploy image rule. Temp folders only.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DiskSpace.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\MarketHoursHold.ps1')
. (Join-Path $PSScriptRoot '..\DataVolumes.ps1')
. (Join-Path $PSScriptRoot '..\DeployImages.ps1')
Set-Location -LiteralPath $env:TEMP
$work = Join-Path ([IO.Path]::GetTempPath()) ("mm-disk-space-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function New-Copy([string]$Ext, [string]$Kind, [string]$Name, [switch]$Unverified) {
    $dir = Join-Path $Ext "PC1-$Kind-$Name"; New-Item -ItemType Directory -Force -Path $dir | Out-Null
    if (-not $Unverified) { Set-Content -LiteralPath (Join-Path $dir 'COPIED_FROM') -Value 'D:\x' }
}
try {
    $days = @('2026-11-12', '2026-11-13', '2026-11-14', '2026-11-16')
    # 1. no drive folder at all: the newest 2 stay and nothing goes
    $p = Get-MmBackupKeepPlan -Names $days -External (Join-Path $work 'none') -Kind volume-backup -KeepCopied 1 -KeepNotCopied 2 -Computer PC1
    Check ($p.Keep -eq 2 -and $p.Remove.Count -eq 0 -and -not $p.NewestCopied) 'no external copy: keep 2, nothing removed'
    Check (($p.KeptNoCopy -join ',') -eq '2026-11-12,2026-11-13,2026-11-14') 'no external copy: the days beyond 1 are named as kept for want of a copy'
    # 2. the newest has its verified copy: only it stays, every older one goes (covered by that newer copy)
    $ext = Join-Path $work 'ext-a'; New-Copy $ext 'volume-backup' '2026-11-16'
    $p = Get-MmBackupKeepPlan -Names $days -External $ext -Kind volume-backup -KeepCopied 1 -KeepNotCopied 2 -Computer PC1
    Check ($p.Keep -eq 1 -and $p.NewestCopied -and ($p.Remove -join ',') -eq '2026-11-12,2026-11-13,2026-11-14') 'newest copied: keep 1, the older 3 go'
    # 3. the newest not copied, an older day copied: newest 2 stay, the ones up to the copied day go
    $ext = Join-Path $work 'ext-b'; New-Copy $ext 'volume-backup' '2026-11-13'; New-Copy $ext 'volume-backup' '2026-11-16' -Unverified
    $p = Get-MmBackupKeepPlan -Names $days -External $ext -Kind volume-backup -KeepCopied 1 -KeepNotCopied 2 -Computer PC1
    Check ($p.Keep -eq 2 -and ($p.Remove -join ',') -eq '2026-11-12,2026-11-13') 'newest not copied: keep 2, only days at or before the newest verified copy go (a .partial copy does not count)'
    Check (($p.KeptNoCopy -join ',') -eq '2026-11-14') 'the kept-for-want-of-a-copy list names the uncovered older day'
    # 4. another PC's copy does not count; snapshots by their stamp
    $ext = Join-Path $work 'ext-c'; New-Item -ItemType Directory -Force -Path (Join-Path $ext 'PC2-snapshot-20261116-043000') | Out-Null
    Set-Content -LiteralPath (Join-Path $ext 'PC2-snapshot-20261116-043000\COPIED_FROM') -Value 'x'
    New-Copy $ext 'snapshot' '20261115-043000'
    $p = Get-MmBackupKeepPlan -Names @('20261114-043000', '20261115-043000', '20261116-043000') -External $ext -Kind snapshot -KeepCopied 1 -KeepNotCopied 2 -Computer PC1
    Check (-not $p.NewestCopied -and $p.Keep -eq 2 -and ($p.Remove -join ',') -eq '20261114-043000') 'snapshots: another PC''s copy does not count; the older one goes behind this PC''s newer copy'

    # stale .partial folders: an earlier day's goes once it is MaxDays old; today's, a finished day and other names stay
    $root = Join-Path $work 'volume-backup'
    foreach ($n in @('2026-11-11.partial', '2026-11-15.partial', '2026-11-16.partial', '2026-11-14', '2026-11-10.replaced', 'notes.partial')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $root $n) | Out-Null
    }
    $gone = @(Remove-MmStalePartials -Root $root -Today '2026-11-16' -MaxDays 1)
    Check ((($gone | Sort-Object) -join ',') -eq'2026-11-11.partial,2026-11-15.partial') "partials 1+ day old are removed ($($gone -join ','))"
    Check ((Test-Path (Join-Path $root '2026-11-16.partial')) -and (Test-Path (Join-Path $root '2026-11-14')) -and (Test-Path (Join-Path $root '2026-11-10.replaced')) -and (Test-Path (Join-Path $root 'notes.partial'))) 'today''s partial, a finished day, a .replaced and other names stay'
    $ext = Join-Path $work 'ext-d'
    foreach ($n in @('PC1-snapshot-20261110-043000.partial', 'PC1-volume-backup-2026-11-10.partial', 'PC2-snapshot-20261110-043000.partial')) { New-Item -ItemType Directory -Force -Path (Join-Path $ext $n) | Out-Null }
    $gone = @(Remove-MmStalePartials -Root $ext -Today '2026-11-16' -MaxDays 1 -Prefix 'PC1-snapshot-')
    Check (($gone -join ',') -eq 'PC1-snapshot-20261110-043000.partial') 'on the drive only this PC''s partials of that kind go'

    # deploy\ops.conf numbers (one place) and Get-MmOpsNumber's fallback
    $conf = Join-Path $PSScriptRoot '..\..\ops.conf'
    Check ((Get-MmOpsNumber -Key 'BUILD_CACHE_KEEP_GB' -Default 99 -Path $conf) -eq 4) 'ops.conf BUILD_CACHE_KEEP_GB is 4 (was 10)'
    Check ((Get-MmOpsNumber -Key 'BACKUP_KEEP_NO_EXTERNAL' -Default 99 -Path $conf) -eq 2) 'ops.conf BACKUP_KEEP_NO_EXTERNAL is 2'
    Check ((Get-MmOpsNumber -Key 'BACKUP_PARTIAL_MAX_DAYS' -Default 99 -Path $conf) -eq 1) 'ops.conf BACKUP_PARTIAL_MAX_DAYS is 1'
    Check ((Get-MmOpsNumber -Key 'DISK_FREE_FLOOR_GB' -Default 99 -Path $conf) -eq 60) 'ops.conf DISK_FREE_FLOOR_GB is 60'
    Check ((Get-MmOpsNumber -Key 'NO_SUCH_KEY' -Default 7 -Path $conf) -eq 7) 'a missing key gives the default'
    $bc = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\BuildCache.ps1') -Raw
    Check ($bc -match '\[int\]\$KeepGB = 4\b') 'the build cache trim defaults to 4 GB'
    $dc = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Daily-Cleanup.ps1') -Raw
    Check ($dc -match "Get-MmOpsNumber -Key 'BUILD_CACHE_KEEP_GB'") 'the daily cleanup reads its cache cap from ops.conf'
    $mm = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\..\..\scripts\mm.ps1') -Raw
    Check ($mm -match 'Daily-Cleanup\.ps1[^\r\n]*-OlderThanLastGood') 'the post-deploy cleanup removes unused images older than the last good deploy'

    # an unused image built before the last good deploy goes; after it, unknown times or no good deploy: it stays
    $smoke = Join-Path $work 'smoke'; New-Item -ItemType Directory -Force -Path $smoke | Out-Null
    Set-Content -LiteralPath (Join-Path $smoke 'last-good.txt') -Value 'abc12345'
    (Get-Item -LiteralPath (Join-Path $smoke 'last-good.txt')).LastWriteTime = [DateTime]'2026-11-16T10:00:00'
    Check (Test-MmImageOlderThanLastGood -Created ([DateTime]'2026-11-15T10:00:00') -SmokeDir $smoke) 'an image built before the last good deploy is older'
    Check (-not (Test-MmImageOlderThanLastGood -Created ([DateTime]'2026-11-16T11:00:00') -SmokeDir $smoke)) 'an image built after it is not'
    Check (-not (Test-MmImageOlderThanLastGood -Created $null -SmokeDir $smoke)) 'an unknown build time is never older'
    Check (-not (Test-MmImageOlderThanLastGood -Created ([DateTime]'2026-11-15T10:00:00') -SmokeDir (Join-Path $work 'nosmoke'))) 'no good deploy yet: nothing is older'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 }
Write-Host 'Disk space: all checks passed'
exit 0
