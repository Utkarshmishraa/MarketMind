# core folder notes (every coding agent)

Everything else (who does what, branches, worktrees, the board, workflow, tests, releases) is in the repository-root
`CLAUDE.md`; commands are in `docs/COMMANDS.md`. Domain ownership is `docs/architecture/owners.yaml` (generated into
`docs/ARCHITECTURE.md` section 2). Where this file and `CLAUDE.md` disagree, `CLAUDE.md` wins.

## Service boundaries

All services run in the one Docker stack (`deploy/docker/compose.yaml`). Only the web app has a published port: the
live app on http://127.0.0.1:4000, the local copy on http://localhost:3000 (container port 3000;
`docs/architecture/routes-and-environments.md`). The other services are reached only inside the stack, by service name,
and the browser reaches them only through the web app's routes (`core/web/lib/front-door-routes.json`). Never start a
service by hand on another port.

| Service (compose name) | Port inside the stack | Must NOT |
|---|---|---|
| broker | 8000 | import ideas packages; expose tokens to the browser |
| ideas | 8001 | place orders; read the broker database directly; import broker packages |
| trades | 8002 | make trading decisions; approve signals |
| market-data | 8004 | place orders; return credentials; count as independent of Kite |
| collector | 8005 | approve or execute trades (observe-only) |
| Web app (`web`) | 3000 (published 4000 live / 3000 local) | call broker APIs from the browser; keep sensitive data in localStorage |

New AI features go to ai/, not core/ (`docs/AI_MIGRATION_PLAN.md`).

## core safety rules

- **No order execution.** Never call `place_order`, `modify_order` or `cancel_order`; demo, replay and manual charts
  never approve a live trade.
- **The ideas service approves first.** Only the ideas service approves F&O setups; the trades service monitors approved trades.
  Live alerts stay blocked while data quality or risk checks fail (stale or missing price, no completed bar, expired
  contract, invalid levels, closed session, ban list: these gates fail closed). Backtest and certification results never
  block an alert; they are shown as a labelled verdict (owner 12 Nov 2026, D-013).
- **Market data is Kite-derived.** `core/market_data` builds market data from Kite, so it is never independent
  confirmation of Kite.
- **Honest data.** DEMO, MOCK, REPLAY and SIMULATED data is labelled and never looks like a live recommendation.
- **Shared plumbing.** Operational logging goes only through `shared.observability` (no per-service file loggers);
  SQLite connections go only through `connect_db()` or `Repository.connect()` (WAL + busy_timeout).
- **No secrets anywhere.** Never log or commit credentials, tokens, raw account or portfolio bodies, runtime databases
  or caches. Operational logs are separate from immutable trading evidence (`evidence/`).
