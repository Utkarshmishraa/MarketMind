#Requires -Version 5.1
<#
  MarketMind Tools (T-343): ONE menu for every small operation, so the desktop needs one icon instead of a dozen.
  Interactive: numbered choices.   Direct: MarketMind-Tools.ps1 -Name morning|study|export|import|lan-on|lan-off|lan-diagnose|lan-devices|phone-on|phone-off|remote-on|remote-off|ban-list|engine|status|data|drills|crash
  Each entry just runs the existing launcher .cmd of the repo root (they keep working on their own).  -List prints the table.
#>
[CmdletBinding()]
param([string]$Name = '', [switch]$List, [string[]]$ToolArgs = @())
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$host.UI.RawUI.WindowTitle = 'MarketMind Tools'
# key, menu label, cmd file in the repo root
$tools = @(
  @('morning',   'Morning Check (GO / NO-GO before the open, read-only)',        'Morning-Check.cmd'),
  @('study',     'Study session (export + import + report, after the close)',    'Study-MarketMind-Session.cmd'),
  @('export',    'Export today''s session (to move to another machine)',         'Export-MarketMind-Session.cmd'),
  @('import',    'Import a session file from another machine',                   'Import-MarketMind-Session.cmd'),
  @('lan-on',    'LAN access ON (phone / other PC at home, read-only, login)',    'Enable-LAN-Access.cmd'),
  @('lan-off',   'LAN access OFF (removes proxy + firewall rule, verifies)',     'Disable-LAN-Access.cmd'),
  @('lan-diagnose','LAN access diagnosis (read-only, writes a report file)',     'Diagnose-LAN-Access.cmd'),
  @('lan-devices','LAN access devices (allow / revoke phone, other PC by IP)',   'Enable-LAN-Access.cmd', '-ManageDevices'),
  @('phone-on',  'Phone access ON (old name of LAN access ON)',                  'Enable-Phone-Access.cmd'),
  @('phone-off', 'Phone access OFF (old name of LAN access OFF)',                'Disable-Phone-Access.cmd'),
  @('remote-on', 'Remote access ON (anywhere, private Tailscale, login required)', 'Enable-Remote-Access.cmd'),
  @('remote-off','Remote access OFF',                                             'Disable-Remote-Access.cmd'),
  @('ban-list',  'Load F&O ban list',                                            'Load-FNO-Ban-List.cmd'),
  @('engine',    'Signal engine mode (observe / submit)',                        'Signal-Engine-Mode.cmd'),
  @('status',    'Status (role, release, services, timers, disk; read-only)',    'Status-MarketMind.cmd'),
  @('data',      'Build data (after the close, Kite logged in)',                 'Build-MarketMind-Data.cmd'),
  @('drills',    'Run fault drills (after the close only)',                      'Run-Fault-Drills.cmd'),
  @('crash',     'Crash report (after a crash; read-only, paste it back)',       'Crash-Report.cmd'))

function Invoke-MmTool([string]$Key) {
  $t = $tools | Where-Object { $_[0] -eq $Key -or $_[2] -eq $Key } | Select-Object -First 1
  if (-not $t) { Write-Host "Unknown tool '$Key'. Names: $(($tools | ForEach-Object { $_[0] }) -join ', ')" -ForegroundColor Red; return 2 }
  $file = Join-Path $root $t[2]
  if (-not (Test-Path $file)) { Write-Host "Missing $($t[2]) in $root" -ForegroundColor Red; return 2 }
  $extra = @(); if ($t.Count -ge 4) { $extra += $t[3] }   # T-380: fixed arguments of an entry (lan-devices)
  & cmd.exe /c "`"$file`" $((@($extra) + @($ToolArgs)) -join ' ')"
  return $LASTEXITCODE
}

if ($List) { $i = 1; foreach ($t in $tools) { '{0,2}  {1,-12} {2}' -f $i, $t[0], $t[1]; $i++ }; exit 0 }
if ($Name) { exit (Invoke-MmTool $Name) }
while ($true) {
  Clear-Host
  Write-Host "`n  MarketMind Tools`n" -ForegroundColor White
  $i = 1; foreach ($t in $tools) { Write-Host ('   {0,2}. {1}' -f $i, $t[1]); $i++ }
  Write-Host '    0. Close'
  $pick = (Read-Host "`n  Choose a number").Trim()
  if ($pick -eq '0' -or $pick -eq '') { break }
  $n = 0
  if ([int]::TryParse($pick, [ref]$n) -and $n -ge 1 -and $n -le $tools.Count) { [void](Invoke-MmTool $tools[$n - 1][0]) } else { [void](Invoke-MmTool $pick) }
}
