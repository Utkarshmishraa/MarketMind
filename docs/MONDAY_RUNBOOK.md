# Monday runbook — MIA + AIAD live session (Mon 5 Oct 2026)

Updated 4 Oct 23:59 IST (T-165) for tonight's changes: Insight on Kite, risk-state and expiry rules, minute snapshots.

Mode for Monday: **SHADOW observation**. Alerts are recorded in the Orchestrator inbox; Telegram forwarding stays
**OFF** (project safety rule until approval wiring and a reviewed strategy report exist). Nothing trades, ever.

## 1–4. Machine, GPU, local AI, model

| Item | Requirement | Check |
|---|---|---|
| Windows | WSL2 `Ubuntu-22.04`, systemd, `.wslconfig` `networkingMode=mirrored`, `vmIdleTimeout=-1` | `wsl -l -v` |
| GPU | NVIDIA driver on Windows (RTX 5070 Ti 12 GB target; this dev box is an RTX 2060 6 GB) | `nvidia-smi` |
| Local AI | Ollama for Windows running (WSL reuses it on `127.0.0.1:11434`) | `curl http://127.0.0.1:11434/api/version` |
| Model | `qwen3:8b` minimum (AIAD picks the model; MIA never names one) | `ollama list` → if missing `ollama pull qwen3:8b` |

## 5–8. Start, health, ports

Double-click **MarketMind** on the Desktop (or `.\Launch-MarketMind.cmd` in the repo). It starts WSL, all services,
VS Code (two log terminals) and the browsers. Manual: `wsl -u root -- marketmind start`.

`wsl -- marketmind health` — all seven lines must be PASS.

| Service | Port | Unit |
|---|---|---|
| Athena API / Orchestrator / Tracker | 8000 / 8001 / 8002 | `mia-athena`, `mia-orchestrator`, `mia-tracker` |
| MIA dashboard | 3000 | `mia-client` |
| AIAD API / web | 8766 / 3100 | `aiad-api`, `aiad-web` |
| Insight (Kite data) / Insight data API | 4173 / 8004 | `mia-insight`, `mia-insight-data` (T-143) |
| Insight original (remote server, comparison only) | 4174 | `mia-insight-reference` |
| Ollama | 11434 | Windows app |

Before 09:15 IST, in this order (each step is a button with its warning on **MIA → Session control**):
1. MIA → Settings → **Connect Zerodha** (daily token). Everything below reads market data through this one Kite
   session (R-068: Kite is the source of truth for prices, option chain, lots, strikes and expiries).
2. `wsl -- marketmind health` — all PASS; the watchdog line also lists `mia-insight-data` and `mia-insight-reference`.
3. http://127.0.0.1:8004/api/snapshots/status → `"recording": true` (after 09:15 `last_minute` advances every minute).
4. Orchestrator shows **SHADOW** and forwarding OFF.

### What the risk blocks mean on Monday (all are expected to appear; none of them is an error)

| Block | Meaning |
|---|---|
| `OPTION_PREMIUM_UNAVAILABLE`, `OPTION_SPREAD_UNAVAILABLE` | No fresh Kite quote with a price / bid+ask for the ATM contract (e.g. before 09:15 or Kite not logged in) |
| `EXCESSIVE_BID_ASK_SPREAD`, `INSUFFICIENT_OPTION_*` | Real quote, but too wide or too thin per `config/risk.yaml` |
| `DAILY_RISK_STATE_UNAVAILABLE` | Orchestrator could not read today's trades/losses from the Tracker (:8002) — fail closed; check `systemctl status mia-tracker` |
| `PROVIDER_DISAGREEMENT` | Fewer than two independent fresh price sources agree. Kite-derived data never counts twice (T-148) |
| `EXPIRY_DAY_EARLY_BLOCK` / `EXPIRY_DAY_CAUTION` | The selected contract expires today (now from Kite's real expiry, T-157) |

### Your manual trade (one lot)
MIA does not trade and gives no advice. To compare your trade with MIA afterwards, write on **Session control →
Note something odd**: contract (e.g. NIFTY 06-Oct 22400 CE), side, entry time and price, exit time and price, reason.
A structured form follows later (T-166).

## 9–10. Verify Qwen and MIA → AIAD

- AIAD: open http://127.0.0.1:3100 → chat "Reply OK" (local model answers).
- MIA → AIAD: `curl -s http://127.0.0.1:8001/api/orchestrator/ai-validations?limit=5`
  → `"enabled": true`; after the first WATCH/ARMED/ALERT signal a row appears with `status`
  `SUPPORTED | CONTRADICTED | INCONCLUSIVE | UNAVAILABLE | ERROR`, `error_code`, `model_used`, `latency_ms`.
  Verified 4 Oct (SIMULATED decision): `qwen3:8b`, 52 s, structured result, INCONCLUSIVE (stale off-market data),
  hand-off 10 ms (never blocks the pipeline).

## 11. Telegram

OFF by design: `curl -s http://127.0.0.1:8001/api/orchestrator/inbox` → forwarding `false`. Do not enable on Monday.

## 12. Where Monday's data is stored (all in WSL)

| What | Where |
|---|---|
| Every decision (incl. NO_TRADE) + immutable evidence (observations, analysis, provider agreement, conflicts, config version) | `/opt/mia/orchestrator/data/orchestrator.sqlite3` tables `decisions`, `decision_evidence` |
| AIAD request (exact context sent), full AI result, status, failure code, model, latency | same DB, table `ai_validations` (keyed by `decision_id`) |
| Notification outbox (what would be delivered) | same DB, `delivery_outbox`; tracker lifecycle in `/opt/mia/trade_tracker/data` |
| Inbox timing/lag log | `/opt/mia/replay_lab/data/live_sessions/2026-10-05/session_log.jsonl` — recorder **auto-starts 08:50 IST** every weekday (`systemctl list-timers mia-recorder.timer`) |
| Minute snapshots of NIFTY + BANKNIFTY option chains (ATM±20, both legs) and indices, from Kite (T-164) | `/var/lib/mia/insight-data/snapshots.db` (kept 7 days on this machine); status: `http://127.0.0.1:8004/api/snapshots/status` |
| Remote Insight vs Kite comparison reports (09:20, 09:45, hourly 10:15–15:15) | `/opt/marketmind/evidence/insight-reference/compare-*/report.md` (T-143/T-145) |
| Daily risk state used by the risk engine | `http://127.0.0.1:8002/api/tracker/risk-day` |
| AIAD's own trial log (prompts, attempts, validation) | `/var/lib/aiad/AIAD/aiad.sqlite3` |
| Service logs / incidents | `journalctl -u mia-orchestrator`, `/var/log/marketmind/incidents` |

## 13. If AI fails

MIA keeps running regardless. Look at `ai-validations` `error_code`:
`AIAD_UNAVAILABLE` → `systemctl status aiad-api` · `MODEL_UNAVAILABLE` → Ollama/model (§1–4) · `TIMEOUT` / `INVALID_RESPONSE` → model overloaded or answer failed validation (`journalctl -u aiad-api`) · `AUTH_FAILED` → token: `sudo -u mia env XDG_DATA_HOME=/var/lib/aiad /opt/aiad/.venv/bin/ai-router client list` · `RESOURCE_EXHAUSTED` → more than 3 queued, signals arriving faster than the model.

## 14. Disable AI without touching MIA

`wsl -u root -- sh -c "echo AIAD_VALIDATION=off >> /etc/mia/orchestrator.env && systemctl restart mia-orchestrator"`
(re-enable: remove that line, restart). Or stop AIAD entirely: `systemctl stop aiad-api` — MIA records `AIAD_UNAVAILABLE` and continues.

## 15. Stop safely

`wsl -u root -- marketmind stop` (pauses the watchdog; data is WAL-safe). `marketmind start` resumes.

## 16–17. After the close

1. Minute bars: the deployed `fetch_minute_history` is now the merging version (T-127), so it no longer overwrites
   older days; Claude still runs the archive in T-107. The option-chain minute snapshots are already stored (T-164).
2. Copy the DB for analysis: `sqlite3 /opt/mia/orchestrator/data/orchestrator.sqlite3 ".backup /tmp/orchestrator-2026-10-05.sqlite3"`.
3. Per signal: `SELECT d.created_at, d.decision, v.status, v.error_code, v.latency_ms FROM decisions d LEFT JOIN ai_validations v ON v.decision_id=d.id WHERE d.created_at LIKE '2026-10-05%' AND d.decision!='NO_TRADE';`
   Evidence for any row: `GET /api/orchestrator/evidence/{decision_id}/image` or `decision_evidence`.
4. Outcomes at 5/10/15/30/60 min, MFE/MAE, target/stop: `python -m replay_lab.tools.session_review --date 2026-10-05 --out evidence/testing/2026-10-05`
   (from the MarketMind checkout after deploy; read-only). Claude runs this in T-107.
5. Re-run the test committee after the usage limit resets (T-097).
