# Run and debug MarketMind (one page)

Short map for whoever has to start, check or debug the stack. Details live in `docs/OPERATIONS.md` (operator manual)
and `docs/AGENT_GUIDE.md` (developer commands). Checked by `tests/ops/test_run_and_debug_doc.py`: every port of OPERATIONS §6 and every root `.cmd` must be listed here, and every repository path named here must exist.

Rules that always apply: the system never places, modifies or cancels a broker order; no changes 08:15-15:45 IST on
trading days (`docs/PROCESS.md`); never print or read the env files that hold credentials.

## 1. Where things run

Since 21 Oct 2026 the services run in Docker (`deploy/docker/compose.yaml`; commands: `docs/COMMANDS.md`). The WSL
systemd tier is retired (T-1162/T-1178/T-1204, 21-22 Oct 2026): no unit files, no `marketmind` CLI, no WSL launchers.
WSL keeps only the release gate's test environment (`mia/scripts/bootstrap-wsl.sh`).

### Services and ports (OPERATIONS §6)

| Unit | Port | What | First check |
|---|---|---|---|
| `mia-server` | 8000 | Kite session, quotes, news, portfolio | `curl -s localhost:8000/health` |
| `mia-orchestrator` | 8001 | decisions, risk, ideas, approval inbox, `/dashboard` | `curl -s localhost:8001/health/ready` |
| `mia-tracker` | 8002 | trade lifecycle, daily risk state | `curl -s localhost:8002/health/ready` |
| `mia-client` | 3000 | MIA web client | `curl -sI localhost:3000/dashboard` |
| `mia-insight-data` | 8004 | option chain / OI / minute snapshots from Kite | `curl -s localhost:8004/health` |
| `mia-collector` | 8005 | signal engine collector, observe-only (optional) | `curl -s localhost:8005/health` |
| `aiad-api` | 8766 | AI app API (advisory only, on demand: `scripts/mm.ps1` ai status) | `curl -s localhost:8766/health` |
| `aiad-web` | 3100 | AI app web | open `http://localhost:3100/` |
| Ollama (Windows app) | 11434 | local AI models | `curl -s localhost:11434/api/tags` |

### Schedules

The one batch schedule is `mia/config/batches.yaml`, run by the Docker jobs container (`batch_scheduler.loop`). The
Docker watchdog is `deploy/docker/watchdog.py` (scheduled task: `deploy/docker/Install-DockerWatchdog.ps1`, thresholds
in `deploy/ops.conf`). The morning go/no-go script (`scripts/go_no_go.py`) still targets the retired WSL loopback ports
and has no Docker launcher yet.

## 2. Windows one-click files (repository root)

| File | What |
|---|---|
| `Backup-MarketMind-Data.cmd` | copy local-data to an external disk as a dated, SHA-256 verified backup (outside 08:15-15:45 IST) |
| `deploy/docker/Run-Docker.ps1` | build or start the Docker app; Tailscale Serve is documented in `docs/DOCKER-LOCAL.md` |

The PowerShell behind them is in `scripts/` and `deploy/docker/`. The WSL-only launchers (session export/import/study, data build, ban-list load, engine mode, fault drills, crash report, Tools menu) were retired with the systemd tier (T-1204).

## 3. Everyday commands

The WSL systemd stack (`marketmind ...`, `systemctl`, `journalctl`) is retired: the app runs in Docker. Commands live in one place: [`docs/COMMANDS.md`](COMMANDS.md) (verified on the live PC, kept current; do not copy commands here).

## 4. Debugging: where to look

| Symptom | Look at |
|---|---|
| A service is down or restarting | `docker ps` (health column), then the Docker watchdog log (`deploy/docker/watchdog.py`) |
| `/health/ready` says not ready | the failing loop is named in the answer; `docker logs <container>` |
| Prices stale / Insight empty | Kite session: `curl -s localhost:8000/broker/kite/status`; log in again from Settings |
| Snapshots missing | `curl -s localhost:8004/api/snapshots/status` (`last_error`) |
| Batch failed after the close | `/batches` page, `docker logs` of the jobs container |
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
| Session report | `bash scripts/test-session-report.sh` (inside WSL) |
| Release gate | `bash scripts/release-gate.sh` (run by the pre-push hook for `main`) |
| Release | develop -> main pull request (owner merges), then `scripts/mm.ps1` deploy (`docs/COMMANDS.md`) |

Other suites per folder: `docs/AGENT_GUIDE.md`. Decisions and their reasons: `docs/DECISIONS.md`.
