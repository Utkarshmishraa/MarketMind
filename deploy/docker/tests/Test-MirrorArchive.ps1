# T-1066 / T-3028: Mirror-Archive.ps1 on a temp outbox and a temp target. A day whose files match its manifest is copied,
# verified on the target and STAYS on D: with a mirrored.json receipt naming its manifest's SHA-256 (the live stores
# delete a raw day only with it); a day whose file does not match gets no receipt and is not copied, and the run reports
# VERIFY_FAILED; a day with a receipt is not copied again; a day only on the target is copied back with its receipt; a
# missing target drive touches nothing. Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MirrorArchive.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Mirror-Archive.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ("mirror-test-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function New-Day($outbox, $name, $text, $badHash) {
    $dir = Join-Path $outbox $name
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $file = Join-Path $dir 'bars_1m.parquet'
    Set-Content -LiteralPath $file -Value $text -Encoding ascii -NoNewline
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower()
    if ($badHash) { $hash = '0' * 64 }
    @{ files = @(@{ dataset = 'bars_1m'; file = 'bars_1m.parquet'; rows = 1; sha256 = $hash }) } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath (Join-Path $dir 'manifest.json') -Encoding utf8
}
function New-Package($outbox, $name, $rel) {
    # T-3112 / T-3124: a run package as backtest/sandbox/run_retention.py writes it (stored files below files\)
    $dir = Join-Path $outbox $name
    $file = Join-Path (Join-Path $dir 'files') ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path (Split-Path $file) | Out-Null
    Set-Content -LiteralPath $file -Value "packed $name" -Encoding ascii -NoNewline
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower()
    @{ schema = 'mm.run_archive.v1'; files = @(@{ file = "files/$rel"; path = $rel; sha256 = $hash }) } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath (Join-Path $dir 'manifest.json') -Encoding utf8
}
function Receipt($dir) {
    $p = Join-Path $dir 'mirrored.json'
    if (Test-Path -LiteralPath $p) { return (Get-Content -LiteralPath $p -Raw | ConvertFrom-Json) }
    return $null
}
try {
    $outbox = Join-Path $work 'outbox'; $target = Join-Path $work 'target'
    New-Day $outbox 'date=2026-10-16' 'good day' $false
    New-Day $outbox 'date=2026-10-17' 'bad day' $true
    New-Day $target 'date=2026-10-15' 'mirrored before T-3028' $false    # on the external drive only
    New-Package $outbox 'test-day=2026-11-02_20261102T164120Z' 'sandbox/orchestrator.sqlite3.gz'
    New-Package $outbox 'setup-run=S20261106T120000Z' 'view.json.gz'
    New-Package $target 'test-day=2026-10-01_20261001T120000Z' 'report.json.gz'   # removed from D: after its receipt
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target | Out-Null
    $code = $LASTEXITCODE
    $status = Get-Content -LiteralPath (Join-Path $outbox 'mirror_status.json') -Raw | ConvertFrom-Json
    $good = Join-Path $outbox 'date=2026-10-16'
    Check ($code -eq 1) 'a failed checksum exits 1'
    Check ($status.state -eq 'VERIFY_FAILED') 'status says VERIFY_FAILED'
    Check (Test-Path (Join-Path $target 'date=2026-10-16\bars_1m.parquet')) 'the good day is on the target'
    Check (Test-Path (Join-Path $good 'bars_1m.parquet')) 'the good day STAYS on D: (the compressed copy)'
    $r = Receipt $good
    Check ($r -and $r.verified -eq $true -and $r.schema -eq 'mm.archive_mirror.v1') 'the good day has a verified receipt'
    Check ($r -and $r.manifest_sha256 -eq (Get-FileHash -LiteralPath (Join-Path $good 'manifest.json') -Algorithm SHA256).Hash.ToLower()) 'the receipt names the manifest SHA-256'
    Check (-not (Test-Path (Join-Path $target 'date=2026-10-16\mirrored.json'))) 'the receipt is not copied to the target'
    Check (-not (Receipt (Join-Path $outbox 'date=2026-10-17'))) 'the bad day has no receipt'
    Check (-not (Test-Path (Join-Path $target 'date=2026-10-17'))) 'the bad day is not copied (D: is checked first)'
    Check (@($status.waiting) -contains 'date=2026-10-17' -and @($status.waiting) -notcontains 'date=2026-10-16') 'waiting lists only days without a receipt'
    $seed = Join-Path $outbox 'date=2026-10-15'
    Check ((Test-Path (Join-Path $seed 'bars_1m.parquet')) -and (Receipt $seed).seeded_from_external -eq $true) 'a day only on the target is copied back with its receipt'
    Check (Test-Path (Join-Path $target 'README.txt')) 'the README is written on the target'
    $pkg = Join-Path $outbox 'test-day=2026-11-02_20261102T164120Z'
    Check ((Test-Path (Join-Path $target 'test-day=2026-11-02_20261102T164120Z\files\sandbox\orchestrator.sqlite3.gz')) -and (Receipt $pkg).verified -eq $true) 'T-3112: a Test a day run package is copied with its files below files\ and gets the receipt'
    Check (Test-Path (Join-Path $target 'setup-run=S20261106T120000Z\files\view.json.gz')) 'T-3124: a Test a setup run package is copied'
    Check (-not (Test-Path (Join-Path $outbox 'test-day=2026-10-01_20261001T120000Z'))) 'T-3112: a run package only on the target is never copied back'

    # a mirrored day is not copied again
    Remove-Item -LiteralPath (Join-Path $target 'date=2026-10-16\bars_1m.parquet')
    Remove-Item -LiteralPath (Join-Path $outbox 'date=2026-10-17') -Recurse
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target | Out-Null
    Check ($LASTEXITCODE -eq 0) 'a run with only mirrored days exits 0'
    Check (-not (Test-Path (Join-Path $target 'date=2026-10-16\bars_1m.parquet'))) 'a day with a receipt is not copied again'

    # lead review 6 Nov: a corrupt manifest and a name clash fail their day with a reason in the status; the run goes on
    $outbox3 = Join-Path $work 'outbox3'; $target3 = Join-Path $work 'target3'
    New-Day $outbox3 'date=2026-10-20' 'good day' $false
    New-Day $outbox3 'date=2026-10-21' 'corrupt' $false
    Set-Content -LiteralPath (Join-Path $outbox3 'date=2026-10-21\manifest.json') -Value '{not json' -Encoding ascii
    New-Item -ItemType Directory -Force -Path (Join-Path $outbox3 'date=2026-10-14') | Out-Null     # no manifest on D:
    New-Day $target3 'date=2026-10-14' 'on the drive' $false
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox3 -Target $target3 | Out-Null
    $code3 = $LASTEXITCODE
    $status3 = Get-Content -LiteralPath (Join-Path $outbox3 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ($code3 -eq 1 -and $status3.state -eq 'VERIFY_FAILED') "a corrupt manifest fails with a status (exit $code3)"
    Check ($status3.note -match 'date=2026-10-21' -and $status3.note -match 'date=2026-10-14 \(a folder of that name') "the status names both days and why: $($status3.note)"
    Check ((Receipt (Join-Path $outbox3 'date=2026-10-20')) -ne $null) 'the good day is still mirrored in the same run'

    $outbox2 = Join-Path $work 'outbox2'
    New-Day $outbox2 'date=2026-10-16' 'good day' $false
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox2 -Target 'Q:\no-such-drive\archive' | Out-Null
    $status2 = Get-Content -LiteralPath (Join-Path $outbox2 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ($LASTEXITCODE -eq 0) 'a missing drive exits 0'
    Check ($status2.state -eq 'TARGET_MISSING' -and @($status2.waiting).Count -eq 1) 'status says TARGET_MISSING with the waiting day'
    Check ((Test-Path (Join-Path $outbox2 'date=2026-10-16\bars_1m.parquet')) -and -not (Receipt (Join-Path $outbox2 'date=2026-10-16'))) 'a missing drive leaves the day without a receipt'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) FAILED"; exit 1 }
Write-Host 'Mirror-Archive: all checks passed'
