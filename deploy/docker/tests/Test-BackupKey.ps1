# T-1449: Get-MmBackupKey (DataVolumes.ps1) finds the environment's backup key file and turns it into a read-only mount
# plus data_backup.snapshot's --key-file, and returns $null while no key exists. Works only in a fresh temp folder with
# a test key file of dummy bytes; it never reads a real key.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-BackupKey.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\DataVolumes.ps1')
$base = Join-Path ([System.IO.Path]::GetTempPath()) ("mm-t1449-" + [guid]::NewGuid().ToString('N'))
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

try {
    New-Item -ItemType Directory -Path (Join-Path $base 'secrets') -Force | Out-Null
    Check ($null -eq (Get-MmBackupKey -DataRoot $base)) 'no key file: expected $null (the copy records encrypted:false)'

    $spec = (Get-MmVolumeSettings).BackupKey
    $keyFile = Join-Path $base ([string]$spec.file).Replace('/', '\')
    [System.IO.File]::WriteAllBytes($keyFile, [byte[]](1..32))
    $k = Get-MmBackupKey -DataRoot $base
    Check ($null -ne $k) 'key file present: expected the mount'
    if ($k) {
        $mountPath = (Resolve-Path -LiteralPath $keyFile).Path.Replace('\', '/')
        Check ($k.DockerArgs.Count -eq 2 -and $k.DockerArgs[0] -eq '-v') "DockerArgs: $($k.DockerArgs -join ' ')"
        Check ($k.DockerArgs[1] -eq "${mountPath}:$($spec.mount):ro") "the key is mounted read-only at its fixed path: $($k.DockerArgs[1])"
        Check (($k.ToolArgs -join ' ') -eq "--key-file $($spec.mount)") "ToolArgs: $($k.ToolArgs -join ' ')"
        Check (-not (($k | Out-String) -match '0102030405')) 'the key bytes never appear in the result'
    }
    New-Item -ItemType Directory -Path (Join-Path $base 'dir-only\secrets\backup-key') -Force | Out-Null
    Check ($null -eq (Get-MmBackupKey -DataRoot (Join-Path $base 'dir-only'))) 'a folder named like the key is not a key'
} finally {
    Remove-Item -LiteralPath $base -Recurse -Force -ErrorAction SilentlyContinue
}
if ($failures.Count) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'Test-BackupKey: all checks passed' -ForegroundColor Green
exit 0
