# T-382: two Windows accounts on the live laptop, one shared data folder

Status: implemented 6 Oct 2026 (evening), not yet deployed. User facts (6 Oct): the live laptop (RTX 5070 Ti) has two
Windows accounts; `vasun` runs the stack, the user has his own account and wants exports, reports and crash reports visible
from either. Tonight's export failed ("already exists; delete it first"), the crash report demanded administrator for one
command, and the two in-session crashes were still unclassified.

## Fact: WSL is per Windows user

Microsoft Learn, *Set up a WSL development environment*: "Linux distributions installed with WSL are a per-user
installation and can't be shared with other Windows user accounts." The Ubuntu-22.04 instance with the MIA/AIAD services
therefore exists only in `vasun`'s account; the other account has no instance, cannot reach `127.0.0.1:3000` of a WSL that
runs in another user's session, and the `wsl.exe -d Ubuntu-22.04` icons fail there. Sharing or duplicating the distro is
unsupported and would mean two databases/two Kite sessions. Decision: ONE account owns and runs the stack (it already does,
24x7 under a logon task); the other account uses the LAN address (read-only until HTTPS) or switches user. Documented in
`docs/OPERATIONS.md` ("Two Windows users on one PC").

## Shared Windows-side folder

`scripts/MarketMind-Shared.ps1` (dot-sourced by Export/Import/Study/Collect-CrashReport/MarketMind-Ops/Install-DesktopLauncher):

- `Get-MmSharedDir <Kind>` -> `C:\ProgramData\MarketMind\<Sessions|CrashReports|Logs|Reports|Diagnostics>`; creates it,
  probes writability, and on the first call copies the legacy per-user files (Desktop `MarketMind-Sessions`,
  `%LOCALAPPDATA%\MarketMind` crash reports) into it. Copy only, never move/delete; `README-moved-to-shared.txt` is left
  in the old place. Fallback to the old per-user path with a `[WARN]` when the shared folder cannot be created or written.
- `Initialize-MmSharedDir`: when the process is elevated and the ACL lacks it, `icacls <root> /grant *S-1-5-32-545:(OI)(CI)M /T`
  (BUILTIN\Users by SID). The existing elevated step is Repair MarketMind -> `Install-DesktopLauncher.ps1`, which now calls it.
  Non-elevated runs only create folders (the creating user can write; the other reads until Repair has run).
- Test overrides: `MARKETMIND_SHARED_ROOT`, `MARKETMIND_SHARED_FALLBACK` (never the real ProgramData in tests).
- Inside WSL nothing changes.

## Export naming

`mia-<host>-<date>-<HHMM>.tgz` per run (the wrapper passes `--force` only for its own same-minute partial); a `-latest.tgz`
hard link (copy when linking fails) points at the newest. Study picks the newest timestamped file of the day
(`Get-MmNewestSession`), the morning rerun supersedes `mia-*-<date>*.tgz`. `session_transfer.py` is unchanged (import reads
the manifest, not the file name).

## Crash report

- Runs without administrator; each `powercfg` call is separate and `/requests` is skipped with a note when not elevated (or
  when the output says it needs administrator).
- `crash_report_wsl.sh` adds `## wsl_boot` (VM boot time from `/proc/uptime`) and `## restarts_market_hours`: per unit,
  `journalctl -u <unit> --since "<date> 09:15" --until "<date> 15:30"` filtered to systemd's own Started/Stopped/Scheduled
  restart/Failed/Main process exited lines, emitted as `RESTART <unit> <iso> <text>`. `REPORT_DATE` comes from `-Date`.
- `Get-MarketHoursReport` (PowerShell, unit-tested with fake journal text) prints the explicit block: service restarts per
  unit (or `none` / `UNKNOWN` when WSL did not answer), WSL restarts (VM boot inside the window vs Windows boot), and
  `No Windows crash in market hours` or the events in the window. An 18:26 update restart is therefore reported as
  outside market hours.
- Output file: `C:\ProgramData\MarketMind\CrashReports\crash-report-<time>.txt`.

## Tests

`scripts/tests/Test-OpsScripts.ps1` (path resolution with fake roots, migration copy-not-move + README + idempotence,
export naming, latest copy, newest-of-day, fallback when the root is blocked, doc section present),
`scripts/tests/Test-CrashReport.ps1` (restart parsing, market-hours block, evening-update exclusion, quiet-day wording,
UNKNOWN when WSL is silent, static guards), `tests/ops/test_crash_report.py` (sections, no elevation, the bash pipeline on
fake journal lines).

## For the lead / other agent

- `Set-PhoneAccess.ps1` LAN-diagnose files: use `Get-MmSharedDir 'Diagnostics'` (dot-source `MarketMind-Shared.ps1`) so both
  accounts see them; Set-PhoneAccess runs elevated, so calling `Initialize-MmSharedDir` there also grants the ACL.
- Tools menu: no new entry needed; Export/Study/Crash entries are unchanged.
- Not done: `disk_guard.py` keeps `/var/lib/marketmind/disk-guard.json` (Linux side, one instance; no Windows-side copy).
