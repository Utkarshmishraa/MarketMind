# 01 — Platform & self-healing (test committee agent 1, T-097)

- Date/time: Mon 5 Oct 2026, 06:20–06:30 IST (before the first LIVE SHADOW session, 09:15)
- Mode: **read-only**. No faults injected, no services stopped/restarted/killed, no `wsl --shutdown`, no Kite login
  change, nothing approved, no code edited or committed. `marketmind verify` was run (its own report file in
  `/var/log/marketmind/verify/` is the only write; it also issues one `POST /api/orchestrator/replay/kite` for
  2026-10-02, which is an in-memory replay report with a 300 s cache — no orders, no inbox/tracker writes).
- Deployed commit: `2ffc434` (athena/orchestrator/tracker all report `2ffc434`). Note: an update was run by
  someone else at 06:16:39 and again at 06:22:24 IST (maintenance flag in the watchdog journal); all units were
  restarted at 06:17:06 and 06:22:50. Results below are after the 06:22 restart.

## Results

| ID | Check | Expected | Observed | PASS/FAIL/BLOCKED | Evidence |
|---|---|---|---|---|---|
| P-01 | `wsl -d Ubuntu-22.04 -- marketmind health` | 7/7 PASS, running commit = deployed | 7/7 PASS (Athena, Orchestrator, Tracker, Dashboard, AIAD API via web, AIAD Web, Ollama); deployed 2ffc434, running athena/orchestrator/tracker=2ffc434; watchdog last check 06:23:57 all ok | PASS | console output, 06:24 |
| P-02 | `wsl -u root -- marketmind verify` | ALL CHECKS PASSED | 23/23 PASS (9 services, GET routes athena 64 / orchestrator 37 / tracker 10 / insight-data 8 with no 500s, 8 pages, 6 news CORS paths, news consolidated, orchestrator /health < 8 s, replay 2026-10-02); 10/10 machine-readiness OK incl. Kite logged in today, NIFTY contract facts FRESH | PASS | `/var/log/marketmind/verify/20261005-062427.md` |
| P-03 | `systemctl list-timers` | watchdog every 60 s; session timers scheduled for today | watchdog 60 s (last 06:23:56); mia-recorder.timer 08:50; aiad-warm 08:55; insight-compare 09:20; insight-archive 15:50; aiad-cool 16:00; mia-batches 16:00. **Also a transient `mia-recorder-20261005.timer` at 08:50** → two recorders at once (F-01-02) | PASS (with finding) | timers list 06:24:38 |
| P-04 | Watchdog unit/config | timer active; oneshot; maintenance flag off; FAIL_LIMIT/RESTART_BUDGET set | timer active since 4 Oct 00:35 (OnBootSec 90, OnUnitActiveSec 60); maintenance off; `FAIL_LIMIT=3` min, `RESTART_BUDGET=3`/unit/h, then `needs-human` incident; 2 h max maintenance; status.json fresh | PASS | `/etc/systemd/system/marketmind-watchdog.{timer,service}`, `scripts/watchdog.sh` |
| P-05 | Restart budgets in unit files | `Restart=on-failure` + StartLimit on every long-running unit | athena/orchestrator/tracker/client/insight-data/aiad-api/aiad-web: on-failure, 5 s, burst 5/120 s, TimeoutStop 20 s; insight/insight-reference: on-failure 10 s, burst 3/60 s; NRestarts=0 on all; recorder/batches oneshot-style `Restart=no` | PASS (with finding F-01-06) | `systemctl show` output |
| P-06 | Orchestrator graceful stop | stops on SIGTERM within TimeoutStopSec | 06:17:06 stop **timed out after 20 s → SIGKILL** of uvicorn + 4 child uvicorn PIDs ("Waiting for connections to close") | FAIL | `journalctl -u mia-orchestrator --since 06:15` (F-01-03) |
| P-07 | `marketmind incidents` | listing works; incidents redacted, AI analysis attached | 7 incidents (4 Oct 00:38 ×4, 00:44 tracker, 11:22 orchestrator "deactivating", 5 Oct 00:20 aiad-api "failed"); each has 1 AI-analysis section (AIAD router / Ollama qwen3:8b fallback); 0 hits for `token/secret/password/api_key` followed by a 12+ char value | PASS | `/var/log/marketmind/incidents/`, `journalctl -u marketmind-ai-*` |
| P-08 | Deployed checkout cleanliness `git -C /opt/marketmind status` | clean at deployed commit | detached HEAD at 2ffc434 (expected for a release); 1 untracked dir `evidence/insight-reference/compare-2026-10-04T224237/` written into the deployed tree | PASS (with finding F-01-08) | git status output |
| P-09 | Disk space | > 3 GB free on WSL root (watchdog advisory threshold) | WSL `/` 943 G free (2 %); journal 401 M; `/var/log/marketmind` 288 K; `/var/lib/mia` 476 M; Windows C: 525 G, D: 220 G free | PASS | `df -h`, `du -sh` |
| P-10 | No Windows process on stack ports (runtime rule) | none listening on 3000/3100/4173/4174/8000–8004/8766 | none | PASS | `Get-NetTCPConnection` |
| P-11 | Windows browser path (`localhost` vs `127.0.0.1`) | both answer promptly | `127.0.0.1:*` 200 in < 1 s; `http://localhost:3000/dashboard` and `localhost:8001/health` 200 only after **~21 s** (`localhost` → `::1` first, services bind 127.0.0.1 only); 20 s client timeout fails | FAIL | PowerShell `Invoke-WebRequest` timings (F-01-05) |
| P-12 | Nightly batches healthy before the session | `mia-batches.service` succeeded | **failed** 03:11:46: `market_events 2026-10-01 FAILED (exit 2) attempts=3`; `nse_fo_ban`, `nse_board_meetings`, `nse_event_calendar` UNAVAILABLE (ReadTimeout); minute_history/insight_archive/scoreboard SUCCESS | FAIL | `journalctl -u mia-batches` (F-01-01) |
| P-13 | Static review `scripts/Start-MarketMind.ps1` | no obvious faults | first-run detection uses `systemctl list-unit-files X` exit code, which is **0 even for a missing unit** on systemd 249 → bootstrap never offered on a fresh distro (F-01-07); otherwise OK (stray-process kill limited to project command lines) | FAIL (minor) | file review + `list-unit-files nonexistent` exit=0 |
| P-14 | Static review `scripts/Update-MarketMind.ps1` | no obvious faults | market-hours prompt window 09:00–15:35 only (recorder starts 08:50); on pull failure auto `stash -u` + backup branch + `reset --hard` (non-destructive but surprising on a dev checkout); localhost checks slow (P-11) | PASS (notes F-01-09) | file review |
| P-15 | Static review `scripts/Repair-MarketMind.ps1` | no market-hours disruption without asking | `wsl --update` runs unconditionally when elevated (not gated by market hours); a WSL package update can terminate running distros (not reproduced — would be a drill) | FAIL (risk) | file review (F-01-04) |
| P-16 | Static review `scripts/Install-DesktopLauncher.ps1` | no obvious faults | none found | PASS | file review |
| P-17 | `marketmind status` / `health` coverage | every stack unit shown | `status` UNITS list omits mia-insight and mia-insight-reference; `health` does not probe :4173/:8004 (verify and watchdog do) | PASS (note F-01-10) | `scripts/marketmind.sh` |
| D-01 | Drill: kill a service (SIGKILL) → systemd restart + incident + AI analysis | — | not run | BLOCKED | deferred until after 15:45 IST — live session |
| D-02 | Drill: `systemctl stop` a service → watchdog restarts + incident | — | not run | BLOCKED | deferred until after 15:45 IST — live session |
| D-03 | Drill: freeze (SIGSTOP) → 3 failed checks → restart | — | not run | BLOCKED | deferred until after 15:45 IST — live session |
| D-04 | Drill: restart budget stops flapping (needs-human after 3/h) | — | not run (code path reviewed in P-04 only) | BLOCKED | deferred until after 15:45 IST — live session |
| D-05 | Drill: reboot WSL (`wsl --shutdown`) → stack returns | — | not run | BLOCKED | deferred until after 15:45 IST — live session |
| D-06 | Launcher on a clean clone | — | not run (requires a new checkout + launcher run) | BLOCKED | deferred until after 15:45 IST — live session |

Counts: **PASS 12 · FAIL 5 · BLOCKED 6** (23 checks) (P-03/P-05/P-08/P-14/P-17 pass with notes).

## Findings

**F-01-01 — P0 (pre-open action) / P1 fix: nightly batch failed; F&O ban list not refreshed.**
`mia-batches.service` is `failed` since 03:11:46. `nse_fo_ban`, `nse_board_meetings`, `nse_event_calendar` are
UNAVAILABLE (ReadTimeout to NSE) on all three attempts and `market_events 2026-10-01` exited 2. The ban-list gate
(agent 3) may be running on stale data today. Repro: `wsl -d Ubuntu-22.04 -- systemctl status mia-batches;
journalctl -u mia-batches --since 02:55`. Pre-open: confirm with agent 3 what ban-list date the Orchestrator holds;
if stale, refresh before 09:15 or treat F&O ideas on ban-eligible symbols as blocked. Watchdog does not alert on
batch failures. Suspected: NSE fetcher timeouts in the market-events batch (`mia/` batch job for `market_events`,
run by `mia-batches.service`), no advisory in `scripts/watchdog.sh`.

**F-01-02 — P1 (decide before 08:50): two live-session recorders will start at 08:50.**
`mia-recorder.timer` (persistent, Mon–Fri 08:50) and transient `mia-recorder-20261005.timer` (created via
`systemd-run`, 08:50) both run `replay_lab.tools.live_session_recorder` for 2026-10-05 and append to the same
`replay_lab/data/live_sessions/2026-10-05/session_log.jsonl`. Each process keeps its own `seen_ids`, so every
inbox event (and SESSION_START/POLL rows) would be written twice — duplicated timing evidence for the first live
day. Repro: `systemctl list-timers | grep recorder; systemctl cat mia-recorder-20261005.service`. Fix (operator
decision, not done here): `wsl -u root -- systemctl stop mia-recorder-20261005.timer` before 08:50, and add a
single-instance lock to the recorder. Suspected: `mia/replay_lab/tools/live_session_recorder.py` (no lock),
whoever scheduled the transient timer.

**F-01-03 — P1: Orchestrator does not stop on SIGTERM; SIGKILLed after 20 s on every restart.**
06:17:06 stop: "Waiting for connections to close" → `State 'stop-sigterm' timed out. Killing.` (uvicorn plus 4 child
uvicorn PIDs). Every update/restart costs 20 s of Orchestrator downtime and an unclean kill of a process that writes
SQLite and runs the delivery loops. Repro: `journalctl -u mia-orchestrator --since 06:15 | grep -i kill`. Suspected:
long-lived connections (SSE/streams or dashboard keep-alive) not closed on shutdown — `mia/orchestrator/main.py` /
`api.py` lifespan; consider `--timeout-graceful-shutdown` in `/etc/systemd/system/mia-orchestrator.service`.

**F-01-04 — P1: Repair-MarketMind can disrupt the live stack without asking.**
When elevated and not `-CheckOnly`, it runs `wsl.exe --update` unconditionally; only the follow-up `wsl --shutdown`
and the aiad-api restart are gated by market hours. A WSL package update can terminate running distros. Not
reproduced (would be a drill). Repro: read `scripts/Repair-MarketMind.ps1` §2. Fix: gate `wsl --update` behind
`-not $marketHours` (or a prompt). Suspected file: `scripts/Repair-MarketMind.ps1`.

**F-01-05 — P2: `localhost` from Windows takes ~21 s; only `127.0.0.1` is instant.**
`localhost` resolves to `::1` first; services bind 127.0.0.1 only and the IPv6 attempt hangs ~21 s before IPv4
fallback. Browsers with happy-eyeballs are probably unaffected (not tested in a browser), but PowerShell clients
with < 21 s timeouts fail and `Update-MarketMind.ps1` "Browser path from Windows" checks take ~21 s each. Repro:
`Measure-Command { iwr -UseBasicParsing http://localhost:3000/dashboard }`. Suspected: WSL networking + 127.0.0.1-only
binds; `scripts/Update-MarketMind.ps1` URLs. Agent 6/7 should confirm browser behaviour on `localhost`.

**F-01-06 — P2: `marketmind restart` does not set the maintenance flag; watchdog can double-restart.**
`restart` in `scripts/marketmind.sh` calls `systemctl restart` without writing `/var/lib/marketmind/maintenance`;
with the 20 s Orchestrator stop (F-01-03) a watchdog tick sees `deactivating`, treats it as down and restarts again
with a spurious incident — matches incident `20261004-112201-mia-orchestrator-auto-restart.md` ("service is
deactivating; restarting"). Fix: set/clear the flag in `restart`, and treat `deactivating` like `activating` in
`scripts/watchdog.sh`. Also: `mia-recorder` has `Restart=no` and is not watched — a crash mid-session loses the
day's recording silently.

**F-01-07 — P2: `systemctl list-unit-files <unit>` exit code is 0 for missing units (systemd 249).**
`Start-MarketMind.ps1` uses it to decide whether MarketMind is installed, so a machine with Ubuntu-22.04 but no
MarketMind skips bootstrap and fails at "Could not start the services". `watchdog.sh` uses the same idiom but the
following `is-enabled` check masks it. `verify.py` (counts the unit name in stdout) is correct. Repro:
`wsl -- systemctl list-unit-files nonexistent-xyz.service; echo $?` → 0. Suspected: `scripts/Start-MarketMind.ps1`
line ~37, `scripts/watchdog.sh` loop.

**F-01-08 — P2: deployed tree gets untracked output.** `/opt/marketmind/evidence/insight-reference/compare-2026-10-04T224237/`
(from `mia-insight-compare`) sits in the deployed clone. Harmless for `mia update` (untracked files ignored by
preclean) but contradicts "release builds must not dirty the deployed checkout". Suspected: insight-compare job
output path.

**F-01-09 — P2: Update-MarketMind market-hours window is 09:00–15:35.** Updates at 08:45–09:00 (recorder start,
Kite pre-open, `aiad-warm` 08:55) are not prompted; align with the 08:45–15:45 window used elsewhere
(`verify.py` uses 08:55–15:45; `marketmind data bootstrap` advice uses 08:45–15:45). Suspected file:
`scripts/Update-MarketMind.ps1` (and same window in `Repair-MarketMind.ps1`).

**F-01-10 — P2: `marketmind status` omits mia-insight / mia-insight-reference; `health` does not probe :4173/:8004.**
Watchdog and verify cover them, so operator views are incomplete only. Suspected file: `scripts/marketmind.sh`
(`UNITS`, `health`).

Cross-area notes (for the owning agents, not scored here): `replay_lab/data` and `replay.sqlite3` are mode 777 and
the live `-wal/-shm` files are owned by `utkarsh` (agent 10); the local dev checkout `D:\Projects\MarketMind` has an
uncommitted edit to `mia/orchestrator/ideas/router.py` from another session (not touched).

## Pre-open checklist items from this area
1. Decide F-01-02 (stop the transient `mia-recorder-20261005.timer` before 08:50) — operator action.
2. Confirm ban-list freshness with agent 3 given F-01-01.
3. No further updates/restarts after 08:45 (each Orchestrator restart costs 20 s + SIGKILL, F-01-03).
4. Re-run `wsl -d Ubuntu-22.04 -- marketmind health` at ~09:00.
