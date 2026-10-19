<#
T-1066 (owner 19 Oct): copy the finished Kite-data archive days from the outbox to the external drive, verify every
file's SHA-256 there against the day's manifest, and only then clear that day from the outbox (one live copy on D:, the
archive on the external drive). The external drive may be unplugged: then nothing is touched, the status file says how
many days are waiting, and the next run copies them.

    powershell -ExecutionPolicy Bypass -File deploy\docker\Mirror-Archive.ps1 [-Outbox <path>] [-Target E:\MarketMind-archive]

Kite market data and account data only (replay_lab/tools/kite_archive.py writes the outbox); no news, logs or settings.
#>
param(
    [string]$Outbox = '',
    [string]$Target = 'E:\MarketMind-archive'
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $Outbox) {
    $dataRoot = if ($env:MARKETMIND_DATA_ROOT) { $env:MARKETMIND_DATA_ROOT } else { Join-Path $repoRoot 'local-data\docker' }
    $Outbox = Join-Path $dataRoot 'archive-outbox'
}
if (-not (Test-Path -LiteralPath $Outbox)) { Write-Host "No archive outbox at $Outbox yet."; exit 0 }
$statusPath = Join-Path $Outbox 'mirror_status.json'
$days = @(Get-ChildItem -LiteralPath $Outbox -Directory | Where-Object { ($_.Name -like 'date=*' -or $_.Name -eq 'base') -and (Test-Path (Join-Path $_.FullName 'manifest.json')) } | Sort-Object Name)
$drive = Split-Path -Qualifier $Target
function Write-Status($state, $copied, $waiting, $note) {
    $free = $null
    try { $free = [math]::Round((Get-PSDrive ($drive.TrimEnd(':'))).Free / 1GB, 1) } catch { }
    @{ state = $state; at = (Get-Date).ToString('o'); target = $Target; copied = $copied; waiting = $waiting; target_free_gb = $free; note = $note } |
        ConvertTo-Json | Set-Content -LiteralPath $statusPath -Encoding utf8
}
if (-not (Test-Path -LiteralPath "$drive\")) {
    Write-Status 'TARGET_MISSING' @() @($days.Name) "$drive is not connected; $($days.Count) day(s) wait in the outbox"
    Write-Host "External drive $drive not connected: $($days.Count) day(s) waiting."
    exit 0
}
New-Item -ItemType Directory -Force -Path $Target | Out-Null
$readme = Join-Path $Target 'README.txt'
if (-not (Test-Path -LiteralPath $readme)) {
    @"
MarketMind Kite-data archive (written by deploy/docker/Mirror-Archive.ps1)

date=YYYY-MM-DD\   one IST trading session: <dataset>.parquet (zstd) or .csv.gz, plus manifest.json with each file's
                   row count and SHA-256. Datasets: bars_1m / bars_5m / bars_15m / bars_day (Kite bars), options_1m,
                   ticks and bars_1m_live (the live collector), oi_chain / oi_chain_rows / index_snapshots (option-chain
                   snapshots), quotes_tape (recorded bid / ask), instruments_<EXCHANGE> (Kite instrument list),
                   account_positions / account_orders / account_order_events / account_position_events (your trades).
base\              the history held before the archive started (5-minute bars by year, daily bars, 1-minute bars by
                   month), sanitized: duplicates dropped, sorted, outside 09:15-15:30 dropped, flat zero-volume bars
                   flagged 'suspect'; prices never changed.

Open with Python (pandas.read_parquet / duckdb), DuckDB, Polars, or Excel through Power Query (Parquet connector).
"@ | Set-Content -LiteralPath $readme -Encoding utf8
}
$copied = @(); $failed = @()
foreach ($day in $days) {
    $dest = Join-Path $Target $day.Name
    $manifest = Get-Content -LiteralPath (Join-Path $day.FullName 'manifest.json') -Raw | ConvertFrom-Json
    & robocopy $day.FullName $dest /E /R:2 /W:5 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { $failed += $day.Name; continue }
    $ok = $true
    foreach ($f in $manifest.files) {
        if (-not $f.sha256) { continue }
        $path = Join-Path $Target (Join-Path $day.Name $f.file)
        if (-not (Test-Path -LiteralPath $path) -or (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower() -ne $f.sha256) { $ok = $false; break }
    }
    if ($ok) { Remove-Item -LiteralPath $day.FullName -Recurse -Force; $copied += $day.Name } else { $failed += $day.Name }
}
$left = @(Get-ChildItem -LiteralPath $Outbox -Directory | Where-Object { $_.Name -like 'date=*' -or $_.Name -eq 'base' }).Name
Write-Status ($(if ($failed.Count) { 'VERIFY_FAILED' } else { 'OK' })) $copied $left ($(if ($failed.Count) { "checksum or copy failed for: $($failed -join ', ') (kept in the outbox)" } else { '' }))
Write-Host "Archive mirror: copied and verified $($copied.Count) day(s) to $Target; failed $($failed.Count); waiting $(@($left).Count)."
if ($failed.Count) { exit 1 }
