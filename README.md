# MarketMind

Market Minds Intelli Assist — one repository with two top folders that run together on a Windows PC in Docker Desktop
(T-2508 R2, owner 31 Oct 2026: `mia/` became `core/`, `aiad/` became `ai/`):

| Folder | What it does | URL |
|---|---|---|
| **core** (`core/`) | Market dashboard, ideas (risk gates, approval inbox), trades tracking, the web app. Decision support only — **never places orders**. | <http://127.0.0.1:4000> |
| **ai** (`ai/`) | The AI backend: local models, news, knowledge; no page of its own (its screens are the web app's AI tab) | inside the app |

> **Something broken and nobody around to help?** Follow [docs/OPERATIONS.md](docs/OPERATIONS.md) — every command,
> symptom → fix, and how to roll back. The essentials are in [The owner's one page](#the-owners-one-page) below.

Both live in this one repository as normal folders (moved in 4 Oct 2026; earlier history stays in the archived
`Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD` repositories), together with the Docker stack (`deploy/docker`), the
one command runner (`scripts/mm.ps1`) and the single VS Code workspace. `main` is the tested release, `develop` the integration branch.

## Run, update and operate

The services run in Docker Desktop (`deploy/docker/compose.yaml`). Every routine job — release gate, deploy, smoke,
hotfix, dev stack, on-demand AI — goes through `scripts/mm.ps1`; the commands and their known problems are in one
place: [docs/COMMANDS.md](docs/COMMANDS.md). The WSL/systemd runtime (the `Launch-`/`Update-`/`Repair-MarketMind`
launchers, the `marketmind` and `mia` CLIs, the WSL watchdog and the systemd units) is retired (T-1162/T-1178/T-1204,
21-22 Oct 2026). WSL Ubuntu-22.04 keeps only the release gate's test environment (`core/scripts/bootstrap-wsl.sh`).

Symptom → fix table and data locations: [docs/OPERATIONS.md](docs/OPERATIONS.md); ports and routes:
[routes and environments](docs/architecture/routes-and-environments.md).
Developing: commit on `develop`, run the release gate (`scripts/mm.ps1 gate`), raise a develop -> main pull request
the owner merges, then deploy the gated SHA (`scripts/mm.ps1 deploy <sha>`).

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
back on a failure), `rollback [-DryRun]`, `hotfix <sha> <service>` for a small urgent fix in market time.
Something red: System page (Health, then Checks, Storage, Jobs), then [docs/OPERATIONS.md](docs/OPERATIONS.md)
sections 3 and 7a. Never: changes in market time except the hotfix lane, a Kite login from the local copy or another
PC (one login per key logs the live app out), secrets in notes or tickets, hand edits under `local-data`.

## Layout

```
MarketMind.code-workspace   one VS Code window
deploy/docker/              the Docker stack (compose files, the Docker runner, watchdog, snapshots, cleanup)
scripts/                    mm.ps1 (the one runner), release gate, precheck, post-deploy smoke, ops tools
docs/                       commands, operations, decisions, board
core/  ai/                 the two projects
```

## Rules that always apply

No broker order placement · secrets only in the server's Kite env file (`local-data/docker/server-state/.env.local`,
`SERVER_KITE_ENV_FILE` in the container) · decision support only: MarketMind never places orders (no order code,
Kite read-only allowlist) · local AI only.
