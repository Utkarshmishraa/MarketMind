# New machine setup

Target: a Windows PC (for example with an RTX 5070 Ti) running Market Inteli Assist continuously in
WSL2. One command installs, configures, builds, starts and verifies everything. Nothing in setup
places broker orders or writes credentials.

## 1. Before you start

| Need | Why |
|---|---|
| Windows 10 21H2+ or Windows 11, admin account | WSL2 with systemd |
| Latest NVIDIA **Windows** driver (570+ for RTX 50-series) | CUDA inside WSL for local AI; never install a Linux driver in WSL |
| Git for Windows | to clone the repository |
| ~40 GB free disk | Ubuntu, Node/Python dependencies, AI models (`qwen3:14b` ≈ 9 GB, `qwen3:8b` ≈ 5 GB) |
| Zerodha Kite Connect app (API key + secret) | entered later in the app, not during setup |

## 2. Install

```powershell
git clone -b develop https://github.com/Utkarshmishraa/MIA.git
cd MIA
.\bootstrap.ps1
```

The repository is private: `git clone` opens a GitHub sign-in window (Git Credential Manager) the
first time. The production copy inside WSL is cloned from — and later updated from — this local
checkout, so no GitHub credentials are ever stored inside WSL.

Run it in **PowerShell opened as administrator**. Re-running is always safe.

What happens, in order:

1. Checks Windows build, admin rights, NVIDIA driver/GPU.
2. Installs WSL2 if missing → **reboot**, then run `.\bootstrap.ps1` again.
3. Installs Ubuntu 22.04 if missing → a window asks for a Linux username/password; when it shows a
   prompt type `exit`, then run `.\bootstrap.ps1` again.
4. Enables systemd in WSL; creates `%USERPROFILE%\.wslconfig` (60% of RAM, `vmIdleTimeout=-1`) if
   you don't have one — an existing file is never changed.
5. Runs `scripts/bootstrap-wsl.sh` inside WSL as root:
   packages → Node 20 → `mia` service account → clone of the chosen ref into `/opt/mia` →
   Python venv from `requirements/runtime.lock.txt` → GPU check, Ollama, models → `/etc/mia/*.env`
   (created once, mode 640) → `npm ci` + Next.js production build → systemd units →
   journal size cap → start → health check.
6. Registers the Windows logon task `MarketInteliAssist-WSL`, which starts the stack and keeps WSL
   alive with no terminal open.

Expected finish:

```
[PASS] Market Inteli Assist is running: http://localhost:3000
```

Options: `-Ref main` (deploy the stable branch), `-SkipModels` (pull AI models later),
`-SkipOllama`, `-NoAutostart`, `-ReplaceUnits` (take over units from an older install; old units are backed up).

## 3. After install

1. Open <http://localhost:3000/settings> → **Connect Zerodha** with your Kite API key/secret.
   Credentials are stored only in `/opt/mia/athena/app/ai/.env.local` (mode 600, never committed).
   Kite tokens expire daily: log in again before 09:15 IST.
2. `wsl -d Ubuntu-22.04 -- mia doctor` should show no `[FAIL]` lines.
3. Trading mode stays `SHADOW` and Telegram forwarding stays off (`/etc/mia/orchestrator.env`) until
   release gates and Orchestrator approval are in place.

## 4. Where things live

| Item | Location (inside WSL) |
|---|---|
| Production code | `/opt/mia` (git checkout of the deployed ref) |
| Python venv | `/opt/mia/.venv` |
| Non-secret config | `/etc/mia/athena.env`, `/etc/mia/orchestrator.env`, `/etc/mia/mia.conf` |
| Kite credentials | `/opt/mia/athena/app/ai/.env.local` (only copy) |
| Databases | `/opt/mia/orchestrator/data`, `/opt/mia/trade_tracker/data`, `/opt/mia/athena/data` |
| Logs | `journalctl -u 'mia-*'` (capped at 500 MB / 30 days); bootstrap log `/var/log/mia-bootstrap.log` |
| Deploy history | `/var/log/mia-deploy.log` |
| AI models | managed by Ollama (`ollama list`) |

Back up the `data` directories and `.env.local`; everything else is reproducible from the repository.

## 5. Updating the always-on machine

Production only changes on an explicit release. Pull the release into the Windows checkout first,
then deploy it:

```powershell
git -C C:\path\to\MIA pull                                # brings new commits from GitHub
wsl -d Ubuntu-22.04 -u root -- mia update develop          # or main, or a tag such as v0.1.0
```

`update` refuses if `/opt/mia` has local edits, fetches from the Windows checkout, checks out the exact commit, re-runs the
idempotent bootstrap (dependencies, build, units, restart, health) and **rolls back automatically**
to the previous commit if anything fails.

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `[FAIL] Driver ... is too old` | Update the NVIDIA Windows driver, reboot, re-run |
| `systemd did not start inside WSL` | `wsl --update`, `wsl --shutdown`, re-run |
| No GPU in `mia doctor` | Update the Windows driver; run `wsl --shutdown`; check `nvidia-smi` inside WSL |
| Services stop after closing terminals | Check Task Scheduler → `MarketInteliAssist-WSL` is Ready/Running; `vmIdleTimeout=-1` in `.wslconfig` |
| Kite data `STALE`/`403` | Daily token expired: Settings → Connect Zerodha |
| Anything else | `mia doctor`, then `mia logs <service>`; bootstrap details in `/var/log/mia-bootstrap.log` |
