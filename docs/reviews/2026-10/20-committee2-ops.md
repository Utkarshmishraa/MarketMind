# Committee Review 2 — Windows/WSL Operations Correctness
**Commit**: 118bcff  |  **Reviewer**: Claude Sonnet 4.6 (peer-code-review skill, read-only)  |  **Date**: 2026-10-06

## Verdict: APPROVED WITH NOTES

All PowerShell scripts parse cleanly. `scripts/tests/Test-OpsScripts.ps1` passes all 51 checks.
No safety blockers found (no order execution, no credential exposure, no live-data leaks).

---

## Findings

### [MAJOR] deploy/systemd/aiad-warm.timer:7 — Persistent=true fires warm after the cool window on late boot

**Scenario**: machine boots Monday at 17:00, after `aiad-cool` would have fired at 16:00.
`aiad-warm.timer` has `Persistent=true` + `OnCalendar=Mon..Fri 08:55`. Systemd replays the
missed slot. `ExecCondition=launch_tasks.py tradingday` returns 0 (Monday is a trading day),
so `ai-router warm` runs at 17:00. `aiad-cool.timer` has **no** `Persistent=true`, so the
missed 16:00 unload never fires. The model stays loaded until Tuesday 16:00.  
**Impact**: GPU VRAM held overnight; no correctness or safety issue.  
**Fix**: Add a time-of-day guard to the ExecCondition (e.g., check `08:30 <= now <= 15:45`),
or accept the benign overnight load as documented behaviour.

### [MINOR] scripts/Set-PhoneAccess.ps1:109 / Set-RemoteAccess.ps1:147 — hardcoded market hours in `Confirm-RestartDuringMarket`

Both functions use hardcoded `09:00`/`15:35` IST instead of reading the freeze window from
`ops.conf` via `Get-MmConf`/`Get-MmFreeze`. If `FREEZE_START`/`FREEZE_END` are changed in
`ops.conf`, the restart-confirmation prompts will still use the old times.  
**Fix**: Replace with `(Get-MmFreeze $root).State -eq 'FROZEN'` (after dot-sourcing Policy).

### [MINOR] mia/deploy/systemd/mia-recorder.timer:8 — Persistent=true on a service with a hard stop time

`mia-recorder.service` starts with `--stop 15:35`. A Persistent replay after 15:35 starts the
recorder, which exits immediately (clean exit 0), consuming one of the `StartLimitBurst=5`
slots. Five missed days at once would hit the burst limit and mark the unit failed.
In practice only one slot replays per boot (Persistent fires once), so this is unlikely.
**Documented**: the recorder re-reads its log so replay is harmless; document explicitly.

### [MINOR] scripts/Update-MarketMind.ps1:29 — `git checkout main` via `cmd /c` suppresses stderr

`cmd /c "git -C \"$root\" checkout main >nul 2>&1"` swallows all output. If the checkout
fails for a reason other than "already on main", the operator sees only the generic fallback
message on line 30. The subsequent `$LASTEXITCODE` check correctly refuses to continue, but
the cause is lost.  
**Fix**: Capture stderr to a variable for the error message rather than directing to `nul`.

### [NOTE] deploy/systemd/aiad-reference-daily.timer:7 — Persistent=true, no ExecCondition

A missed weekday comparison fires on the next boot regardless of time of day. The comparison
is read-only analytics (Liquide vs MIA) and its service exits gracefully, so a late-boot
replay is harmless. No change needed; add a brief comment confirming this is intentional.

### [NOTE] deploy/systemd/marketmind-preopen-check.timer:9 — Persistent=true is safe

`launch_tasks.py preopen` guards its own 08:30–15:30 window and always exits 0. A late-boot
replay produces a one-line "outside window" message and exits. Confirmed safe.

### [NOTE] scripts/Install-StudySchedule.ps1 / Install-WslWatchdog.ps1 — account binding

Both use `$env:USERDOMAIN\$env:USERNAME` for `New-ScheduledTaskPrincipal`. Tasks are
registered for the user who runs the script (the logged-in `vasun` account on the live
machine, invoked from `Invoke-MmEnsureRegistrations` without elevation). Correct; no change
needed. If a future installer runs elevated under a different account, the tasks would bind to
that account's session — document this risk.

### [NOTE] scripts/Update-MarketMind.ps1:80–84 — re-exec after self-update

`$Reason` is stripped from `$PSBoundParameters` and passed via `$env:MARKETMIND_FORCE_REASON_B64`
because spaces do not survive a PS 5.1 native argument list. `-SkipLog:($env:MARKETMIND_UPDATE_REEXEC -eq '1')`
prevents double-logging the incident. Correct; the comment at line 82 explains the pattern.

---

## Test results

| Suite | Command | Result |
|---|---|---|
| PowerShell parse | `[Parser]::ParseFile` on all `.ps1` | **51/51 PASS** |
| Ops logic | `scripts/tests/Test-OpsScripts.ps1` | **ALL PASSED** (51 checks) |
| WSL ops tests | `tests/ops/` (Python) | not executable on dev Windows machine; no failures from static analysis |

## Safety checklist (all pass)

- No `place_order`, `modify_order`, `cancel_order` anywhere in reviewed files
- No hardcoded credentials or tokens
- Orchestrator not called directly from launcher (only via HTTP health probe)
- Dashboard JS not involved in these scripts
- Telegram/Notifier not touched; forwarding switch stays OFF

## Scenario matrix

| Scenario | Result |
|---|---|
| No WSL installed | `$distros -notcontains $Distro` triggers bootstrap |
| WSL running, services down | watchdog's `start-services` branch correct |
| Second run of any script | Idempotent (stamps, `Get-ScheduledTask` -Force, `Remove-MmStaleShortcuts`) |
| Failed `git pull` | Stash + backup branch + `reset --hard`; backup preserved |
| `index.lock` present, no git running | Lock removed; logged |
| Local uncommitted changes | Stashed to `update-backup-<stamp>` before reset |
| Machine not in `live-machines.txt` | Study and watchdog tasks silently removed |
| Unicode in console | Only ASCII used in output strings; `UTF8Encoding($false)` for VS Code settings write |
| `%LOCALAPPDATA%` per-user | All log and incident paths use `$env:LOCALAPPDATA` (per-user); correct under `vasun` |
