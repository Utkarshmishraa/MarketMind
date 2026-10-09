#Requires -Version 5.1
<#
  MarketMind launcher (desktop icon / Launch-MarketMind.cmd).
  First run on a machine: runs bootstrap.ps1 (as administrator) to install everything.
  Every run: WSL kept alive -> stray Windows copies stopped -> all servers started (systemd) ->
  ONE VS Code window inside WSL (MarketMind.code-workspace: MIA + AIAD) with two split terminals
  (MIA servers | AIAD servers) -> dashboards opened. Servers keep running when VS Code closes.
#>
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-22.04', [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$host.UI.RawUI.WindowTitle = 'MarketMind'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
. (Join-Path $PSScriptRoot 'MarketMind-Policy.ps1')
. (Join-Path $PSScriptRoot 'MarketMind-Ops.ps1')

function Step($m) { Write-Host "  > $m" -ForegroundColor Cyan }
function Ok($m) { Write-Host "    [OK] $m" -ForegroundColor Green }
function Note($m) { Write-Host "    [!] $m" -ForegroundColor Yellow }
function Stop-WithError($m) { Write-Host "`n  [FAILED] $m" -ForegroundColor Red; Write-Host '  Press Enter to close.'; [void](Read-Host); exit 1 }
function Wsl-Root([string]$cmd) {
  $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($cmd))
  & wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash" 2>&1 | Out-Null
  return $LASTEXITCODE
}

Write-Host "`n  MarketMind  (MIA + AIAD)`n" -ForegroundColor White
# Tell the user when GitHub has newer code for this branch (never updates by itself).
try {
  $branch = (& git -C $root rev-parse --abbrev-ref HEAD 2>$null).Trim()
  cmd /c "git -C `"$root`" fetch --quiet origin >nul 2>&1"
  $behind = [int](& git -C $root rev-list --count "HEAD..origin/$branch" 2>$null)
  if ($behind -gt 0) { Write-Host "  Update available: $behind new commit(s) on $branch. Close this and double-click 'MarketMind Update' (or run Update-MarketMind.cmd).`n" -ForegroundColor Yellow }
} catch { }
try {
  # Owner (7 Oct 2026): one Windows account runs MarketMind, the others open its dashboards (scripts\MarketMind-Shared.ps1).
  . (Join-Path $PSScriptRoot 'MarketMind-Shared.ps1')
  $handFile = Join-Path (Get-MmSharedRoot) 'Transfer\handover.json'
  $hand = $null; if (Test-Path -LiteralPath $handFile) { try { $hand = Get-Content -LiteralPath $handFile -Raw | ConvertFrom-Json } catch { } }
  if ($hand -and $hand.ToSid -eq (Get-MmMe).Sid) {
    Step "MarketMind is being moved to this account from '$($hand.FromName)': finishing the move (administrator)"
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $PSScriptRoot 'Move-MarketMindOwner.ps1'), '-Distro', $Distro, '-Elevated')
    if ($p.ExitCode -ne 0) { Stop-WithError 'The move did not finish (see its window). Run Move-MarketMind-Owner.cmd again.' }
  } elseif (Test-MmGuest) {
    [void](Invoke-MmGuestOpen -NoBrowser:$NoBrowser)
    Write-Host ''; [void](Read-Host '  Press Enter to close'); exit 0
  }

  # 0. First run: install everything (needs administrator; a UAC prompt appears once).
  $distros = @((& wsl.exe --list --quiet 2>$null) -replace "`0", '' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
  # F-01-07: `systemctl list-unit-files X` exits 0 even for a missing unit (systemd 249); `systemctl cat` fails for one.
  $installed = ($distros -contains $Distro) -and ((Wsl-Root 'systemctl cat marketmind.target mia-athena.service >/dev/null 2>&1') -eq 0)
  if (-not $installed) {
    Step 'First run on this machine: installing MarketMind (administrator)'
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $root 'bootstrap.ps1'), '-PauseOnExit')
    if ($p.ExitCode -ne 0) {
      $log = Join-Path $env:LOCALAPPDATA 'MarketMind\install.log'
      if (Test-Path $log) { Write-Host "`n  Last lines of $log :" -ForegroundColor Yellow; Get-Content $log -Tail 25 | ForEach-Object { Write-Host "  $_" } }
      $why = switch ($p.ExitCode) { 3010 { 'WSL was installed: reboot Windows, then click the launcher again.' }
                                    3 { 'Create the Linux user in the Ubuntu window (or reboot), then click the launcher again.' }
                                    default { "Installation stopped (exit $($p.ExitCode)). Send the lines above (or the whole log) for help." } }
      Stop-WithError $why
    }
  }

  Step "WSL ($Distro)"
  # T-507/T-549 (user 9 Oct 2026): the owner's keep-alive may be 'MarketMind-WSL-KeepAlive' when the old machine-wide name
  # 'MarketInteliAssist-WSL' is still held by a former owner's task; either one keeps WSL up.
  $task = @('MarketMind-WSL-KeepAlive', 'MarketInteliAssist-WSL' | ForEach-Object { Get-ScheduledTask -TaskName $_ -ErrorAction SilentlyContinue } | Where-Object { $_ })[0]
  if ($task) { if ($task.State -ne 'Running') { Start-ScheduledTask -TaskName $task.TaskName }; Ok "kept alive (logon task $($task.TaskName))" }
  else { Start-Process wsl.exe -ArgumentList @('-d', $Distro, '-u', 'root', '--', 'sh', '-c', 'exec sleep infinity') -WindowStyle Hidden; Note 'kept alive for this session only' }

  Step 'Windows copies of the stack (MarketMind runs only inside WSL)'
  $ports = 3000, 3100, 4173, 8000, 8001, 8002, 8003, 8004, 8766
  # T-231: Enable Phone Access's port proxy (<LAN IP>:3000 -> 127.0.0.1:3001) is intended, not a stray copy.
  $phoneProxy = @((& netsh.exe interface portproxy show v4tov4 2>$null) | ForEach-Object { if ($_ -match '^\s*(\S+)\s+3000\s+127\.0\.0\.1\s+3001\s*$') { $Matches[1] } })
  $stray = Get-NetTCPConnection -LocalPort $ports -State Listen -ErrorAction SilentlyContinue | ForEach-Object {
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$($_.OwningProcess)" -ErrorAction SilentlyContinue
    if ($proc -and $proc.Name -ne 'wslrelay.exe' -and -not ($_.LocalPort -eq 3000 -and $phoneProxy -contains $_.LocalAddress)) { [pscustomobject]@{ Port = $_.LocalPort; Pid = $proc.ProcessId; Cmd = "$($proc.CommandLine)" } }
  }
  foreach ($s in $stray) {
    # Only processes started from these projects are stopped; anything else is reported, never killed.
    if ($s.Cmd -match 'Market Inteli Assist|\\AIAD\\|Project insight|MarketMind') {
      Stop-Process -Id $s.Pid -Force -ErrorAction SilentlyContinue; Ok "stopped Windows process on :$($s.Port) (pid $($s.Pid))"
    } else { Note "port $($s.Port) is used by another Windows program (pid $($s.Pid)); MarketMind may not be reachable on it" }
  }
  if (-not $stray) { Ok 'none' }

  Step 'Servers'
  if ((Wsl-Root 'systemctl start marketmind.target mia-athena mia-orchestrator mia-tracker mia-client aiad-api aiad-web marketmind-watchdog.timer') -ne 0) {
    Stop-WithError 'Could not start the services. In WSL run: marketmind status'
  }
  $deadline = (Get-Date).AddSeconds(150); $ready = $false
  while (-not $ready -and (Get-Date) -lt $deadline) {
    Start-Sleep 3
    try {
      $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8001/health' -TimeoutSec 5
      $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:3000/dashboard' -TimeoutSec 10
      $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:3100/' -TimeoutSec 10
      $ready = $true
    } catch { }
  }
  if ($ready) { Ok 'MIA dashboard, Orchestrator and AIAD responding' } else { Note 'still starting; watch the terminals in VS Code' }

  # T-343 one launcher: every Windows-side registration (desktop icons, evening study + WSL watchdog tasks) and the WSL timers
  # are ensured here, silently and idempotently; inside the freeze window only read-only checks. Never blocks or fails the launch.
  Step 'Registrations (icons, scheduled tasks, timers)'
  try {
    $ErrorActionPreference = 'Continue'
    [void](Invoke-MmEnsureRegistrations -Root $root -Distro $Distro)
  } catch { Note "registrations skipped: $($_.Exception.Message)" }
  finally { $ErrorActionPreference = 'Stop' }

  # T-383: LAN / Tailscale access survives restarts: re-applied silently when it is ON (never prompts, never touches the passcode,
  # no web client restart 09:15-15:30). One summary line; never blocks or fails the launch.
  Step 'Web access (LAN / Tailscale re-apply and self-test)'
  try {
    $ErrorActionPreference = 'Continue'
    [void](Invoke-MmEnsureWebAccess -Root $root -Distro $Distro)
  } catch { Note "web access check skipped: $($_.Exception.Message)" }
  finally { $ErrorActionPreference = 'Stop' }

  # R-095: launch-time work. Never blocks or fails the launch; a NO-GO is shown, not acted on.
  Step 'Launch checks (recorder, F&O ban list, morning go/no-go)'
  try {
    $ErrorActionPreference = 'Continue'
    # Live machine + NSE trading day + inside the window only; otherwise one "nothing to do" line. Starts existing idempotent units.
    $hook = 'python3 /usr/local/lib/marketmind/scripts/launch_tasks.py launch'   # T-653: root-owned snapshot (install-suite), not readlink of the wrapper
    $b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($hook))
    & wsl.exe -d $Distro -u root -- bash -c "echo $b64 | base64 -d | bash" 2>&1 | ForEach-Object { Write-Host "    $_" }
    # Read-only morning check (exit 0 GO, 1 NO-GO, 2 not the live machine); the check logs its own result.
    & wsl.exe -d $Distro -u root -- marketmind go-no-go 2>&1 | ForEach-Object { Write-Host "    $_" }
    $verdict = $LASTEXITCODE
    if ($verdict -eq 0) { Ok 'go/no-go: GO' } elseif ($verdict -eq 1) { Note 'go/no-go: NO-GO - read the lines above (Morning Check shows them again)' } else { Note 'go/no-go: not armed on this machine' }
  } catch { Note "launch checks skipped: $($_.Exception.Message)" }
  finally { $ErrorActionPreference = 'Stop' }

  Step 'VS Code (inside WSL)'
  $code = (Get-Command code -ErrorAction SilentlyContinue).Source
  if (-not $code) { $code = Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\bin\code.cmd' }
  if (-not (Test-Path $code)) { Stop-WithError 'VS Code is not installed: https://code.visualstudio.com (then click the launcher again).' }
  if (-not ((& $code --list-extensions) -contains 'ms-vscode-remote.remote-wsl')) { & $code --install-extension ms-vscode-remote.remote-wsl --force | Out-Null; Ok 'installed the VS Code WSL extension' }
  $settings = Join-Path $env:APPDATA 'Code\User\settings.json'
  if (-not (Test-Path $settings)) { New-Item -ItemType File -Force -Path $settings -Value "{`n}`n" | Out-Null }
  $json = Get-Content $settings -Raw
  if ($json -notmatch '"task\.allowAutomaticTasks"') {
    Copy-Item $settings "$settings.bak-marketmind" -Force
    [IO.File]::WriteAllText($settings, ($json -replace '^\s*\{', "{`n    `"task.allowAutomaticTasks`": `"on`","), (New-Object Text.UTF8Encoding($false)))
    Ok 'enabled automatic tasks (backup: settings.json.bak-marketmind)'
  }
  $wslRoot = ((& wsl.exe -d $Distro -- wslpath -a ($root -replace '\\', '/')) | Select-Object -First 1).Trim()
  # No --new-window: when this workspace is already open VS Code focuses that window instead of opening another one
  # (a new window per launch also started two more terminals every time).
  & $code --remote "wsl+$Distro" "$wslRoot/MarketMind.code-workspace"
  Ok 'one window: MIA + AIAD, terminals: MIA servers | AIAD servers'
  Note "First time only: if VS Code asks 'Do you trust the authors?', tick the parent-folder option and click Yes."

  # User 9 Oct 2026: open only the MIA dashboard; AIAD (:3100) is linked from the dashboard and no longer opens at launch.
  if (-not $NoBrowser) { Start-Process 'http://127.0.0.1:3000/dashboard' }
  Write-Host "`n  Ready. Servers run 24x7 and heal themselves (watchdog); everything else (Morning Check, Status, Study session ...) is in the MarketMind Tools icon`n" -ForegroundColor Green
  Start-Sleep 6
} catch { Stop-WithError $_.Exception.Message }
