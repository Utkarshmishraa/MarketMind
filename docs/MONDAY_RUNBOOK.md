# Session-day runbook: MIA + AIAD live session (Docker stack)

First written for Mon 5 Oct 2026 (T-165, WSL era); rewritten 24 Oct 2026 for the Docker stack (T-1538). Commands live in
[`COMMANDS.md`](COMMANDS.md); this page says what to check and what the answers mean.

Mode: **SHADOW observation**. Alerts are recorded in the Orchestrator inbox; Telegram forwarding stays **OFF** (project
safety rule until approval wiring and a reviewed strategy report exist). Nothing trades, ever.

## 1-4. Machine, GPU, local AI, model

| Item | Requirement | Check |
|---|---|---|
| Windows | Docker Desktop running the `marketmind-prod` stack | `docker ps --format "{{.Names}} {{.Status}}"`: every container healthy |
| GPU | NVIDIA driver on Windows (RTX 5070 Ti 12 GB target; the dev box is an RTX 2060 6 GB) | `nvidia-smi` |
| Local AI | Ollama for Windows running; the `ai` container reaches it | `scripts\mm.ps1 ai status` |
| Model | `qwen3:8b` minimum (AIAD picks the model; MIA never names one) | `ollama list` -> if missing `ollama pull qwen3:8b` |

## 5-8. Start, health, addresses

The stack runs all the time under Docker Desktop; a deploy (`scripts\mm.ps1 deploy <sha>`) starts it. Only the web app
publishes a port: the app is http://127.0.0.1:4000. The services (server, decisions, trades, market-data, live-signals,
jobs, ai) are reached only inside the stack by service name ([routes and environments](architecture/routes-and-environments.md));
from the PC read them through the web app (`/mia-backend/<server|orchestrator|tracker>/...`) or System > Health.

Before 09:15 IST, in this order:
1. MIA -> Settings -> **Connect Zerodha** (daily token). Everything below reads market data through this one Kite
   session (R-068: Kite is the source of truth for prices, option chain, lots, strikes and expiries).
2. The morning go/no-go says GO (scheduled 08:30; `scripts\go_no_go.py`, [`COMMANDS.md`](COMMANDS.md)), and System >
   Health shows every service healthy.
3. Recording: `curl.exe -s http://127.0.0.1:4000/api/market-insight/snapshots/status` -> `"recording": true` (after
   09:15 `last_minute` advances every minute).
4. The Orchestrator shows **SHADOW** and forwarding OFF.

### What the risk blocks mean (all are expected to appear; none of them is an error)

| Block | Meaning |
|---|---|
| `OPTION_PREMIUM_UNAVAILABLE`, `OPTION_SPREAD_UNAVAILABLE` | No fresh Kite quote with a price / bid+ask for the ATM contract (e.g. before 09:15 or Kite not logged in) |
| `EXCESSIVE_BID_ASK_SPREAD`, `INSUFFICIENT_OPTION_*` | Real quote, but too wide or too thin per `config/risk.yaml` |
| `DAILY_RISK_STATE_UNAVAILABLE` | The Orchestrator could not read today's trades/losses from the Trade Tracker (`trades`) - fail closed; check the trades card on System > Health (`docker logs --tail 50 marketmind-prod-trades`) |
| `PROVIDER_DISAGREEMENT` | Fewer than two independent fresh price sources agree. Kite-derived data never counts twice (T-148) |
| `EXPIRY_DAY_EARLY_BLOCK` / `EXPIRY_DAY_CAUTION` | The selected contract expires today (from Kite's real expiry, T-157) |

### Your manual trade
MIA does not trade and gives no advice. Your Kite positions appear on the Desk and Trades pages by themselves (the
Trade Tracker reads them); add a note on the trade for anything MIA cannot see.

## 9-10. Verify Qwen and MIA -> AIAD

- AIAD: open the app's AI tab (http://127.0.0.1:4000/ai) -> the AI card shows the model loaded.
- MIA -> AIAD: `curl.exe -s "http://127.0.0.1:4000/mia-backend/orchestrator/api/orchestrator/ai-validations?limit=5"`
  -> `"enabled": true`; after the first WATCH/ARMED/ALERT signal a row appears with `status`
  `SUPPORTED | CONTRADICTED | INCONCLUSIVE | UNAVAILABLE | ERROR`, `error_code`, `model_used`, `latency_ms`.

## 11. Telegram

OFF by design: `curl.exe -s http://127.0.0.1:4000/mia-backend/orchestrator/api/orchestrator/inbox` -> forwarding `false`.

## 12. Where the session's data is stored (Docker volumes)

| What | Where |
|---|---|
| Every decision (incl. NO_TRADE) + immutable evidence | decisions container, `/var/lib/mia/orchestrator/orchestrator.sqlite3` (volume `orchestrator-state`), tables `decisions`, `decision_evidence` |
| AIAD request, full AI result, status, failure code, model, latency | same database, table `ai_validations` (keyed by `decision_id`) |
| Notification outbox (what would be delivered) | same database, `delivery_outbox`; the Tracker's lifecycle in its own volume `tracker-state` |
| Minute snapshots of the index option chains and indices, from Kite (T-164) | market-data's `snapshots.db` (volume `insight-data-state`); archived nightly by the jobs service (OPERATIONS section 7) |
| Daily risk state used by the risk engine | `curl.exe -s http://127.0.0.1:4000/mia-backend/tracker/api/tracker/risk-day` |
| Service logs / incidents | `docker logs --tail 100 marketmind-prod-<service>`; System > Operations |

## 13. If AI fails

MIA keeps running regardless. Look at `ai-validations` `error_code`:
`AIAD_UNAVAILABLE` -> `scripts\mm.ps1 ai status` and `docker logs --tail 50 marketmind-prod-ai` · `MODEL_UNAVAILABLE` ->
Ollama/model (sections 1-4) · `TIMEOUT` / `INVALID_RESPONSE` -> model overloaded or answer failed validation (`docker logs`
of the ai container) · `AUTH_FAILED` -> the AIAD client token (`aiad-client`, OPERATIONS section 6) · `RESOURCE_EXHAUSTED` -> more
than 3 queued, signals arriving faster than the model.

## 14. AI off without touching MIA

`scripts\mm.ps1 ai off` (stays off for the rest of the day's window; `mm ai on` brings it back). MIA records
`AIAD_UNAVAILABLE` and continues. To free memory only, unload the model instead (`ollama stop <model>`, COMMANDS known
problem 15).

## 15. Stop safely

Do not stop the stack in market hours. Outside 08:15-15:45 IST: the stop command in [`COMMANDS.md`](COMMANDS.md)
(data stays in the volumes, WAL-safe); a deploy starts it again.

## 16-17. After the close

1. The jobs service runs the after-close batches (minute history, archive, scoreboard, alert review):
   `docker exec marketmind-prod-jobs sh -c "cd /opt/mia && python -m batch_scheduler.cli status"`.
2. Evidence for any decision: `GET /api/orchestrator/evidence/{decision_id}/image` (through the web app) or the
   `decision_evidence` table.
3. Backups: `Backup-MarketMind-Data.cmd` and the backup rows in [`COMMANDS.md`](COMMANDS.md).
