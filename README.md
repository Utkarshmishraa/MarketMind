# MarketMind

Market Minds Intelli Assist — one bundle for two projects that run together on a Windows PC inside WSL:

| Project | What it does | URL |
|---|---|---|
| **MIA** — Market Inteli Assist (`mia/`) | Market dashboard, Orchestrator (ideas, risk gates, approval inbox), Trade Tracker. Decision support only — **never places orders**. | <http://127.0.0.1:3000> |
| **AIAD** (`aiad/`) | The AI system: local models, AI runtime, chat, research/data views, market intelligence over MIA's API | <http://127.0.0.1:3100> |

> **Something broken and nobody around to help?** Follow [docs/OPERATIONS.md](docs/OPERATIONS.md) — every command,
> symptom → fix, and how to roll back. The essentials are in [Operate](#operate) below.

Both live in this one repository as normal folders (moved in 4 Oct 2026; earlier history stays in the archived
`Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD` repositories), together with the launcher, installer, watchdog
and the single VS Code workspace. `main` is the tested release, `develop` the integration branch.

## Run it (any Windows 10/11 machine)

```powershell
git clone https://github.com/Utkarshmishraa/MarketMind.git
cd MarketMind
.\Launch-MarketMind.cmd
```

The first run installs everything (one administrator prompt; WSL may need a reboot or a Linux username —
it tells you, then run the launcher again) and puts a **MarketMind** icon on the Desktop. After that, just
click the icon. It:

1. keeps WSL running 24x7 and stops stray Windows copies of the servers (MarketMind runs only inside WSL),
2. starts every server under systemd (auto-restart) and waits until MIA and AIAD answer,
3. opens **one VS Code window inside WSL** with MIA and AIAD and **two split terminals**:
   **MIA servers** (Athena, Orchestrator, Tracker, Client, Insight + watchdog) · **AIAD servers** (API, Web),
4. opens both dashboards in the browser.

First time in VS Code only: when it asks *"Do you trust the authors?"*, tick the parent-folder option and
click **Yes** (untrusted folders do not run the terminal tasks). Then connect Zerodha in MIA → Settings
(daily login before 09:15 IST).

Requirements: Windows 10 21H2+/11, Git, VS Code, internet for the first install. GPU AI: latest NVIDIA
Windows driver (570+ for RTX 50-series). If Ollama is already installed on Windows it is reused (WSL runs
with mirrored networking); otherwise it is installed inside WSL with `qwen3` models sized to the GPU.

**Analysis machine (RTX 5070 Ti, Qwen 14B + optional Claude/Codex):** see [docs/RTX5070TI_SETUP.md](docs/RTX5070TI_SETUP.md).
Daily operator actions (Zerodha login, health, SHADOW check, notes, Liquide screenshots) are on MIA's **Session control** page.

## Update

Double-click **Update MarketMind** on the Desktop (or run `Update-MarketMind.cmd`): it pulls the latest code of
this checkout's branch from GitHub, deploys it inside WSL (MIA + AIAD, rolls back if unhealthy) and shows health.
The MarketMind launcher tells you when an update is available. **MarketMind Terminal** opens a Linux shell in WSL.
**Repair MarketMind** checks and fixes the machine: NVIDIA driver and GPU inside WSL (`nvidia-smi`), `wsl --update`,
Ollama and models, the VS Code WSL extension, a Windows Terminal "MarketMind (WSL)" profile, desktop icons, health.

## Operate

Every market morning, before 09:15 IST: click **MarketMind** → MIA **Settings → Connect Zerodha** →
`wsl -- marketmind health` (all PASS) → MIA **Session control** (all checks PASS).

```powershell
wsl -- marketmind health             # every server, AIAD and local AI: PASS/FAIL
wsl -u root -- marketmind verify     # full release check: services, every route, pages, news from the browser; report in /var/log/marketmind/verify
wsl -- marketmind status             # which services run
wsl -- marketmind incidents          # self-healing and advisory reports, newest first
wsl -- marketmind incident           # the latest report, with the local-AI analysis
wsl -- marketmind watch mia          # live logs (also: watch aiad)
wsl -u root -- marketmind restart    # restart everything (~1 min, data is safe)
wsl -u root -- marketmind stop       # stop everything (pauses the watchdog); start: marketmind start
wsl -u root -- systemctl reset-failed aiad-api; wsl -u root -- systemctl restart aiad-api   # one service stuck in FAIL
wsl -u root -- journalctl -u mia-orchestrator -n 100 --no-pager                         # last log lines of one service
wsl -u root -- marketmind update     # deploy this checkout's branch (MIA + AIAD; rolls back if the install fails)
wsl -u root -- marketmind update known-good-2026-10-05   # go back to the last verified version
wsl -- tail -5 /var/log/mia-deploy.log                   # deploy history (old -> new commit)
wsl -- mia doctor                    # deep MIA diagnostics (never prints secrets)
wsl --shutdown                       # last resort when WSL hangs; then click MarketMind
```

Quick checks: Kite `curl.exe -s http://127.0.0.1:8000/broker/kite/status` · mode must be SHADOW
`curl.exe -s http://127.0.0.1:8001/api/orchestrator/status` · Telegram must be off
`curl.exe -s http://127.0.0.1:8001/api/orchestrator/inbox` · today's risk state
`curl.exe -s http://127.0.0.1:8002/api/tracker/risk-day` · Kite snapshots `curl.exe -s http://127.0.0.1:8004/api/snapshots/status` ·
Kite contract facts `curl.exe -s http://127.0.0.1:8001/api/orchestrator/contract-facts` (NIFTY must be FRESH after 08:35) ·
data sources `curl.exe -s http://127.0.0.1:8004/api/sources`.
From Windows always use `127.0.0.1`, not `localhost`: Windows tries `::1` first and the WSL services listen on
127.0.0.1 only (loopback-only by design), so `localhost` can stall ~21 s before falling back (T-223).
Symptom → fix table, ports and data locations: [docs/OPERATIONS.md](docs/OPERATIONS.md).

Self-healing: [docs/RUNBOOK.md](docs/RUNBOOK.md). Testing: [docs/TESTING_COMMITTEE.md](docs/TESTING_COMMITTEE.md).
Developing: edit in the VS Code window, commit on `develop`, run the release gate on the exact commit, push
`develop` and `main` only when it passes, then `marketmind update` deploys it (verify + automatic rollback):

```powershell
wsl -d Ubuntu-22.04 -- bash /mnt/c/DONOTDELETE/MarketMind/scripts/release-gate.sh HEAD   # every test suite on the commit
git push origin develop; git push origin develop:main
wsl -u root -- marketmind update develop
```

After the close (automatic, `mia-batches` timer 16:00-20:00 IST, catches up missed days): market-event calendar,
option-snapshot archive, 1-minute history, daily scoreboard vs Liquide, historical backtest fetch + run. Details:
[docs/BATCHES_AND_CALENDAR.md](docs/BATCHES_AND_CALENDAR.md), [docs/BACKTEST.md](docs/BACKTEST.md),
[docs/LIQUIDE_PLAN.md](docs/LIQUIDE_PLAN.md) (how we beat Liquide; results so far).

## Layout

```
Launch-MarketMind.cmd       double-click entry point (first run installs; creates the Desktop icon)
bootstrap.ps1               installer (MIA: mia\bootstrap.ps1; AIAD + suite: scripts/install-suite.sh)
MarketMind.code-workspace   one VS Code window, two log terminals
scripts/                    launcher, installer, watchdog, AI incident analysis, `marketmind` command
deploy/systemd/             AIAD services, marketmind.target, watchdog timer
docs/                       runbook, test committee, AI migration plan, Liquide benchmark plan
mia/  aiad/                 the two projects
```

Installed inside WSL: one clone of this repository in `/opt/marketmind`; `/opt/mia` and `/opt/aiad` point
to its folders. Data in `/opt/mia/*/data` and
`/var/lib/aiad`, incidents in `/var/log/marketmind/incidents`. Nothing runs from the Windows folders.

## Rules that always apply

No broker order placement · secrets only in `/opt/mia/athena/app/ai/.env.local` (mode 600) · trading mode
SHADOW and Telegram forwarding off until Orchestrator approval and release gates pass · local AI only.
