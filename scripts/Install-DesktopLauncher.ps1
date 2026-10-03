#Requires -Version 5.1
<#
  Builds "MarketMind.exe" on the Desktop with the C# compiler that ships with Windows (no downloads).
  The exe runs scripts\Start-MarketMind.ps1 from this checkout. Re-run after moving the folder.
#>
[CmdletBinding()]
param([string]$Destination = [Environment]::GetFolderPath('Desktop'))
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { $csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe' }
if (-not (Test-Path $csc)) { throw '.NET Framework 4 C# compiler not found (it ships with Windows 10/11).' }
$tmp = Join-Path $env:TEMP 'MarketMindLauncher.cs'
(Get-Content (Join-Path $root 'tools\launcher\MarketMindLauncher.cs') -Raw).Replace('__ROOT_PATH__', $root.Replace('"', '""')) |
  Set-Content -Path $tmp -Encoding UTF8
$exe = Join-Path $Destination 'MarketMind.exe'
& $csc /nologo /target:winexe /optimize+ "/out:$exe" /reference:System.Windows.Forms.dll $tmp
if ($LASTEXITCODE -ne 0) { throw "Compilation failed ($LASTEXITCODE)." }
Remove-Item $tmp -Force
Write-Host "[OK] $exe -> $root\scripts\Start-MarketMind.ps1" -ForegroundColor Green
