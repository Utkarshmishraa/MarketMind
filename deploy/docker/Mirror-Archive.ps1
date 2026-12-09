<#
T-1066 (owner 19 Oct): copy the finished Kite-data archive days from the outbox to the external drive and verify every
file's SHA-256 there against the day's manifest. The external drive may be unplugged: then nothing is touched, the
status file says how many days are waiting, and the next run copies them.

T-3028 (owner 6 Nov 2026: raw data stays 5 trading days in the live stores, older days only in the compressed
archive "D: + verified E:"; "data on D drive only to be deleted once a copy is done on external drive"): the outbox day
now STAYS on D: as the compressed copy the backtests read, and after both checks passed (every file matches its
manifest on D: first, then on the external drive) this script writes the receipt mirrored.json into the D: day folder
(schema mm.archive_mirror.v1, the manifest's SHA-256). The live stores delete a raw day only with that receipt
(core/shared/contracts/archive_copy.py). A day with a receipt for its current manifest is not copied again. A day on
the external drive that is not on D: (mirrored before T-3028, when the outbox was cleared) is verified there, copied
back and given its receipt, so the older live days can leave the live stores too.

    powershell -ExecutionPolicy Bypass -File deploy\docker\Mirror-Archive.ps1 [-Outbox <path>] [-Target E:\MarketMind-archive]

Kite market data and account data only (backtest/tools/kite_archive.py writes the outbox); no news, logs or settings.

T-3112 / T-3124 (owner rule 6 Nov 2026, as above): the finished Test a day and Test a setup runs that have to shrink
are packed into the outbox as test-day=<run id>\ / setup-run=<run id>\ (core/backtest/sandbox/run_retention.py: every
file gzip-compressed, manifest.json with each file's SHA-256). They are copied, verified and given the same receipt; the
jobs side removes the run's files, and then the package, only behind that receipt. Never copied back from the drive.

Review 17 Nov 2026: the NSE bhavcopy inbox (local-data\bhavcopy-inbox: fo\ the only source of the F&O end-of-day
store, cm\, the fetch log; ~2,600 zips, ~1.7 GB) was copied by no backup. It is mirrored to <Target>\bhavcopy-inbox\ the
same way: a manifest.json in the inbox (each file's size, write time and SHA-256; a file whose size and write time did
not change keeps its hash, so D: is not re-read every night), each file copied only when the drive's copy is missing or
does not match its hash, every file's hash checked on the drive, then the same receipt mirrored.json in the inbox. Nothing
on D: is ever deleted or changed apart from those two files at the inbox root (fo\ and cm\ are untouched). A test run
that names -Outbox mirrors no inbox unless it names -Inbox too (never the machine's real inbox).
#>
param(
    [string]$Outbox = '',
    [string]$Inbox = '',     # default (no -Outbox given): <data root>\..\bhavcopy-inbox, the folder compose binds
    [string]$Target = 'E:\MarketMind-archive',
    [string]$Now = '',       # tests: the receipt time
    [int]$RawKeepSessions = -1   # tests; -1 = deploy\ops.conf ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Outbox) {
    $dataRoot = if ($env:MARKETMIND_DATA_ROOT) { $env:MARKETMIND_DATA_ROOT } else { Join-Path $repoRoot 'local-data\docker' }
    $Outbox = Join-Path $dataRoot 'archive-outbox'
    if (-not $Inbox) { $Inbox = Join-Path (Split-Path -Parent $dataRoot) 'bhavcopy-inbox' }
}
$InboxName = 'bhavcopy-inbox'
$Receipt = 'mirrored.json'
if (-not (Test-Path -LiteralPath $Outbox)) { Write-Host "No archive outbox at $Outbox yet."; exit 0 }
$statusPath = Join-Path $Outbox 'mirror_status.json'
$drive = Split-Path -Qualifier $Target

function Get-Hash([string]$Path) { (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower() }
function Get-ArchiveDays([string]$Root) {
    @(Get-ChildItem -LiteralPath $Root -Directory -ErrorAction SilentlyContinue |
        Where-Object { ($_.Name -like 'date=*' -or $_.Name -eq 'base' -or $_.Name -like 'test-day=*' -or $_.Name -like 'setup-run=*' -or $_.Name -like 'gate-versions=*' -or $_.Name -like 'migration-backup=*' -or $_.Name -like 'one-off=*') -and (Test-Path -LiteralPath (Join-Path $_.FullName 'manifest.json')) } |
        Sort-Object Name)
}
function Test-ArchiveFolder([string]$Dir, [switch]$WithExternalOnly) {
    # every file the manifest lists with a checksum is there and matches it (an unreadable manifest: not verified).
    # Review 17 Nov 2026 (A1): on the external drive also every external_only entry (the raw originals retired on D:,
    # whose only copy is here), except the files raw-pruned.json records as removed by the raw retention below; a new
    # receipt is then proof the drive still holds them, so the live store may delete its originals behind it
    try { $manifest = Get-Content -LiteralPath (Join-Path $Dir 'manifest.json') -Raw | ConvertFrom-Json } catch { return $false }
    if (-not $manifest -or -not @($manifest.files).Count) { return $false }
    $entries = @($manifest.files)
    if ($WithExternalOnly) {
        $pruned = @()
        $pr = Join-Path $Dir 'raw-pruned.json'
        if (Test-Path -LiteralPath $pr) { try { $pruned = @((Get-Content -LiteralPath $pr -Raw | ConvertFrom-Json).files | ForEach-Object { $_.file }) } catch { return $false } }
        $entries += @($manifest.external_only | Where-Object { $_ -and $pruned -notcontains $_.file })
    }
    foreach ($f in $entries) {
        if (-not $f.sha256) { continue }
        $path = Join-Path $Dir $f.file
        if (-not (Test-Path -LiteralPath $path) -or (Get-Hash $path) -ne $f.sha256) { return $false }
    }
    return $true
}
function Test-Mirrored([string]$Dir) {
    # the receipt names exactly this manifest
    $r = Join-Path $Dir $Receipt
    if (-not (Test-Path -LiteralPath $r)) { return $false }
    try { $body = Get-Content -LiteralPath $r -Raw | ConvertFrom-Json } catch { return $false }
    return ($body.verified -eq $true) -and ($body.manifest_sha256 -eq (Get-Hash (Join-Path $Dir 'manifest.json')))
}
function Write-Receipt([string]$Dir, [string]$Dest, [bool]$Seeded) {
    $at = if ($Now) { $Now } else { (Get-Date).ToString('o') }
    $files = @((Get-Content -LiteralPath (Join-Path $Dir 'manifest.json') -Raw | ConvertFrom-Json).files | Where-Object { $_.sha256 }).Count
    $body = [ordered]@{ schema = 'mm.archive_mirror.v1'; day = (Split-Path -Leaf $Dir); at = $at; target = $Dest
        manifest_sha256 = (Get-Hash (Join-Path $Dir 'manifest.json')); files = $files; verified = $true
        checked = 'every manifest file matched its SHA-256 on D: and on the external drive'; seeded_from_external = $Seeded }
    $tmp = Join-Path $Dir "$Receipt.tmp"
    $body | ConvertTo-Json | Set-Content -LiteralPath $tmp -Encoding utf8
    Move-Item -LiteralPath $tmp -Destination (Join-Path $Dir $Receipt) -Force
}
function Update-InboxManifest([string]$Dir) {
    # the inbox's manifest.json: every file below it (the manifest, the receipt and their temp names at its root
    # excluded), sorted, with size, write time (UTC ticks) and SHA-256; a file whose size and write time are as the last
    # manifest says keeps that hash (not re-read). Rewritten only when its list changed, so an unchanged inbox keeps the
    # manifest its receipt names. Returns the entries.
    $path = Join-Path $Dir 'manifest.json'
    $old = @{}
    if (Test-Path -LiteralPath $path) {
        try { foreach ($e in @((Get-Content -LiteralPath $path -Raw | ConvertFrom-Json).files)) { $old[[string]$e.file] = $e } } catch { $old = @{} }
    }
    $skip = @('manifest.json', 'manifest.json.tmp', $Receipt, "$Receipt.tmp")
    $base = (Get-Item -LiteralPath $Dir).FullName.TrimEnd('\')
    $entries = @(foreach ($f in @(Get-ChildItem -LiteralPath $Dir -File -Recurse | Sort-Object FullName)) {
        $rel = $f.FullName.Substring($base.Length + 1) -replace '\\', '/'
        if ($skip -contains $rel) { continue }
        $ticks = $f.LastWriteTimeUtc.Ticks
        $was = $old[$rel]
        $sha = if ($was -and [int64]$was.bytes -eq $f.Length -and [int64]$was.write_ticks -eq $ticks -and $was.sha256) { [string]$was.sha256 } else { Get-Hash $f.FullName }
        [ordered]@{ file = $rel; bytes = $f.Length; write_ticks = $ticks; sha256 = $sha }
    })
    $same = $old.Count -eq $entries.Count -and -not @($entries | Where-Object {
        $o = $old[$_.file]; -not $o -or $o.sha256 -ne $_.sha256 -or [int64]$o.bytes -ne $_.bytes -or [int64]$o.write_ticks -ne $_.write_ticks }).Count
    if (-not $same) {
        $tmp = "$path.tmp"
        [ordered]@{ schema = 'mm.folder_manifest.v1'; folder = (Split-Path -Leaf $Dir); files = $entries } |
            ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $tmp -Encoding utf8
        Move-Item -LiteralPath $tmp -Destination $path -Force
    }
    return $entries
}
function Sync-Inbox([string]$Dir, [string]$Dest, [bool]$DriveThere) {
    # Review 17 Nov 2026: the bhavcopy inbox to <Target>\bhavcopy-inbox. {state, copied, files, note}; never deletes.
    if (-not $Dir -or -not (Test-Path -LiteralPath $Dir)) { return [ordered]@{ state = 'NO_INBOX'; copied = 0; files = 0; note = "no inbox at $Dir" } }
    $entries = @(Update-InboxManifest $Dir)
    if (Test-Mirrored $Dir) { return [ordered]@{ state = 'MIRRORED'; copied = 0; files = $entries.Count; note = 'unchanged since its verified copy' } }
    if (-not $DriveThere) { return [ordered]@{ state = 'TARGET_MISSING'; copied = 0; files = $entries.Count; note = 'waiting for the drive' } }
    New-Item -ItemType Directory -Force -Path $Dest | Out-Null
    $copied = 0; $bad = @()
    foreach ($e in $entries) {
        $src = Join-Path $Dir ($e.file -replace '/', '\')
        $to = Join-Path $Dest ($e.file -replace '/', '\')
        if ((Test-Path -LiteralPath $to) -and (Get-Item -LiteralPath $to).Length -eq $e.bytes -and (Get-Hash $to) -eq $e.sha256) { continue }
        if ((Get-Hash $src) -ne $e.sha256) { $bad += "$($e.file) (changed on D: while mirroring)"; continue }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $to) | Out-Null
        Copy-Item -LiteralPath $src -Destination "$to.tmp" -Force
        Move-Item -LiteralPath "$to.tmp" -Destination $to -Force
        if ((Get-Hash $to) -ne $e.sha256) { $bad += "$($e.file) (the drive's copy does not match)"; continue }
        $copied++
    }
    Copy-Item -LiteralPath (Join-Path $Dir 'manifest.json') -Destination (Join-Path $Dest 'manifest.json') -Force
    if ($bad.Count) { return [ordered]@{ state = 'VERIFY_FAILED'; copied = $copied; files = $entries.Count; note = ($bad[0..([math]::Min(4, $bad.Count - 1))] -join ', ') } }
    Write-Receipt $Dir $Dest $false
    return [ordered]@{ state = 'OK'; copied = $copied; files = $entries.Count; note = "every file's SHA-256 matched on the drive" }
}

$days = Get-ArchiveDays $Outbox
function Get-Waiting { @(Get-ArchiveDays $Outbox | Where-Object { -not (Test-Mirrored $_.FullName) } | ForEach-Object Name) }
function Write-Status($state, $copied, $waiting, $note, $seeded = @(), $inbox = $null) {
    $free = $null
    try { $free = [math]::Round((Get-PSDrive ($drive.TrimEnd(':'))).Free / 1GB, 1) } catch { }
    @{ state = $state; at = (Get-Date).ToString('o'); target = $Target; copied = $copied; seeded = $seeded; waiting = $waiting
       target_free_gb = $free; note = $note; inbox = $inbox } |
        ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $statusPath -Encoding utf8
}
$inboxResult = $null
if (-not (Test-Path -LiteralPath "$drive\")) {
    $waiting = Get-Waiting
    try { $inboxResult = Sync-Inbox $Inbox ([IO.Path]::Combine($Target, $InboxName)) $false } catch { $inboxResult = [ordered]@{ state = 'VERIFY_FAILED'; note = $_.Exception.Message } }
    Write-Status 'TARGET_MISSING' @() $waiting "$drive is not connected; $($waiting.Count) day(s) wait in the outbox" @() $inboxResult
    Write-Host "External drive $drive not connected: $($waiting.Count) day(s) waiting."
    exit 0
}
New-Item -ItemType Directory -Force -Path $Target | Out-Null
$readme = Join-Path $Target 'README.txt'
if (-not (Test-Path -LiteralPath $readme)) {
    @"
MarketMind Kite-data archive (written by deploy/docker/Mirror-Archive.ps1)

date=YYYY-MM-DD\   one IST trading session: <dataset>.parquet (zstd) or .csv.gz, plus manifest.json with each file's
                   row count and SHA-256. Datasets: options_1m, ticks and bars_1m_live (the live collector), raw_*
                   (the raw capture), oi_chain / oi_chain_rows / index_snapshots (option-chain snapshots), quotes_tape
                   (recorded bid / ask), instruments_<EXCHANGE> (Kite instrument list), account_positions /
                   account_orders / account_order_events / account_position_events (your trades). Only what Kite cannot
                   give back (owner 9 Dec 2026): index, stock and future candles are fetched again from Kite, not archived.
base\              the history held before 9 Dec 2026 (5-minute bars by year, daily bars, 1-minute bars by month; Kite
                   candles); no longer written.
test-day=<run>\    one SIMULATED Test a day run: files\<path>.gz (report, events, its sandbox copy of the decisions store)
setup-run=<run>\   one Test a setup run (RESEARCH): files\<path>.gz (its result and charts)
gate-versions=<v>\ / migration-backup=<id>\ / one-off=<folder>\   old backtest gate versions, pre-upgrade database copies and unread one-off folders packed by
                   core/backtest/sandbox/store_retention.py (gzip files + manifest.json), removed on D: only behind the receipt
bhavcopy-inbox\    the NSE bhavcopy zips as fetched (fo\ F&O, cm\ cash) with manifest.json (size, write time, SHA-256 of
                   each file); the source of the F&O end-of-day store. Files are added, never removed here

Open with Python (pandas.read_parquet / duckdb), DuckDB, Polars, or Excel through Power Query (Parquet connector).
"@ | Set-Content -LiteralPath $readme -Encoding utf8
}
$copied = @(); $failed = @(); $seeded = @()
# lead review 6 Nov: one day's error (a corrupt manifest, a name clash, a locked file) fails that day with its reason in
# the status; it never stops the run before the status is written
foreach ($day in $days) {
    try {
        if (Test-Mirrored $day.FullName) { continue }   # its external copy of this manifest verified before
        $dest = Join-Path $Target $day.Name
        if (-not (Test-ArchiveFolder $day.FullName)) { $failed += "$($day.Name) (D: copy does not match its manifest or the manifest is unreadable)"; continue }
        & robocopy $day.FullName $dest /E /XF $Receipt "$Receipt.tmp" /R:2 /W:5 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8) { $failed += "$($day.Name) (copy)"; continue }
        $same = (Test-Path -LiteralPath (Join-Path $dest 'manifest.json')) -and ((Get-Hash (Join-Path $dest 'manifest.json')) -eq (Get-Hash (Join-Path $day.FullName 'manifest.json')))
        if ($same -and (Test-ArchiveFolder $dest -WithExternalOnly)) { Write-Receipt $day.FullName $dest $false; $copied += $day.Name }
        else { $failed += "$($day.Name) (external copy does not match)" }
    } catch { $failed += "$($day.Name) ($($_.Exception.Message))" }
}
# T-3028: days mirrored before the outbox kept its days: verified on the external drive, copied back, given a receipt
$onD = @($days | ForEach-Object Name)
foreach ($ext in @(Get-ArchiveDays $Target | Where-Object { $_.Name -like 'date=*' -and $onD -notcontains $_.Name })) {
    try {
        if (-not (Test-ArchiveFolder $ext.FullName)) { $failed += "$($ext.Name) (external copy does not match its manifest; not copied back)"; continue }
        $back = Join-Path $Outbox $ext.Name
        if (Test-Path -LiteralPath $back) { $failed += "$($ext.Name) (a folder of that name is already in the outbox; not copied back)"; continue }
        $tmp = Join-Path $Outbox ".seed-$($ext.Name)"
        if (Test-Path -LiteralPath $tmp) { Remove-Item -LiteralPath $tmp -Recurse -Force }   # this script's own unfinished copy
        # T-3788 (f): the raw originals stay on the drive only when its manifest has retired them (external_only); a
        # manifest that still lists raw_ticks in `files` needs them on D: too, or the copied-back day never verifies
        $em = Get-Content -LiteralPath (Join-Path $ext.FullName 'manifest.json') -Raw | ConvertFrom-Json
        $skipRaw = if (@($em.files | Where-Object { $_.dataset -eq 'raw_ticks' -or "$($_.file)" -like 'raw_ticks/*' }).Count) { @() } else { @('/XD', 'raw_ticks') }
        & robocopy $ext.FullName $tmp /E @skipRaw /R:2 /W:5 /NFL /NDL /NJH /NJS /NP | Out-Null
        if ($LASTEXITCODE -ge 8 -or -not (Test-ArchiveFolder $tmp)) { $failed += "$($ext.Name) (copy back to D:)"; continue }
        Rename-Item -LiteralPath $tmp -NewName $ext.Name
        Write-Receipt $back $ext.FullName $true
        $seeded += $ext.Name
    } catch { $failed += "$($ext.Name) ($($_.Exception.Message))" }
}
# Storage audit 16 Nov 2026 (P14, lead): the whole raw originals (3.3 GB a session) are kept on the external drive for
# deploy\ops.conf ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS sessions (archive days that still hold raw originals there), not
# forever. An older day's raw_ticks\ files go, oldest first, only when ALL of these hold: its D: manifest no longer lists
# them (retired on D:, kept as external_only), its manifest lists the reduced kept set, bars and summary (kept forever)
# and those files verify on the drive, and a NEWER raw day has a verified copy (its receipt). One record per day:
# raw-pruned.json in that drive folder (file, SHA-256, when, why). Nothing else in the day is touched.
$prunedRaw = @()
try {
    . (Join-Path $PSScriptRoot 'MarketHoursHold.ps1')   # Get-MmOpsNumber
    $keepExt = if ($RawKeepSessions -ge 0) { $RawKeepSessions } else { [int](Get-MmOpsNumber -Key 'ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS' -Default 0) }
    $rawOnE = @(Get-ChildItem -LiteralPath $Target -Directory -Filter 'date=*' -ErrorAction SilentlyContinue |
        Where-Object { @(Get-ChildItem -LiteralPath (Join-Path $_.FullName 'raw_ticks') -Filter '*.parquet' -File -ErrorAction SilentlyContinue).Count } |
        Sort-Object Name)
    if ($keepExt -gt 0 -and $rawOnE.Count -gt $keepExt) {
        $newerVerified = @($rawOnE | Where-Object { Test-Mirrored (Join-Path $Outbox $_.Name) } | ForEach-Object Name)
        foreach ($old in @($rawOnE[0..($rawOnE.Count - $keepExt - 1)])) {
            if (-not @($newerVerified | Where-Object { $_ -gt $old.Name }).Count) { continue }
            $dManifest = Join-Path (Join-Path $Outbox $old.Name) 'manifest.json'
            if (-not (Test-Path -LiteralPath $dManifest)) { continue }
            $dm = Get-Content -LiteralPath $dManifest -Raw | ConvertFrom-Json
            if (@($dm.files | Where-Object { $_.dataset -eq 'raw_ticks' }).Count) { continue }   # not retired on D: yet
            $reduced = @($dm.files | Where-Object { $_.dataset -in @('raw_kept', 'raw_bars_1m', 'raw_minute_summary') })
            if ($reduced.Count -lt 3) { continue }                                                 # no reduced copy: keep
            $ok = $true
            foreach ($f in $reduced) { $p = Join-Path $old.FullName $f.file; if (-not (Test-Path -LiteralPath $p) -or (Get-Hash $p) -ne $f.sha256) { $ok = $false } }
            if (-not $ok) { continue }
            $gone = @()
            foreach ($file in @(Get-ChildItem -LiteralPath (Join-Path $old.FullName 'raw_ticks') -Filter '*.parquet' -File)) {
                $gone += [ordered]@{ file = "raw_ticks/$($file.Name)"; sha256 = (Get-Hash $file.FullName); bytes = $file.Length }
                Remove-Item -LiteralPath $file.FullName -Force
            }
            [ordered]@{ schema = 'mm.archive_raw_pruned.v1'; day = $old.Name; at = $(if ($Now) { $Now } else { (Get-Date).ToString('o') })
                        kept_sessions = $keepExt; files = $gone
                        why = "older than the newest $keepExt raw days on this drive; the reduced kept set, bars and summary stay (verified)" } |
                ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $old.FullName 'raw-pruned.json') -Encoding utf8
            $prunedRaw += $old.Name
        }
    }
} catch { $failed += "raw retention on the drive ($($_.Exception.Message))" }
# review 17 Nov 2026: the bhavcopy inbox (its own failure fails the run like a day's, with its reason)
try { $inboxResult = Sync-Inbox $Inbox ([IO.Path]::Combine($Target, $InboxName)) $true } catch { $inboxResult = [ordered]@{ state = 'VERIFY_FAILED'; note = $_.Exception.Message } }
if ($inboxResult.state -eq 'VERIFY_FAILED') { $failed += "$InboxName ($($inboxResult.note))" }
$left = Get-Waiting
Write-Status ($(if ($failed.Count) { 'VERIFY_FAILED' } else { 'OK' })) $copied $left ($(if ($failed.Count) { "checksum or copy failed for: $($failed -join ', ') (kept in the outbox, no receipt)" } elseif ($prunedRaw.Count) { "raw originals older than the kept sessions removed from the drive: $($prunedRaw -join ', ')" } else { '' })) $seeded $inboxResult
Write-Host "Archive mirror: copied and verified $($copied.Count) day(s) to $Target; copied back $($seeded.Count); failed $($failed.Count); waiting $(@($left).Count); bhavcopy inbox $($inboxResult.state) ($($inboxResult.copied) file(s) copied)."
if ($failed.Count) { exit 1 }
