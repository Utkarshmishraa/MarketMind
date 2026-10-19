# T-1066: Mirror-Archive.ps1 on a temp outbox and a temp target. A day whose files match its manifest is copied and
# cleared from the outbox; a day whose file does not match is kept in the outbox and the run reports VERIFY_FAILED;
# a missing target drive touches nothing. Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MirrorArchive.ps1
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
    @{ files = @(@{ file = 'bars_1m.parquet'; rows = 1; sha256 = $hash }) } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath (Join-Path $dir 'manifest.json') -Encoding utf8
}
try {
    $outbox = Join-Path $work 'outbox'; $target = Join-Path $work 'target'
    New-Day $outbox 'date=2026-10-16' 'good day' $false
    New-Day $outbox 'date=2026-10-17' 'bad day' $true
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target | Out-Null
    $code = $LASTEXITCODE
    $status = Get-Content -LiteralPath (Join-Path $outbox 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ($code -eq 1) 'a failed checksum exits 1'
    Check ($status.state -eq 'VERIFY_FAILED') 'status says VERIFY_FAILED'
    Check (Test-Path (Join-Path $target 'date=2026-10-16\bars_1m.parquet')) 'the good day is on the target'
    Check (-not (Test-Path (Join-Path $outbox 'date=2026-10-16'))) 'the good day left the outbox'
    Check (Test-Path (Join-Path $outbox 'date=2026-10-17\bars_1m.parquet')) 'the bad day stays in the outbox'
    Check (Test-Path (Join-Path $target 'README.txt')) 'the README is written on the target'

    $outbox2 = Join-Path $work 'outbox2'
    New-Day $outbox2 'date=2026-10-16' 'good day' $false
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox2 -Target 'Q:\no-such-drive\archive' | Out-Null
    $status2 = Get-Content -LiteralPath (Join-Path $outbox2 'mirror_status.json') -Raw | ConvertFrom-Json
    Check ($LASTEXITCODE -eq 0) 'a missing drive exits 0'
    Check ($status2.state -eq 'TARGET_MISSING') 'status says TARGET_MISSING'
    Check (Test-Path (Join-Path $outbox2 'date=2026-10-16\bars_1m.parquet')) 'a missing drive leaves the day in the outbox'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) FAILED"; exit 1 }
Write-Host 'Mirror-Archive: all checks passed'
