# 17 Nov 2026: core/backtest/sandbox/store_retention.py packs old backtest gate versions (gate-versions=<v>\) and
# pre-upgrade database copies (migration-backup=<id>\) into the archive outbox; Mirror-Archive.ps1 copies them to the
# external drive and writes the same verified receipt as for the other packages (old code: never copied, so the D:
# originals could never go). Temp folders only. Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MirrorStorePackages.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Mirror-Archive.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ("mirror-pkg-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function New-Package([string]$Outbox, [string]$Name, [string]$Text, [bool]$Bad) {
    $dir = Join-Path $Outbox $Name
    $file = Join-Path $dir 'files\item.gz'
    New-Item -ItemType Directory -Force -Path (Split-Path $file) | Out-Null
    Set-Content -LiteralPath $file -Value $Text -Encoding ascii -NoNewline
    $hash = if ($Bad) { '0' * 64 } else { (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLower() }
    @{ schema = 'mm.store_archive.v1'; files = @(@{ file = 'files/item.gz'; path = 'item'; sha256 = $hash }) } | ConvertTo-Json -Depth 4 |
        Set-Content -LiteralPath (Join-Path $dir 'manifest.json') -Encoding utf8
    return $dir
}
try {
    $outbox = Join-Path $work 'outbox'; $target = Join-Path $work 'target'
    $gate = New-Package $outbox 'gate-versions=v12' 'gate v12' $false
    $mig = New-Package $outbox 'migration-backup=orchestrator-v9' 'db v9' $false
    $bad = New-Package $outbox 'gate-versions=v13' 'gate v13' $true
    & powershell -NoProfile -ExecutionPolicy Bypass -File $script -Outbox $outbox -Target $target -RawKeepSessions 0 | Out-Null
    foreach ($d in $gate, $mig) {
        $name = Split-Path -Leaf $d
        Check (Test-Path -LiteralPath (Join-Path $target "$name\files\item.gz")) "$name is copied to the external drive"
        $r = Get-Content -LiteralPath (Join-Path $d 'mirrored.json') -Raw | ConvertFrom-Json
        Check ($r.verified -eq $true -and $r.manifest_sha256) "$name gets its verified receipt on D:"
    }
    Check (-not (Test-Path -LiteralPath (Join-Path $bad 'mirrored.json'))) 'a package that does not match its manifest gets no receipt'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) failed"; exit 1 }
Write-Host 'Mirror store packages: all checks passed'
exit 0
