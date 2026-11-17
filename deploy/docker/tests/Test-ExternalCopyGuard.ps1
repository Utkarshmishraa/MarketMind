# Owner 6 Nov 2026: "data on D drive only to be deleted once a copy is done on external drive". Test-ExternalCopy
# (deploy/docker/DataVolumes.ps1) is the one check Volume-Copy.ps1's after-close retention asks before it removes a day
# folder: true only when the verified external copy <External>\<PC>-volume-backup-<day> exists; an unfinished .partial
# copy, a missing folder, a missing drive or an empty setting keep the day on D:.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-ExternalCopyGuard.ps1
$env:MM_TEST_CLOCK = '1'   # T-3802 review S1: -Now (and --now) is a test clock, honoured only under MM_TEST_CLOCK=1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\DataVolumes.ps1')
. (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')
# the gate starts this from a WSL folder: cmd.exe prints a UNC-path warning on stderr for the stub docker.cmd, which PowerShell 5.1 turns into an error
Set-Location -LiteralPath $env:TEMP
$work = Join-Path ([IO.Path]::GetTempPath()) ("external-copy-guard-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
try {
    $ext = Join-Path $work 'MarketMind-Backups'
    foreach ($done in @('PC1-volume-backup-2026-11-04', 'PC1-volume-backup-2026-11-05.partial', 'PC1-snapshot-20261106-043003')) {
        New-Item -ItemType Directory -Force -Path (Join-Path $ext $done) | Out-Null
        Set-Content -LiteralPath (Join-Path (Join-Path $ext $done) 'COPIED_FROM') -Value 'D:\x'
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $ext 'PC1-volume-backup-2026-11-02') | Out-Null   # no COPIED_FROM
    Check (Test-ExternalCopy -External $ext -Day '2026-11-04' -Computer 'PC1') 'a verified external copy allows the delete'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-05' -Computer 'PC1')) 'an unfinished .partial copy keeps the day'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-03' -Computer 'PC1')) 'no copy keeps the day'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-04' -Computer 'PC2')) 'another PC''s copy does not count'
    Check (-not (Test-ExternalCopy -External '' -Day '2026-11-04' -Computer 'PC1')) 'no external setting keeps the day'
    Check (-not (Test-ExternalCopy -External 'Q:\MarketMind-Backups' -Day '2026-11-04' -Computer 'PC1')) 'a drive not attached keeps the day'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-02' -Computer 'PC1')) 'a folder without COPIED_FROM (not verified) keeps the day'
    # T-3028: the nightly snapshot kind
    Check (Test-ExternalCopy -External $ext -Day '20261106-043003' -Computer 'PC1' -Kind snapshot) 'a verified external snapshot copy allows the delete'
    Check (-not (Test-ExternalCopy -External $ext -Day '20261105-043003' -Computer 'PC1' -Kind snapshot)) 'no external snapshot copy keeps it'
    $sr = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Snapshot-Retention.ps1') -Raw
    # owner 16 Nov 2026: the keep plan (Get-MmBackupKeepPlan, tested below) decides; an older snapshot goes only behind a verified copy
    Check ($sr -match 'Get-MmBackupKeepPlan [^
]*-Kind snapshot' -and $sr -match 'Test-MmCoveredByExternal') 'snapshot retention removes an older snapshot only behind a verified external copy'
    # T-3028: the base of the next incremental nightly snapshot is the newest one whose restore drill passed
    $snaps = Join-Path $work 'snapshots'
    foreach ($s in @(@('20261104-043000', 2), @('20261105-043000', 2), @('20261106-043000', 1))) {
        $d = Join-Path $snaps $s[0]; New-Item -ItemType Directory -Force -Path $d | Out-Null
        Set-Content -LiteralPath (Join-Path $d 'COMPLETE') -Value 'x'
        if ($s[1] -eq 2) { Set-Content -LiteralPath (Join-Path $d 'DRILL_OK') -Value '{}' }
    }
    Check ((Get-MmNewestVerifiedSnapshot -Root $snaps) -eq '20261105-043000') 'the incremental base is the newest drilled snapshot'
    Check ((Get-MmNewestVerifiedSnapshot -Root (Join-Path $work 'none')) -eq '') 'no snapshot: no base (a full copy)'
    $rd = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Run-Docker.ps1') -Raw
    Check ($rd -match "Get-MmNewestVerifiedSnapshot -Root \`$snapRoot" -and $rd -match "'--base', `"/snapshots/\`$baseSnap`"") 'the nightly snapshot passes that base'
    $vc = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Volume-Copy.ps1') -Raw
    Check ($vc -match "Get-MmBackupKeepPlan [^
]*-Kind 'volume-backup'" -and $vc -match '\$plan\.Remove -contains \$_\.Name') 'the retention removes a day only behind the keep plan (a verified external copy)'
    $spec = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\data-volumes.json') -Raw | ConvertFrom-Json
    Check ([string]$spec.after_close.external_copy -ne '') 'data-volumes.json names the external copy folder'

    # ── T-3084 (6 Nov 2026: a deploy waited 30 min on the Run-Docker lock while the after-close copy wrote to E:, and gave
    # up): Volume-Copy.ps1 end to end with a stub docker, a stub copy script and test-only locks, fixed clock. ──
    $dockerLock = "Global\MarketMind-RunDocker-t3084-$PID"; $externalLock = "Global\MarketMind-ExternalCopy-t3084-$PID"
    $stubs = Join-Path $work 'stubs'; New-Item -ItemType Directory -Force -Path $stubs | Out-Null
    $prefix = 't3084'
    @(Get-MmDataVolumes -Prefix $prefix | ForEach-Object { $_.Name }) | Set-Content -LiteralPath (Join-Path $stubs 'volumes.txt') -Encoding ascii
    Set-Content -LiteralPath (Join-Path $stubs 'docker.cmd') -Encoding ascii -Value @(
        '@echo off'
        'if "%~1"=="volume" ( type "%~dp0volumes.txt" & exit /b 0 )'
        'if "%~1"=="inspect" ( echo MARKETMIND_BUILD_SHA=abc12345 & exit /b 0 )'
        'echo {"files":1,"written_bytes":1,"raw_bytes":1}'
        'exit /b 0')
    # the stub copy script runs in its own process, as the real one does: it records which lock is free at that moment and
    # writes the verified-copy marker for the days named in STUB_COPY_DAYS
    $probe = Join-Path $work 'probe.txt'
    $stubCopy = Join-Path $stubs 'copy.ps1'
    Set-Content -LiteralPath $stubCopy -Encoding utf8 -Value @'
param([string]$Target, [string]$Kind, [string]$LocalData, [switch]$LockHeldByCaller)
if ($env:STUB_COPY_FAIL) { [Console]::Error.WriteLine($env:STUB_COPY_FAIL); exit 1 }   # 16 Nov 2026: the rename error of that night
function Free([string]$name) { $m = New-Object System.Threading.Mutex($false, $name); try { $got = $m.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $got = $true }; if ($got) { $m.ReleaseMutex() }; $m.Dispose(); return $got }
$day = Get-ChildItem -LiteralPath (Join-Path $LocalData 'volume-backup') -Directory | Where-Object { $_.Name -match '^\d{4}-\d{2}-\d{2}$' } | Sort-Object Name | Select-Object -Last 1
"docker_free=$(Free $env:STUB_DOCKER_LOCK) external_free=$(Free $env:STUB_EXTERNAL_LOCK) held_by_caller=$LockHeldByCaller newest=$($day.Name)" | Set-Content -LiteralPath $env:STUB_PROBE
foreach ($d in ($env:STUB_COPY_DAYS -split ',' | Where-Object { $_ })) {
    $dir = Join-Path $Target "$env:COMPUTERNAME-volume-backup-$d"; New-Item -ItemType Directory -Force -Path $dir | Out-Null
    Set-Content -LiteralPath (Join-Path $dir 'COPIED_FROM') -Value 'stub'
}
'@
    function Run-VolumeCopy([string]$Root, [string]$Ext, [string]$CopyDays, [string]$Fail = '', [string[]]$More = @()) {
        $ErrorActionPreference = 'Continue'   # the exit code decides; PowerShell 5.1 would throw on a native stderr line
        $env:STUB_DOCKER_LOCK = $dockerLock; $env:STUB_EXTERNAL_LOCK = $externalLock; $env:STUB_PROBE = $probe; $env:STUB_COPY_DAYS = $CopyDays; $env:STUB_COPY_FAIL = $Fail
        $savedPath = $env:PATH; $env:PATH = "$stubs;$env:PATH"
        try {
            $null = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot '..\Volume-Copy.ps1') -Mode after-close -Force `
                -Now '2026-11-07T10:00:00+05:30' -Prefix $prefix -BackupRoot $Root -ExternalLockName $externalLock -External $Ext -CopyScript $stubCopy -IncidentFile (Join-Path $work 'incidents.jsonl') @More *>&1
            return $LASTEXITCODE
        } finally { $env:PATH = $savedPath }
    }
    function New-OldDay([string]$Root) {
        $old = Join-Path $Root '2026-11-06'; New-Item -ItemType Directory -Force -Path $old | Out-Null
        Set-Content -LiteralPath (Join-Path $old 'COMPLETE') -Value 'x'
        return $old
    }
    $root1 = Join-Path $work 'data1\volume-backup'; $old1 = New-OldDay $root1; $ext1 = Join-Path $work 'ext1'
    $code = Run-VolumeCopy $root1 $ext1 ''
    Check ($code -eq 0) "the after-close copy runs with the stubs (exit $code)"
    $seen = if (Test-Path -LiteralPath $probe) { Get-Content -LiteralPath $probe -Raw } else { '' }
    Check ($seen -match 'docker_free=True') "the Run-Docker lock is free during the external copy, so a deploy need not wait ($seen)"
    Check ($seen -match 'external_free=False') 'the external-copy lock is held during the external copy'
    Check ($seen -match 'held_by_caller=True') 'the copy is told its caller holds that lock (no wait on itself)'
    Check ($seen -match 'newest=2026-11-07') 'the external copy runs on the finished day folder (after the swap)'
    Check (Test-Path -LiteralPath (Join-Path $root1 '2026-11-07\COMPLETE')) 'the day folder is finished'
    Check (Test-Path -LiteralPath $old1) 'no verified copy on the external drive: the older day stays on D: (the prune is behind Test-ExternalCopy)'
    $logged = @(Get-Content -LiteralPath (Join-Path $root1 'copies.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })[-1]
    Check ($logged.kept_no_external_copy -contains '2026-11-06') 'the log names the day kept for want of an external copy'
    $root2 = Join-Path $work 'data2\volume-backup'; $old2 = New-OldDay $root2; $ext2 = Join-Path $work 'ext2'
    # owner 16 Nov 2026: once the NEWEST day has its verified copy only it stays; the older day goes (a newer copy holds all of it)
    Check ((Run-VolumeCopy $root2 $ext2 '2026-11-07') -eq 0 -and -not (Test-Path -LiteralPath $old2)) 'a verified copy of the newest day allows the older day''s removal, after the copy ran'
    # the newest day not copied: the newest 2 stay (BACKUP_KEEP_NO_EXTERNAL), an older day goes behind a copy of a newer one,
    # and an earlier failed run's .partial older than BACKUP_PARTIAL_MAX_DAYS goes too
    $root4 = Join-Path $work 'data4\volume-backup'; $old4 = New-OldDay $root4; $ext4 = Join-Path $work 'ext4'
    $older4 = Join-Path $root4 '2026-11-05'; New-Item -ItemType Directory -Force -Path $older4 | Out-Null; Set-Content -LiteralPath (Join-Path $older4 'COMPLETE') -Value 'x'
    $stale4 = Join-Path $root4 '2026-11-04.partial'; New-Item -ItemType Directory -Force -Path $stale4 | Out-Null
    Check ((Run-VolumeCopy $root4 $ext4 '2026-11-06') -eq 0) 'the after-close copy runs with only an older day copied'
    Check ((Test-Path -LiteralPath $old4) -and (Test-Path -LiteralPath (Join-Path $root4 '2026-11-07\COMPLETE'))) 'the newest day has no copy: the newest 2 days stay on D:'
    Check (-not (Test-Path -LiteralPath $older4)) 'a day older than the kept 2 goes behind the verified copy of a newer day'
    Check (-not (Test-Path -LiteralPath $stale4)) 'an earlier failed run''s .partial folder is removed'
    $root5 = Join-Path $work 'data5\volume-backup'; $old5 = New-OldDay $root5
    $older5 = Join-Path $root5 '2026-11-05'; New-Item -ItemType Directory -Force -Path $older5 | Out-Null; Set-Content -LiteralPath (Join-Path $older5 'COMPLETE') -Value 'x'
    Check ((Run-VolumeCopy $root5 (Join-Path $work 'ext5') '') -eq 0 -and (Test-Path -LiteralPath $older5) -and (Test-Path -LiteralPath $old5)) 'no copy on the external drive: nothing is deleted'

    # 16 Nov 2026 ("After-close copy: Failed" although the day was complete on D:): the external copy step failed with
    # "Rename-Item : Cannot create a file when that file already exists." on stderr; under 'Stop' that line failed the whole
    # after-close row. Now the D: backup's row is a success and the external step has its own failed row and an incident.
    $root6 = Join-Path $work 'data6\volume-backup'; $ext6 = Join-Path $work 'ext6'
    $code6 = Run-VolumeCopy $root6 $ext6 '' 'Rename-Item : Cannot create a file when that file already exists.'
    $rows6 = @(Get-Content -LiteralPath (Join-Path $root6 'copies.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })
    $after6 = @($rows6 | Where-Object { $_.mode -eq 'after-close' })[-1]; $ext6row = @($rows6 | Where-Object { $_.mode -eq 'external-copy' })[-1]
    Check ($code6 -eq 0 -and $after6.ok -eq $true -and $after6.day -eq '2026-11-07') "a failed external step does not fail the D: backup's row (exit $code6, ok $($after6.ok))"
    Check ($ext6row.state -eq 'failed' -and $ext6row.ok -eq $false -and $ext6row.detail -match 'Cannot create a file' -and $ext6row.rerun -match 'Copy-BackupToDrive') "the external step has its own failed row with the plain reason and the command ($($ext6row | ConvertTo-Json -Compress))"
    $inc6 = @(Get-Content -LiteralPath (Join-Path $work 'incidents.jsonl') -ErrorAction SilentlyContinue | ForEach-Object { $_ | ConvertFrom-Json })
    Check (@($inc6 | Where-Object { $_.detail -match 'External drive copy of 2026-11-07 failed' }).Count -eq 1) 'the failed external step raises one plain incident'
    # -Recheck after the repair by hand: new rows from the markers, history untouched
    $ext6dir = Join-Path $ext6 "$env:COMPUTERNAME-volume-backup-2026-11-07"; New-Item -ItemType Directory -Force -Path $ext6dir | Out-Null
    Set-Content -LiteralPath (Join-Path $ext6dir 'COPIED_FROM') -Value 'by hand'
    $before6 = Get-Content -LiteralPath (Join-Path $root6 'copies.jsonl')
    $codeR = Run-VolumeCopy $root6 $ext6 '' '' @('-Recheck', '-Day', '2026-11-07')
    $all6 = @(Get-Content -LiteralPath (Join-Path $root6 'copies.jsonl'))
    $new6 = @($all6 | Select-Object -Skip $before6.Count | ForEach-Object { $_ | ConvertFrom-Json })
    Check ($codeR -eq 0 -and (($all6 | Select-Object -First $before6.Count) -join "`n") -eq ($before6 -join "`n")) "the recheck never edits earlier rows (exit $codeR)"
    Check ($new6.Count -eq 2 -and @($new6 | Where-Object { $_.mode -eq 'external-copy' -and $_.state -eq 'ok' -and $_.recheck }).Count -eq 1 -and
           @($new6 | Where-Object { $_.mode -eq 'after-close' -and $_.ok -eq $true -and $_.recheck -and $_.day -eq '2026-11-07' }).Count -eq 1) "the recheck appends a true row for each part ($($new6 | ConvertTo-Json -Compress))"
    $codeM = Run-VolumeCopy $root6 $ext6 '' '' @('-Recheck', '-Day', '2026-11-01')
    $miss = @(Get-Content -LiteralPath (Join-Path $root6 'copies.jsonl') | ForEach-Object { $_ | ConvertFrom-Json })[-1]
    Check ($codeM -eq 1 -and $miss.ok -eq $false -and $miss.detail -match 'no finished copy') 'a recheck of a day that is on neither drive says failed'

    # the external-copy lock keeps a second copy, a direct copy and Compact-Disks out; a held lock is a test holder process
    $lockFile = (Resolve-Path (Join-Path $PSScriptRoot '..\RunDockerLock.ps1')).Path
    $holdFor = 600   # far past the checks below under a loaded gate; the finally stops the holder as soon as they end
    $ready = Join-Path $work 'holder-ready'
    $holder = Start-Process powershell -PassThru -WindowStyle Hidden -ArgumentList @('-NoProfile', '-Command',
        ". '$lockFile'; `$l = Enter-MmExternalCopyLock -Action holder -WaitMinutes 0.05 -Name '$externalLock'; Set-Content -LiteralPath '$ready' -Value x; Start-Sleep -Seconds $holdFor")
    try {
        $deadline = (Get-Date).AddSeconds(30)
        while (-not (Test-Path -LiteralPath $ready) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }
        Check (Test-Path -LiteralPath $ready) 'the test holder has the external-copy lock'
        $refused = ''
        try { $second = Enter-MmExternalCopyLock -Action second -WaitMinutes 0.01 -Name $externalLock; $second.ReleaseMutex(); $second.Dispose() } catch { $refused = $_.Exception.Message }
        Check ($refused -match 'T-3084') "a second copy is refused while the external copy runs ($refused)"
        $copyOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot '..\Copy-BackupToDrive.ps1') -Target (Join-Path $work 'ext3') -LocalData (Join-Path $work 'none') -LockName $externalLock -LockWaitMinutes 0.01 *>&1)
        Check ($LASTEXITCODE -eq 1 -and "$copyOut" -match 'T-3084') 'a direct Copy-BackupToDrive waits and then refuses, nothing copied'
        $savedPath = $env:PATH; $env:PATH = "$stubs;$env:PATH"
        try {
            $compactOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot '..\Compact-Disks.ps1') -DryRun -Now '2026-11-07T10:00:00+05:30' -ExternalLockName $externalLock *>&1)
            Check ($LASTEXITCODE -eq 2 -and "$compactOut" -match 'copy to the external drive') 'Compact-Disks refuses during an external copy'
        } finally { $env:PATH = $savedPath }
    } finally {
        if (-not $holder.HasExited) { Stop-Process -Id $holder.Id -Force -ErrorAction SilentlyContinue }
        $holder.WaitForExit()
    }
    # the lock free: Compact-Disks passes that check and reaches its next one (the stub docker reports a container)
    $savedPath = $env:PATH; $env:PATH = "$stubs;$env:PATH"
    try {
        $compactOut = @(& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot '..\Compact-Disks.ps1') -DryRun -Now '2026-11-07T10:00:00+05:30' -ExternalLockName $externalLock *>&1)
        Check ($LASTEXITCODE -eq 2 -and "$compactOut" -match 'container' -and "$compactOut" -notmatch 'external drive') 'with no external copy running Compact-Disks goes on to its other checks'
    } finally { $env:PATH = $savedPath }
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 } else { Write-Host 'all passed'; exit 0 }
