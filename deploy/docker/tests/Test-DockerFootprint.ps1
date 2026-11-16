# T-1083: the Docker numbers the daily cleanup records (build cache, images, volumes, VM memory, disk file vs data).
# Fixture lines only (the 24 Oct 12:44 measurement of this PC); no docker runs.
# Run: powershell -NoProfile -ExecutionPolicy Bypass -File deploy\docker\tests\Test-DockerFootprint.ps1
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\DockerFootprint.ps1')
$failures = @()
function Check([bool]$Condition, [string]$Message) { if (-not $Condition) { $script:failures += $Message } }

$df = @('Images|7.982GB|3.01GB (37%)', 'Containers|872.4kB|0B (0%)', 'Local Volumes|11.93GB|3.712GB (31%)', 'Build Cache|2.79GB|0B')
$mem = @('MemTotal:       14680064 kB', 'MemFree:         1048576 kB', 'MemAvailable:    9437184 kB')
$f = Get-MmDockerFootprint -DfLines $df -MemInfo $mem -VhdxBytes 61.9e9
Check ($f.build_cache_gb -eq 2.79 -and $f.images_gb -eq 7.98 -and $f.images_reclaimable_gb -eq 3.01 -and $f.volumes_gb -eq 11.93) "df: $($f | ConvertTo-Json -Compress)"
Check ($f.held_gb -eq 22.7) "held: $($f.held_gb)"
Check ($f.vhdx_gb -eq 61.9 -and $f.vhdx_slack_gb -eq 39.2) "vhdx: $($f.vhdx_gb) slack $($f.vhdx_slack_gb)"
Check ($f.vm_mem_total_gb -eq 14 -and $f.vm_mem_available_gb -eq 9) "memory: $($f.vm_mem_total_gb) / $($f.vm_mem_available_gb)"
Check ($f.line -match 'owner step' -and $f.line -match 'VM memory 9 of 14 GB') "line: $($f.line)"
Check ((ConvertTo-MmGB '872.4kB') -eq 0) 'kB rounds to 0 GB'
Check ($null -eq (ConvertTo-MmGB 'n/a')) 'unknown size -> $null, never 0'

# T-2987: the build cache's part shared with kept images is counted once (under Images), not twice
$s = Get-MmDockerFootprint -DfLines $df -MemInfo $mem -VhdxBytes 61.9e9 -CacheDuLines @('Shared:   2.29GB', 'Private:  500MB')
Check ($s.build_cache_shared_gb -eq 2.29 -and $s.held_gb -eq 20.41 -and $s.vhdx_slack_gb -eq 41.49) "shared counted once: $($s | ConvertTo-Json -Compress)"
Check ($null -eq $f.build_cache_shared_gb) "no buildx split: shared unknown, df total kept: $($f.build_cache_shared_gb)"

# no memory reading: the numbers are missing (null), not invented
$g = Get-MmDockerFootprint -DfLines $df -MemInfo @() -VhdxBytes 1e9
Check ($g.vhdx_slack_gb -eq 0) "a disk file smaller than its data never shows negative slack: $($g.vhdx_slack_gb)"
Check ($null -eq $g.vm_mem_total_gb -and $g.line -notmatch 'VM memory') "no meminfo: $($g.line)"

# T-3340: the WSL Ubuntu disk file against the data df counts inside it (6 Nov: 72 GB file for 16 GB)
$w = Get-MmWslDiskFootprint -VhdxBytes 72.04e9 -UsedBytes 16.31e9
Check ($w.vhdx_gb -eq 72.04 -and $w.held_gb -eq 16.31 -and $w.vhdx_slack_gb -eq 55.73) "wsl: $($w | ConvertTo-Json -Compress)"
Check ($w.line -eq 'WSL: disk file 72.04 GB on D: for 16.31 GB of data (55.73 GB the weekly compact gives back)') "wsl line: $($w.line)"
$sp = Get-MmWslDiskFootprint -VhdxBytes 39.63e9 -UsedBytes 27.47e9 -Sparse $true
Check ($sp.sparse -and $sp.line -like '*12.16 GB a sparse disk gives back after a trim inside WSL)') "wsl sparse line: $($sp.line)"

# T-3086: a sparse file counts the bytes it takes on the drive, not its logical Length (16 Nov: ext4.vhdx 59.8 vs 39.6 GB)
$tmp = Join-Path ([IO.Path]::GetTempPath()) ("mm-sparse-" + [guid]::NewGuid().ToString('N') + '.bin')
try {
    New-Item -ItemType File -Path $tmp | Out-Null
    & fsutil sparse setflag $tmp | Out-Null
    $fs = [IO.File]::Open($tmp, 'Open', 'ReadWrite'); $fs.SetLength(64MB); $fs.Close()
    Check ((Get-Item -LiteralPath $tmp).Length -eq 64MB -and (Get-MmFileBytesOnDisk $tmp) -lt 1MB) "sparse on-disk bytes: $(Get-MmFileBytesOnDisk $tmp)"
    $plain = "$tmp.plain"; [IO.File]::WriteAllBytes($plain, (New-Object byte[] 8192))
    Check ((Get-MmFileBytesOnDisk $plain) -eq 8192) "ordinary file on-disk bytes = Length: $(Get-MmFileBytesOnDisk $plain)"
} finally { Remove-Item -LiteralPath $tmp, "$tmp.plain" -Force -ErrorAction SilentlyContinue }
$u = Get-MmWslDiskFootprint -VhdxBytes 10e9 -UsedBytes 12e9
Check ($u.vhdx_slack_gb -eq 0) "wsl: a file smaller than its data never shows negative slack: $($u.vhdx_slack_gb)"
$n = Get-MmWslDiskFootprint -VhdxBytes 10e9 -UsedBytes $null -Distro 'MarketMind-No-Such-Distro'
Check ($null -eq $n.held_gb -and $null -eq $n.vhdx_slack_gb -and $n.line -match 'data not measured') "wsl unmeasured: $($n.line)"

if ($failures) { $failures | ForEach-Object { Write-Host "FAIL: $_" -ForegroundColor Red }; exit 1 }
Write-Host 'PASS: the daily cleanup records Docker build cache, images, volumes, VM memory and the disk-file gap'
exit 0
