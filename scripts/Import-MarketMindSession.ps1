#Requires -Version 5.1
<#
.SYNOPSIS
  One click: pick a session file exported on another machine and import it for the after-market study. Runs
  `marketmind session import` inside WSL for you. The study goes to /var/lib/mia/study/<machine>-<date>/ and never
  touches this machine's own databases.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [string]$File = '', [switch]$Yes)
$ErrorActionPreference = 'Continue'
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }
Write-Host "`n  MarketMind session import`n" -ForegroundColor White
if (-not $File) {
  Add-Type -AssemblyName System.Windows.Forms
  $dialog = New-Object System.Windows.Forms.OpenFileDialog
  $dialog.Title = 'Pick the MarketMind session file (mia-<machine>-<date>-<time>.tgz or -latest.tgz)'
  $dialog.Filter = 'MarketMind session (*.tgz)|*.tgz'
  . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')                     # T-382: shared folder, both Windows accounts
  $start = Get-MmSharedDir 'Sessions'
  $dialog.InitialDirectory = $(if (Test-Path $start) { $start } else { [Environment]::GetFolderPath('Desktop') })
  if ($dialog.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { Write-Host '  Nothing picked.'; Done 1 }
  $File = $dialog.FileName
}
if (-not (Test-Path $File)) { Write-Host "  $File not found." -ForegroundColor Red; Done 1 }
$wslFile = (& wsl.exe -d $Distro wslpath -a ($File -replace '\\', '/')).Trim()
& wsl.exe -d $Distro -u root -- marketmind session import $wslFile
$code = $LASTEXITCODE
& wsl.exe -d $Distro -u root -- marketmind session list
if ($code -ne 0) { Write-Host "  Import failed (exit $code)." -ForegroundColor Red; Done $code }
Write-Host "`n  [OK] Imported. Tell Claude the study is ready." -ForegroundColor Green
Done 0
