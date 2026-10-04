---
name: mia-architecture
description: >
  Loads core MIA architecture context before any multi-service edit.
  Use this when changes touch more than one service or the shared contracts layer.
model: claude-sonnet-4-6
tools:
  - Read
  - Glob
  - Grep
---

# MIA Architecture Context Loader

Before touching any cross-service code, load and apply the constraints below.

## Service ports (never change without explicit user instruction)
| Service | Port | Owner |
|---------|------|-------|
| Athena API | 8000 | Claude |
| Orchestrator | 8001 | Claude |
| Trade Tracker | 8002 | Claude |
| Notifier | 8003 | Claude |
| Athena Client (Next.js) | 3000 | Codex |
| Project Insight | 4173 | Never modify |

## Hard rules (never deviate)
1. **No order execution** — never call `place_order`, `modify_order`, or `cancel_order` on any broker
2. **No credential exposure** — secrets stay in `.env.local` / env vars; never in code, logs, or config files
3. **Orchestrator approval gate** — live alerts only flow after Orchestrator approval; no side-channel approvals
4. **Project Insight** (R-065, T-143) — MIA's copy uses Kite data via `insight_data` (:8004); original frozen in `insight-reference` (:4174); Kite-derived data is never independent of Kite
5. **Logging via market_observability** — do not introduce a new logging backend or per-service file logger
6. **WAL + busy_timeout on all SQLite** — use `connect_db()` / `Repository.connect()` which set these pragmas

## Communication topology
```
Orchestrator ←─HTTP GET─ Athena   (/zerodha/live-prices, /broker/kite/status)
Orchestrator ←─HTTP GET─ Insight  (/api/fyers/status, /api/market/indices)
Orchestrator ──HTTP GET→ Zerodha Kite API (own adapter, candles direct)
Dashboard    ←─poll 30s─ Orchestrator API
TradeTracker ←─HTTP POST─ Orchestrator (ALERT tokens, future)
Telegram     ←─HTTP POST─ Orchestrator (deferred until Orchestrator approves)
```

## Ownership lanes
- **Claude** owns: architecture, Orchestrator/risk/contracts, AI/RAG/chat, replay/backtesting, Insight API integration
- **Codex** owns: Athena UI, batch jobs, heatmap/dashboard market data, news, portfolio, settings, launcher

Both agents **must** cross-review each other's changes before marking a task IN REVIEW.

## Key files to read before any cross-service edit
- `SERVICE_RESPONSIBILITIES.md` — canonical boundary matrix
- `docs/PROJECT_TRACKER.md` — live task state and requirements
- `docs/COLLABORATION.md` — hand-off protocol
- `orchestrator/contracts.py` — shared data contracts
- `market_observability/client.py` — telemetry transport
