# MIA folder notes (every coding agent)

Everything else (who does what, branches, worktrees, the board, workflow, tests, releases) is in the repository-root
`CLAUDE.md`; commands are in `docs/COMMANDS.md`. Domain ownership is `docs/architecture/owners.yaml` (generated into
`docs/ARCHITECTURE.md` section 2). Where this file and `CLAUDE.md` disagree, `CLAUDE.md` wins.

## Service boundaries

All services run in the one Docker stack (`deploy/docker/compose.yaml`). Only the web app has a published port: the
live app on http://127.0.0.1:4000, the local copy on http://localhost:3000 (container port 3000;
`docs/architecture/routes-and-environments.md`). The other services are reached only inside the stack, by service name,
and the browser reaches them only through the web app's routes (`mia/web/lib/front-door-routes.json`). Never start a
service by hand on another port.

| Service (compose name) | Port inside the stack | Must NOT |
|---|---|---|
| Server API (`server`) | 8000 | import Orchestrator packages; expose tokens to the browser |
| Orchestrator (`decisions`) | 8001 | place orders; read the Server database directly; import Server packages |
| Trade Tracker (`trades`) | 8002 | make trading decisions; approve signals |
| Insight data, Kite (`market-data`) | 8004 | place orders; return credentials; count as independent of Kite |
| Signal engine (`live-signals`) | 8005 | approve or execute trades (observe-only) |
| Web app (`web`) | 3000 (published 4000 live / 3000 local) | call broker APIs from the browser; keep sensitive data in localStorage |

New AI features go to AIAD, not MIA (`docs/AI_MIGRATION_PLAN.md`).

## MIA safety rules

- **No order execution.** Never call `place_order`, `modify_order` or `cancel_order`; demo, replay and manual charts
  never approve a live trade.
- **Orchestrator approval first.** Only the Orchestrator approves F&O setups; the Tracker monitors approved trades.
  Live alerts stay blocked while required evidence, risk checks or strategy validation is missing (alert-quality gates
  fail closed).
- **Insight data is Kite-derived.** `mia/insight_data` builds market data from Kite, so it is never independent
  confirmation of Kite.
- **Honest data.** DEMO, MOCK, REPLAY and SIMULATED data is labelled and never looks like a live recommendation.
- **Shared plumbing.** Operational logging goes only through `market_observability` (no per-service file loggers);
  SQLite connections go only through `connect_db()` or `Repository.connect()` (WAL + busy_timeout).
- **No secrets anywhere.** Never log or commit credentials, tokens, raw account or portfolio bodies, runtime databases
  or caches. Operational logs are separate from immutable trading evidence (`evidence/`).
