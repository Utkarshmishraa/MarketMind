# Architecture (as of 7 Oct 2026, code `5b3d17e`)

The canonical boundary matrix is `mia/SERVICE_RESPONSIBILITIES.md`. It is dated 2 Oct and partly outdated: it
still describes Insight as Fyers-backed, the Tracker as "not built" and breadth as stubbed. This file reflects the
current code. Where they differ, this file and the code win. The discrepancies are listed in `CURRENT_STATE.md`.

## 1. Deployment topology
```
Windows 10/11 (live: RTX 5070 Ti; dev: RTX 2060)
├─ Launch / Update / Repair / Tools / LAN-access .cmd scripts  (repo root, scripts/*.ps1, PowerShell 5.1)
├─ Ollama for Windows (:11434, reused by WSL via mirrored networking when present)
└─ WSL Ubuntu-22.04 (systemd)
   ├─ /opt/marketmind  one clone of this repo (origin = the Windows checkout; deployed by `marketmind update <ref>`)
   │   ├─ /opt/mia  -> mia/     venv /opt/marketmind/mia/.venv (Python 3.10)
   │   └─ /opt/aiad -> aiad/    venv (Python 3.11)
   ├─ secrets: /opt/mia/athena/app/ai/.env.local (600), /etc/mia/athena.env, /etc/mia/orchestrator.env (640)
   ├─ data: /opt/mia/*/data, /var/lib/mia, /var/lib/aiad; logs: journald, /var/log/marketmind
   └─ units: marketmind.target -> mia-* and aiad-* services, timers (batches, watchdog, preopen, bundle, disk guard)
```
Services listen on 127.0.0.1 only. The LAN path is the separate read-only gateway (section 5).

## 2. Services
| Unit | Port | Owns | Must not |
|---|---|---|---|
| `mia-athena` | 8000 | Kite session and login, quotes, holdings/portfolio, news, candle history (`/zerodha/candles/history`), research services, Rules and limits data | expose tokens to the browser; make Orchestrator decisions; import Orchestrator packages |
| `mia-client` | 3000 | Next.js UI: layered header (`components/AppShell.jsx`, `HeaderStatus.jsx`), the single refresh (`lib/mia-refresh.js`, window event `mia-refresh`), pages under `app/` | call broker APIs; keep secrets in localStorage |
| `mia-orchestrator` | 8001 | decision scheduler, NIFTY pipeline, idea engine (`orchestrator/ideas/`), risk + alert-quality gates (`ideas/risk_gate.py`, `risk.py`), approval inbox, alert budget/history/acks, early exit, picks, observed signals, provenance (`provenance.py`), desk dashboard (`orchestrator/dashboard/`) | place orders; read Athena's DB; import Athena packages |
| `mia-tracker` | 8002 | trade lifecycle, personal trades from fills (`personal_trades.py`, `fills_basis.py`), personal stops (`/api/tracker/personal/positions/{id}/plan`), analytics (`/api/tracker/analytics`), risk-day | trade; approve signals |
| `mia-insight-data` | 8004 | option chain, OI analytics, PCR per window, walls, max pain, buildup (`insight_data/`), minute snapshots | count as independent confirmation of Kite |
| `mia-insight` / `-reference` | 4173 / 4174 | Insight UI (Kite) / frozen original UI for comparison | modify the reference |
| `mia-collector` | 8005 | signal engine (`signal_engine/`), observe-only | forward alerts |
| `mia-lan-gateway` | 127.0.0.1:3001 + LAN IP:3010 | passcode login, read-only enforcement for remote sessions, traffic log (`athena/app/client/scripts/lan-gateway.mjs`) | allow writes from remote sessions |
| `aiad-api` / `aiad-web` | 8766 / 3100 | AI runtime, routing, chat, knowledge; consumes MIA's public HTTP API only | approve or execute trades |
| Notifier (`telegram_bot`) | 8003 | Telegram delivery | it is deferred, and forwarding is OFF |

Shared modules: `mia/market_schedule.py` + `config/session_schedule.yaml` (one effective-dated session schedule,
T-360), `mia/kite_limiter.py` (cross-process Kite rate budget, T-374), `market_observability` (logging),
`index_constituents.py`, `market_rates.py`, `signal_mode.py`.

## 3. Data flows
```
Kite API ──► Athena (session owner) ──HTTP──► Orchestrator, Tracker, client (same-origin proxy)
Kite API ──► Orchestrator candles (own adapter, shared limiter)          Kite API ──► insight_data, signal engine
Orchestrator ── ideas/alerts ──► approval inbox ──► desk + client (poll / single header refresh)
Orchestrator ── approved/taken ──► Tracker (lifecycle)    Tracker ◄── user fills (read-only)
Batches (16:00-20:00) ──► history, backtest stats, scoreboard, session bundle, evening study
AIAD ◄── MIA public HTTP API (evidence only) ; AIAD never writes trading state
```
- **Decisions and ideas** are stamped with `code_commit` and `config_id` (T-365). Past-dated items found in the
  live store are quarantined as `REPLAYED_INTO_LIVE` and never deleted.
- **Index option expiry** settles at 15:30. The cash-market closing auction for F&O stocks runs 15:15–15:35, and
  derivatives trade to 15:40, from 3 Aug 2026 per NSE CMTR/74466 and FAOP/74467. See
  `docs/designs/T-360-session-schedule.md`.

## 4. AI routing
- **MIA:** no direct LLM calls in Orchestrator decision paths (checked by grep, 7 Oct). Athena still holds older
  AI services that are scheduled to move to AIAD (`AI_MIGRATION_PLAN.md`, phases 1–5).
- **AIAD:** local Qwen (`qwen3:8b`, `qwen3:14b`) through Ollama. Cloud CLIs run only where
  `AIAD_ANALYSIS_PROVIDERS` opts in, with evidence only and each answer labelled with its provider.
- **Kite MCP:** the client in Athena is limited to a 15-name read-only tool allowlist. Order tools are permanently
  excluded.

## 5. Remote access (read-only)
- **LAN** (`docs/designs/T-380-mirrored-mode.md`)
  - On the mirrored-mode live machine, the gateway binds `192.168.1.14:3010` inside WSL.
  - The Windows Firewall rule `MarketMind-PhoneAccess` is Private profile, LocalSubnet only. The Hyper-V rule is
    `MarketMind-PhoneAccess-HyperV`.
  - There is no port proxy. Port 3000 is owned by WSL in mirrored mode, so a port proxy never listens.
  - NAT mode keeps the older port-proxy topology.
- **Tailscale** (`scripts/Set-RemoteAccess.ps1`): still uses a `:3000` port proxy, which is probably broken in
  mirrored mode for the same reason. This is open.
- **Remote sessions** are read-only: writes get HTTP 403 until HTTPS exists. Public-IP exposure is refused
  (`docs/designs/T-381-remote-access-security.md`).

## 6. Release and quality pipeline
`scripts/release-gate.sh <commit>` runs these against a `git archive` of the commit:
- orchestrator, insight_data, other mia packages and athena pytest
- AIAD pytest
- client vitest
- AIAD web typecheck
- node `--test` for the dashboard
- `tests/ops` policy and go/no-go
- watchdog helpers
- a headless browser smoke of the Orchestrator dashboard
- nine panel e2e scripts
- shell tests
- the mutation floor (informational)

The pre-push hook runs the gate for `develop` and `main`. `marketmind update <ref>` deploys with verification and
automatic rollback.
