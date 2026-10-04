# MIA — WSL2 Standalone Setup (legacy)

> **Legacy layout.** New machines use `.\bootstrap.ps1` (see the [repository README](../README.md#how-to-run)),
> which installs into `/opt/mia` with rendered units from `deploy/systemd/`. This directory documents the
> original layout that still runs the first development machine until it is migrated (tracker T-086).
> `install-wsl.ps1` and `scripts/market-intelli.ps1` were removed; the `mia.local` Caddy route is
> currently invalid (T-085), so use <http://localhost:3000>.

Run all MIA services inside WSL2 under systemd so they start automatically,
restart on crash, and are reachable at **http://mia.local** from any browser
on this Windows machine — no port numbers required.

---

## Prerequisites

| Requirement | Check |
|---|---|
| Windows 11 | `winver` |
| WSL2 + Ubuntu 22.04+ | `wsl --list --verbose` |
| systemd enabled in WSL2 | See step 1 |
| D: drive accessible from WSL2 | `ls /mnt/d/Projects/` |
| Python 3.11+ in WSL2 | `python3 --version` |
| Node.js 18+ in WSL2 | `node --version` |

---

## Step 1 — Enable systemd in WSL2 (one-time)

Open `%USERPROFILE%\.wslconfig` in Notepad and add:

```ini
[wsl2]
systemd=true
localhostForwarding=true
memory=6GB
processors=4
```

Then restart WSL2:

```powershell
wsl --shutdown
wsl -d Ubuntu
```

Verify: `systemctl status` should show systemd running.

---

## Step 2 — Run the setup script (one-time)

Inside Ubuntu WSL2, from the repo root:

```bash
bash wsl/setup.sh
```

This script:
- Installs Python venv at `.venv-wsl/` (beside the Windows `.venv`)
- Installs all Python dependencies
- Builds Next.js in **production mode** (`npm run build`)
- Installs Caddy as the reverse proxy
- Deploys all systemd unit files to `/etc/systemd/system/`
- Copies env files to `/etc/mia/` (protected, chmod 600)

---

## Step 3 — Add mia.local to Windows hosts (one-time, as Administrator)

```powershell
.\scripts\setup-network-access.ps1
```

This adds `127.0.0.1  mia.local` to the Windows hosts file.
WSL2's `localhostForwarding=true` already forwards Caddy's port 80 to Windows.

---

## Step 4 — Start the stack

```bash
# Inside WSL2:
sudo systemctl start mia.target

# Auto-start on every WSL boot:
sudo systemctl enable mia.target
```

Open **http://mia.local** in any Windows browser. All done.

---

## Daily operations

| Task | Command (WSL2) |
|---|---|
| Start everything | `sudo systemctl start mia.target` |
| Stop everything | `sudo systemctl stop mia.target` |
| Restart one service | `sudo systemctl restart mia-orchestrator` |
| Check status | `systemctl status 'mia-*'` |
| Tail all logs | `journalctl -f -u 'mia-*'` |
| Tail one service | `journalctl -f -u mia-orchestrator` |
| See errors only | `journalctl -p err -u 'mia-*'` |

Or from Windows PowerShell: `wsl -d Ubuntu-22.04 -- bash start-mia.sh status` (run from the repository).

---

## Update workflow

```bash
# Inside WSL2:
cd "/mnt/d/Projects/Market Inteli Assist"
git pull origin develop
pip install -r orchestrator/requirements.txt   # if deps changed
cd athena/app/client && npm run build           # if frontend changed
sudo systemctl restart mia.target
```

---

## URL map (via Caddy on port 80)

| Path | Service | Port |
|---|---|---|
| `/` | Athena Client (Next.js) | 3000 |
| `/api/*` | Athena API (FastAPI) | 8000 |
| `/broker/*` | Athena API — Kite broker | 8000 |
| `/orchestrator/*` | Orchestrator (FastAPI) | 8001 |
| `/tracker/*` | Trade Tracker (FastAPI) | 8002 |
| `/health` | Aggregated health (Orchestrator) | 8001 |
| `/insight/*` | Project Insight (read-only) | 4173 |

---

## Service dependencies

```
mia.target
├── mia-client.service     (Next.js :3000)
├── mia-athena.service     (FastAPI :8000)
├── mia-orchestrator.service  (needs mia-athena)
├── mia-tracker.service    (FastAPI :8002)
└── mia-insight.service    (read-only :4173)

mia-notifier.service       NOT in target — start manually
                           only after Orchestrator approval is wired
```

---

## Kite access token (required on trading days)

The Kite access token in `/etc/mia/athena.env` expires daily. Before 09:15 IST:

```bash
# Edit the token:
sudo nano /etc/mia/athena.env
# Update: KITE_ACCESS_TOKEN=<new-token>

# Restart Athena API:
sudo systemctl restart mia-athena
```

---

## Troubleshooting

**http://mia.local does not load**
- Check Caddy: `systemctl status caddy`
- Check Caddy config: `sudo caddy validate --config /etc/caddy/Caddyfile`
- Check `localhostForwarding=true` is in `.wslconfig` and WSL was restarted after adding it

**Service fails to start**
- `journalctl -u mia-orchestrator --no-pager -n 50`
- Check env file: `sudo cat /etc/mia/orchestrator.env`

**Next.js shows old code**
- `cd /mnt/d/Projects/Market\ Inteli\ Assist/athena/app/client && npm run build`
- `sudo systemctl restart mia-client`

**Port 80 already in use**
- `sudo lsof -i :80` — find the process, stop it, then start Caddy
