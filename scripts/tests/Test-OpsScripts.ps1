#Requires -Version 5.1
<# Parser checks for every PowerShell script of T-255 plus the pure logic of the policy helper and the Windows
   watchdog's decision table. Changes nothing, starts no service.   powershell -File scripts\tests\Test-OpsScripts.ps1 #>
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$fail = 0
function Check([bool]$ok, [string]$name) { if ($ok) { Write-Host "[PASS] $name" } else { Write-Host "[FAIL] $name"; $script:fail++ } }

foreach ($f in 'Update-MarketMind', 'Repair-MarketMind', 'Start-MarketMind', 'MarketMind-Policy', 'Watch-MarketMindWsl', 'Install-WslWatchdog', 'Install-DesktopLauncher', 'MarketMind-Ops', 'Build-MarketMindData', 'Run-FaultDrills', 'Set-SignalEngineMode', 'Load-BanList', 'Study-MarketMindSession', 'Export-MarketMindSession', 'MarketMind-Tools', 'MarketMind-Shared', 'Import-MarketMindSession', 'Install-StudySchedule', 'Collect-CrashReport') {
  $errors = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "scripts\$f.ps1"), [ref]$null, [ref]$errors)
  Check ($errors.Count -eq 0) "parses: $f.ps1 $($errors | ForEach-Object { $_.Message } | Select-Object -First 2)"
}
$watchdogInstaller = Get-Content (Join-Path $root 'scripts\Install-WslWatchdog.ps1') -Raw
Check (($watchdogInstaller -match '-AllowStartIfOnBatteries') -and ($watchdogInstaller -match '-DontStopIfGoingOnBatteries')) 'T-571 watchdog task starts and continues on battery'
$watchdog = Get-Content (Join-Path $root 'scripts\watchdog.sh') -Raw
Check (($watchdog -notmatch 'x-aiad-token:\s*\$token') -and ($watchdog -match 'aiad-header') -and ($watchdog -match '\|@\$\{header_file\}"')) 'T-579 curl receives the AIAD header from a protected file, not token argv'
Check ((Get-Content (Join-Path $root 'Morning-Check.cmd') -Raw) -match 'marketmind go-no-go') 'Morning-Check.cmd calls marketmind go-no-go'
foreach ($c in 'Status-MarketMind', 'Build-MarketMind-Data', 'Load-FNO-Ban-List', 'Signal-Engine-Mode', 'Run-Fault-Drills') {   # 5 Oct: every operational step is one icon
  $raw = [IO.File]::ReadAllText((Join-Path $root "$c.cmd"))
  Check (($raw -match "`r`n") -and ($raw -notmatch "[^`r]`n")) "$c.cmd uses CRLF line endings"
}
Check ((Get-Content (Join-Path $root 'scripts\Update-MarketMind.ps1') -Raw) -match 'marketmind post-update') 'Update runs marketmind post-update itself'

. (Join-Path $root 'scripts\MarketMind-Policy.ps1')
function At([string]$istText) {   # IST wall time -> UTC datetime
  $ist = [DateTime]::ParseExact($istText, 'yyyy-MM-dd HH:mm', $null)
  return [TimeZoneInfo]::ConvertTimeToUtc($ist, [TimeZoneInfo]::FindSystemTimeZoneById('India Standard Time'))
}
$cases = @(
  @('2026-10-06 10:00', 'FROZEN'), @('2026-10-06 08:30', 'FROZEN'), @('2026-10-06 15:45', 'FROZEN'), @('2026-10-06 15:46', 'RELEASE'),
  # user 8 Oct 2026 (OUTSIDE_FREEZE_WARN=false, FREEZE_START 08:15): outside the freeze a trading day is simply RELEASE
  @('2026-10-06 07:00', 'RELEASE'), @('2026-10-06 08:14', 'RELEASE'), @('2026-10-06 08:15', 'FROZEN'),
  @('2026-10-06 20:30', 'RELEASE'), @('2026-10-10 11:00', 'OPEN'), @('2026-10-02 11:00', 'OPEN'),
  @('2026-10-20 11:00', 'OPEN'), @('2026-10-09 21:00', 'RELEASE'))
foreach ($c in $cases) { Check ((Get-MmFreeze $root (At $c[0])).State -eq $c[1]) "freeze state $($c[0]) IST -> $($c[1])" }

# Refusal and forced override (typed reason, logged)
$env:LOCALAPPDATA = Join-Path ([IO.Path]::GetTempPath()) ('mm-ops-test-' + [guid]::NewGuid())
# Invoke-MmFreezeGate reads the real clock; force a frozen state by shadowing Get-MmFreeze.
function Get-MmFreeze([string]$Root, [datetime]$NowUtc = [DateTime]::MinValue) { [pscustomobject]@{ State = 'FROZEN'; Message = 'frozen (test)'; Now = 'test'; Conf = @{} } }
Check (-not (Invoke-MmFreezeGate -Root $root -Action 'x').Allowed) 'frozen: refused without -Force'
Check (-not (Invoke-MmFreezeGate -Root $root -Action 'x' -Force -Reason 'short' -NonInteractive).Allowed) 'frozen: -Force with a short reason is refused'
$g = Invoke-MmFreezeGate -Root $root -Action 'x' -Force -Reason 'Kite feed down, rolling back' -NonInteractive
Check ($g.Allowed -and $g.ReasonB64) 'frozen: -Force with a typed reason is allowed'
Check (@(Get-ChildItem (Join-Path $env:LOCALAPPDATA 'MarketMind\incidents') -Filter '*freeze-force*').Count -eq 1) 'forced override is written as an incident'
Remove-Item $env:LOCALAPPDATA -Recurse -Force -ErrorAction SilentlyContinue   # only the unique temp folder created above

. (Join-Path $root 'scripts\Watch-MarketMindWsl.ps1')   # dot-sourced: defines functions, runs nothing
$table = @(
  @($true, $true, $false, $false, 'start-wsl-and-services'), @($true, $true, $true, $false, 'start-services'), @($true, $true, $true, $true, 'none-healthy'),
  @($false, $true, $false, $false, 'none-outside-market-hours'), @($true, $false, $false, $false, 'none-not-live'))
foreach ($t in $table) { Check ((Get-MmWslAction -MarketHours $t[0] -IsLive $t[1] -WslRunning $t[2] -HealthOk $t[3]) -eq $t[4]) "watchdog decision market=$($t[0]) live=$($t[1]) wsl=$($t[2]) ok=$($t[3]) -> $($t[4])" }
$src = Get-Content (Join-Path $root 'scripts\Watch-MarketMindWsl.ps1') -Raw
Check ($src -notmatch '(?m)^\s*(&|Start-Process)?\s*wsl(\.exe)?\s+(--shutdown|--update|--terminate)') 'watchdog never runs wsl --shutdown/--update/--terminate'

# R-095: launch-time checks never block the launch and the new pre-open unit exists
$ls = Get-Content (Join-Path $root 'scripts\Start-MarketMind.ps1') -Raw
$blk = $ls.Substring($ls.IndexOf('Launch checks'), $ls.IndexOf("Step 'VS Code") - $ls.IndexOf('Launch checks'))
Check (($ls -match 'launch_tasks\.py') -and ($ls -match 'marketmind go-no-go')) 'launcher runs launch_tasks and go-no-go'
Check (($blk -notmatch 'Stop-WithError') -and ($blk -match 'catch')) 'launch checks never fail the launch'
Check ((Test-Path (Join-Path $root 'deploy\systemd\marketmind-preopen-check.timer')) -and ((Get-Content (Join-Path $root 'deploy\systemd\marketmind-preopen-check.timer') -Raw) -match 'Mon\.\.Fri 08:35 Asia/Kolkata')) 'pre-open check timer at 08:35 IST'


# T-343 one launcher: the Tools menu exists, the shared ensure function is idempotent, stale icons go only when they point into this folder
foreach ($f in 'MarketMind-Tools') {
  $errors = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "scripts\$f.ps1"), [ref]$null, [ref]$errors)
  Check ($errors.Count -eq 0) "parses: $f.ps1"
}
$tl = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root 'scripts\MarketMind-Tools.ps1') -List
Check ((($tl -join ' ') -match 'morning') -and (($tl -join ' ') -match 'drills') -and (($tl -join ' ') -match 'lan-off')) 'Tools menu lists morning, LAN access, drills'
Check ((Get-Content (Join-Path $root 'Update-MarketMind.cmd') -Raw) -match 'Update-MarketMind.ps1') 'Update cmd intact'
$updateScript = Get-Content (Join-Path $root 'scripts\Update-MarketMind.ps1') -Raw
Check (($updateScript -match "Release source \(origin/main\)") -and ($updateScript -match "refs/heads/main:refs/remotes/origin/main")) 'Update release source is always GitHub main'
Check (($updateScript -notmatch 'git pull') -and ($updateScript -notmatch 'stash push') -and ($updateScript -notmatch 'reset --hard') -and ($updateScript -notmatch 'checkout main')) 'Update never mutates the active checkout'
Check ((Get-Content (Join-Path $root 'scripts\Update-MarketMind.ps1') -Raw) -match 'Invoke-MmEnsureRegistrations') 'Update uses the shared ensure function'
Check ((Get-Content (Join-Path $root 'scripts\Start-MarketMind.ps1') -Raw) -match 'Invoke-MmEnsureRegistrations') 'launcher uses the shared ensure function'
$ldesk = Get-Content (Join-Path $root 'scripts\Install-DesktopLauncher.ps1') -Raw
Check (($ldesk -match 'MarketMind Tools') -and ($ldesk -notmatch "'Morning Check'")) 'desktop set is Update/Repair/Tools (+ MarketMind.exe); no per-task icons'

. (Join-Path $root 'scripts\MarketMind-Ops.ps1')
$tmpBase = Join-Path ([IO.Path]::GetTempPath()) ('mm-t343-' + [guid]::NewGuid())
$oldLocal = $env:LOCALAPPDATA
$env:LOCALAPPDATA = Join-Path $tmpBase 'local'
$env:MARKETMIND_SHARED_ROOT = Join-Path $tmpBase 'ProgramData\MarketMind'      # T-382: fake shared root, never the real one
$desk = Join-Path $tmpBase 'desktop'
New-Item -ItemType Directory -Force -Path $desk, $env:LOCALAPPDATA | Out-Null
$ws = New-Object -ComObject WScript.Shell
function New-Lnk([string]$path, [string]$target) { $l = $ws.CreateShortcut($path); $l.TargetPath = $target; $l.Save() }
New-Lnk (Join-Path $desk 'Morning Check.lnk') (Join-Path $root 'Morning-Check.cmd')          # ours: stale, removed
New-Lnk (Join-Path $desk 'Other App.lnk') (Join-Path $env:WINDIR 'System32\notepad.exe')      # not ours: kept
New-Lnk (Join-Path $desk 'MarketMind Tools.lnk') (Join-Path $root 'MarketMind-Tools.cmd')      # in keep list: kept
$gone = Remove-MmStaleShortcuts -Root $root -Destination $desk -Keep @('MarketMind Tools.lnk')
Check ((@($gone) -contains 'Morning Check.lnk') -and (Test-Path (Join-Path $desk 'Other App.lnk')) -and (Test-Path (Join-Path $desk 'MarketMind Tools.lnk'))) 'stale removal: only shortcuts into this folder, never others'

function Get-MmFreeze([string]$Root, [datetime]$NowUtc = [DateTime]::MinValue) { [pscustomobject]@{ State = 'FROZEN'; Message = 'frozen (test)'; Now = 'test'; Conf = @{} } }
$r1 = Invoke-MmEnsureRegistrations -Root $root -Destination $desk -SkipTasks -SkipWsl -Quiet
$stamp = Join-Path $env:LOCALAPPDATA 'MarketMind\desktop-icons.stamp'
Check ((Test-Path $stamp) -and (Test-Path (Join-Path $desk 'MarketMind Tools.lnk')) -and (Test-Path (Join-Path $desk 'MarketMind Update.lnk')) -and (Test-Path (Join-Path $desk 'MarketMind Repair.lnk'))) 'ensure (frozen window): icons registered (registration cannot change the release)'
Check (-not (Test-Path (Join-Path $desk 'Morning Check.lnk'))) 'ensure: old per-task icon removed'
$t1 = (Get-Item $stamp).LastWriteTimeUtc
Start-Sleep -Milliseconds 1200
$r2 = Invoke-MmEnsureRegistrations -Root $root -Destination $desk -SkipTasks -SkipWsl -Quiet
Check (((Get-Item $stamp).LastWriteTimeUtc -eq $t1) -and (@($r2 | Where-Object { $_.Step -eq 'desktop icons' })[0].State -eq 'OK')) 'ensure is idempotent: second run reports current and rewrites nothing'
Check ((Get-Content (Join-Path $env:MARKETMIND_SHARED_ROOT 'Logs\launch.log') -Raw) -match 'desktop icons') 'ensure writes launch.log into the shared Logs folder (T-382)'
Check ((@($r2 | Where-Object { $_.Step -eq 'WSL timers/units' })[0].State) -eq 'SKIP') 'ensure: WSL step skippable (never touches WSL in tests)'
$env:LOCALAPPDATA = $oldLocal
Remove-Item $tmpBase -Recurse -Force -ErrorAction SilentlyContinue   # only the unique temp folder created above
$env:MARKETMIND_SHARED_ROOT = $null

# ---- T-382: shared data folder for two Windows accounts (path resolution, export naming, copy-not-move migration, fallback) ----
. (Join-Path $root 'scripts\MarketMind-Shared.ps1')
$t382 = Join-Path ([IO.Path]::GetTempPath()) ('mm-t382-' + [guid]::NewGuid())
$env:MARKETMIND_SHARED_ROOT = Join-Path $t382 'ProgramData\MarketMind'
$env:MARKETMIND_SHARED_FALLBACK = Join-Path $t382 'user'
$legacySessions = Join-Path $env:MARKETMIND_SHARED_FALLBACK 'Desktop\MarketMind-Sessions'
$legacyLocal = Join-Path $env:MARKETMIND_SHARED_FALLBACK 'Local\MarketMind'
New-Item -ItemType Directory -Force -Path $legacySessions, $legacyLocal | Out-Null
Set-Content -Path (Join-Path $legacySessions 'mia-laptop-2026-10-06.tgz') -Value 'tgz-bytes' -Encoding ASCII
Set-Content -Path (Join-Path $legacyLocal 'crash-report-20261006-183000.txt') -Value 'crash' -Encoding ASCII
Set-Content -Path (Join-Path $legacyLocal 'desktop-icons.stamp') -Value 'stamp' -Encoding ASCII    # per-user state: must NOT migrate
$sessDir = Get-MmSharedDir 'Sessions' -Quiet
Check ($sessDir -eq (Join-Path $env:MARKETMIND_SHARED_ROOT 'Sessions') -and (Test-Path $sessDir)) 'T-382 Sessions resolves to <ProgramData>\MarketMind\Sessions and is created'
Check (Test-Path (Join-Path $sessDir 'mia-laptop-2026-10-06.tgz')) 'T-382 migration copied the legacy Desktop export'
Check (Test-Path (Join-Path $legacySessions 'mia-laptop-2026-10-06.tgz')) 'T-382 migration never moves or deletes the original'
Check (Test-Path (Join-Path $legacySessions 'README-moved-to-shared.txt')) 'T-382 migration leaves a README in the old place'
$crashDir = Get-MmSharedDir 'CrashReports' -Quiet
Check ((Test-Path (Join-Path $crashDir 'crash-report-20261006-183000.txt')) -and -not (Test-Path (Join-Path $crashDir 'desktop-icons.stamp'))) 'T-382 crash reports migrate; per-user stamp files do not'
$again = @(Copy-MmLegacyFiles 'Sessions' -Quiet)
Check ($again.Count -eq 0) 'T-382 migration is idempotent (second run copies nothing)'
$n = Get-MmSessionExportName 'MIA-Laptop' '2026-10-06' ([datetime]'2026-10-06 19:07:00')
Check ($n.File -eq 'mia-mia-laptop-2026-10-06-1907.tgz' -and $n.Latest -eq 'mia-mia-laptop-2026-10-06-latest.tgz') 'T-382 export name carries the minute stamp; latest name is fixed'
Set-Content -Path (Join-Path $sessDir 'mia-laptop-2026-10-06-1907.tgz') -Value 'newer' -Encoding ASCII
$how = Set-MmLatestCopy (Join-Path $sessDir 'mia-laptop-2026-10-06-1907.tgz') (Join-Path $sessDir 'mia-laptop-2026-10-06-latest.tgz')
Check (($how -in 'link', 'copy') -and (Test-Path (Join-Path $sessDir 'mia-laptop-2026-10-06-latest.tgz'))) "T-382 latest copy written ($how)"
$newest = @(Get-MmNewestSession $sessDir '2026-10-06')
Check ($newest.Count -eq 2 -and $newest[0].Name -eq 'mia-laptop-2026-10-06-1907.tgz') 'T-382 newest session of the day is the timestamped one; -latest is not listed twice'
Check ((Get-Content (Join-Path $root 'scripts\Export-MarketMindSession.ps1') -Raw) -notmatch 'delete it first') 'T-382 export never refuses because a file exists'
# Fallback: the shared root cannot be created (a FILE sits at its path) -> legacy path, no exception
Remove-Item $t382 -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path (Split-Path $env:MARKETMIND_SHARED_ROOT) | Out-Null
Set-Content -Path $env:MARKETMIND_SHARED_ROOT -Value 'blocker' -Encoding ASCII
$fb = Get-MmSharedDir 'Sessions' -Quiet
Check ($fb -eq $legacySessions -and (Test-Path $fb)) 'T-382 falls back to the per-user folder when the shared root cannot be created'
Remove-Item $t382 -Recurse -Force -ErrorAction SilentlyContinue   # only the unique temp folder created above
$env:MARKETMIND_SHARED_ROOT = $null; $env:MARKETMIND_SHARED_FALLBACK = $null
Check ((Get-Content (Join-Path $root 'scripts\Install-DesktopLauncher.ps1') -Raw) -match 'Initialize-MmSharedDir') 'T-382 the elevated Repair path (Install-DesktopLauncher) initialises the shared folder'
Check ((Get-Content (Join-Path $root 'docs\OPERATIONS.md') -Raw) -match '## Two Windows users on one PC') 'T-382 OPERATIONS.md documents two Windows users'

# ---- T-383: LAN / Tailscale access survives restarts (pure decisions with fake inputs; nothing touches the machine) ----
. (Join-Path $root 'scripts\MarketMind-Ops.ps1')
function New-WaState([hashtable]$Over = @{}) {
  $s = @{ LanOn = $true; LanHost = '192.168.1.14'; PcAddress = '192.168.1.14'; LoopbackOk = $true; WslAddress = '172.24.80.5'; GatewayBind = ''; GatewayActive = $true
          LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '127.0.0.1' }); IpHelperRunning = $true; LanRuleAddress = '192.168.1.14'
          TailOn = $false; TailIp = ''; TailHosts = @(); TailProxies = @(); TailRuleAddress = ''; ClientRestartAllowed = $true }
  foreach ($k in $Over.Keys) { $s[$k] = $Over[$k] }
  return [pscustomobject]$s
}
function Ids($plan) { (@($plan) | ForEach-Object { $_.Id }) -join ',' }
Check ((Ids (Get-MmWebAccessPlan (New-WaState))) -eq '') 'T-383 everything current: nothing to re-apply'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LanOn = $false }))) -eq '') 'T-383 access OFF: nothing is touched'
$p = @(Get-MmWebAccessPlan (New-WaState @{ PcAddress = '192.168.1.77' }))
Check ((Ids $p) -eq 'lan-host,lan-proxy,lan-firewall') 'T-383 DHCP changed the PC address: host + proxy + firewall re-applied'
Check ((-not $p[0].Deferred) -and ($p[0].Needs -eq 'wsl') -and ($p[1].Needs -eq 'admin')) 'T-383 DHCP change outside the session: web client restart allowed'
$p = @(Get-MmWebAccessPlan (New-WaState @{ PcAddress = '192.168.1.77'; ClientRestartAllowed = $false }))
Check ($p[0].Id -eq 'lan-host' -and $p[0].Deferred -and -not $p[1].Deferred) 'T-383 inside 09:15-15:30 the web client restart is deferred (reported), proxy/firewall still fixed'
$p = @(Get-MmWebAccessPlan (New-WaState @{ LoopbackOk = $false; GatewayBind = '172.24.80.5'; WslAddress = '172.24.80.9'; LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '172.24.80.5' }) }))
Check ((Ids $p) -eq 'gateway-bind,lan-proxy') 'T-383 WSL VM address changed (fallback): gateway bind + proxy follow it, no web client restart'
Check ((-not @($p | Where-Object { $_.Deferred }).Count) -and ($p[0].Value -eq '172.24.80.9') -and ($p[1].Value -eq '172.24.80.9')) 'T-383 gateway restart is never deferred; both use the new WSL address'
$p = @(Get-MmWebAccessPlan (New-WaState @{ LoopbackOk = $false; GatewayBind = '172.24.80.5'; WslAddress = '172.24.80.5'; LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '172.24.80.5' }) }))
Check ((Ids $p) -eq '') 'T-383 fallback in use and unchanged: nothing to do'
$p = @(Get-MmWebAccessPlan (New-WaState @{ LoopbackOk = $true; GatewayBind = '172.24.80.5'; WslAddress = '172.24.80.9'; LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '172.24.80.5' }) }))
Check ((Ids $p) -eq 'gateway-bind,lan-proxy') 'T-383 loopback works and the old WSL bind is stale: bind dropped, proxy -> 127.0.0.1'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LoopbackOk = $true; GatewayBind = '172.24.80.5'; LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '172.24.80.5' }) }))) -eq '') 'T-383 loopback works and the bind is still the live WSL address: left alone (no needless restart)'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ GatewayActive = $false }))) -eq 'gateway-start') 'T-383 gateway unit inactive: started'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LanProxies = @() }))) -eq 'lan-proxy') 'T-383 proxy missing (reboot cleared it): re-added'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LanRuleAddress = '' }))) -eq 'lan-firewall') 'T-383 firewall rule missing: re-created'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ IpHelperRunning = $false }))) -eq 'iphelper') 'T-383 IP Helper stopped: started'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ PcAddress = '' }))) -eq 'lan-no-address') 'T-383 no Private home address: reported, nothing invented'
$p = @(Get-MmWebAccessPlan (New-WaState @{ LanOn = $false; TailOn = $true; TailIp = '100.101.1.2'; TailHosts = @('100.101.1.1'); TailProxies = @('100.101.1.1'); TailRuleAddress = '100.101.1.1' }))
Check ((Ids $p) -eq 'tail-hosts,tail-proxy,tail-firewall') 'T-383 tailnet IP changed: hosts + proxy + firewall re-applied'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LanOn = $false; TailOn = $true; TailIp = '100.101.1.2'; TailHosts = @('100.101.1.2'); TailProxies = @('100.101.1.2'); TailRuleAddress = '100.101.1.2' }))) -eq '') 'T-383 tailnet current: nothing to do'
Check ((Ids (Get-MmWebAccessPlan (New-WaState @{ LanOn = $false; TailOn = $true; TailIp = '' }))) -eq 'tail-not-running') 'T-383 Tailscale down: reported, no proxy invented'
$st = ConvertFrom-MmWebAccessStatus "access:   on`nhosts:    192.168.1.14,100.101.1.2,pc.tail1.ts.net`npasscode: set`ngateway:  active" "gateway-unit: active`ngateway-http: 200`ngateway-bind: 172.24.80.5`nwsl-address:  172.24.80.5"
Check ($st.On -and $st.LanHost -eq '192.168.1.14' -and @($st.TailHosts).Count -eq 2 -and $st.GatewayActive -and $st.GatewayBind -eq '172.24.80.5' -and $st.WslAddress -eq '172.24.80.5') 'T-383 status/selftest text parsed'
Check (-not (ConvertFrom-MmWebAccessStatus "access:   off`nhosts:    " "gateway-unit: inactive").On) 'T-383 access off parsed'
# ---- T-380 mirrored networking: no LAN port proxy, gateway on <LAN IP>:3010, Hyper-V rule ----
$mir = @{ Mirrored = $true; GatewayBind = '192.168.1.14'; GatewayBindPort = 3010; LanProxies = @(); HyperVRuleAddress = '192.168.1.14'; WslAddress = '192.168.1.14' }
Check ((Ids (Get-MmWebAccessPlan (New-WaState $mir))) -eq '') 'T-380 mirrored and current: nothing to re-apply (no proxy expected)'
$m2 = $mir.Clone(); $m2.GatewayBind = ''; $m2.GatewayBindPort = 3001; $m2.HyperVRuleAddress = ''; $m2.LanProxies = @([pscustomobject]@{ ListenAddress = '192.168.1.14'; ConnectAddress = '127.0.0.1' })
$p = @(Get-MmWebAccessPlan (New-WaState $m2))
Check ((Ids $p) -eq 'gateway-bind,lan-proxy-remove,lan-hyperv') 'T-380 switched to mirrored: gateway to LAN:3010, old proxy removed, Hyper-V rule added'
Check ($p[0].Value -eq '192.168.1.14' -and -not $p[0].Deferred -and $p[1].Needs -eq 'admin' -and $p[2].Needs -eq 'admin') 'T-380 mirrored actions: gateway (wsl, not deferred), proxy/Hyper-V (admin)'
Check ((Ids (Get-MmWebAccessPlan (New-WaState ($mir + @{})) )) -eq '') 'T-380 mirrored: IP Helper not required for the LAN'
$m3 = $mir.Clone(); $m3.IpHelperRunning = $false
Check ((Ids (Get-MmWebAccessPlan (New-WaState $m3))) -eq '') 'T-380 mirrored: stopped IP Helper is not an action'
$m4 = $mir.Clone(); $m4.PcAddress = '192.168.1.77'; $m4.WslAddress = '192.168.1.77'
Check ((Ids (Get-MmWebAccessPlan (New-WaState $m4))) -eq 'gateway-bind,lan-host,lan-firewall,lan-hyperv') 'T-380 mirrored + DHCP change: gateway, host, firewall and Hyper-V rule follow'
$p = @(Get-MmWebAccessPlan (New-WaState @{ GatewayBind = '192.168.1.14'; GatewayBindPort = 3010; HyperVRuleAddress = '192.168.1.14'; WslAddress = '172.24.80.5' }))
Check ((Ids $p) -eq 'gateway-bind,lan-hyperv-remove') 'T-380 back to NAT: gateway back to :3001 on loopback, Hyper-V rule removed, proxy kept'
$st = ConvertFrom-MmWebAccessStatus "access:   on`nhosts:    192.168.1.14" "gateway-unit: active`ngateway-bind: 192.168.1.14`ngateway-bind-port: 3010`ngateway-lan-http: 200`nwsl-address:  192.168.1.14`nwsl-addresses: 192.168.1.14 100.96.191.4"
Check ($st.GatewayBind -eq '192.168.1.14' -and $st.GatewayBindPort -eq 3010 -and (@($st.WslAddresses) -join ',') -eq '192.168.1.14,100.96.191.4') 'T-380 selftest bind port and all WSL addresses parsed'
$st = ConvertFrom-MmWebAccessStatus "access:   on" "gateway-bind: `ngateway-bind-port: 3001`nwsl-address:  172.24.80.5"
Check ($st.GatewayBind -eq '' -and $st.GatewayBindPort -eq 3001) 'T-380 empty bind not confused with the next line'
$pass = @([pscustomobject]@{ Id = 'a'; Name = 'x'; Pass = $true }, [pscustomobject]@{ Id = 'f'; Name = 'y'; Pass = $true })
Check ((Get-MmWebAccessSummary 'LAN access' ([pscustomobject]@{ On = $true; Url = 'http://192.168.1.14:3000'; SelfTest = $pass; Deferred = ''; Pending = '' })) -eq 'LAN access: ON http://192.168.1.14:3000 (self-test PASS)') 'T-383 summary line: PASS'
$bad = @([pscustomobject]@{ Id = 'd'; Name = 'proxy'; Pass = $false }, [pscustomobject]@{ Id = 'f'; Name = 'y'; Pass = $null })
Check ((Get-MmWebAccessSummary 'LAN access' ([pscustomobject]@{ On = $true; Url = 'u'; SelfTest = $bad; Deferred = ''; Pending = '' })) -match 'FAIL at layer d: proxy') 'T-383 summary line names the failing layer'
Check ((Get-MmWebAccessSummary 'LAN access' ([pscustomobject]@{ On = $true; Url = 'u'; SelfTest = @($pass[0], [pscustomobject]@{ Id = 'f'; Name = 'y'; Pass = $null }); Deferred = ''; Pending = '' })) -match 'PASS; layer f cannot be judged') 'T-383 summary: layer f unjudged is not a failure'
Check ((Get-MmWebAccessSummary 'LAN access' ([pscustomobject]@{ On = $false })) -eq 'LAN access: OFF') 'T-383 summary: off'
Check (-not (Test-MmPrivateIPv4 '8.8.8.8') -and (Test-MmPrivateIPv4 '172.31.0.1') -and (Test-MmTailnetHost '100.64.0.1') -and -not (Test-MmTailnetHost '100.128.0.1') -and (Test-MmTailnetHost 'pc.tail1.ts.net')) 'T-383 address classifiers'
Check (-not (Test-MmMarketSession $root (At '2026-10-06 15:31'))) 'T-383 market session ends 15:30'
Check ((Test-MmMarketSession $root (At '2026-10-06 09:15')) -and (Test-MmMarketSession $root (At '2026-10-06 15:30'))) 'T-383 market session 09:15-15:30 inclusive'
Check (-not (Test-MmMarketSession $root (At '2026-10-06 09:14'))) 'T-383 market session starts 09:15'
Check (-not (Test-MmMarketSession $root (At '2026-10-10 11:00'))) 'T-383 weekend is not a market session'
$wsrc = Get-Content (Join-Path $root 'scripts\Watch-MarketMindWsl.ps1') -Raw
$osrc = Get-Content (Join-Path $root 'scripts\MarketMind-Ops.ps1') -Raw
Check (($wsrc -match 'Invoke-MmEnsureWebAccess') -and ($wsrc -match 'WebAccessOnly')) 'T-383 Windows watchdog re-applies web access after it started WSL'
Check ((Get-Content (Join-Path $root 'scripts\Start-MarketMind.ps1') -Raw) -match 'Invoke-MmEnsureWebAccess') 'T-383 launcher re-applies web access on every launch'
$ensure = $osrc.Substring($osrc.IndexOf('function Invoke-MmEnsureWebAccess'))
Check (($ensure -notmatch 'Read-Host|set-passcode|-Verb RunAs|Get-Credential') -and ($ensure -notmatch 'systemctl restart mia-client')) 'T-383 re-apply never prompts, never touches the passcode, never restarts the web client itself'
$wp = $null; [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root 'scripts\Set-PhoneAccess.ps1'), [ref]$null, [ref]$wp)
Check ($wp.Count -eq 0) 'T-383 parses: Set-PhoneAccess.ps1'
Check ((Get-Content (Join-Path $root 'docs\OPERATIONS.md') -Raw) -match 'Web access survives restarts') 'T-383 OPERATIONS.md documents the re-apply'
foreach ($f in 'Set-PhoneAccess.ps1', 'Set-RemoteAccess.ps1') {
  $src = Get-Content (Join-Path $root "scripts\$f") -Raw
  Check (($src -notmatch "'09:00'|'15:35'") -and ($src -match 'Get-MmFreeze')) "T-454 $f restart prompt reads the freeze window (Get-MmFreeze), no fixed 09:00/15:35"
  $pe = $null; [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path $root "scripts\$f"), [ref]$null, [ref]$pe)
  Check ($pe.Count -eq 0) "T-454 parses: $f"
}
if ($fail) { Write-Host "$fail FAILED"; exit 1 } else { Write-Host 'ALL PASSED' }
