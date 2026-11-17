# MarketMind

Market Minds Intelli Assist is decision support for the Indian markets: prepare the day, review ideas and track your
own trades. **MarketMind never places, modifies or cancels an order.** You place every order yourself in Kite.

One repository has two top folders, running together on a Windows PC in Docker Desktop:

| Folder | What it does | URL |
|---|---|---|
| **core** (`core/`) | Market data, ideas, trade records, scheduled jobs, recorded tests and the web app | <http://127.0.0.1:4000> |
| **ai** (`ai/`) | Local models, news and knowledge; its screens are inside the web app | inside the app |

Start with [CLAUDE.md](CLAUDE.md) for roles and rules, then [docs/COMMANDS.md](docs/COMMANDS.md) for verified commands
and known problems, and [docs/CURRENT_STATE.md](docs/CURRENT_STATE.md) for current work.

> **Something broken and nobody around to help?** Follow [docs/OPERATIONS.md](docs/OPERATIONS.md) — every command,
> symptom → fix, and how to roll back. The essentials are in [The owner's one page](#the-owners-one-page) below.

The folders share the Docker stack (`deploy/docker`), one command runner (`scripts/mm.ps1`) and one VS Code workspace.
`main` is the tested release; `develop` is the integration branch.

## Run, update and operate

The services run in Docker Desktop (`deploy/docker/compose.yaml`). Every routine job — release gate, deploy, smoke,
dev stack, on-demand AI — goes through `scripts/mm.ps1`; the commands and their known problems are in one
place: [docs/COMMANDS.md](docs/COMMANDS.md). WSL Ubuntu-22.04 supplies the verified test environment
(`core/scripts/bootstrap-wsl.sh`); Docker Desktop runs the app.

Symptom → fix table and data locations: [docs/OPERATIONS.md](docs/OPERATIONS.md); ports and routes:
[routes and environments](docs/architecture/routes-and-environments.md).
Developing: use a temporary worktree branch from the latest `develop`. The lead reviews and merges fixes, runs the
release gate and prepares the develop -> main pull request. The owner merges that pull request; deployment uses the gated SHA.

After the close (automatic, the Docker jobs container runs `core/config/batches.yaml`, catches up missed days):
market-event calendar, option-snapshot archive, 1-minute history, daily scoreboard, historical backtest fetch + run.
Details: [docs/BATCHES_AND_CALENDAR.md](docs/BATCHES_AND_CALENDAR.md); backtest layers: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
section 11.

## What it is for

You trade Indian index and stock options on Zerodha. MarketMind has two jobs (owner, 6 Oct 2026): **create alerts**
(intraday setups with entry, stop, targets, honest evidence and live-quote checks, approved on the Desk) and **track
your own trades** (real fills read from Kite read-only: P&L, charges, R-multiples, early-exit warnings and personal
analytics). You place every order yourself in Kite. The goal is accuracy and timing with nothing hard-coded; "better"
is claimed only when measured on the same sessions, rules and costs.

## The owner's one page

| Copy | Open it at | For |
|---|---|---|
| **Live app** | http://127.0.0.1:4000 (phone: the Tailscale address) | your trading day: Kite login, live prices, alerts |
| **Local copy** | http://localhost:3000 (`mm dev up [-Mirror]`, `mm dev down`) | trying a change on recorded days (or a read-only mirror of today); never a Kite login |

Every command starts with `.\scripts\mm.ps1` from PowerShell in `D:\MarketMind` (rows in
[docs/COMMANDS.md](docs/COMMANDS.md)): `start` each morning (then log in to Kite), `gate` before a deploy
(`RELEASE GATE PASSED` = safe to deploy; refused 08:15-15:45 on a trading day), `deploy <sha>` (checks itself and goes
back on a failure), `rollback [-DryRun]`; in market time `deploy` restarts only the services a change reaches (never the collector).
Something red: System page (Health, Services and jobs, then Storage), then [docs/OPERATIONS.md](docs/OPERATIONS.md)
sections 3 and 7a. Never: a collector change in market time, a Kite login from the local copy or another
PC (one login per key logs the live app out), secrets in notes or tickets, hand edits under `local-data`.

## Layout

```
MarketMind.code-workspace   one VS Code window
deploy/docker/              the Docker stack (compose files, the Docker runner, watchdog, snapshots, cleanup)
scripts/                    mm.ps1 (the one runner), release gate, precheck, post-deploy smoke, ops tools
docs/                       commands, operations, decisions, board
core/  ai/                 the two projects
```

## Components and pages

| Component | Job |
|---|---|
| `broker` | Read-only broker account access and the app’s broker connection |
| `ideas` | Rule checks, idea evidence and the Desk |
| `trades` | Recorded fills, trade tracking and review |
| `market-data` (`core/market_data`) | Quotes, candles and option snapshots |
| `collector` | Market-data capture |
| `jobs` | Scheduled jobs and after-close work |
| `backtest` | Tests on recorded market days |
| `shared` | Common models, session rules and utilities |
| `web` | The browser app in `core/web` |
| `ai` | Local AI models, news and knowledge in `ai/` |

Each page has one job ([page design](docs/designs/T-2507-one-job-per-page.md), section 8.2):

| Page | Question it answers |
|---|---|
| Dashboard | How is the market moving, and what is the plan? |
| Desk | Which idea do I take, watch or reject, and how big? |
| Trades · Today | What is my money doing? |
| Trades · History | How did my recorded trades perform over this period? |
| Trades · Holdings | Which holdings need a look? |
| Options | Where are option positions building? |
| Charts | What does this chart show, with my levels? |
| News | Which reported stories touch me? |
| Backtest | How did an idea type perform on recorded days? |
| System | What needs fixing, and is the app ready? |
| Dev board | What work and release evidence are recorded? |

## Rules that always apply

No broker order placement · secrets only in the server's Kite env file (`local-data/docker/server-state/.env.local`,
`SERVER_KITE_ENV_FILE` in the container) · decision support only: MarketMind never places orders (no order code,
Kite read-only allowlist) · local AI only.
