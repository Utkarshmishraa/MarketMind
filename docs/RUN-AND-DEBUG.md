# Run and debug MarketMind (one page)

Short map for whoever has to start, check or debug the stack. Details live in `docs/OPERATIONS.md` (operator manual)
and `docs/AGENT_GUIDE.md` (developer commands). Checked by `tests/ops/test_run_and_debug_doc.py`: every systemd unit,
every port of OPERATIONS §6 and every root `.cmd` must be listed here, and every repository path named here must exist.

Rules that always apply: the system never places, modifies or cancels a broker order; no changes 08:15-15:45 IST on
trading days (`docs/PROCESS.md`); never print or read the env files that hold credentials.

## 1. Where things run

Everything runs inside WSL `Ubuntu-22.04` under systemd. The code in this checkout is deployed to `/opt/mia`
(MIA) and `/opt/marketmind`; AIAD data lives in `/var/lib/aiad`. Unit templates: `mia/deploy/systemd/` (MIA) and
`deploy/systemd/` (AIAD + MarketMind ops). Wrapper CLI: `scripts/marketmind.sh` (installed as `marketmind`).

### Services and ports (OPERATIONS §6)

| Unit | Port | What | First check |
|---|---|---|---|
| `mia-athena` | 8000 | Kite session, quotes, news, portfolio | `curl -s localhost:8000/health` |
| `mia-orchestrator` | 8001 | decisions, risk, ideas, approval inbox, `/dashboard` | `curl -s localhost:8001/health/ready` |
| `mia-tracker` | 8002 | trade lifecycle, daily risk state | `curl -s localhost:8002/health/ready` |
| `mia-client` | 3000 | MIA web client | `curl -sI localhost:3000/dashboard` |
| `mia-insight-data` | 8004 | option chain / OI / minute snapshots from Kite | `curl -s localhost:8004/health` |
| `mia-insight` | 4173 | Insight dashboard (Kite data) | open `http://localhost:4173/` |
| `mia-insight-reference` | 4174 | original Insight, comparison only | open `http://localhost:4174/` |
| `mia-collector` | 8005 | signal engine collector, observe-only (optional) | `curl -s localhost:8005/health` |
| `mia-lan-gateway` | 3001 | home Wi-Fi gateway to :3000, read-only (optional) | `curl -sI localhost:3001/dashboard` |
| `aiad-api` | 8766 | AI app API (advisory only) | `marketmind health` |
| `aiad-web` | 3100 | AI app web | open `http://localhost:3100/` |
| Ollama (Windows app) | 11434 | local AI models | `curl -s localhost:11434/api/tags` |

### Timers and one-shot units

| Unit | When | What |
|---|---|---|
| `marketmind-watchdog` (.service + .timer) | every minute | health checks, bounded restarts, incident reports (`scripts/watchdog.sh`) |
| `marketmind-preopen-check` (.service + .timer) | Mon-Fri 08:35 | read-only go/no-go (`scripts/go_no_go.py`) |
| `marketmind-session-bundle` (.service + .timer) | Mon-Fri 19:20, rerun 08:00 | nightly session bundle (`scripts/session_bundle.py`) |
| `marketmind-disk-guard` (.service + .timer) | daily 19:30 | free-space history (`scripts/disk_guard.py`) |
| `mia-ban-list` (.service + .timer) | Mon-Fri 07:30-21:30 | NSE F&O ban list into the Orchestrator |
| `mia-batches` (.service + .timer) | Mon-Fri 16:00-20:00 | after-close batch jobs |
| `mia-recorder` (.service + .timer) | Mon-Fri 08:50 | live-session recorder |
| `mia-insight-compare` (.service + .timer) | Mon-Fri 09:20, 09:45, then 10:15-15:15 hourly | remote Insight vs Kite comparison |
| `aiad-warm` (.service + .timer) | Mon-Fri 08:55 | load the local model |
| `aiad-cool` (.service + .timer) | Mon-Fri 16:00 | unload the local model |
| `aiad-knowledge-intake` (.service + .timer) | every 2 min | Orchestrator evidence into AIAD knowledge |
| `aiad-reference-daily` (.service + .timer) | Mon-Fri 16:30 | daily reference comparison |
| `mia.target`, `marketmind.target` | - | group units: start/stop the whole stack |

`systemctl list-timers 'mia-*' 'aiad-*' 'marketmind-*'` shows last and next run. The watchdog reports a listed timer
that has not fired for its period + 5 minutes (advisory, never a restart).

## 2. Windows one-click files (repository root)

| File | What |
|---|---|
| `Launch-MarketMind.cmd` | first run installs; every run starts the stack, icons, tasks and timers |
| `Update-MarketMind.cmd` | git pull + deploy inside WSL + health (refuses in the freeze) |
| `Repair-MarketMind.cmd` | check and repair WSL, GPU, local AI, terminal profile |
| `Status-MarketMind.cmd` | read-only status: role, commit, services, Kite, timers, disk |
| `Morning-Check.cmd` | read-only GO / NO-GO for the session |
| `MarketMind-Tools.cmd` | one menu for the tools below |
| `Crash-Report.cmd` | read-only crash report after a crash |
| `Export-MarketMind-Session.cmd` | export today's session file |
| `Import-MarketMind-Session.cmd` | import a session file from another machine |
| `Study-MarketMind-Session.cmd` | evening study: fresh export, import, aggregate report |
| `Build-MarketMind-Data.cmd` | build replay/backtest data after the close |
| `Load-FNO-Ban-List.cmd` | load the NSE F&O ban list (NSE first, else paste) |
| `Signal-Engine-Mode.cmd` | signal engine observe (safe) or submit (typed confirmation) |
| `Run-Fault-Drills.cmd` | self-healing drills, after the close only |
| `Move-MarketMind-Owner.cmd` | hand the stack to another Windows account |
| `Enable-Phone-Access.cmd` / `Disable-Phone-Access.cmd` | home Wi-Fi access via the LAN gateway |
| `Enable-LAN-Access.cmd` / `Disable-LAN-Access.cmd` | aliases of the phone access files |
| `Diagnose-LAN-Access.cmd` | read-only LAN access diagnosis |
| `Enable-Remote-Access.cmd` / `Disable-Remote-Access.cmd` | private Tailscale access |

The PowerShell behind them is in `scripts/` (shared helpers in `scripts/MarketMind-Shared.ps1`).

## 3. Everyday commands (PowerShell)

| Goal | Command |
|---|---|
| Health of every service | `wsl -- marketmind health` |
| Full read-only check with a report | `wsl -u root -- marketmind verify` (`/var/log/marketmind/verify/`) |
| Which units run | `wsl -- marketmind status` |
| Start / restart / stop all | `wsl -u root -- marketmind start` / `restart` / `stop` (outside the freeze) |
| Restart one service | `wsl -u root -- systemctl restart mia-orchestrator` (outside the freeze) |
| Live logs | `wsl -- marketmind watch mia` · `wsl -- marketmind watch aiad` |
| Last lines of one unit | `wsl -u root -- journalctl -u mia-athena -n 100 --no-pager` |
| Logs of a past day | `wsl -u root -- marketmind logs show --day 2026-10-08 --service athena` |
| What logs exist | `wsl -u root -- marketmind logs coverage` |
| Watchdog incidents | `wsl -- marketmind incidents`, then `wsl -- marketmind incident <file>` |
| Freeze state now | `python3 scripts/mm_policy.py state` |

## 4. Debugging: where to look

| Symptom | Look at |
|---|---|
| A service is down or restarting | `marketmind health`, then the newest file in `/var/log/marketmind/incidents/` (watchdog report with health answers, ports and the last 150 log lines) |
| `/health/ready` says not ready | the failing loop is named in the answer; `journalctl -u <unit>` |
| Prices stale / Insight empty | Kite session: `curl -s localhost:8000/broker/kite/status`; log in again from Settings |
| Snapshots missing | `curl -s localhost:8004/api/snapshots/status` (`last_error`) |
| Batch failed after the close | `/batches` page, `journalctl -u mia-batches`, `/opt/mia/orchestrator/data/batch_scheduler/state.json` |
| Timer did not run | `systemctl list-timers`, `systemctl status <name>.timer` |
| Watchdog view of the platform | `/var/lib/marketmind/status.json` (`checked_at`, `written_at`, `required_failing`) |
| Evening numbers | `evidence/sessions/<date>-<host>/REPORT.md` (leading metrics L2-L8, targets proposed) |
| Disk | `wsl -- df -h /`; disk guard history (`scripts/disk_guard.py`) |

Data locations (all owned by the `mia` service user, read as root):

| Data | Where |
|---|---|
| Decisions, ideas, evidence, Operations events | `/opt/mia/orchestrator/data/orchestrator.sqlite3` |
| Trade tracker | `/opt/mia/trade_tracker/data/tracker.sqlite3` |
| Option-chain minute snapshots | `/var/lib/mia/insight-data/snapshots.db` |
| Archive (bundles, incident + verify tarballs) | `/var/lib/mia/archive/<yyyy>/<mm>/` |
| Logs config and retention | `mia/config/logging.yaml` (journald 120 days, incidents and verify reports 400 days then archived) |
| Deploy history | `/var/log/mia-deploy.log`, `/var/log/marketmind-install.log` |

## 5. Developer loop (dev machine, never logs in to Kite)

| Step | Command |
|---|---|
| Ops tests | `wsl.exe -d Ubuntu-22.04 -- bash -c "cd /mnt/c/DONOTDELETE/MarketMind && /opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider tests/ops"` |
| PowerShell ops tests | `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/tests/Test-OpsScripts.ps1` |
| Watchdog helpers | `bash tests/ops/test_watchdog_lib.sh` |
| Session report | `bash scripts/test-session-report.sh` (inside WSL) |
| Release gate | `bash scripts/release-gate.sh` (run by the pre-push hook for `main`) |
| Promote to main | `bash scripts/promote-main.sh` (outside the freeze) |

Other suites per folder: `docs/AGENT_GUIDE.md`. Decisions and their reasons: `docs/DECISIONS.md`.
