# Storage audit 16 Nov 2026 (P14, lead): Mirror-Archive.ps1 keeps the whole raw capture originals on the external drive
# for ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS sessions only (old code: forever). An older day's raw_ticks files go, oldest
# first, only when the D: manifest has retired them (external_only), the reduced kept set, bars and summary verify on
# the drive and a newer raw day has a verified copy; one raw-pruned.json record per day. Temp folders only.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MirrorRawRetention.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Mirror-Archive.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ("mirror-raw-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function Put([string]$Path, [string]$Text) {
    New-Item -ItemType Directory -Force -Path (Split-Path $Path) | Out-Null
    Set-Content -LiteralPath $Path -Value $Text -Encoding ascii -NoNewline
    (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLower()
}
function New-RawDay([string]$Outbox, [string]$Target, [string]$Day, [bool]$Retired, [bool]$Reduced) {
    # D: the archive day as kite_archive leaves it; E: the raw originals from an earlier mirror
    $d = Join-Path $Outbox "date=$Day"; $e = Join-Path $Target "date=$Day"
    $files = @(@{ dataset = 'bars_1m'; file = 'bars_1m.parquet'; rows = 1; sha256 = (Put (Join-Path $d 'bars_1m.parquet') "bars $Day") })
    if ($Reduced) {
        foreach ($set in 'raw_kept', 'raw_bars_1m', 'raw_minute_summary') {
            $files += @{ dataset = $set; file = "$set/x.parquet"; rows = 1; sha256 = (Put (Join-Path $d "$set\x.parquet") "$set $Day") }
        }
    }
    $rawHash = Put (Join-Path $e 'raw_ticks\raw-0001.parquet') "raw $Day"
    $rawEntry = @{ dataset = 'raw_ticks'; file = 'raw_ticks/raw-0001.parquet'; rows = 1; sha256 = $rawHash }
    if ($Retired) { $body = @{ files = $files; external_only = @($rawEntry) } }
    else { Put (Join-Path $d 'raw_ticks\raw-0001.parquet') "raw $Day" | Out-Null; $body = @{ files = @($files + $rawEntry) } }
    $body | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $d 'manifest.json') -Encoding utf8
}
try {
    $outbox = Join-Path $work 'outbox'; $target = Join-Path $work 'target'
    New-RawDay $outbox $target '2026-11-10' $true $true      # oldest: retired on D:, reduced: goes
    New-RawDay $outbox $target '2026-11-11' $false $true     # still listed on D: (not retired): stays
    New-RawDay $outbox $target '2026-11-12' $true $false     # no reduced copy: stays
    New-RawDay $outbox $target '2026-11-13' $true $true      # newest: inside the kept sessions
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target -RawKeepSessions 1 | Out-Null
    Check ($LASTEXITCODE -eq 0) "the mirror run passes (exit $LASTEXITCODE)"
    $raw = { param($day) Test-Path -LiteralPath (Join-Path $target "date=$day\raw_ticks\raw-0001.parquet") }
    Check (-not (& $raw '2026-11-10')) 'an old retired and reduced day loses its raw originals on the drive (old code: kept forever)'
    Check ((Test-Path -LiteralPath (Join-Path $target 'date=2026-11-10\raw_kept\x.parquet')) -and (Test-Path -LiteralPath (Join-Path $target 'date=2026-11-10\bars_1m.parquet'))) 'its reduced kept set and bars stay'
    $rec = Get-Content -LiteralPath (Join-Path $target 'date=2026-11-10\raw-pruned.json') -Raw | ConvertFrom-Json
    Check ($rec.files[0].file -eq 'raw_ticks/raw-0001.parquet' -and $rec.files[0].sha256 -and $rec.kept_sessions -eq 1) 'the drive folder records what went'
    Check (& $raw '2026-11-11') 'a day whose D: manifest still lists the raw files keeps them'
    Check (& $raw '2026-11-12') 'a day without its reduced copy keeps them'
    Check (& $raw '2026-11-13') 'the newest days inside the kept sessions keep them'
    $status = Get-Content -LiteralPath (Join-Path $outbox 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ($status.state -eq 'OK' -and $status.note -match '2026-11-10') "the status names the pruned day ($($status.note))"
    # review 17 Nov 2026 (A1): after the D: copy retired (raw only in external_only, the old receipt gone with the old
    # manifest), a new receipt, which the live delete waits for, is written only when the drive's raw copy verifies
    $o2 = Join-Path $work 'outbox2'; $t2 = Join-Path $work 'target2'
    New-RawDay $o2 $t2 '2026-11-14' $true $true
    $rawE = Join-Path $t2 'date=2026-11-14\raw_ticks\raw-0001.parquet'
    Set-Content -LiteralPath $rawE -Value 'raw 2026-11-1' -Encoding ascii -NoNewline     # truncated on the drive
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o2 -Target $t2 -RawKeepSessions 0 | Out-Null
    Check (-not (Test-Path -LiteralPath (Join-Path $o2 'date=2026-11-14\mirrored.json'))) 'a truncated raw copy on the drive gets no receipt, so the live originals stay (old code: receipt)'
    Set-Content -LiteralPath $rawE -Value 'raw 2026-11-14' -Encoding ascii -NoNewline
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o2 -Target 'Q:\MarketMind-archive' -RawKeepSessions 0 | Out-Null
    Check (-not (Test-Path -LiteralPath (Join-Path $o2 'date=2026-11-14\mirrored.json'))) 'a disconnected drive writes no receipt'
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o2 -Target $t2 -RawKeepSessions 0 | Out-Null
    Check (Test-Path -LiteralPath (Join-Path $o2 'date=2026-11-14\mirrored.json')) 'an intact raw copy on the drive gets its receipt'
    # A3: the copy back from the drive never brings the raw originals back to D:
    $o3 = Join-Path $work 'outbox3'; New-Item -ItemType Directory -Force -Path $o3 | Out-Null
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o3 -Target $t2 -RawKeepSessions 0 | Out-Null
    Check ((Test-Path -LiteralPath (Join-Path $o3 'date=2026-11-14\manifest.json')) -and -not (Test-Path -LiteralPath (Join-Path $o3 'date=2026-11-14\raw_ticks'))) 'a day copied back from the drive comes without its raw originals'
    # T-3788 (f): a drive day whose manifest still lists raw_ticks in `files` (not retired) comes back WITH them, so it
    # verifies (old code: always left them out, the copy back failed and the day never returned)
    $o5 = Join-Path $work 'outbox5'; $t5 = Join-Path $work 'target5'
    New-RawDay $o5 $t5 '2026-11-15' $false $true
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o5 -Target $t5 -RawKeepSessions 0 | Out-Null
    $o6 = Join-Path $work 'outbox6'; New-Item -ItemType Directory -Force -Path $o6 | Out-Null
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $o6 -Target $t5 -RawKeepSessions 0 | Out-Null
    $st6 = Get-Content -LiteralPath (Join-Path $o6 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ((Test-Path -LiteralPath (Join-Path $o6 'date=2026-11-15\raw_ticks\raw-0001.parquet')) -and (Test-Path -LiteralPath (Join-Path $o6 'date=2026-11-15\mirrored.json')) -and $st6.state -eq 'OK') "a drive day still listing its raw files in the manifest comes back with them and verifies ($($st6.state) $($st6.note))"

    # 0 keeps every day
    New-RawDay $outbox $target '2026-11-09' $true $true
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target -RawKeepSessions 0 | Out-Null
    Check (& $raw '2026-11-09') 'a keep of 0 removes nothing'
    # review 17 Nov 2026 (A2): the committed deploy\ops.conf value is 0 (owner to decide): a run with no override prunes nothing
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target | Out-Null
    Check ((& $raw '2026-11-09') -and (& $raw '2026-11-11')) 'the committed setting keeps every raw day on the drive'
    Check ((Select-String -LiteralPath (Join-Path $root 'deploy\ops.conf') -Pattern '^ARCHIVE_RAW_KEEP_EXTERNAL_SESSIONS=5$').Count -eq 1) 'ops.conf keeps the newest 5 raw days on the drive (owner 9 Dec 2026)'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host 'Mirror raw retention: all checks passed'
exit 0
