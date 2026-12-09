#Requires -Version 5.1
<#
.SYNOPSIS
  T-946 (owner 22 Oct 2026): the Docker named volumes that hold MarketMind's live data, for every host script that needs
  them (Run-Docker.ps1, Migrate-ToVolumes.ps1, Volume-Copy.ps1). The one list is deploy/docker/data-volumes.json.
  Dot-source this file; nothing runs on load.

  Get-MmDataVolumes          -> the list (key, host_dir, owner, exclude, copy, volume name for a prefix)
  Get-MmVolumeState          -> per volume: exists, entries at its root, owner uid (one throwaway container, no network)
  Initialize-MmDataVolumes   -> before 'up': create each missing volume with the compose labels, give its root the
                                service owner, and REFUSE (throw) when a volume is empty while its D: folder still holds
                                data: the migration has not run, and starting would give the services empty databases.
  Get-MmVolumeTool           -> the committed copy of deploy/docker/volume_copy.py for a commit (git show), so the
                                throwaway containers run reviewed code, never the working tree.
#>

function Get-MmDataVolumes {
    param([Parameter(Mandatory)] [string]$Prefix, [string]$ListFile = (Join-Path $PSScriptRoot 'data-volumes.json'))
    $spec = Get-Content -LiteralPath $ListFile -Raw | ConvertFrom-Json
    foreach ($v in $spec.volumes) {
        $copy = $true
        if ($null -ne $v.PSObject.Properties['copy']) { $copy = [bool]$v.copy }
        [pscustomobject]@{
            Key = [string]$v.key; HostDir = [string]$v.host_dir; Owner = [string]$v.owner
            Exclude = @($v.exclude | Where-Object { $_ }); Copy = $copy; Name = "$Prefix-$($v.key)"
        }
    }
}

function Get-MmVolumeSettings {
    param([string]$ListFile = (Join-Path $PSScriptRoot 'data-volumes.json'))
    $spec = Get-Content -LiteralPath $ListFile -Raw | ConvertFrom-Json
    [pscustomobject]@{ Safety = $spec.safety; AfterClose = $spec.after_close }
}

function Test-ExternalCopy {
    # Owner 6 Nov 2026: a backup day on D: may be deleted only once its copy is done on the external drive. True only
    # when <External>\<Computer>-volume-backup-<Day> exists: Copy-BackupToDrive.ps1 builds it as .partial and renames it
    # only after every file's SHA-256 matched. No drive, no folder or an empty setting = false (the day stays on D:).
    # T-3028: -Kind snapshot answers the same for a nightly snapshot (<Computer>-snapshot-<stamp>, -Day = the stamp).
    param([string]$External, [Parameter(Mandatory)][string]$Day, [string]$Computer = $env:COMPUTERNAME,
          [ValidateSet('volume-backup', 'snapshot')][string]$Kind = 'volume-backup')
    if (-not $External) { return $false }
    $drive = Split-Path -Qualifier $External
    if (-not (Test-Path -LiteralPath "$drive\")) { return $false }
    return [bool](Test-Path -LiteralPath (Join-Path (Join-Path $External "$Computer-$Kind-$Day") 'COPIED_FROM'))
}

function Get-MmNewestExternalCopy {
    # The newest day (or snapshot stamp) of this PC's VERIFIED copies of one kind on the external drive (COPIED_FROM,
    # never a .partial); '' when there is none, the drive is not attached or no folder is set.
    param([string]$External, [ValidateSet('volume-backup', 'snapshot')][string]$Kind = 'volume-backup', [string]$Computer = $env:COMPUTERNAME)
    if (-not $External) { return '' }
    $drive = Split-Path -Qualifier $External
    if (-not (Test-Path -LiteralPath "$drive\") -or -not (Test-Path -LiteralPath $External)) { return '' }
    $prefix = "$Computer-$Kind-"
    $shape = if ($Kind -eq 'snapshot') { '^\d{8}-\d{6}$' } else { '^\d{4}-\d{2}-\d{2}$' }
    $names = @(Get-ChildItem -LiteralPath $External -Directory |
        Where-Object { $_.Name.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COPIED_FROM')) } |
        ForEach-Object { $_.Name.Substring($prefix.Length) } | Where-Object { $_ -match $shape } | Sort-Object)
    if ($names.Count) { return [string]$names[-1] }
    return ''
}

function Get-MmExternalKeptSnapshots {
    # 16 Nov 2026 (the snapshots of 11-16 Nov were moved from D: to the external drive by hand, robocopy /MOVE): the
    # nightly snapshots of this PC that are KEPT on the external drive: <External>\<PC>-snapshot-<stamp>, finished
    # (COMPLETE) with a receipt (COPIED_FROM: Copy-BackupToDrive verified every file; or DRILL_OK: its restore drill
    # passed). Stamps, oldest first; none when the drive is not attached. A status answer only: retention on D: still
    # deletes only behind COPIED_FROM (Get-MmBackupKeepPlan).
    param([string]$External, [string]$Computer = $env:COMPUTERNAME)
    if ($External -notmatch '^[A-Za-z]:') { return @() }
    if (-not (Test-Path -LiteralPath "$($External.Substring(0, 2))\") -or -not (Test-Path -LiteralPath $External)) { return @() }
    $prefix = "$Computer-snapshot-"
    return @(Get-ChildItem -LiteralPath $External -Directory | Where-Object {
        $_.Name.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and $_.Name.Substring($prefix.Length) -match '^\d{8}-\d{6}$' -and
        (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) -and
        ((Test-Path -LiteralPath (Join-Path $_.FullName 'COPIED_FROM')) -or (Test-Path -LiteralPath (Join-Path $_.FullName 'DRILL_OK')))
    } | ForEach-Object { $_.Name.Substring($prefix.Length) } | Sort-Object)
}

function Get-MmBackupKeepPlan {
    # Owner 16 Nov 2026 (D: must keep 150 GB free), over the owner's rule of 6 Nov ("data on D drive only to be deleted
    # once a copy is done on external drive"): which of the VERIFIED backups on D: (-Names: day folders or snapshot
    # stamps, any order) stay. The newest -KeepCopied stay once the newest one has its verified external copy; while it
    # has none, the newest -KeepNotCopied (deploy\ops.conf BACKUP_KEEP_NO_EXTERNAL). An older one goes (Remove) only when
    # a verified external copy of it or of a NEWER one exists (CoveredThrough): every backup is a full tree, so a newer
    # verified copy holds everything the older one held. No drive, no folder or no copy = nothing goes (KeptNoCopy:
    # every one beyond -KeepCopied that stays). Until 16 Nov a day was removed only behind its OWN copy, so a day made
    # while the drive was away stayed on D: for good, and a snapshot only when the newest one was copied.
    param([string[]]$Names = @(), [string]$External, [ValidateSet('volume-backup', 'snapshot')][string]$Kind = 'volume-backup',
          [int]$KeepCopied = 1, [int]$KeepNotCopied = 2, [string]$Computer = $env:COMPUTERNAME)
    $sorted = @($Names | Where-Object { $_ } | Sort-Object)
    $covered = Get-MmNewestExternalCopy -External $External -Kind $Kind -Computer $Computer
    $plan = [pscustomobject]@{ Keep = 0; NewestCopied = $false; CoveredThrough = $covered; Remove = @(); KeptNoCopy = @() }
    if (-not $sorted.Count) { return $plan }
    $plan.NewestCopied = [bool](Test-ExternalCopy -External $External -Day $sorted[-1] -Computer $Computer -Kind $Kind)
    $KeepCopied = [math]::Max(1, $KeepCopied)
    $plan.Keep = if ($plan.NewestCopied) { $KeepCopied } else { [math]::Max($KeepCopied, $KeepNotCopied) }
    $older = if ($sorted.Count -gt $plan.Keep) { @($sorted[0..($sorted.Count - $plan.Keep - 1)]) } else { @() }
    $plan.Remove = @($older | Where-Object { Test-MmCoveredByExternal -Name $_ -CoveredThrough $covered })
    $beyond = if ($sorted.Count -gt $KeepCopied) { @($sorted[0..($sorted.Count - $KeepCopied - 1)]) } else { @() }
    $plan.KeptNoCopy = @($beyond | Where-Object { $plan.Remove -notcontains $_ })
    return $plan
}

function Test-MmCoveredByExternal {
    # true when the external drive holds a verified copy of this backup or of a newer one (names sort by time)
    param([Parameter(Mandatory)][string]$Name, [string]$CoveredThrough)
    return [bool]($CoveredThrough -and [string]::CompareOrdinal($Name, $CoveredThrough) -le 0)
}

function Remove-MmStalePartials {
    # Unfinished copies of failed runs (<prefix><name>.partial, the name starting with its day as yyyy-MM-dd or
    # yyyyMMdd): removed once that day is -MaxDays or more before -Today (yyyy-MM-dd). They were never cleaned (16 Nov
    # 2026: 2026-11-11.partial still on D:; the same day's next run only removes its own). A finished folder, a
    # .replaced one, a link and anything not named like this are never touched. Returns the removed names.
    param([Parameter(Mandatory)][string]$Root, [Parameter(Mandatory)][string]$Today, [int]$MaxDays = 1, [string]$Prefix = '')
    $removed = @()
    if (-not (Test-Path -LiteralPath $Root)) { return $removed }
    $culture = [Globalization.CultureInfo]::InvariantCulture
    $now = [DateTime]::ParseExact($Today, 'yyyy-MM-dd', $culture)
    $shape = '^' + [regex]::Escape($Prefix) + '(\d{4})-?(\d{2})-?(\d{2})(-\d{6})?\.partial$'
    foreach ($dir in @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object { $_.Name -match $shape })) {
        if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
        $null = $dir.Name -match $shape
        $at = [DateTime]::MinValue
        if (-not [DateTime]::TryParseExact("$($Matches[1])-$($Matches[2])-$($Matches[3])", 'yyyy-MM-dd', $culture, [Globalization.DateTimeStyles]::None, [ref]$at)) { continue }
        if (($now - $at).TotalDays -lt $MaxDays) { continue }
        Remove-Item -LiteralPath $dir.FullName -Recurse -Force
        $removed += $dir.Name
    }
    return $removed
}

function Get-MmNewestVerifiedSnapshot {
    # T-3028: the name of the newest nightly snapshot folder (yyyyMMdd-HHmmss) with COMPLETE and DRILL_OK (its restore
    # drill passed), the base of the next incremental snapshot; '' when there is none (the next one is a full copy).
    param([Parameter(Mandatory)][string]$Root)
    if (-not (Test-Path -LiteralPath $Root)) { return '' }
    $ok = @(Get-ChildItem -LiteralPath $Root -Directory | Where-Object {
        $_.Name -match '^\d{8}-\d{6}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'COMPLETE')) -and (Test-Path -LiteralPath (Join-Path $_.FullName 'DRILL_OK'))
    } | Sort-Object Name)
    if ($ok.Count) { return $ok[-1].Name }
    return ''
}

function Test-MmSnapshotHasBase {
    # T-3240: does the image's snapshot tool take --base (T-3028 incremental copies)? Asked with `snapshot --help` in a
    # throw-away container. docker compose writes warnings on stderr (8 Nov 2026: "volume ... already exists but was not
    # created by Docker Compose"); under the caller's ErrorActionPreference 'Stop' Windows PowerShell 5.1 turned that
    # redirected line into a terminating NativeCommandError and the nightly snapshot stopped before any copy (7 and 8 Nov).
    # So stderr is dropped with 'Continue' here and only stdout decides; an unreadable help means a full copy ($false).
    param([string[]]$DockerArgs = @(), [string]$Service = 'ideas')
    $eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
    try {
        $help = @(& docker @DockerArgs run --rm --no-deps $Service python -m data_backup.snapshot snapshot --help 2>$null)
        return [bool](($help -join ' ') -match '--base')
    } catch {
        return $false
    } finally { $ErrorActionPreference = $eap }
}

function Get-MmVolumeState {
    <# One container mounts every existing volume read-only and prints "<key> <entries> <uid>" per volume. #>
    param([Parameter(Mandatory)] $Volumes, [Parameter(Mandatory)] [string]$Image)
    $existing = @(& docker volume ls -q)
    $mounts = @(); $state = @{}
    foreach ($v in $Volumes) {
        $exists = $existing -contains $v.Name
        $state[$v.Key] = [pscustomobject]@{ Key = $v.Key; Name = $v.Name; Exists = $exists; Entries = 0; Uid = '' }
        if ($exists) { $mounts += @('-v', "$($v.Name):/v/$($v.Key):ro") }
    }
    if ($mounts.Count -gt 0) {
        # no double quotes inside the script: Windows PowerShell 5.1 strips them from a native command's arguments
        $out = & docker run --rm --network none --user 0 @mounts $Image sh -c 'for d in /v/*; do echo ${d#/v/} $(ls -A $d | wc -l) $(stat -c %u $d); done'
        if ($LASTEXITCODE -ne 0) { throw "T-946: could not read the data volumes with $Image" }
        foreach ($line in @($out)) {
            $parts = "$line".Trim() -split '\s+'
            if ($parts.Count -eq 3 -and $state.ContainsKey($parts[0])) { $state[$parts[0]].Entries = [int]$parts[1]; $state[$parts[0]].Uid = $parts[2] }
        }
    }
    return $state
}

function Test-MmHostFolderHasData {
    param([Parameter(Mandatory)] [string]$Folder, [string[]]$Exclude = @())
    if (-not (Test-Path -LiteralPath $Folder)) { return $false }
    foreach ($item in @(Get-ChildItem -LiteralPath $Folder -Force)) {
        $skip = $false
        foreach ($pattern in $Exclude) { if ($item.Name -like $pattern) { $skip = $true } }
        if (-not $skip) { return $true }
    }
    return $false
}

function Initialize-MmDataVolumes {
    param([Parameter(Mandatory)] [string]$Prefix, [Parameter(Mandatory)] [string]$Project, [Parameter(Mandatory)] [string]$Image,
          [Parameter(Mandatory)] [string]$DataRoot, [switch]$AllowEmpty)
    $volumes = @(Get-MmDataVolumes -Prefix $Prefix)
    $state = Get-MmVolumeState -Volumes $volumes -Image $Image
    $notMigrated = @(); $withData = @()
    foreach ($v in $volumes) {
        if (-not $v.Copy -or $AllowEmpty) { continue }
        if (Test-MmHostFolderHasData -Folder (Join-Path $DataRoot $v.HostDir) -Exclude $v.Exclude) {
            $withData += $v.HostDir
            if ($state[$v.Key].Entries -eq 0) { $notMigrated += "$($v.Name) (from $($v.HostDir))" }
        }
    }
    if ($notMigrated) {
        throw "T-946: these volumes are empty while their D: folders hold data: $($notMigrated -join '; '). Nothing was started. Run deploy\docker\Migrate-ToVolumes.ps1 (outside 08:15-15:45 IST) first; starting now would give the services empty databases."
    }
    # a failed or partial migration never says 'verified': never start on half-copied volumes
    $markerState = ''
    try { $markerState = [string](Get-Content -LiteralPath (Join-Path $DataRoot 'volumes-migrated.json') -Raw | ConvertFrom-Json).state } catch { $markerState = '' }
    if ($withData -and $markerState -ne 'verified') {
        throw "T-946: the D: folders $($withData -join ', ') hold data and no verified migration is recorded (local-data\docker\volumes-migrated.json state '$markerState'; Migrate-ToVolumes.ps1 marks it verified only when every volume verified). Nothing was started."
    }
    foreach ($v in $volumes) {
        if (-not $state[$v.Key].Exists) {
            & docker volume create --label "com.docker.compose.project=$Project" --label "com.docker.compose.volume=$($v.Key)" $v.Name | Out-Null
            if ($LASTEXITCODE -ne 0) { throw "T-946: docker volume create $($v.Name) failed" }
        }
    }
    $fix = @(); $mounts = @()
    foreach ($v in $volumes) {
        $uid = $v.Owner.Split(':')[0]
        if ("$($state[$v.Key].Uid)" -ne $uid) { $fix += "chown $($v.Owner) /v/$($v.Key)"; $mounts += @('-v', "$($v.Name):/v/$($v.Key)") }
    }
    if ($fix) {
        # only each volume's top folder: the services create their own files under it (migrated content is already owned)
        & docker run --rm --network none --user 0 @mounts $Image sh -c ($fix -join ' && ') | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'T-946: could not set the data volumes'' owners' }
    }
    # T-4337: after a WSL restart the D: bind folders the broker writes (the Kite env file, the market config) show root:root
    # 0775 to uid 10001 and the credential save fails. Hand the top folder to the broker uid again on every up, at the same
    # mode (never wider, never recursive: the secret files inside keep their own owner and mode).
    $binds = @('server-state', 'server-candles/config')
    $bindMounts = @(); $bindFix = @()
    foreach ($b in $binds) {
        $hostDir = Join-Path $DataRoot $b
        if (-not (Test-Path -LiteralPath $hostDir)) { continue }
        $bindMounts += @('-v', "$((Resolve-Path -LiteralPath $hostDir).Path.Replace('', '/')):/b/$($bindFix.Count)")
        $bindFix += "chown 10001:10001 /b/$($bindFix.Count) && chmod 775 /b/$($bindFix.Count)"
    }
    if ($bindFix) {
        & docker run --rm --network none --user 0 @bindMounts $Image sh -c ($bindFix -join ' && ') | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'T-4337: could not hand the Kite bind folders to the broker user' }
    }
}

function Get-MmVolumeTool {
    <# The committed volume_copy.py of $Ref, extracted with git archive into local-data\volume-tools\<sha>\ (never the
       working tree). Returns the folder to mount read-only at /tool. #>
    param([Parameter(Mandatory)] [string]$RepoRoot, [string]$Ref = 'HEAD')
    $sha = (& git -C $RepoRoot rev-parse --verify "$Ref^{commit}" 2>$null)
    if ($LASTEXITCODE -ne 0 -or "$sha" -notmatch '^[0-9a-f]{40}$') { throw "T-946: unknown commit $Ref" }
    $sha = "$sha".Trim()
    $dir = Join-Path $RepoRoot "local-data\volume-tools\$($sha.Substring(0, 12))"
    $file = Join-Path $dir 'volume_copy.py'
    if (-not (Test-Path -LiteralPath $file)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
        # git archive + tar write the committed bytes (a console pipe would re-encode them); the same pair Run-Docker uses
        $tar = Join-Path $dir 'tool.tar'
        & git -C $RepoRoot archive --format=tar "--output=$tar" $sha -- deploy/docker/volume_copy.py 2>$null
        $archived = $LASTEXITCODE -eq 0
        # T-1443: the Windows tar by full path; from Git Bash a bare tar.exe is GNU tar, which reads "D:" as a host
        if ($archived) { & (Join-Path $env:SystemRoot 'System32\tar.exe') -xf $tar -C $dir; $archived = $LASTEXITCODE -eq 0 }
        Remove-Item -LiteralPath $tar -ErrorAction SilentlyContinue   # only this function's own archive
        $extracted = Join-Path $dir 'deploy\docker\volume_copy.py'
        if (-not $archived -or -not (Test-Path -LiteralPath $extracted)) {
            throw "T-946: commit $($sha.Substring(0, 8)) has no deploy/docker/volume_copy.py"
        }
        Move-Item -LiteralPath $extracted -Destination $file
    }
    return $dir
}

function ConvertTo-MmDockerPath { param([Parameter(Mandatory)] [string]$Path) return (Resolve-Path -LiteralPath $Path).Path.Replace('\', '/') }
