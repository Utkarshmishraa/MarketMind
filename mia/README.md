# Market Inteli Assist (MIA)

Intraday NIFTY and stock F&O research, analysis and decision support (bought CE/PE only).
**No automatic order execution**: there are no `place_order` / `modify_order` / `cancel_order` calls anywhere.

## Architecture

```
Athena API      :8000  market feed, Kite session, portfolio, news, local AI (Ollama)
Orchestrator    :8001  pipeline, regime, risk, ideas, approval inbox, trade monitor UI
Trade Tracker   :8002  lifecycle of approved trades
Notifier        :8003  Telegram delivery (deferred: forwarding stays off)
Athena Client   :3000  Next.js dashboard  ->  http://localhost:3000
Project Insight        read-only NSE/FYERS data via its remote API (never modified)
```

The Orchestrator consumes Athena and Insight over HTTP. Every alert needs Orchestrator approval.

## Operating rule (strict)

**MIA runs only inside WSL and is installed and operated through the MarketMind bundle**
(<https://github.com/Utkarshmishraa/MarketMind>: MIA + AIAD, one launcher, one VS Code workspace).
Never start servers from a Windows terminal (`start-market-stack.ps1` refuses while the WSL stack is up):
a Windows copy on the same ports shadows the real servers and shows an old build.

Daily start: double-click **MarketMind** on the Desktop — it starts every server, opens one VS Code window
inside WSL with two split terminals (MIA servers · AIAD servers) and opens the dashboard at
<http://127.0.0.1:3000>. AI models, AI runtime and research data views belong to AIAD (<http://127.0.0.1:3100>).
## How to run

### 1. New machine — one command (production, always-on)

Windows 10 21H2+ / Windows 11, administrator PowerShell. For GPU AI (e.g. RTX 5070 Ti) install the
latest NVIDIA **Windows** driver first (570+ for RTX 50-series).

```powershell
git clone -b develop https://github.com/Utkarshmishraa/MIA.git
cd MIA
.\bootstrap.ps1
```

It installs/verifies WSL2 + Ubuntu 22.04 + systemd, then inside WSL: packages, Node 20, a locked Python
venv, Ollama + `qwen3` models sized to the GPU, the production web build, and supervised services in
`/opt/mia`. It finishes with a health check and keeps the stack running across reboots. If it asks for
a reboot or a Linux username, do that and run `.\bootstrap.ps1` again (it is safe to re-run).

Then open <http://localhost:3000> → **Settings → Connect Zerodha** (Kite tokens expire daily; log in
before 09:15 IST). Details and troubleshooting: [docs/setup/NEW_MACHINE_SETUP.md](docs/setup/NEW_MACHINE_SETUP.md).

### 2. Operate an installed machine

```powershell
wsl -d Ubuntu-22.04 -- mia status                # service states
wsl -d Ubuntu-22.04 -- mia health                # endpoint checks
wsl -d Ubuntu-22.04 -- mia doctor                # PASS/WARN/FAIL for every layer (never prints secrets)
wsl -d Ubuntu-22.04 -- mia logs orchestrator     # follow one service (athena|orchestrator|tracker|client)
wsl -d Ubuntu-22.04 -u root -- mia restart
wsl -d Ubuntu-22.04 -u root -- mia stop
wsl -d Ubuntu-22.04 -u root -- mia start
```

| URL | What |
|---|---|
| <http://localhost:3000> | Dashboard |
| <http://localhost:3000/orchestrator> | Approvals and trade monitor |
| <http://localhost:8001/health> | Platform health (JSON) |

### 3. Release a new version to the installed machine

Production never auto-pulls. Pull into the Windows clone, then deploy explicitly:

```powershell
git pull
wsl -d Ubuntu-22.04 -u root -- mia update develop    # or main, or a tag; rolls back if unhealthy
wsl -d Ubuntu-22.04 -- mia version
```

### 4. Developing

Edit code in the VS Code window the launcher opens (it runs inside WSL), then from that window
(**Terminal → Run Task**):

| Changed | Task (this machine's layout) |
|---|---|
| Python (Athena / Orchestrator / Tracker) | **MIA: Restart all servers** (or `sudo systemctl restart mia-orchestrator`) |
| Web client (`athena/app/client`) | **MIA: Rebuild & deploy web client** — builds while the site stays up, swaps, restarts, rolls back if unhealthy |

On machines installed with `bootstrap.ps1` the servers run a released copy in `/opt/mia`: commit and push,
then `wsl -d Ubuntu-22.04 -u root -- mia update develop`.

The Windows-only stack (`start-market-stack.ps1` / `stop-market-stack.ps1`) is kept for machines
without WSL and refuses to start while the WSL stack is running.

### 5. Existing WSL machine with the legacy layout

The first development machine still runs the original `wsl/setup.sh` + `wsl/units/` layout from the
Windows checkout. Inside WSL: `bash start-mia.sh [start|stop|status|logs]`. It will move to the
`/opt/mia` layout with `.\bootstrap.ps1 -ReplaceUnits` (tracker T-086); see [wsl/README.md](wsl/README.md).

### 6. Run the tests

```powershell
python -m pytest orchestrator/tests -q
cd athena/app/ai; python -m pytest tests -q; cd ../../..
cd athena/app/client; npm test; npm run build; cd ../../..
```

Browser checks against a running client (fixture data, no live calls):
`cd athena/app/client; $env:UI_QA_BASE_URL='http://127.0.0.1:3000'; npx playwright test -c playwright.verification.config.ts`

## Configuration and credentials

| Where | What |
|---|---|
| `/etc/mia/athena.env`, `/etc/mia/orchestrator.env` (installed machine) | Non-secret settings: trading mode (`SHADOW`), forwarding (off), Insight URL, Ollama model |
| `athena/app/ai/.env.local` | **Only** Kite credential file, written by Settings → Connect Zerodha; mode 600, never committed |
| `orchestrator/.env` (Windows development) | Copied from `orchestrator/.env.example` |
| `requirements/runtime.lock.txt`, `athena/app/client/package-lock.json`, `.nvmrc` | Locked dependencies |

## Branches

| Branch | Purpose |
|---|---|
| `develop` | Integration branch: clone and develop from here |
| `main` | Stable, validated baseline for the always-on machine |
| `feature/*` | Isolated work, merged into `develop` after review |

## Service boundaries

| Service | Owns | Must NOT |
|---|---|---|
| Athena API :8000 | Kite session, market feed, portfolio | Expose tokens to the browser |
| Orchestrator :8001 | Pipeline, regime, risk, decision inbox | Place orders, import Athena packages |
| Trade Tracker :8002 | Approved trade lifecycle | Make trading decisions |
| Notifier :8003 | Telegram delivery | Hold trading logic |
| Dashboard :3000 | UI | Call broker APIs directly |
| Project Insight | FYERS/NSE data (read-only) | Be modified |

## Project structure

```
athena/app/ai/      Athena API (FastAPI)
athena/app/client/  Next.js dashboard
orchestrator/       Orchestrator service and its dashboard
trade_tracker/      Trade Tracker service
telegram_bot/       Notifier (deferred)
market_contracts/   Shared contracts      market_observability/  Shared telemetry
replay_lab/         Replay, backtesting and live-session recorder
deploy/             systemd unit and env templates used by the bootstrap
scripts/            bootstrap-wsl.sh, app.sh (mia), log helpers
wsl/                Legacy WSL layout for the first machine
Project insight/    Vendored Insight UI served by the Windows development stack (read-only)
docs/               Tracker, setup, stabilization audit and guides
evidence/           Review notes and manifests (screenshots are not committed)
```

## Key documents

| Doc | Purpose |
|---|---|
| [docs/setup/NEW_MACHINE_SETUP.md](docs/setup/NEW_MACHINE_SETUP.md) | Install, operate, update, troubleshoot |
| [docs/stabilization/STABILIZATION_AUDIT.md](docs/stabilization/STABILIZATION_AUDIT.md) | Runtime and security audit with status |
| [docs/PROJECT_TRACKER.md](docs/PROJECT_TRACKER.md) | Canonical tasks and requirements |
| [docs/MONDAY_LIVE_CHECKLIST.md](docs/MONDAY_LIVE_CHECKLIST.md) | Pre-session checklist |
| [docs/DEBUGGING.md](docs/DEBUGGING.md) | Debugging guide |
| [docs/UI_PATTERNS.md](docs/UI_PATTERNS.md) | UI conventions |
| [AGENTS.md](AGENTS.md) · [SERVICE_RESPONSIBILITIES.md](SERVICE_RESPONSIBILITIES.md) | Rules for coding agents, service boundaries |
