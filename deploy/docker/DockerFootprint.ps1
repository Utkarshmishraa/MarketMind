#Requires -Version 5.1
<#
.SYNOPSIS
  T-1083 (owner 19 Oct: "docker is something we need to track and cleanup"): the Docker numbers the daily cleanup
  records in local-data\cleanup\cleanup.jsonl (key "docker") after it ran, so the 23:30 run leaves the morning's
  starting point on record: build cache, images, volumes, the Docker VM's memory and the size of Docker's disk file
  against what it holds. The disk file (docker_data.vhdx) never shrinks when images or cache are removed; the gap
  ("vhdx_slack_gb") is only returned by compacting it with Docker stopped and admin rights, an owner step that is
  reported here, never run. Read-only: docker system df, one throwaway no-network container reading /proc/meminfo
  (the VM's, not the container's), and the file size. Dot-source this file; nothing runs on load.
  -DfLines / -MemInfo / -VhdxBytes exist for deploy\docker\tests\Test-DockerFootprint.ps1.
#>

function ConvertTo-MmGB([string]$Size) {
    # docker system df sizes: "7.982GB", "872.4kB", "0B", "11.93GB"
    if ($Size -notmatch '^\s*([\d.]+)\s*([kMGT]?B)\s*$') { return $null }
    $mult = @{ 'B' = 1e-9; 'kB' = 1e-6; 'MB' = 1e-3; 'GB' = 1; 'TB' = 1e3 }[$Matches[2]]
    return [math]::Round([double]$Matches[1] * $mult, 2)
}

function Get-MmDockerVhdx {
    # Docker Desktop's data disk: <CustomWslDistroDir>\disk\docker_data.vhdx (settings-store.json), else the default
    $dir = $null
    $store = Join-Path $env:APPDATA 'Docker\settings-store.json'
    try { $dir = (Get-Content -LiteralPath $store -Raw | ConvertFrom-Json).CustomWslDistroDir } catch { $dir = $null }
    if (-not $dir) { $dir = Join-Path $env:LOCALAPPDATA 'Docker\wsl' }
    $file = Join-Path $dir 'disk\docker_data.vhdx'
    if (Test-Path -LiteralPath $file) { return Get-Item -LiteralPath $file }
    return $null
}

function Get-MmDockerFootprint {
    param([string[]]$DfLines = $null, [string[]]$MemInfo = $null, $VhdxBytes = $null, [string]$Image = '')
    if ($null -eq $DfLines) { $DfLines = @(& docker system df --format '{{.Type}}|{{.Size}}|{{.Reclaimable}}' 2>$null) }
    $df = @{}
    foreach ($line in $DfLines) {
        $type, $size, $reclaim = "$line" -split '\|', 3
        $df[$type] = @{ size = (ConvertTo-MmGB $size); reclaimable = (ConvertTo-MmGB (("$reclaim" -split ' ')[0])) }
    }
    if ($null -eq $MemInfo -and $Image) { $MemInfo = @(& docker run --rm --network none $Image cat /proc/meminfo 2>$null) }
    $mem = @{}
    foreach ($line in @($MemInfo)) { if ("$line" -match '^(MemTotal|MemAvailable):\s+(\d+) kB') { $mem[$Matches[1]] = [math]::Round([double]$Matches[2] / 1MB, 2) } }
    if ($null -eq $VhdxBytes) { $v = Get-MmDockerVhdx; if ($v) { $VhdxBytes = $v.Length } }
    $held = 0.0
    foreach ($t in 'Images', 'Containers', 'Local Volumes', 'Build Cache') { if ($df[$t] -and $null -ne $df[$t].size) { $held += $df[$t].size } }
    $vhdx = if ($null -ne $VhdxBytes) { [math]::Round([double]$VhdxBytes / 1e9, 2) } else { $null }
    $out = [ordered]@{
        build_cache_gb = $df['Build Cache'].size; images_gb = $df['Images'].size; images_reclaimable_gb = $df['Images'].reclaimable
        volumes_gb = $df['Local Volumes'].size; held_gb = [math]::Round($held, 2)
        vhdx_gb = $vhdx; vhdx_slack_gb = $(if ($null -ne $vhdx) { [math]::Round([math]::Max([double]0, [double]($vhdx - $held)), 2) } else { $null })
        vm_mem_total_gb = $mem['MemTotal']; vm_mem_available_gb = $mem['MemAvailable']
    }
    $parts = @("build cache $($out.build_cache_gb) GB, images $($out.images_gb) GB, volumes $($out.volumes_gb) GB")
    if ($null -ne $vhdx) { $parts += "disk file $vhdx GB for $($out.held_gb) GB of data ($($out.vhdx_slack_gb) GB only a compaction with Docker stopped returns: owner step)" }
    if ($mem['MemTotal']) { $parts += "VM memory $($mem['MemAvailable']) of $($mem['MemTotal']) GB available" }
    $out['line'] = 'DOCKER: ' + ($parts -join '; ')
    return $out
}
