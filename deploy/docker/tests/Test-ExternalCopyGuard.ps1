# Owner 6 Nov 2026: "data on D drive only to be deleted once a copy is done on external drive". Test-ExternalCopy
# (deploy/docker/DataVolumes.ps1) is the one check Volume-Copy.ps1's after-close retention asks before it removes a day
# folder: true only when the verified external copy <External>\<PC>-volume-backup-<day> exists; an unfinished .partial
# copy, a missing folder, a missing drive or an empty setting keep the day on D:.
# Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-ExternalCopyGuard.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\DataVolumes.ps1')
$work = Join-Path ([IO.Path]::GetTempPath()) ("external-copy-guard-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
try {
    $ext = Join-Path $work 'MarketMind-Backups'
    New-Item -ItemType Directory -Force -Path (Join-Path $ext 'PC1-volume-backup-2026-11-04') | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $ext 'PC1-volume-backup-2026-11-05.partial') | Out-Null
    Check (Test-ExternalCopy -External $ext -Day '2026-11-04' -Computer 'PC1') 'a verified external copy allows the delete'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-05' -Computer 'PC1')) 'an unfinished .partial copy keeps the day'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-03' -Computer 'PC1')) 'no copy keeps the day'
    Check (-not (Test-ExternalCopy -External $ext -Day '2026-11-04' -Computer 'PC2')) 'another PC''s copy does not count'
    Check (-not (Test-ExternalCopy -External '' -Day '2026-11-04' -Computer 'PC1')) 'no external setting keeps the day'
    Check (-not (Test-ExternalCopy -External 'Q:\MarketMind-Backups' -Day '2026-11-04' -Computer 'PC1')) 'a drive not attached keeps the day'
    $vc = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\Volume-Copy.ps1') -Raw
    Check ($vc -match 'if \(Test-ExternalCopy -External \$external -Day \$d\.Name\) \{ Remove-Item') 'the retention removes a day only behind Test-ExternalCopy'
    $spec = Get-Content -LiteralPath (Join-Path $PSScriptRoot '..\data-volumes.json') -Raw | ConvertFrom-Json
    Check ([string]$spec.after_close.external_copy -ne '') 'data-volumes.json names the external copy folder'
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures) { Write-Host "$failures FAILED"; exit 1 } else { Write-Host 'all passed'; exit 0 }
