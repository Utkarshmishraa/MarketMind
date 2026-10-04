# MarketMind

Market Minds Intelli Assist — one bundle for two projects that run together on a Windows PC inside WSL:

| Project | What it does | URL |
|---|---|---|
| **MIA** — Market Inteli Assist (`mia/`) | Market dashboard, Orchestrator (ideas, risk gates, approval inbox), Trade Tracker. Decision support only — **never places orders**. | <http://127.0.0.1:3000> |
| **AIAD** (`aiad/`) | The AI system: local models, AI runtime, chat, research/data views, market intelligence over MIA's API | <http://127.0.0.1:3100> |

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

```powershell
wsl -- marketmind health             # every server, AIAD and local AI: PASS/FAIL
wsl -- marketmind status
wsl -- marketmind incidents          # self-healing and advisory reports, newest first
wsl -- marketmind incident           # the latest report, with the local-AI analysis
wsl -u root -- marketmind restart
wsl -u root -- marketmind update     # deploy this checkout's branch (MIA + AIAD together; rolls back if unhealthy)
wsl -- mia doctor                    # deep MIA diagnostics (never prints secrets)
```

Self-healing: [docs/RUNBOOK.md](docs/RUNBOOK.md). Testing: [docs/TESTING_COMMITTEE.md](docs/TESTING_COMMITTEE.md).
Developing: edit in the VS Code window, commit/push on `develop` in this repository, then
`marketmind update` deploys it.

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
