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
    param([string[]]$DfLines = $null, [string[]]$MemInfo = $null, $VhdxBytes = $null, [string]$Image = '', [string[]]$CacheDuLines = $null)
    $fixture = $null -ne $DfLines
    if ($null -eq $DfLines) { $DfLines = @(& docker system df --format '{{.Type}}|{{.Size}}|{{.Reclaimable}}' 2>$null) }
    $df = @{}
    foreach ($line in $DfLines) {
        $type, $size, $reclaim = "$line" -split '\|', 3
        $df[$type] = @{ size = (ConvertTo-MmGB $size); reclaimable = (ConvertTo-MmGB (("$reclaim" -split ' ')[0])) }
    }
    if ($null -eq $MemInfo -and $Image) { $MemInfo = @(& docker run --rm --network none $Image cat /proc/meminfo 2>$null) }
    $mem = @{}
    foreach ($line in @($MemInfo)) { if ("$line" -match '^(MemTotal|MemAvailable):\s+(\d+) kB') { $mem[$Matches[1]] = [math]::Round([double]$Matches[2] / 1MB, 2) } }
    if ($null -eq $VhdxBytes) { $v = Get-MmDockerVhdx; if ($v) { $VhdxBytes = Get-MmFileBytesOnDisk $v.FullName } }   # T-3086: bytes on D:
    $held = 0.0
    foreach ($t in 'Images', 'Containers', 'Local Volumes', 'Build Cache') { if ($df[$t] -and $null -ne $df[$t].size) { $held += $df[$t].size } }
    # T-2987: the build cache's Shared part is kept images' layers, already counted under Images; counted twice it
    # hid 8 GB of the disk file's slack (16 Nov: 65.1 GB "data" for 57 GB)
    . (Join-Path $PSScriptRoot 'BuildCache.ps1')
    if ($null -eq $CacheDuLines -and $fixture) { $CacheDuLines = @() }   # fixture df lines: never ask the real docker
    $split = Get-MmBuildCacheSplit -DuLines $CacheDuLines
    $shared = if ($null -ne $split) { [math]::Round($split.Shared / 1e9, 2) } else { $null }
    if ($null -ne $shared) { $held = [math]::Max([double]0, $held - $shared) }
    $vhdx = if ($null -ne $VhdxBytes) { [math]::Round([double]$VhdxBytes / 1e9, 2) } else { $null }
    $out = [ordered]@{
        build_cache_gb = $df['Build Cache'].size; build_cache_shared_gb = $shared; images_gb = $df['Images'].size; images_reclaimable_gb = $df['Images'].reclaimable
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

function Get-MmFileBytesOnDisk([string]$Path) {
    # T-3086 (16 Nov: ext4.vhdx Length 59.8 GB, 39.6 GB on D:): a sparse file's Length is its logical size; what it
    # takes on the drive is GetCompressedFileSizeW (allocated clusters; equals Length for an ordinary file). Read-only.
    if (-not ('MarketMind.FileAlloc' -as [type])) {
        Add-Type -Namespace MarketMind -Name FileAlloc -MemberDefinition '[DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)] public static extern uint GetCompressedFileSizeW(string name, out uint high);'
    }
    $high = [uint32]0
    $low = [MarketMind.FileAlloc]::GetCompressedFileSizeW($Path, [ref]$high)
    if ($low -eq [uint32]::MaxValue -and [Runtime.InteropServices.Marshal]::GetLastWin32Error() -ne 0) { return (Get-Item -LiteralPath $Path -Force).Length }
    return ([uint64]$high -shl 32) + [uint64]$low
}

function Get-MmWslVhdx([string]$Distro = 'Ubuntu-22.04') {
    # T-3340: the distro's disk file: <BasePath>\ext4.vhdx from its Lxss registry entry (read-only), else Compact-Disks' path
    $base = $null
    try {
        $base = (Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss' -ErrorAction Stop |
            ForEach-Object { Get-ItemProperty $_.PSPath } | Where-Object { $_.DistributionName -eq $Distro } |
            Select-Object -First 1).BasePath
    } catch { $base = $null }
    if (-not $base) { $base = "D:\WSL\$Distro" }
    $file = Join-Path ($base -replace '^\\\\\?\\', '') 'ext4.vhdx'
    if (Test-Path -LiteralPath $file) { return Get-Item -LiteralPath $file }
    return $null
}

function Get-MmWslDiskFootprint {
    # T-3340: the WSL Ubuntu disk file (ext4.vhdx) against the data df counts inside it, recorded beside Docker's
    # (cleanup.jsonl key "wsl"). Like Docker's file it never shrinks by itself; the gap comes back only with the weekly
    # compact (Compact-Disks.ps1). Read-only: the file size and one df. -VhdxBytes / -UsedBytes are for the tests.
    param($VhdxBytes = $null, $UsedBytes = $null, [string]$Distro = 'Ubuntu-22.04', $Sparse = $null)
    # T-3086: the bytes the file takes on D: (Ubuntu's disk is sparse since 6 Nov: Length overstated it by 20 GB)
    if ($null -eq $VhdxBytes) {
        $v = Get-MmWslVhdx $Distro
        if ($v) { $VhdxBytes = Get-MmFileBytesOnDisk $v.FullName; $Sparse = [bool]($v.Attributes -band [IO.FileAttributes]::SparseFile) }
    }
    if ($null -eq $UsedBytes -and $null -ne $VhdxBytes) {
        $lines = @(& wsl.exe -d $Distro -u root -- df -B1 --output=used / 2>$null)
        $num = $lines | Where-Object { "$_".Trim() -match '^\d+$' } | Select-Object -Last 1
        if ($num) { $UsedBytes = [double]"$num".Trim() }
    }
    $vhdx = if ($null -ne $VhdxBytes) { [math]::Round([double]$VhdxBytes / 1e9, 2) } else { $null }
    $held = if ($null -ne $UsedBytes) { [math]::Round([double]$UsedBytes / 1e9, 2) } else { $null }
    $slack = if ($null -ne $vhdx -and $null -ne $held) { [math]::Round([math]::Max([double]0, $vhdx - $held), 2) } else { $null }
    $out = [ordered]@{ vhdx_gb = $vhdx; held_gb = $held; vhdx_slack_gb = $slack; sparse = $Sparse }
    # a sparse disk is skipped by the compact (the disk tool cannot attach a sparse file, T-3648): its freed blocks go back after a trim inside WSL
    $gives = if ($Sparse) { 'a sparse disk gives back after a trim inside WSL' } else { 'the weekly compact gives back' }
    $out['line'] = if ($null -eq $vhdx) { "WSL: no $Distro disk file found" }
        elseif ($null -eq $held) { "WSL: disk file $vhdx GB on D:; data not measured (distro did not answer)" }
        else { "WSL: disk file $vhdx GB on D: for $held GB of data ($slack GB $gives)" }
    return $out
}
