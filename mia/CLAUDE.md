# Repository instructions

@AGENTS.md
@SKILL.md

Read and follow `AGENTS.md` and `SKILL.md` before any repository work. Use this checkout and the current `enable-notification` branch. Do not create worktrees or alternate checkouts unless the human user explicitly requests one.

Read `docs/PROJECT_TRACKER.md` and `docs/COLLABORATION.md` before each batch. Record requirements, claim files, preserve other agents' changes and cross-review using the shared task IDs. Supporting ledgers do not override the canonical tracker.

## Core safety rules — NEVER violate these

- **No order execution** — never call `place_order`, `modify_order`, or `cancel_order` on any broker API
- **No credential exposure** — secrets stay in `.env.local` / env vars; never in code, logs, or committed config files
- **Orchestrator approval first** — live alerts only flow after Orchestrator marks a setup as approved
- **No Telegram notifications yet** — the forwarding switch stays OFF until Orchestrator approval is wired
- **Project Insight** — user decision 4 Oct (R-065, T-143): MIA's copy (`mia/Project insight`) reads market data from Kite via `mia/insight_data` (:8004) and may be enhanced; the original UI is frozen in `mia/insight-reference` (:4174) for comparison and `D:\Projects\Project insight` stays untouched. Kite-derived data never counts as independent confirmation of Kite
- **Logging via market_observability** — no new per-service file loggers; route through the shared telemetry client
- **WAL + busy_timeout on SQLite** — all connections must use `connect_db()` or `Repository.connect()` which set these pragmas
- **Demo data clearly marked** — DEMO/MOCK/SIMULATED data must never look like live recommendations
- **AI explanation local only** — Athena uses local Ollama; never call remote LLM APIs

## Service layer boundaries (do not cross)

| Service | Port | Agent | Must NOT |
|---------|------|-------|---------|
| Athena API | 8000 | Claude | Import Orchestrator packages; expose tokens to browser |
| Orchestrator | 8001 | Claude | Place orders; call Athena DB directly; import Athena packages |
| Trade Tracker | 8002 | Claude | Make trading decisions; approve signals |
| Notifier | 8003 | Claude | Hold trading logic; log credentials |
| Athena Client | 3000 | Codex | Call broker APIs directly from JS; store sensitive data in localStorage |
| Project Insight | 4173 | Claude | Call broker APIs from the browser; take credentials |
| Insight data (Kite) | 8004 | Claude | Place orders; count as independent of Kite |
| Insight original | 4174 | Frozen | Be developed (reference only) |

## Communication topology
```
Orchestrator ←─HTTP GET─ Athena   (/zerodha/live-prices, /broker/kite/status)
Orchestrator ←─HTTP GET─ Insight  (/api/fyers/status, /api/market/indices)
Orchestrator ──HTTP GET→ Zerodha Kite API (direct, own adapter)
Dashboard    ←─poll 30s─ Orchestrator API
TradeTracker ←─HTTP POST─ Orchestrator (ALERT tokens, when enabled)
Telegram     ←─HTTP POST─ Orchestrator (deferred, requires Orchestrator approval)
```

## Skills to use
Apply the skills in `SKILL.md`:
- **peer-code-review** — before any task is marked done
- **mia-context-load** — at the start of each multi-service session
- **safe-edit-preflight** — before every code change
- **screenshot-intake** — when user shares trade screenshots
- **task-update** — after every task state change

Native Claude Code versions of these skills are in `.claude/agents/` for `/skill` invocation.
