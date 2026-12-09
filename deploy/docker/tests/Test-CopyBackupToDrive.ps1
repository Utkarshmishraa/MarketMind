# Owner 24 Oct 2026: Copy-BackupToDrive.ps1 on a temp local-data and a temp target. The newest VERIFIED backup is
# copied (a snapshot without DRILL_OK and an unfinished day are never picked), every file is checked against its
# manifest, a changed file fails the run and leaves no finished copy, only -Keep copies stay, and a missing drive
# touches nothing. Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-CopyBackupToDrive.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Copy-BackupToDrive.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ("backup-copy-test-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
# one snapshot-tool folder: data\<rel>, manifest.json {files: [{path, sha256}]}, COMPLETE (written at -At)
function New-Snap($dir, $rel, $text, [datetime]$at, [switch]$BadHash) {
    $file = Join-Path (Join-Path $dir 'data') $rel
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $file) | Out-Null
    Set-Content -LiteralPath $file -Value $text -Encoding ascii -NoNewline
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower()
    if ($BadHash) { $hash = '0' * 64 }
    @{ files = @(@{ path = ($rel -replace '\\', '/'); kind = 'file'; sha256 = $hash }) } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath (Join-Path $dir 'manifest.json') -Encoding utf8
    Set-Content -LiteralPath (Join-Path $dir 'COMPLETE') -Value 'done' -Encoding ascii
    (Get-Item -LiteralPath (Join-Path $dir 'COMPLETE')).LastWriteTimeUtc = $at
}
function Copy-Run([string[]]$extra) {
    $extra = @($extra) + @('-LockName', "Global\MarketMind-ExternalCopy-test-$PID")   # T-3084: never the machine's lock (Copy-Run never verifies)
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script @extra *> $null
    return $LASTEXITCODE
}
try {
    $data = Join-Path $work 'local-data'; $target = Join-Path $work 'target'
    $t0 = [datetime]::UtcNow.AddDays(-3)
    # an older verified nightly snapshot, a newer after-close copy (two volumes), and two newer ones never to pick
    $snap = Join-Path $data 'snapshots\20261022-043000'
    New-Snap $snap 'tracker-state\tracker.sqlite3' 'snapshot db' $t0
    Set-Content -LiteralPath (Join-Path $snap 'DRILL_OK') -Value '{}' -Encoding ascii
    $day = Join-Path $data 'volume-backup\2026-10-23'
    New-Snap (Join-Path $day 'tracker-state') 'tracker.sqlite3' 'day db' $t0.AddHours(12)
    New-Snap (Join-Path $day 'orchestrator-state') 'nested\orchestrator.sqlite3' 'orch db' $t0.AddHours(12)
    Set-Content -LiteralPath (Join-Path $day 'COMPLETE') -Value 'done' -Encoding ascii
    (Get-Item -LiteralPath (Join-Path $day 'COMPLETE')).LastWriteTimeUtc = $t0.AddHours(12)
    $noDrill = Join-Path $data 'snapshots\20261024-043000'
    New-Snap $noDrill 'tracker-state\tracker.sqlite3' 'drill failed' $t0.AddDays(1)
    New-Item -ItemType Directory -Force -Path (Join-Path $data 'volume-backup\2026-10-24.partial') | Out-Null

    $code = Copy-Run @('-Target', $target, '-LocalData', $data, '-AllowSameDrive')
    $copy = Join-Path $target "$env:COMPUTERNAME-volume-backup-2026-10-23"
    Check ($code -eq 0) "a good copy exits 0 (got $code)"
    Check (Test-Path -LiteralPath (Join-Path $copy 'orchestrator-state\data\nested\orchestrator.sqlite3')) 'the newest verified backup (the after-close copy) is on the target'
    Check (Test-Path -LiteralPath (Join-Path $copy 'COPIED_FROM')) 'a verified copy is marked COPIED_FROM'
    Check (-not (Test-Path -LiteralPath "$copy.partial")) 'no unfinished folder is left'
    Check (-not (Test-Path -LiteralPath (Join-Path $copy 'NOT_FINISHED'))) 'a finished copy carries no NOT_FINISHED marker'
    Check (-not (Test-Path -LiteralPath (Join-Path $target "$env:COMPUTERNAME-snapshot-20261024-043000"))) 'a snapshot without DRILL_OK is never copied'
    $status = Get-Content -LiteralPath (Join-Path $target 'copy_status.json') -Raw | ConvertFrom-Json
    Check ($status.state -eq 'OK') 'status says OK'
    Check (Test-Path -LiteralPath (Join-Path $day 'tracker-state\data\tracker.sqlite3')) 'the source is left as it was'
    Check ((Copy-Run @('-Target', $target, '-LocalData', $data, '-AllowSameDrive')) -eq 0) 'a second run of the same backup exits 0 (already there)'

    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Verify $copy *> $null
    Check ($LASTEXITCODE -eq 0) '-Verify passes on an intact copy'
    Set-Content -LiteralPath (Join-Path $copy 'tracker-state\data\tracker.sqlite3') -Value 'tampered' -Encoding ascii
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Verify $copy *> $null
    Check ($LASTEXITCODE -eq 1) '-Verify fails on a changed file'

    Check ((Copy-Run @('-Target', $target, '-LocalData', $data, '-AllowSameDrive', '-Kind', 'snapshot')) -eq 0) '-Kind snapshot copies the verified snapshot'
    Check (Test-Path -LiteralPath (Join-Path $target "$env:COMPUTERNAME-snapshot-20261022-043000\data\tracker-state\tracker.sqlite3")) 'the snapshot copy has its data'

    # two more after-close days: only the newest 2 after-close copies stay; T-3028: the snapshot copy (another kind) stays
    New-Item -ItemType Directory -Force -Path (Join-Path $target 'someone-elses-folder') | Out-Null
    foreach ($n in 1, 2) {
        $dayN = Join-Path $data ('volume-backup\2026-10-2' + (4 + $n - 1))
        New-Snap (Join-Path $dayN 'tracker-state') 'tracker.sqlite3' "day$n db" $t0.AddDays(1 + $n)
        Set-Content -LiteralPath (Join-Path $dayN 'COMPLETE') -Value 'done' -Encoding ascii
        (Get-Item -LiteralPath (Join-Path $dayN 'COMPLETE')).LastWriteTimeUtc = $t0.AddDays(1 + $n)
        Check ((Copy-Run @('-Target', $target, '-LocalData', $data, '-AllowSameDrive', '-Kind', 'volume-backup')) -eq 0) "after-close day $n is copied"
    }
    $left = @(Get-ChildItem -LiteralPath $target -Directory | Where-Object { $_.Name -like "$env:COMPUTERNAME-*" }).Name
    Check ($left.Count -eq 3 -and $left -notcontains "$env:COMPUTERNAME-volume-backup-2026-10-23" -and $left -contains "$env:COMPUTERNAME-snapshot-20261022-043000") "only the newest 2 copies per kind stay (left: $($left -join ', '))"
    Check (Test-Path -LiteralPath (Join-Path $target 'someone-elses-folder')) 'a folder this script did not write is never removed'

    # T-3028: a compressed manifest entry (stored as <path>.gz) is checked under its stored name
    $gzDay = Join-Path $work 'gz-data\volume-backup\2026-10-26'
    $gzVol = Join-Path $gzDay 'tracker-state'
    New-Item -ItemType Directory -Force -Path (Join-Path $gzVol 'data') | Out-Null
    Set-Content -LiteralPath (Join-Path $gzVol 'data\tracker.sqlite3.gz') -Value 'gz bytes' -Encoding ascii -NoNewline
    $gzHash = (Get-FileHash -LiteralPath (Join-Path $gzVol 'data\tracker.sqlite3.gz') -Algorithm SHA256).Hash.ToLower()
    @{ files = @(@{ path = 'tracker.sqlite3'; stored = 'tracker.sqlite3.gz'; kind = 'sqlite'; sha256 = $gzHash; raw_sha256 = ('1' * 64) }) } |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $gzVol 'manifest.json') -Encoding utf8
    Set-Content -LiteralPath (Join-Path $gzVol 'COMPLETE') -Value 'done' -Encoding ascii
    Set-Content -LiteralPath (Join-Path $gzDay 'COMPLETE') -Value 'done' -Encoding ascii
    Check ((Copy-Run @('-Target', (Join-Path $work 'gz-target'), '-LocalData', (Join-Path $work 'gz-data'), '-AllowSameDrive')) -eq 0) 'a compressed entry verifies under its stored name'

    # 16 Nov 2026 (the after-close copy failed on "Rename-Item : Cannot create a file when that file already exists"): a
    # folder of the final name made by hand. Old code copied for hours and then failed the rename.
    $clashData = Join-Path $work 'clash-data'; $clashDay = Join-Path $clashData 'volume-backup\2026-11-16'
    New-Snap (Join-Path $clashDay 'tracker-state') 'tracker.sqlite3' 'clash db' $t0
    Set-Content -LiteralPath (Join-Path $clashDay 'COMPLETE') -Value 'done' -Encoding ascii
    $clashTarget = Join-Path $work 'clash-target'; $clashFinal = Join-Path $clashTarget "$env:COMPUTERNAME-volume-backup-2026-11-16"
    New-Item -ItemType Directory -Force -Path $clashTarget | Out-Null
    Copy-Item -LiteralPath $clashDay -Destination $clashFinal -Recurse   # the same backup, copied by hand (no COPIED_FROM)
    Check ((Copy-Run @('-Target', $clashTarget, '-LocalData', $clashData, '-AllowSameDrive')) -eq 0) 'a hand copy of the same backup under the final name is a success'
    Check (Test-Path -LiteralPath (Join-Path $clashFinal 'COPIED_FROM')) 'the verified hand copy is marked COPIED_FROM'
    Check (-not (Test-Path -LiteralPath "$clashFinal.partial")) 'no duplicate .partial is left'
    $cs = Get-Content -LiteralPath (Join-Path $clashTarget 'copy_status.json') -Raw | ConvertFrom-Json
    Check ($cs.state -eq 'OK' -and $cs.note -match 'by hand') "status names the hand copy (got $($cs.note))"
    # review 17 Nov 2026 (D2): a hand copy with one volume lacking its COMPLETE is not accepted as verified
    $twoData = Join-Path $work 'two-data'; $twoDay = Join-Path $twoData 'volume-backup\2026-11-15'
    New-Snap (Join-Path $twoDay 'tracker-state') 'tracker.sqlite3' 'a db' $t0
    New-Snap (Join-Path $twoDay 'orchestrator-state') 'orch.sqlite3' 'b db' $t0
    Set-Content -LiteralPath (Join-Path $twoDay 'COMPLETE') -Value 'done' -Encoding ascii
    $twoTarget = Join-Path $work 'two-target'; $twoFinal = Join-Path $twoTarget "$env:COMPUTERNAME-volume-backup-2026-11-15"
    New-Item -ItemType Directory -Force -Path $twoTarget | Out-Null
    Copy-Item -LiteralPath $twoDay -Destination $twoFinal -Recurse
    Remove-Item -LiteralPath (Join-Path $twoFinal 'orchestrator-state\COMPLETE')
    Check ((Copy-Run @('-Target', $twoTarget, '-LocalData', $twoData, '-AllowSameDrive')) -eq 0) 'a hand copy with an unfinished volume is copied again'
    Check (@(Get-ChildItem -LiteralPath $twoTarget -Directory -Filter "$env:COMPUTERNAME-volume-backup-2026-11-15.replaced-*").Count -eq 1 -and (Test-Path -LiteralPath (Join-Path $twoFinal 'orchestrator-state\COMPLETE'))) 'the unfinished hand copy is moved aside (old code: given COPIED_FROM)'

    # a different (damaged) folder under the final name: moved aside, never deleted, and the new copy takes the name
    Remove-Item -LiteralPath $clashFinal -Recurse -Force
    Copy-Item -LiteralPath $clashDay -Destination $clashFinal -Recurse
    Set-Content -LiteralPath (Join-Path $clashFinal 'tracker-state\data\tracker.sqlite3') -Value 'rotten' -Encoding ascii
    Check ((Copy-Run @('-Target', $clashTarget, '-LocalData', $clashData, '-AllowSameDrive')) -eq 0) 'a damaged folder under the final name does not fail the copy'
    $aside = @(Get-ChildItem -LiteralPath $clashTarget -Directory -Filter "$env:COMPUTERNAME-volume-backup-2026-11-16.replaced-*")
    Check ($aside.Count -eq 1 -and (Get-Content -LiteralPath (Join-Path $aside[0].FullName 'tracker-state\data\tracker.sqlite3') -Raw) -match 'rotten') 'the damaged folder is kept aside as .replaced-<time>'
    Check ((Get-Content -LiteralPath (Join-Path $clashFinal 'tracker-state\data\tracker.sqlite3') -Raw) -eq 'clash db' -and (Test-Path -LiteralPath (Join-Path $clashFinal 'COPIED_FROM'))) 'the final name holds the new verified copy'
    # T-3788 (b): the moved-aside folders are named in the status (the System row reads the result line) and removed
    # once BACKUP_REPLACED_MAX_DAYS old; 0 (the committed value) keeps them. Old code: never shown, never removed.
    $cs = Get-Content -LiteralPath (Join-Path $clashTarget 'copy_status.json') -Raw | ConvertFrom-Json
    Check (@($cs.replaced) -contains $aside[0].Name -and $cs.note -match 'moved aside on the drive') "the status names the moved-aside folder (got $($cs.note))"
    $oldAside = Join-Path $clashTarget "$env:COMPUTERNAME-volume-backup-2026-10-01.replaced-$((Get-Date).AddDays(-30).ToString('yyyyMMdd'))-101010"
    $foreign = Join-Path $clashTarget "OTHERPC-volume-backup-2026-10-01.replaced-20200101-101010"
    New-Item -ItemType Directory -Force -Path $oldAside, $foreign | Out-Null
    Check ((Copy-Run @('-Target', $clashTarget, '-LocalData', $clashData, '-AllowSameDrive')) -eq 0) 'a run with the committed setting passes'
    Check ((Test-Path -LiteralPath $oldAside) -and (Test-Path -LiteralPath $foreign)) 'BACKUP_REPLACED_MAX_DAYS=0 removes no moved-aside folder'
    $conf = Join-Path $work 'ops.conf'
    Set-Content -LiteralPath $conf -Value "BACKUP_PARTIAL_MAX_DAYS=1`r`nBACKUP_REPLACED_MAX_DAYS=14" -Encoding ascii
    $savedConf = $env:MM_OPS_CONF; $env:MM_OPS_CONF = $conf
    try { $rc = Copy-Run @('-Target', $clashTarget, '-LocalData', $clashData, '-AllowSameDrive') } finally { $env:MM_OPS_CONF = $savedConf }
    $cs = Get-Content -LiteralPath (Join-Path $clashTarget 'copy_status.json') -Raw | ConvertFrom-Json
    Check ($rc -eq 0 -and -not (Test-Path -LiteralPath $oldAside)) 'a moved-aside folder older than BACKUP_REPLACED_MAX_DAYS is removed'
    Check ((Test-Path -LiteralPath $aside[0].FullName) -and (Test-Path -LiteralPath $foreign)) "today's moved-aside folder and another PC's stay"
    Check (@($cs.replaced_removed) -contains (Split-Path -Leaf $oldAside) -and $cs.note -match 'removed 14 days after') "the status says what went and when the rest go (got $($cs.note))"

    # a source whose file does not match its manifest: no finished copy, exit 1
    $bad = Join-Path $work 'bad-data'
    $badDay = Join-Path $bad 'volume-backup\2026-10-25'
    New-Snap (Join-Path $badDay 'tracker-state') 'tracker.sqlite3' 'bad db' $t0 -BadHash
    Set-Content -LiteralPath (Join-Path $badDay 'COMPLETE') -Value 'done' -Encoding ascii
    $badTarget = Join-Path $work 'bad-target'
    Check ((Copy-Run @('-Target', $badTarget, '-LocalData', $bad, '-AllowSameDrive')) -eq 1) 'a checksum mismatch exits 1'
    Check (-not (Test-Path -LiteralPath (Join-Path $badTarget "$env:COMPUTERNAME-volume-backup-2026-10-25"))) 'a mismatch leaves no finished copy'
    Check (Test-Path -LiteralPath (Join-Path $badTarget "$env:COMPUTERNAME-volume-backup-2026-10-25.partial\FAILED")) 'the failed copy is kept as .partial with FAILED'
    Check (Test-Path -LiteralPath (Join-Path $badTarget "$env:COMPUTERNAME-volume-backup-2026-10-25.partial\NOT_FINISHED")) 'the failed copy is marked NOT_FINISHED'

    Check ((Copy-Run @('-Target', 'Q:\no-such-drive\backups', '-LocalData', $data)) -eq 2) 'a missing drive exits 2 and copies nothing'
    Check ((Copy-Run @('-Target', (Join-Path $work 't2'), '-LocalData', (Join-Path $work 'empty'), '-AllowSameDrive')) -eq 1) 'no verified backup exits 1'
    Check ((Copy-Run @('-Target', (Join-Path $work 't3'), '-LocalData', $data)) -eq 1) 'the same drive is refused without -AllowSameDrive'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host 'Copy-BackupToDrive: all checks passed'
exit 0
