# MarketMind

Market Minds Intelli Assist — one repository with two top folders that run together on a Windows PC in Docker Desktop
(T-2508 R2, owner 31 Oct 2026: `mia/` became `core/`, `aiad/` became `ai/`):

| Folder | What it does | URL |
|---|---|---|
| **core** (`core/`) | Market dashboard, ideas (risk gates, approval inbox), trades tracking, the web app. Decision support only — **never places orders**. | <http://127.0.0.1:4000> |
| **ai** (`ai/`) | The AI backend: local models, news, knowledge; no page of its own (its screens are the web app's AI tab) | inside the app |

> **Something broken and nobody around to help?** Follow [docs/OPERATIONS.md](docs/OPERATIONS.md) — every command,
> symptom → fix, and how to roll back. The essentials are in [Operate](#operate) below.

Both live in this one repository as normal folders (moved in 4 Oct 2026; earlier history stays in the archived
`Utkarshmishraa/MIA` and `Utkarshmishraa/AIAD` repositories), together with the Docker stack (`deploy/docker`), the
one command runner (`scripts/mm.ps1`) and the single VS Code workspace. `main` is the tested release, `develop` the integration branch.

## Run, update and operate

The services run in Docker Desktop (`deploy/docker/compose.yaml`). Every routine job — release gate, deploy, smoke,
hotfix, dev stack, on-demand AI — goes through `scripts/mm.ps1`; the commands and their known problems are in one
place: [docs/COMMANDS.md](docs/COMMANDS.md). The WSL/systemd runtime (the `Launch-`/`Update-`/`Repair-MarketMind`
launchers, the `marketmind` and `mia` CLIs, the WSL watchdog and the systemd units) is retired (T-1162/T-1178/T-1204,
21-22 Oct 2026). WSL Ubuntu-22.04 keeps only the release gate's test environment (`core/scripts/bootstrap-wsl.sh`).

Start here as the owner: [docs/OWNER-GUIDE.md](docs/OWNER-GUIDE.md) (one page). Symptom → fix table and data
locations: [docs/OPERATIONS.md](docs/OPERATIONS.md); the two environments (live http://127.0.0.1:4000, local
http://localhost:3000), ports and routes: [routes and environments](docs/architecture/routes-and-environments.md).
Developing: commit on `develop`, run the release gate (`scripts/mm.ps1 gate`), raise a develop -> main pull request
the owner merges, then deploy the gated SHA (`scripts/mm.ps1 deploy <sha>`).

After the close (automatic, the Docker jobs container runs `core/config/batches.yaml`, catches up missed days):
market-event calendar, option-snapshot archive, 1-minute history, daily scoreboard vs Liquide, historical backtest
fetch + run. Details: [docs/BATCHES_AND_CALENDAR.md](docs/BATCHES_AND_CALENDAR.md), [docs/BACKTEST.md](docs/BACKTEST.md),
[docs/LIQUIDE_PLAN.md](docs/LIQUIDE_PLAN.md) (how we beat Liquide; results so far).

## Layout

```
MarketMind.code-workspace   one VS Code window
deploy/docker/              the Docker stack (compose.yaml, Run-Docker.ps1, watchdog, snapshots, cleanup)
scripts/                    mm.ps1 (the one runner), release gate, precheck, post-deploy smoke, ops tools
docs/                       commands, operations, decisions, board
core/  ai/                 the two projects
```

## Rules that always apply

No broker order placement · secrets only in the server's Kite env file (`local-data/docker/server-state/.env.local`,
`SERVER_KITE_ENV_FILE` in the container) · decision support only: MarketMind never places orders (no order code,
Kite read-only allowlist) · local AI only.
