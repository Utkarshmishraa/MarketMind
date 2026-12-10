<#
Owner 24 Oct 2026 ("everything old should be removed"; one backup copy): copy the NEWEST VERIFIED backup the machine
already made to another drive (an external disk), check every file's SHA-256 there against its manifest, and keep the
newest -Keep copies of that kind this script wrote on that drive (T-3028: per kind; a compressed entry is checked under
its stored name <path>.gz). Replaces scripts\Backup-MarketMindData.ps1, which copied the
local-data bind folders with the stack stopped and missed the Docker named volumes (T-946).

Sources (only finished, verified ones; nothing is stopped, nothing on D: is changed):
  local-data\snapshots\<stamp>\         the 04:30 nightly snapshot: COMPLETE + DRILL_OK (the restore drill passed)
  local-data\volume-backup\<date>\      the 16:10 after-close copy: COMPLETE (written after every volume verified)
The newer of the two (by its COMPLETE marker) is copied; -Kind snapshot | volume-backup picks one kind.

    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Target E:\MarketMind-Backups
    powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\Copy-BackupToDrive.ps1 -Verify E:\MarketMind-Backups\<folder>

On the target: <PC>-<kind>-<name>\ (built as .partial, renamed only after every file verified) and copy_status.json.
A missing drive changes nothing (exit 2). Secrets are not in either source (the snapshot tool leaves them out).
Exit 0 = copied and verified (or already there), 1 = no verified source / copy or checksum failed, 2 = target missing.
#>
[CmdletBinding(DefaultParameterSetName = 'Copy')]
param(
    [Parameter(ParameterSetName = 'Copy')][string]$Target = 'E:\MarketMind-Backups',
    [Parameter(ParameterSetName = 'Copy')][ValidateSet('newest', 'snapshot', 'volume-backup')][string]$Kind = 'newest',
    [Parameter(ParameterSetName = 'Copy')][ValidateRange(1, 30)][int]$Keep = 2,
    [Parameter(ParameterSetName = 'Copy')][string]$LocalData = '',
    # tests or a second internal disk; a copy on the source drive does not survive that drive failing
    [Parameter(ParameterSetName = 'Copy')][switch]$AllowSameDrive,
    # T-3084: one copy to the external drive at a time (RunDockerLock.ps1 Enter-MmExternalCopyLock). Volume-Copy.ps1 holds
    # that lock itself, across this copy and its prune, and says so; -LockName / -LockWaitMinutes are for tests
    [Parameter(ParameterSetName = 'Copy')][switch]$LockHeldByCaller,
    [Parameter(ParameterSetName = 'Copy')][string]$LockName = 'Global\MarketMind-ExternalCopy',
    [Parameter(ParameterSetName = 'Copy')][double]$LockWaitMinutes = 20,
    [Parameter(ParameterSetName = 'Verify', Mandatory = $true)][string]$Verify
)
$ErrorActionPreference = 'Stop'

# every manifest.json under the folder (one for a snapshot, one per volume for an after-close copy); each lists
# {path, sha256} of the files below its own data\ folder
function Test-Copy([string]$dir) {
    # only <dir>\manifest.json and <dir>\<volume>\manifest.json: files of that name inside a data\ folder are data
    $found = @(Get-Item -LiteralPath (Join-Path $dir 'manifest.json') -ErrorAction SilentlyContinue) +
             @(Get-ChildItem -LiteralPath $dir -Directory | ForEach-Object { Get-Item -LiteralPath (Join-Path $_.FullName 'manifest.json') -ErrorAction SilentlyContinue })
    $manifests = @($found | Where-Object { $_ -and (Test-Path -LiteralPath (Join-Path $_.DirectoryName 'COMPLETE')) })
    if (-not $manifests.Count) { return @("no finished manifest.json under $dir") }
    $problems = @(); $checked = 0
    foreach ($m in $manifests) {
        $body = Get-Content -LiteralPath $m.FullName -Raw | ConvertFrom-Json
        foreach ($e in @($body.files)) {
            # T-3028: a compressed entry is stored as <path>.gz (its "stored" name); sha256 is the stored file's
            $rel = if ($e.stored) { $e.stored } else { $e.path }
            $file = Join-Path (Join-Path $m.DirectoryName 'data') ($rel -replace '/', '\')
            if (-not (Test-Path -LiteralPath $file)) { $problems += "missing: $($e.path)"; continue }
            if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower() -ne "$($e.sha256)".ToLower()) { $problems += "changed: $($e.path)" }
            $checked++
        }
    }
    if (-not $problems.Count -and -not $checked) { $problems += "the manifests under $dir list no files" }
    return $problems
}

function Get-ManifestPrints([string]$dir) {
    # relative path of each finished manifest.json -> its SHA-256: two copies of one backup have the same set
    $prints = @{}
    foreach ($m in @(@(Get-Item -LiteralPath (Join-Path $dir 'manifest.json') -ErrorAction SilentlyContinue) +
                     @(Get-ChildItem -LiteralPath $dir -Directory -ErrorAction SilentlyContinue | ForEach-Object { Get-Item -LiteralPath (Join-Path $_.FullName 'manifest.json') -ErrorAction SilentlyContinue }) | Where-Object { $_ })) {
        $prints[$m.FullName.Substring($dir.TrimEnd('\').Length)] = (Get-FileHash -LiteralPath $m.FullName -Algorithm SHA256).Hash
    }
    return $prints
}

function Test-SameVerifiedCopy([string]$Existing, [string]$Reference) {
    # 16 Nov 2026 (the after-close copy failed on "Rename-Item : Cannot create a file when that file already exists": a
    # hand copy of the day already had the final name): an existing folder is the same backup when it holds the same
    # manifests as the reference and every file of it matches them (Test-Copy). Returns '' when it is, else why not.
    $mine = Get-ManifestPrints $Existing; $want = Get-ManifestPrints $Reference
    if (-not $want.Count) { return "no manifest in $Reference" }
    if ($mine.Count -ne $want.Count -or @($want.Keys | Where-Object { $mine[$_] -ne $want[$_] }).Count) { return 'its manifests differ from the backup' }
    # review 17 Nov 2026 (D2): Test-Copy checks only manifests with COMPLETE beside them; every wanted one must be checked
    $finished = @($mine.Keys | Where-Object { Test-Path -LiteralPath (Join-Path (Split-Path -Parent ($Existing.TrimEnd('\') + $_)) 'COMPLETE') }).Count
    if ($finished -ne $want.Count) { return "only $finished of $($want.Count) manifests are finished (COMPLETE)" }
    $problems = @(Test-Copy $Existing)
    if ($problems.Count) { return "$($problems.Count) file problem(s), first: $($problems[0])" }
    return ''
}

function Complete-CopyName([string]$Partial, [string]$Final, [string]$Source) {
    # The final step of a copy: <name>.partial (verified) becomes <name>. A folder of that name already there (a hand
    # copy) is accepted when it is the same verified backup: the duplicate .partial goes and COPIED_FROM is written; a
    # different or damaged one is moved aside as <name>.replaced-<time> (never deleted) and the new copy takes the name.
    # A finished, verified copy never fails on a name clash. Returns what happened, in words.
    $name = Split-Path -Leaf $Final
    if (-not (Test-Path -LiteralPath $Final)) { Rename-Item -LiteralPath $Partial -NewName $name; return 'copied and verified' }
    $why = Test-SameVerifiedCopy -Existing $Final -Reference $Partial
    if (-not $why) {
        if (-not (Test-Path -LiteralPath (Join-Path $Final 'COPIED_FROM'))) { Set-Content -LiteralPath (Join-Path $Final 'COPIED_FROM') -Value $Source -Encoding utf8 }
        Remove-Item -LiteralPath $Partial -Recurse -Force   # the duplicate of a verified copy, on the external drive only
        return "the folder of that name already held this backup, verified file by file: kept it"
    }
    $aside = "$name.replaced-$((Get-Date).ToString('yyyyMMdd-HHmmss'))"
    Rename-Item -LiteralPath $Final -NewName $aside
    Rename-Item -LiteralPath $Partial -NewName $name
    return "copied and verified; the earlier folder of that name ($why) was moved aside as $aside"
}

if ($PSCmdlet.ParameterSetName -eq 'Verify') {
    $problems = @(Test-Copy $Verify)
    if ($problems.Count) { $problems | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }; Write-Host "$($problems.Count) problem(s): this copy is not intact."; exit 1 }
    Write-Host "Every file of $Verify matches its manifest." -ForegroundColor Green
    exit 0
}

if (-not $LockHeldByCaller) {
    . (Join-Path $PSScriptRoot 'RunDockerLock.ps1')
    try { $externalLock = Enter-MmExternalCopyLock -Action 'copy to the external drive' -WaitMinutes $LockWaitMinutes -Name $LockName }   # released when this process exits
    catch { Write-Host $_.Exception.Message -ForegroundColor Red; exit 1 }
}
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $LocalData) { $LocalData = Join-Path $repoRoot 'local-data' }
$candidates = @()
if ($Kind -ne 'volume-backup') {
    $snapRoot = Join-Path $LocalData 'snapshots'
    if (Test-Path -LiteralPath $snapRoot) {
        $candidates += @(Get-ChildItem -LiteralPath $snapRoot -Directory | Where-Object {
            $_.Name -match '^\d{8}-\d{6}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'DRILL_OK'))
        } | ForEach-Object { [pscustomobject]@{ Kind = 'snapshot'; Dir = $_; At = (Get-Item -LiteralPath (Join-Path $_.FullName 'COMPLETE')).LastWriteTimeUtc } })
    }
}
if ($Kind -ne 'snapshot') {
    $volRoot = Join-Path $LocalData 'volume-backup'
    if (Test-Path -LiteralPath $volRoot) {
        $candidates += @(Get-ChildItem -LiteralPath $volRoot -Directory | Where-Object {
            $_.Name -match '^\d{4}-\d{2}-\d{2}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE'))
        } | ForEach-Object { [pscustomobject]@{ Kind = 'volume-backup'; Dir = $_; At = (Get-Item -LiteralPath (Join-Path $_.FullName 'COMPLETE')).LastWriteTimeUtc } })
    }
}
if (-not $candidates.Count) { Write-Host "No verified backup under $LocalData (snapshots with DRILL_OK, or volume-backup with COMPLETE)." -ForegroundColor Red; exit 1 }
$pick = $candidates | Sort-Object At | Select-Object -Last 1
$source = $pick.Dir.FullName

$drive = Split-Path -Qualifier $Target
if (-not (Test-Path -LiteralPath "$drive\")) { Write-Host "Target drive $drive is not connected: nothing copied (newest backup: $source)." -ForegroundColor Yellow; exit 2 }
if (-not $AllowSameDrive -and [IO.Path]::GetPathRoot($Target) -eq [IO.Path]::GetPathRoot($source)) {
    Write-Host "The target is on the same drive as the backup ($([IO.Path]::GetPathRoot($source))). Choose the external disk." -ForegroundColor Red; exit 1
}
New-Item -ItemType Directory -Force -Path $Target | Out-Null
$name = "$env:COMPUTERNAME-$($pick.Kind)-$($pick.Dir.Name)"
$dest = Join-Path $Target $name
$statusPath = Join-Path $Target 'copy_status.json'
. (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # Get-MmOpsNumber
# T-3788 (b) (review 17 Nov 2026: the <name>.replaced-<time> folders a name clash moves aside were never shown or
# pruned): this PC's folders of this kind moved aside are removed once their stamp is BACKUP_REPLACED_MAX_DAYS old
# (deploy\ops.conf; 0 = keep every one) and the rest are named in the status and in the result line (the System row).
# Only this script's own .replaced-yyyyMMdd-HHmmss names; never a link, never anything else on the drive.
function Update-MmReplacedCopies([string]$Root, [string]$Prefix, [int]$MaxDays, [datetime]$Today) {
    $out = @{ removed = @(); kept = @() }
    $shape = '^' + [regex]::Escape($Prefix) + '.+\.replaced-(\d{8})-\d{6}$'
    foreach ($dir in @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object { $_.Name -match $shape } | Sort-Object Name)) {
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $null = $dir.Name -match $shape
        $at = [DateTime]::MinValue
        $parsed = [DateTime]::TryParseExact($Matches[1], 'yyyyMMdd', [Globalization.CultureInfo]::InvariantCulture, [Globalization.DateTimeStyles]::None, [ref]$at)
        if ($MaxDays -gt 0 -and $parsed -and ($Today.Date - $at).TotalDays -ge $MaxDays) {
            Remove-Item -LiteralPath $dir.FullName -Recurse -Force
            $out.removed += $dir.Name
        } else { $out.kept += $dir.Name }
    }
    return $out
}
$replacedMaxDays = [int](Get-MmOpsNumber -Key 'BACKUP_REPLACED_MAX_DAYS' -Default 0)
$replaced = Update-MmReplacedCopies -Root $Target -Prefix "$env:COMPUTERNAME-$($pick.Kind)-" -MaxDays $replacedMaxDays -Today (Get-Date)
$replacedNote = ''
if ($replaced.kept.Count) {
    $replacedNote = "; $($replaced.kept.Count) earlier folder(s) moved aside on the drive: $($replaced.kept -join ', ')" +
        $(if ($replacedMaxDays -gt 0) { " (removed $replacedMaxDays days after)" } else { ' (kept until removed by hand: BACKUP_REPLACED_MAX_DAYS=0)' })
}
if ($replaced.removed.Count) { $replacedNote += "; removed moved-aside folder(s) older than $replacedMaxDays days: $($replaced.removed -join ', ')" }
function Write-Status($state, $note) {
    @{ state = $state; at = (Get-Date).ToString('o'); source = $source; copy = $dest; note = "$note$replacedNote"
       replaced = @($replaced.kept); replaced_removed = @($replaced.removed) } | ConvertTo-Json |
        Set-Content -LiteralPath $statusPath -Encoding utf8
}
if (Test-Path -LiteralPath (Join-Path $dest 'COPIED_FROM')) {
    Write-Status 'OK' 'already copied'
    Write-Host "Already on the drive: $dest$replacedNote" -ForegroundColor Green
    exit 0
}
# 16 Nov 2026: a folder of the final name without COPIED_FROM (a copy made by hand) that holds this very backup, verified
# file by file, is accepted as it is: no second copy of hours to the drive
if ((Test-Path -LiteralPath $dest) -and -not (Test-SameVerifiedCopy -Existing $dest -Reference $source)) {
    Set-Content -LiteralPath (Join-Path $dest 'COPIED_FROM') -Value $source -Encoding utf8
    Write-Status 'OK' 'the folder was already on the drive (copied by hand); every file verified against the backup'
    Write-Host "Already on the drive and verified: $dest$replacedNote" -ForegroundColor Green
    exit 0
}
$partial = "$dest.partial"
if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Recurse -Force }   # an earlier failed run's own copy
$sourceBytes = (Get-ChildItem -LiteralPath $source -Recurse -File | Measure-Object Length -Sum).Sum
$free = (Get-PSDrive ($drive.TrimEnd(':'))).Free
if ($free -lt [long]($sourceBytes * 1.1)) {
    Write-Status 'NO_SPACE' ("{0:N1} GB free, {1:N1} GB needed" -f ($free / 1GB), ($sourceBytes * 1.1 / 1GB))
    Write-Host "Not enough space on ${drive}: $([math]::Round($free / 1GB, 1)) GB free." -ForegroundColor Red; exit 1
}
# T-4341 (the 1 Dec external copy stopped mid-transfer, yet robocopy had already copied the source's root COMPLETE and
# report.json, so a human saw a finished-looking folder): the unfinished copy says so in its own root and in the status
# until every file is verified; NOT_FINISHED is removed only just before the rename to the final name.
New-Item -ItemType Directory -Force -Path $partial | Out-Null
Set-Content -LiteralPath (Join-Path $partial 'NOT_FINISHED') -Value 'copy in progress or interrupted: not restorable until renamed without .partial' -Encoding utf8
Write-Status 'COPYING' "started; an interrupted copy stays at $partial marked NOT_FINISHED"
& robocopy $source $partial /E /COPY:DAT /DCOPY:DAT /R:2 /W:5 /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { Write-Status 'COPY_FAILED' "robocopy exit $LASTEXITCODE; unfinished copy kept at $partial"; Write-Host "Copy failed (robocopy $LASTEXITCODE)." -ForegroundColor Red; exit 1 }
$problems = @(Test-Copy $partial)
if ($problems.Count) {
    Set-Content -LiteralPath (Join-Path $partial 'FAILED') -Value ($problems -join "`r`n") -Encoding utf8
    Write-Status 'VERIFY_FAILED' "$($problems.Count) problem(s); kept at $partial"
    $problems | Select-Object -First 20 | ForEach-Object { Write-Host "  $_" -ForegroundColor Red }
    exit 1
}
Remove-Item -LiteralPath (Join-Path $partial 'NOT_FINISHED') -Force
Set-Content -LiteralPath (Join-Path $partial 'COPIED_FROM') -Value $source -Encoding utf8
$named = Complete-CopyName -Partial $partial -Final $dest -Source $source
if ($named -match 'moved aside as (\S+)$') {   # this run's own moved-aside folder is shown too (never removed the same day)
    $replaced.kept += $Matches[1]
    $replacedNote = "; $($replaced.kept.Count) earlier folder(s) moved aside on the drive: $($replaced.kept -join ', ')" +
        $(if ($replacedMaxDays -gt 0) { " (removed $replacedMaxDays days after)" } else { ' (kept until removed by hand: BACKUP_REPLACED_MAX_DAYS=0)' }) +
        $(if ($replaced.removed.Count) { "; removed moved-aside folder(s) older than $replacedMaxDays days: $($replaced.removed -join ', ')" } else { '' })
}
# retention: only this script's verified copies (COPIED_FROM) of this PC; anything else on the drive is never touched.
# T-3028: -Keep counts per kind (the nightly snapshot is now copied every night too): the D: retentions delete a day or a
# snapshot only behind its own external copy (Test-ExternalCopy), so one kind's copies never push out the other's.
$mine = @(Get-ChildItem -LiteralPath $Target -Directory | Where-Object {
    $_.Name -like "$env:COMPUTERNAME-$($pick.Kind)-*" -and $_.Name -notlike '*.partial' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COPIED_FROM'))
} | Sort-Object { (Get-Item -LiteralPath (Join-Path $_.FullName 'COPIED_FROM')).LastWriteTimeUtc })
$removed = @()
if ($mine.Count -gt $Keep) { foreach ($d in $mine[0..($mine.Count - $Keep - 1)]) { Remove-Item -LiteralPath $d.FullName -Recurse -Force; $removed += $d.Name } }
# owner 16 Nov 2026: this PC's unfinished copies of that kind from failed runs (<name>.partial; one copy runs at a time,
# so none is in progress) go once their day is BACKUP_PARTIAL_MAX_DAYS old (deploy\ops.conf); they were never cleaned
. (Join-Path $PSScriptRoot 'DataVolumes.ps1')       # Remove-MmStalePartials
$removed += @(Remove-MmStalePartials -Root $Target -Today (Get-Date).ToString('yyyy-MM-dd') -Prefix "$env:COMPUTERNAME-$($pick.Kind)-" `
    -MaxDays ([int](Get-MmOpsNumber -Key 'BACKUP_PARTIAL_MAX_DAYS' -Default 1)))
Write-Status 'OK' ("$named; removed: " +($(if ($removed.Count) { $removed -join ', ' } else { 'none' })))
Write-Host "Copied and verified $source -> $dest (keeping the newest $Keep copies; removed $($removed.Count))$replacedNote." -ForegroundColor Green
exit 0
