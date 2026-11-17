# Review 17 Nov 2026: Mirror-Archive.ps1 also mirrors the NSE bhavcopy inbox (local-data\bhavcopy-inbox, the only source
# of the F&O end-of-day store; no backup copied it). Temp folders only (never the machine's inbox, outbox or E:): the
# inbox gets a manifest.json (size, write time, SHA-256 per file) and, after every file's hash matched on the drive, the
# receipt mirrored.json naming that manifest; an unchanged inbox is not copied again, a new file is copied alone, a
# drive copy that does not match is copied again; nothing on D: is deleted or changed (only the two files at its root),
# and a file gone from D: stays on the drive. A run that names -Outbox mirrors no inbox unless it names -Inbox.
# Old code: no inbox step at all. Run: powershell -ExecutionPolicy Bypass -File deploy\docker\tests\Test-MirrorInbox.ps1
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..\..')).Path
$script = Join-Path $root 'deploy\docker\Mirror-Archive.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ("mirror-inbox-test-" + [guid]::NewGuid().ToString('N'))
$failures = 0
function Check($ok, $what) { if ($ok) { Write-Host "ok   $what" } else { Write-Host "FAIL $what"; $script:failures++ } }
function Put($path, $text) {
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
    Set-Content -LiteralPath $path -Value $text -Encoding ascii -NoNewline
}
function Hash($path) { (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower() }
function Status($outbox) { Get-Content -LiteralPath (Join-Path $outbox 'mirror_status.json') -Raw | ConvertFrom-Json }
function Receipt($dir) {
    $p = Join-Path $dir 'mirrored.json'
    if (Test-Path -LiteralPath $p) { return (Get-Content -LiteralPath $p -Raw | ConvertFrom-Json) }
    return $null
}
function Mirror($outbox, $inbox, $target) {
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $script, '-Outbox', $outbox, '-Target', $target)
    if ($inbox) { $a += @('-Inbox', $inbox) }
    & powershell @a | Out-Null
    return $LASTEXITCODE
}
try {
    $outbox = Join-Path $work 'outbox'; $inbox = Join-Path $work 'bhavcopy-inbox'; $target = Join-Path $work 'target'
    New-Item -ItemType Directory -Force -Path $outbox | Out-Null
    Put (Join-Path $inbox 'fo\fo01JAN2024bhav.csv.zip') 'fo one'
    Put (Join-Path $inbox 'fo\BhavCopy_NSE_FO_0_0_0_20241108_F_0000.csv.zip') 'fo two'
    Put (Join-Path $inbox 'cm\cm01JAN2024bhav.csv.zip') 'cm one'
    Put (Join-Path $inbox 'fo-fetch.log') 'fetched'
    $before = @{}; Get-ChildItem -LiteralPath $inbox -File -Recurse | ForEach-Object { $before[$_.FullName] = Hash $_.FullName }
    $mirror = Join-Path $target 'bhavcopy-inbox'

    $code = Mirror $outbox $inbox $target
    $s = Status $outbox
    Check ($code -eq 0 -and $s.state -eq 'OK') "the first run passes (exit $code, $($s.state): $($s.note))"
    Check ($s.inbox.state -eq 'OK' -and $s.inbox.copied -eq 4 -and $s.inbox.files -eq 4) "the status counts the inbox: $($s.inbox | ConvertTo-Json -Compress)"
    $m = Get-Content -LiteralPath (Join-Path $inbox 'manifest.json') -Raw | ConvertFrom-Json
    $zip = @($m.files | Where-Object { $_.file -eq 'fo/fo01JAN2024bhav.csv.zip' })
    Check ($m.schema -eq 'mm.folder_manifest.v1' -and @($m.files).Count -eq 4 -and $zip.Count -eq 1 -and $zip[0].sha256 -eq (Hash (Join-Path $inbox 'fo\fo01JAN2024bhav.csv.zip'))) 'the inbox manifest lists every file with its SHA-256'
    Check ((Hash (Join-Path $mirror 'fo\fo01JAN2024bhav.csv.zip')) -eq $zip[0].sha256 -and (Test-Path (Join-Path $mirror 'cm\cm01JAN2024bhav.csv.zip')) -and (Test-Path (Join-Path $mirror 'manifest.json'))) 'every file and the manifest are on the drive'
    $r = Receipt $inbox
    Check ($r -and $r.verified -eq $true -and $r.schema -eq 'mm.archive_mirror.v1' -and $r.manifest_sha256 -eq (Hash (Join-Path $inbox 'manifest.json'))) 'the receipt names the manifest, as an archive day''s does'
    Check (-not (Test-Path (Join-Path $mirror 'mirrored.json'))) 'the receipt stays on D:'
    $kept = @($before.Keys | Where-Object { -not (Test-Path -LiteralPath $_) -or (Hash $_) -ne $before[$_] })
    Check (-not $kept.Count -and @(Get-ChildItem -LiteralPath $inbox -File -Recurse).Count -eq 6) 'nothing on D: changed: the inbox files plus the manifest and the receipt'

    # unchanged: nothing copied again
    $drivePath = Join-Path $mirror 'fo\fo01JAN2024bhav.csv.zip'
    (Get-Item -LiteralPath $drivePath).LastWriteTimeUtc = [datetime]'2001-01-01'
    $code = Mirror $outbox $inbox $target
    $s = Status $outbox
    Check ($code -eq 0 -and $s.inbox.state -eq 'MIRRORED' -and $s.inbox.copied -eq 0) "an unchanged inbox is not copied again ($($s.inbox.state))"
    Check ((Get-Item -LiteralPath $drivePath).LastWriteTimeUtc -eq [datetime]'2001-01-01') 'the drive copy was not touched'

    # a new session's file: copied alone; a drive copy that no longer matches: copied again
    Put (Join-Path $inbox 'fo\BhavCopy_NSE_FO_0_0_0_20241111_F_0000.csv.zip') 'fo three'
    Put (Join-Path $mirror 'cm\cm01JAN2024bhav.csv.zip') 'damaged'
    $code = Mirror $outbox $inbox $target
    $s = Status $outbox
    Check ($code -eq 0 -and $s.inbox.state -eq 'OK' -and $s.inbox.copied -eq 2 -and $s.inbox.files -eq 5) "the new file and the damaged copy are copied, nothing else ($($s.inbox | ConvertTo-Json -Compress))"
    Check ((Get-Item -LiteralPath $drivePath).LastWriteTimeUtc -eq [datetime]'2001-01-01') 'a matching drive copy is left as it is'
    Check ((Hash (Join-Path $mirror 'cm\cm01JAN2024bhav.csv.zip')) -eq (Hash (Join-Path $inbox 'cm\cm01JAN2024bhav.csv.zip'))) 'the damaged copy matches again'
    Check ((Receipt $inbox).manifest_sha256 -eq (Hash (Join-Path $inbox 'manifest.json'))) 'the receipt names the new manifest'

    # a file gone from D: stays on the drive; a missing drive leaves the inbox waiting with no new receipt
    Remove-Item -LiteralPath (Join-Path $inbox 'fo-fetch.log')
    $old = (Receipt $inbox).manifest_sha256
    $code = Mirror $outbox $inbox 'Q:\no-such-drive\archive'
    $s = Status $outbox
    Check ($code -eq 0 -and $s.inbox.state -eq 'TARGET_MISSING' -and (Receipt $inbox).manifest_sha256 -eq $old) "a missing drive leaves the inbox waiting ($($s.inbox.state))"
    $code = Mirror $outbox $inbox $target
    Check ($code -eq 0 -and (Test-Path (Join-Path $mirror 'fo-fetch.log')) -and (Status $outbox).inbox.state -eq 'OK') 'a file gone from D: is never removed from the drive'

    # a test run that names -Outbox only never looks at an inbox
    $code = Mirror $outbox '' $target
    Check ($code -eq 0 -and (Status $outbox).inbox.state -eq 'NO_INBOX') 'no -Inbox with -Outbox: no inbox mirrored'
} finally {
    if (Test-Path -LiteralPath $work) { Remove-Item -LiteralPath $work -Recurse -Force }
}
if ($failures) { Write-Host "$failures check(s) FAILED"; exit 1 }
Write-Host 'Mirror-Archive bhavcopy inbox: all checks passed'
