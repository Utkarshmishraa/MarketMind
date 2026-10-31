# 02 — Market data & broker session (T-097, agent 2 of 10)

- Run: Mon 5 Oct 2026, 06:24–06:32 IST (pre-market; last NSE session was Thu 1 Oct, since 2 Oct was a holiday and 3–4 Oct a weekend)
- Target: the WSL install (`/opt/mia -> /opt/marketmind/mia`, commit `2ffc434`). The Windows `localhost:3000` browser view was checked as well.
- Mode: read-only. No restarts, no Kite login changes, no broker writes, no code edits. Secrets are not reproduced here. One live response (`/broker/kite/status`) contained the full API key; it is not copied into this file (see F6).
- Off-market behaviour is judged as expected, unless a label claims something is live or fresh when it is not.

## Results

| ID | Check | Expected | Observed | Result | Evidence |
|---|---|---|---|---|---|
| 2.01 | `GET :8000/broker/kite/status` (valid path) | connected/tokenValid true | 06:24: `connected:true, tokenValid:true, tokenExpired:false` | PASS | curl 06:24:15 |
| 2.02 | Kite live diagnostics (profile, margins, quote, ltp, historical) | all OK while the token is valid | 06:24: 5/5 OK (HTTP 200). **06:28: 5/5 HTTP 403 `TokenException`** | PASS (path) / **see F1** | `/broker/kite/diagnostics` twice |
| 2.03 | Expired path: Athena status | `tokenExpired:true`, connected false | 06:28: `connected:false, tokenExpired:true, tokenValid:false` | PASS | curl 06:28:49 |
| 2.04 | Expired path: offline simulation (patched env + HTTP) | valid / expired / no-token / network-fail are told apart | valid, expired and no-token are correct. **A network failure reports `tokenExpired:true`** | PASS with note (F7) | WSL venv simulation, no network |
| 2.05 | Expired path: Insight `:8004` | names the expiry, no silent fallback | `/api/fyers/status token_valid:false`, `/api/market/indices` 503 `TOKEN_EXPIRED`, `/api/sources` KITE healthy:false. `/health` still says `status:ok, kite_logged_in:true` | PASS with note (F11) | curl 06:28 |
| 2.06 | Expired path: Orchestrator `/health` | Kite outage visible | `platform:healthy, insight:healthy, zerodha:"configured"` | **FAIL** (F3) | curl 06:28 |
| 2.07 | Expired path: Orchestrator providers | auth failure shown as an outage | `ZERODHA DISCONNECTED "Provider authentication failed"` interpreted as "Market closed: … (not an outage)" | **FAIL** (F4) | `/api/orchestrator/providers` 06:29 |
| 2.08 | Expired path: dashboard header and heatmap | clear "session needs refresh" marker | Header pill `QUOTES OFFLINE` ("Kite quote requests are failing — refresh the broker session"). Heatmap: "Live quotes unavailable — Kite session needs a refresh". All 50 tiles show "no quote" | PASS | in-app browser, localhost:3000 |
| 2.09 | Off-market index strip STALE markers | index tiles marked not live | 4/4 index tiles have `data-stale`, with hover "Not live (DELAYED)". **VIX and Breadth tiles have no stale marker** | PASS with note (F5) | DOM query |
| 2.10 | Header pills off-market | session state honest | `PRE-OPEN`, `TEST MODE` ("TEST / HISTORICAL REPLAY … never forwarded") and `QUOTES OFFLINE` are all present | PASS | DOM |
| 2.11 | Orchestrator status: SHADOW + provider freshness | SHADOW, providers not VALID off-market | `mode:SHADOW`. FYERS DELAYED (stale 154109 s), ZERODHA STALE→DISCONNECTED. Latest decision `NO_TRADE` with reasons incl. PROVIDER_DISAGREEMENT and LOW_DATA_CONFIDENCE | PASS | `/api/orchestrator/status` |
| 2.12 | Insight `:8004` / `:4173` off-market source labels | not `*_LIVE` when closed | Both report `source:"KITE_CLOSED"` with a real timestamp `2026-10-01T17:35:05+05:30` | PASS | curl 06:24 |
| 2.13 | Orchestrator indices pass-through (`/api/providers/fyers/market/indices`) | same facts as Insight, honest labels | `source:"NSE_LIVE"`, row `timestamp:""`, `orchestrator.status:DELAYED`. **Breadth 32▲18▼ (A/D 1.78) vs Kite Insight and Orchestrator breadth 13▲35▼ (0.37)**. VIX 14.44 vs 14.46 | **FAIL** (F5) | curl 06:24 |
| 2.14 | `/api/sources` selection | one provider per data type, no auto-fallback | KITE for all 4 types. INSIGHT_REMOTE shows Fyers token expired (healthy:false) | PASS | curl |
| 2.15 | `/api/snapshots/status` | recording armed, session CLOSED | `recording:true, session:CLOSED, last_minute:null` | PASS (off-market) | curl |
| 2.16 | Option chain NIFTY / BANKNIFTY (`:8004/api/market/option-chain/{sym}`) | real timestamps, closed label | `source:KITE_CLOSED`, top-level `timestamp 2026-10-01T17:17:54+05:30`, 41 strikes. Per-strike timestamps have no timezone. BANKNIFTY `oi_change_status: LOADING` | PASS with note (F12) | curl 06:26 |
| 2.17 | Contract facts (`:8001/api/orchestrator/contract-facts`) | Kite-sourced, fetched today, no drift | 4 symbols `FRESH`, `kite_fetched_at 2026-10-05T06:22:51+05:30`, `config_drift:{}`. NIFTY lot 65 / step 50 / nearest expiry 2026-10-06. Still FRESH after the token expired (static facts, already fetched) | PASS | curl 06:24 and 06:28 |
| 2.18 | No fabricated timestamps (current code) | values carry a source time or null | Insight `:8004` correct. The Orchestrator adapter substitutes the receipt time for an empty upstream timestamp but forces UNKNOWN/STALE (fix 8929cf9). The pass-through `observed_at` = receipt time | PASS with note (F9) | `orchestrator/adapters/insight.py:64-70` |
| 2.19 | No fabricated timestamps (stored history) | no VALID/LIVE rows on non-trading days | `/api/orchestrator/market/nifty`: Sat 3 Oct 05:43–06:06 UTC rows `status:VALID, mode:LIVE`, `observed_at` ≈ `received_at` (about 10 µs apart), recorded before the 3 Oct 11:42 IST fix | **FAIL (history)** (F9) | curl 06:24 |
| 2.20 | Recorder timer | exactly one recorder at 08:50 IST | **Two timers at 08:50**: `mia-recorder.timer` (enabled) and the transient `mia-recorder-20261005.timer` | **FAIL** (F2) | `systemctl list-timers 'mia-recorder*'`, `systemctl cat` |
| 2.21 | Kite WebSocket status | reports real state | `last_connect_error: "No module named 'src.services.market_data.kite_ws_client'"` | FAIL (F8) | `/broker/kite/ws-status` |
| 2.22 | Bindings | loopback only | 3000, 3100, 4173, 8000, 8001, 8002, 8004 and 8766 are all on 127.0.0.1 | PASS | `ss -ltn` (WSL) |
| 2.23 | `/zerodha/market-state` | pre-market, closed | `session:pre_market, isOpen:false, reason:before_open` | PASS | curl |

Counts: 23 checks, of which 13 PASS, 4 PASS with note, 6 FAIL and 0 BLOCKED. The 6 FAILs are 2.06, 2.07, 2.13, 2.19, 2.20 and 2.21.

## Findings

### P0: blocks Monday

**F1 — The Kite access token expired at about 06:25 IST. A new login is needed before 09:15.**
`.env.local` was last written at 05:37 IST, before Kite's daily 06:00 IST token reset. At 06:24 all five diagnostics passed. By 06:28 every Kite call returned 403 `TokenException` ("Incorrect api_key or access_token"), and the effects reached the dependent services:
- Insight `:8004` indices and option chain return 503 `TOKEN_EXPIRED`.
- The dashboard heatmap shows no quotes.
- The Orchestrator ZERODHA provider is `DISCONNECTED`.

This is operational, not a code defect: the expired path behaved correctly in Athena, Insight and the UI.
- **Action (user):** log in to Kite again from MIA Settings after 06:00 IST, then confirm `GET :8000/broker/kite/diagnostics` shows 5/5 OK and `:8004/api/market/indices` returns 200 before 09:15.
- Repro: `curl :8000/broker/kite/diagnostics` shows every check at 403.
- Suggested follow-up (P2): Settings should warn when a login happens between 00:00 and 06:00 IST, because Kite resets that token at 06:00.

### P1: fix this week (F2 should be fixed before 08:50 today)

**F2 — Two recorder timers fire at 08:50, so the live-session evidence will be duplicated.**
Both `mia-recorder.timer` (`/etc/systemd/system`, weekdays 08:50) and the transient `mia-recorder-20261005.timer` (`/run/systemd/transient`, `--date 2026-10-05 --stop 15:35`) will start a `live_session_recorder`. The recorder has no lock, and each process keeps its own `seen_ids`. Both append to `replay_lab/data/live_sessions/2026-10-05/session_log.jsonl`, so every inbox event, its lag and SESSION_START will be written twice in the first live-day timing ledger.
- Repro: `systemctl list-timers 'mia-recorder*'`.
- Fix: an operator stops the transient timer (`sudo systemctl stop mia-recorder-20261005.timer`). Not done here because this run is read-only. Add a lock or pidfile to `replay_lab/tools/live_session_recorder.py`.

**F3 — Orchestrator `/health` reports a healthy platform while Kite is expired.**
At 06:28 it returned `platform:healthy`, `insight:healthy` and `zerodha:"configured"`, with no market data available.
- `zerodha` only checks that a key and token exist, not that the token is valid.
- `insight` probes the remote reference server `INSIGHT_API_BASE_URL` (whose own Fyers token is expired, yet it answers HTTP 200). The Kite-backed `:8004` that serves option evidence is never probed.
- Repro: let the token expire, then `curl :8001/health`.
- Suspected file: `orchestrator/api.py` around lines 554–600.

**F4 — A Kite authentication failure is presented as "market closed, not an outage".**
The interpretation is chosen only from the market session: any non-VALID row outside market hours becomes "Market closed: no fresh quotes are expected (not an outage)". This includes `ZERODHA DISCONNECTED / Provider authentication failed`. Before the open, this hides exactly the failure that needs a fix before 09:15.
- Repro: `curl :8001/api/orchestrator/providers` while the token is expired.
- Suspected file: `orchestrator/api.py:635-640`. Rows with an auth or DISCONNECTED status should say "outage: log in again".

**F5 — The dashboard breadth and VIX tiles show the remote feed's numbers, which contradict the decision engine, and they have no stale marker.**
The index strip reads `/api/providers/fyers/market/indices`, a pass-through of the remote Fyers-backed Insight at `INSIGHT_API_BASE_URL`. It showed:
- **32▲ 18▼, A/D 1.78**, while Kite Insight (`:8004`/`:4173`) and Orchestrator `/api/orchestrator/breadth` both give **13▲ 35▼, A/D 0.37** for the same 1 Oct close (NIFTY −0.88%). The latest decision uses BEARISH breadth, while the header suggests bullish breadth.
- The VIX and Breadth tiles have no `data-stale`, and the source text reads "NSE via Insight (NSE_LIVE)" off-market. The index tiles themselves are correctly marked stale.
- Repro: load `http://localhost:3000/`, then compare the Breadth tile with `curl :8001/api/orchestrator/breadth`.
- Suspected files: `athena/app/client/components/dashboard/IndexStrip.jsx` (breadth and VIX tiles ignore `stale`; the label uses the upstream source) and `useDashboardData.js` (`useInsightIndices`). The remote feed's breadth source or date needs checking, or the strip should switch to `:8004`.

### P2: later

**F6 — `GET :8000/broker/kite/status` returns the full Kite API key** (`apiKey`, next to `apiKeyHint`), and the Settings page keeps it in the `kite-api-key` input.
- This is by design, for prefilling the reconnect form. It is reachable only on loopback, and the API key is not the secret or token. Still, it is the only place the key leaves the env file, and it ended up in this agent's tool output.
- Suggested change: return the hint only, and let the user re-enter or keep the saved key on the server.
- File: `athena/app/ai/src/services/kite_auth_service.py:186-188`.

**F7 — A network failure while verifying the token shows as "token expired".**
`verify_token()` returns False on exception (not cached), and `get_status()` sets `tokenExpired = has_credentials and not token_valid`. A short outage of the Kite API can therefore prompt an unnecessary login.
- Reproduced offline with a patched `httpx.get` that raises an error, which gives `tokenExpired:true`.
- File: `kite_auth_service.py:57-69, 170-172`. No Athena test covers the expired or network-failure path (no `tokenExpired` hits under `athena/app/ai/tests`).

**F8 — The Kite WebSocket routes import a module that does not exist.**
`/broker/kite/ws-status` and `/broker/kite/ws-start` import `src.services.market_data.kite_ws_client`, which is not in the tree or in git history. The status route always reports `connected:false` with an import error, which reads as a WebSocket failure.
- File: `athena/app/ai/src/controllers/broker_controller.py:269-310`. Remove the routes or implement the module.

**F9 — Receipt time is used as observation time.**
- **Current code:** the pass-through `orchestrator.observed_at` is the receipt time when the upstream timestamp is empty. Status is DELAYED or STALE, so it is not passed off as live. Index rows carry `timestamp:""` instead of `null`. The UI shows "Not supplied by source", which is correct.
- **History:** the 3 Oct (Saturday) NIFTY observations stored before fix 8929cf9 are `VALID/LIVE` with a fabricated `observed_at`. Replay, backtests and evidence should exclude or relabel them.
- Files: `orchestrator/adapters/insight.py:64-70`, `orchestrator/providers.py` (`fetch_fyers_indices`) and the orchestrator observations table.

**F10 — `/api/orchestrator/options` is a hard-coded stub.** It says "No live option-chain provider is configured", although `INSIGHT_OPTION_BASE_URL` (`:8004`) serves option chains. It has no UI consumer, but it misleads diagnostics. File: `orchestrator/api.py:1087-1094`.

**F11 — Insight `:8004` `/health` reports `status:ok` and `kite_logged_in:true` while the session is expired.** `last_error` does say "expired", and `/api/sources` reports `logged_in:true, healthy:false`. "logged_in" should mean the token is valid, not merely present. Suspected location: the Insight data service health handler (MIA's `insight_data`, not Project Insight).

**F12 — Option-chain per-strike timestamps have no timezone** (`"2026-10-01 17:17:53"`). The top-level timestamp has `+05:30`. Consumers must not parse the per-strike values as UTC.

## Watch items for 09:15 (not findings yet)
- The Orchestrator ZERODHA provider has `last_success_at: null` with 1824 errors. After the new login, confirm it turns VALID within the first minute of the open.
- `test-mode` is `active:true` (label "TEST / HISTORICAL REPLAY") off-market. Confirm it deactivates at the open (area 4).
- Snapshots `last_minute` should start advancing at 09:15, and `mia-insight-compare.timer` fires at 09:20.
- Out of area (for agent 1): `mia-batches.service` is in the `failed` state (last run 03:04 IST).
