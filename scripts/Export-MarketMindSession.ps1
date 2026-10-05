#Requires -Version 5.1
<#
.SYNOPSIS
  One click: export today's MarketMind session (decisions, ideas, approvals, Operations, Tracker incl. personal
  trades, recorder, Insight archive, batch state, incidents, service logs) to Desktop\MarketMind-Sessions\ so it
  can be studied on another machine. Runs `marketmind session export` inside WSL for you.
  Never includes .env, token or credential files. The file DOES contain your account and trade data: keep it
  between your own machines; never share or commit it.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [string]$Date = '', [switch]$Yes)
$ErrorActionPreference = 'Continue'
function Done($code) { Write-Host ''; if (-not $Yes) { [void](Read-Host 'Press Enter to close') }; exit $code }
$ist = [TimeZoneInfo]::ConvertTimeBySystemTimeZoneId([DateTime]::UtcNow, 'India Standard Time')
if (-not $Date) { $Date = $ist.ToString('yyyy-MM-dd') }
Write-Host "`n  MarketMind session export ($Date)`n" -ForegroundColor White
if ($Date -eq $ist.ToString('yyyy-MM-dd') -and $ist.DayOfWeek -notin 'Saturday', 'Sunday' -and $ist.TimeOfDay -lt [TimeSpan]'15:50') {
  Write-Host '  The session is not over yet (archives are written after 15:50 IST). Export anyway? (y/N)' -ForegroundColor Yellow
  if (-not $Yes -and (Read-Host) -notmatch '^[yY]') { Done 1 }
}
$folder = Join-Path ([Environment]::GetFolderPath('Desktop')) 'MarketMind-Sessions'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
$name = "mia-$($env:COMPUTERNAME.ToLower())-$Date.tgz"
$file = Join-Path $folder $name
if (Test-Path $file) { Write-Host "  $file already exists; delete it first to export again." -ForegroundColor Yellow; Done 1 }
$wslFile = (& wsl.exe -d $Distro wslpath -a ($file -replace '\\', '/')).Trim()   # wsl.exe drops backslashes
& wsl.exe -d $Distro -u root -- marketmind session export --date $Date $wslFile
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $file)) { Write-Host "  Export failed (exit $LASTEXITCODE). Send this window's text to the developers." -ForegroundColor Red; Done 1 }
Write-Host "`n  [OK] $file ($([math]::Round((Get-Item $file).Length / 1MB, 1)) MB)" -ForegroundColor Green
Write-Host '  Copy this file to the other machine (USB stick or network share), then double-click' -ForegroundColor Cyan
Write-Host '  "Import MarketMind Session" there and pick the file. Nothing needs to be pushed to GitHub.' -ForegroundColor Cyan
Start-Process explorer.exe "/select,`"$file`""
Done 0
