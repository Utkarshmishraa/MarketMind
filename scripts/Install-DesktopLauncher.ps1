#Requires -Version 5.1
<#
  T-343 (one launcher): the desktop carries ONLY four icons: MarketMind (launch + registers everything), MarketMind Update,
  MarketMind Repair, MarketMind Tools (menu: morning check, study session, phone access, ban list, engine mode, status,
  build data, fault drills). The individual .cmd files stay in the repo (the Tools menu runs them); old desktop shortcuts
  that point into this folder are removed, nothing else is ever deleted.
  Builds "MarketMind.exe" on the Desktop with the C# compiler that ships with Windows (no downloads).
  The exe runs scripts\Start-MarketMind.ps1 from this checkout. Re-run after moving the folder.
#>
[CmdletBinding()]
param([string]$Destination = [Environment]::GetFolderPath('Desktop'))
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')
# T-382: shared data folder for both Windows accounts. Repair MarketMind runs this script elevated, so this is the step
# that grants BUILTIN\Users Modify on C:\ProgramData\MarketMind once; non-elevated runs only create the folder.
try { . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1'); [void](Initialize-MmSharedDir) } catch { }
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe' }
if (-not (Test-Path $csc)) { throw '.NET Framework 4 C# compiler not found (it ships with Windows 10/11).' }
$tmp = Join-Path $env:TEMP 'MarketMindLauncher.cs'
(Get-Content (Join-Path $root 'tools\launcher\MarketMindLauncher.cs') -Raw).Replace('__ROOT_PATH__', $root.Replace('"', '""')) |
  Set-Content -Path $tmp -Encoding UTF8
$exe = Join-Path $Destination 'MarketMind.exe'
& $csc /nologo /target:winexe /optimize+ "/out:$exe" /reference:System.Windows.Forms.dll $tmp
# The exe is locked while it is the icon that started this run: keep the existing one (same launcher script) instead of failing.
if ($LASTEXITCODE -ne 0) { if (Test-Path $exe) { Write-Host "[--] $exe is in use; kept as is" -ForegroundColor Gray } else { throw "Compilation failed ($LASTEXITCODE)." } }
Remove-Item $tmp -Force
Write-Host "[OK] $exe -> $root\scripts\Start-MarketMind.ps1" -ForegroundColor Green

$shell = New-Object -ComObject WScript.Shell
$icons = @(
  @('MarketMind Update', 'Update-MarketMind.cmd', 'Pull the latest MarketMind code and deploy it inside WSL (outside market hours)', 238),
  @('MarketMind Repair', 'Repair-MarketMind.cmd', 'Check and repair this MarketMind machine', 316),
  @('MarketMind Tools', 'MarketMind-Tools.cmd', 'Menu: Morning Check, Study session, Phone access, F&O ban list, Signal engine mode, Status, Build data, Fault drills', 21))
$keep = @('MarketMind Update.lnk', 'MarketMind Repair.lnk', 'MarketMind Tools.lnk')
foreach ($icon in $icons) {
  $sc = $shell.CreateShortcut((Join-Path $Destination "$($icon[0]).lnk"))
  $sc.TargetPath = Join-Path $root $icon[1]
  $sc.WorkingDirectory = $root
  $sc.Description = $icon[2]
  $sc.IconLocation = "$env:WINDIR\System32\shell32.dll,$($icon[3])"
  $sc.Save()
  Write-Host "[OK] $(Join-Path $Destination "$($icon[0]).lnk")" -ForegroundColor Green
}
# Old per-task icons (Update MarketMind, Repair MarketMind, Morning Check, Export/Import/Study, Phone Access, Status, ...) are now
# in MarketMind Tools. Only shortcuts that point into this folder are removed.
foreach ($n in (Remove-MmStaleShortcuts -Root $root -Destination $Destination -Keep $keep)) { Write-Host "[--] removed old icon $n (now in MarketMind Tools)" -ForegroundColor Gray }
