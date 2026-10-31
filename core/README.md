# core (once Market Inteli Assist, MIA)

Intraday NIFTY and stock F&O research, analysis and decision support (bought CE/PE only).
**No automatic order execution**: there are no `place_order` / `modify_order` / `cancel_order` calls anywhere.

core is one folder of the MarketMind repository. It runs in Docker Desktop with ai/; the old WSL/systemd install
(`bootstrap.ps1`, the `mia` CLI, `/opt/mia` units) is retired. Everything about running, testing and releasing lives
in the repository root, not here:

| Need | File |
|---|---|
| Rules and read order | `../CLAUDE.md` |
| Every command (gate, deploy, tests, dev stack) | `../docs/COMMANDS.md` |
| What runs today, open problems | `../docs/CURRENT_STATE.md` |
| Operator guide, ports, symptom → fix | `../docs/OWNER-GUIDE.md`, `../docs/OPERATIONS.md`, `../docs/architecture/routes-and-environments.md` |
| Services and boundaries | `../docs/ARCHITECTURE.md`, `SERVICE_RESPONSIBILITIES.md` |
| Tickets | `python scripts/tasks.py list` (repository root), the Development page |

## Service boundaries

| Service | Owns | Must NOT |
|---|---|---|
| Server API :8000 | Kite session, market feed, portfolio | Expose tokens to the browser |
| Orchestrator :8001 | Pipeline, regime, risk, decision inbox | Place orders, import Server packages |
| Trade Tracker :8002 | Approved trade lifecycle | Make trading decisions |
| Insight data API :8004 | Option chain, OI analytics, indices built from Kite (read-only) | Write broker state |
| Dashboard (web) | UI | Call broker APIs directly |

`docs/PROJECT_TRACKER.md` in this folder is a superseded tracker kept only for its history; `docs/evaluation/` holds
frozen evaluation outputs cited by `evidence/`.
