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

# Second icon: "Update MarketMind" (git pull + deploy inside WSL + health).
$shell = New-Object -ComObject WScript.Shell
$lnk = $shell.CreateShortcut((Join-Path $Destination 'Update MarketMind.lnk'))
$lnk.TargetPath = Join-Path $root 'Update-MarketMind.cmd'
$lnk.WorkingDirectory = $root
$lnk.Description = 'Pull the latest MarketMind code and deploy it inside WSL'
$lnk.IconLocation = "$env:WINDIR\System32\shell32.dll,238"
$lnk.Save()
Write-Host "[OK] $(Join-Path $Destination 'Update MarketMind.lnk')" -ForegroundColor Green

# Third icon: "MarketMind Terminal" opens a Linux shell in the WSL distribution (no Windows Terminal profile needed).
$term = $shell.CreateShortcut((Join-Path $Destination 'MarketMind Terminal.lnk'))
$term.TargetPath = Join-Path $env:WINDIR 'System32\wsl.exe'
$term.Arguments = '-d Ubuntu-22.04 --cd ~'
$term.Description = 'Linux terminal inside WSL (marketmind health, marketmind incidents, mia doctor...)'
$term.Save()
Write-Host "[OK] $(Join-Path $Destination 'MarketMind Terminal.lnk')" -ForegroundColor Green

# Fourth icon: "Repair MarketMind" (GPU in WSL, WSL update, local AI, VS Code WSL extension, terminal profile, health).
$rep = $shell.CreateShortcut((Join-Path $Destination 'Repair MarketMind.lnk'))
$rep.TargetPath = Join-Path $root 'Repair-MarketMind.cmd'
$rep.WorkingDirectory = $root
$rep.Description = 'Check and repair this MarketMind machine'
$rep.IconLocation = "$env:WINDIR\System32\shell32.dll,316"
$rep.Save()
Write-Host "[OK] $(Join-Path $Destination 'Repair MarketMind.lnk')" -ForegroundColor Green

# Fifth to ninth icons: export / import / study a day's session for the after-market study (no WSL typing).
$icons = @(
  @('Export MarketMind Session', 'Export-MarketMind-Session.cmd', 'Export today''s session to Desktop\MarketMind-Sessions (for the study on another machine)', 45),
  @('Import MarketMind Session', 'Import-MarketMind-Session.cmd', 'Import a session file exported on another machine for the study', 46),
  # T-230: export if needed + import + aggregate report into evidence\sessions\ in one click.
  @('Study MarketMind Session', 'Study-MarketMind-Session.cmd', 'After the market: build today''s session study report for Claude to review', 22),
  # T-255: one click before the open: GO / NO-GO with reasons (read-only).
  @('Morning Check', 'Morning-Check.cmd', 'Before the open: GO / NO-GO for today''s session with reasons (changes nothing)', 144),
  # T-231: phone access on the home Wi-Fi only (login required); both ask for administrator.
  @('Enable Phone Access', 'Enable-Phone-Access.cmd', 'Open MIA from the phone on the home Wi-Fi (login screen; Private network only)', 17),
  @('Disable Phone Access', 'Disable-Phone-Access.cmd', 'Switch phone access off (removes the port proxy and the firewall rule)', 131),
  # 5 Oct 2026 ("handle everything via scripts"): every operational step is one icon; nobody types WSL commands.
  @('Status MarketMind', 'Status-MarketMind.cmd', 'Read-only: role, deployed commit, services, Kite, signal engine, last night, timers, disk', 23),
  @('Build MarketMind Data', 'Build-MarketMind-Data.cmd', 'After the close, logged in to Kite: build replay/backtest data (clears the readiness warnings; refused in market hours)', 8),
  @('Load F&O Ban List', 'Load-FNO-Ban-List.cmd', 'Get the NSE F&O ban list: tries NSE, otherwise opens Notepad to paste it', 70),
  @('Signal Engine Mode', 'Signal-Engine-Mode.cmd', 'Choose observe (safe) or submit (typed confirmation) for the signal engine on this machine', 21),
  @('Run Fault Drills', 'Run-Fault-Drills.cmd', 'After the close only: prove the self-healing (kill/stop/freeze services) and print PASS/FAIL with timings', 78))
foreach ($icon in $icons) {
  $sc = $shell.CreateShortcut((Join-Path $Destination "$($icon[0]).lnk"))
  $sc.TargetPath = Join-Path $root $icon[1]
  $sc.WorkingDirectory = $root
  $sc.Description = $icon[2]
  $sc.IconLocation = "$env:WINDIR\System32\shell32.dll,$($icon[3])"
  $sc.Save()
  Write-Host "[OK] $(Join-Path $Destination "$($icon[0]).lnk")" -ForegroundColor Green
}
