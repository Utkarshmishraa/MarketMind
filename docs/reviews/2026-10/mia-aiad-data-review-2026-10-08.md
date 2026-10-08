# MIA ↔ AIAD data review — 8 Oct 2026 (read-only)

Reviewer: Claude (agent), on the request of the lead. Code at `92b76b8` (develop) / live stack restarted 22:56 IST.
Method: code read of every MIA→AIAD and AIAD→MIA call site; read-only HTTP GETs on the live machine
(Orchestrator :8001, Tracker :8002, Athena :8000 `/ai/status`, AIAD through its own web proxy :3100
`/api/aiad/*` so the session token was never read). No secrets, env values or broker bodies were read or printed;
only field names, counts, timestamps and env-file mtimes. Nothing was edited, restarted or triggered (no inference).
Probe time: 22:58–23:03 IST, 8 Oct (after the session; all data is from the 8 Oct session).

## 1. Path map

### MIA → AIAD (bearer token of AIAD client `mia`, `Authorization: Bearer`, `AIAD_URL` default `http://127.0.0.1:8766`)
| # | Caller | AIAD endpoint / capability | What MIA sends |
|---|---|---|---|
| M1 | Orchestrator `engine.py:427-430` → `aiad_validation.submit` (only `WATCH_/ARMED_/ALERT_*`, `aiad_validation.py:30,279`) | `POST /v1/intelligence/analyze` → `market/explain_decision` (`aiad_validation.py:153-157,210-236`) | 16 decision fields (`CONTEXT_FIELDS`, `:43-45`) |
| M2 | Ideas store `ideas/store.py:556-580` → `aiad_validation.submit_idea` (live `ACTIVATED`, not held) | same, `market/explain_decision` | decision-shaped idea (`idea_context`, `aiad_validation.py:310-327`) |
| M3 | `GET /api/orchestrator/explanation/{id}/ai` (`api.py:1552-1564`) → `aiad_text.explain_decision` | `market/explain_decision` | same as M1 |
| M4 | `GET /api/orchestrator/ideas/{id}/review?narrative=true` (`ideas/router.py:264-285`; button "Explain with local AI", `dashboard/ideas-view.js:830-857`) → `aiad_text.answer` | `market/answer_question` | `explain.idea_evidence` (`explain.py:138-145`) |
| M5 | Athena skills (`news_consolidate`, `news_deep_dive`, `portfolio_analysis`, `finance_*_explain`) → `ai_gateway._generate` (`ai_gateway.py:97-170`) | `text/generate` | headlines; holding technicals; allocation/forecast JSON |
| M6 | Athena `knowledge_client.publish / search / list / metrics / purge / aiad_jobs` (`knowledge_client.py:46-247`) | `/v1/knowledge/*`, `/v1/operations/jobs` | news items, market events, ticker snapshots |
| M7 | Athena `/ai/status` (`system_controller.py:42-47`) → `ai_gateway.status` | `GET /v1/intelligence/status` | nothing |

AIAD side: `client_guard` (`aiad/src/aiad/api/app.py:321-341`: loopback Host, no Origin, SHA-256 token hash,
scope `intelligence`, 60/min rate), `require_capability` (`:343-351`; client `mia` has `capabilities = NULL` = all).

### AIAD → MIA (read-only connector `aiad/src/aiad/intelligence/connectors/mia.py`)
- Base URL only `127.0.0.1:8001` (Orchestrator) by default (`mia.py:24`), loopback/private only (`:44-58`), GET only,
  fixed allowlist `/health, /decision, /batch/daily, /history, /ideas, /paper-trades, /status` + `/ideas/{id}/review`
  (`:25-34`), 2 MB cap, no redirects, no credentials sent (`:75-97`).
- Users: AIAD UI `/v1/market/status|decisions|analytics|desk|ask|explain` (`app.py:719-893`), knowledge intake timer
  (`knowledge/intake.py:54-108`), reference daily (`reference/daily.py:30-31`).
- AIAD never calls Athena :8000 or Tracker :8002 directly; Tracker data reaches it only via
  `/api/orchestrator/paper-trades` (proxy of `/api/tracker/trades`, `mia/orchestrator/api.py:1517-1536`).
- No POST/PUT/DELETE from AIAD to any MIA service exists (grep of `aiad/src`).

## 2. Findings, ranked

### S1 — Every MIA→AIAD call is rejected with HTTP 401 since 8 Oct ~05:08 IST (live, now)
Evidence:
- Athena `GET :8000/ai/status` at 22:58 IST: `{"available": false, "configured": true, "error": "AIAD HTTP 401"}`.
- Orchestrator `ai_validations`: all four 8 Oct rows `ERROR / AUTH_FAILED`, `result {"http_status": 401}`
  (09:48, 10:17, 10:36, 11:09 IST).
- Athena journal: `knowledge request to AIAD failed: HTTPStatusError` from 7 Oct 23:38 UTC (8 Oct 05:08 IST);
  publish failures every run after that.
- AIAD registry (`/api/aiad/clients`): client `mia` created 4 Oct, **not revoked**, `last_used_at 2026-10-07T17:35:50Z`
  (23:05 IST 7 Oct). AIAD's Requests log has **no `mia` row on 8 Oct**.
- `/etc/mia/athena.env` and `/etc/mia/orchestrator.env` mtime **7 Oct 22:39 IST** (contents not read). Inference:
  the env files were rewritten (owner move / reinstall on 7 Oct) with a token that no longer matches the hash AIAD
  stores; the services picked it up on their next restart.

Impact: M1–M7 all dead — no idea validations, "Explain with local AI" and decision explanations fail (they do fail
honestly: "AI explanation unavailable (AIAD): AIAD HTTP 401"), news/holding summaries empty, the knowledge store
stopped receiving MIA news/events (stale RAG for AIAD chat), Batch page shows AIAD jobs UNAVAILABLE. Nothing alerted.

Minimal fix (user, on the live machine, outside the freeze; the agent must not handle the token):
1. `ai-router client revoke mia && ai-router client add mia --capabilities market/explain_decision,market/answer_question,text/generate,knowledge/*`
   (least privilege instead of NULL = all), put the new token into `AIAD_CLIENT_TOKEN` in both
   `/etc/mia/athena.env` and `/etc/mia/orchestrator.env`, restart `mia-athena mia-orchestrator`.
2. Verify: `curl -s 127.0.0.1:8000/ai/status` → `available: true`; `/api/aiad/clients` `last_used_at` moves.
3. Code (ticket): make an AIAD auth failure visible — the health/Morning Check reads Athena `/ai/status` and reports
   `AIAD HTTP 401` as a named failure. Test in `tests/ops/`: a fake `/ai/status` returning
   `{"configured": true, "available": false, "error": "AIAD HTTP 401"}` must produce a FAIL line, not OK.
   Also add the 401 case to `docs/OPERATIONS.md` and to the T-113 rotation checklist (rotate both files + AIAD in one step).

### S2 — Trade desk: tonight's T-409 CONTEXT decisions will be presented as non-NO_TRADE ("actionable") decisions
`trade_desk.gather` splits only on `decision != "NO_TRADE"` (`aiad/src/aiad/intelligence/trade_desk.py:177-178`), and
`/v1/market/desk` lists `decision != "NO_TRADE"` as "decisions" (`app.py:816`). From tomorrow every usable NIFTY cycle
is `CONTEXT` with `risk.status = INFORMATIONAL` (`mia/orchestrator/engine.py:271-277,378-384,410`). They will fill
`non_no_trade_decisions` (the prompt's "decisions ... risk blocks" list) together with their blocks, and the UI line
"N non-NO_TRADE decisions" will count them. Today's data had none yet (200/200 NO_TRADE, CONTEXT deployed 19:31).
The `nifty_context` card itself is dropped (not in `DecisionContext`, `market.py:61-78`; not in `compact_decision`).
Fix: in `trade_desk.py` treat `{"NO_TRADE","CONTEXT"}` as non-entry: `context_summary` (count + latest 3, with
`nifty_context` compacted) separate from entries; add `CONTEXT`/`INFORMATIONAL` to `GLOSSARY`; `app.py:816` same filter.
Test: `aiad/tests/test_trade_desk.py` — gather over 3 CONTEXT + 2 NO_TRADE → `non_no_trade_decisions == []`,
`context_summary.count == 3`. Note also `aiad_validation.ACTIONABLE` (M1) can no longer match any NIFTY decision;
M1 is now dead code by design — say so in its docstring or remove.

### S3 — Trade desk evidence silently covers a fraction of the day, and says the wrong totals
- Ideas: 189 live ideas on 8 Oct; `gather` keeps ≤25, then pops until ≤9000 chars (`trade_desk.py:186,193-195`).
  Measured: compact idea ≈ 929 chars → **about 9 ideas** reach the model (the 8 Oct 04:51 IST request #447 carried 3).
  Ideas are newest-first (14:45 → 09:30), so the morning is never seen. The evidence has no total and no
  "truncated" flag; the UI says "Session …: 3 ideas" (`TradeDesk.tsx` evidence line).
- Decisions: `decision_history(200)` (`app.py:797`) covered only 13:35–15:14 IST on 8 Oct (decisions every ~30 s;
  page 2 reaches back to 11:55). `no_trade_summary.count = 200` is the cap, not the day.
Fix: add to the evidence `ideas_total`, `ideas_by_status` (counts from the full list), `ideas_shown`, `truncated: true`,
and page `/history` with `offset` until `created_at` leaves the session (connector already supports offset on
paper-trades); the prompt must say "counts are in *_total; only a sample of items is listed". Test: 189 ideas in →
`ideas_total == 189`, `truncated is True`; 450 decisions fixture → `no_trade_summary.count == 450`.

### S4 — Idea fields AIAD receives are misleading after trailing (units/semantics)
Live 8 Oct: **118/189** ideas have `stop ≠ initial_stop`; AIAD's `compact_idea` (`trade_desk.py:160-171`) and
`explain.idea_evidence` (`explain.py:140-143`) send only `stop` (the *current, trailed* stop) — the model describes it
as the idea's stop/risk. Events keep only `type/at/price` (`trade_desk.py:170`, `explain.py:139`): for
`STOP_TRAILED` the `price` is the bar close, the new stop is in `detail.new_stop` — **206/206** events differ
(e.g. price 18.9 vs new stop 16.5). The grounding check passes because 18.9 is in the evidence, so "stop trailed to
18.9" would be validated. `return_pct` on TARGET/STOP events, `realised_legs` (FLASH legs) and `exit_state` are dropped.
For OPTION ideas, entry/stop/targets are premiums (₹ per unit) next to an equity `symbol`; there is no unit label.
Fix (both `compact_idea` and `idea_evidence`): add `initial_stop`, `realised_legs`, per-event `new_stop` /
`return_pct` (from `detail`), and `"price_basis": "option premium (₹/unit)"|"stock price (₹)"`. Test: fixture idea with one
STOP_TRAILED event → compact event has `new_stop` and the close is labelled `bar_close`.

### S5 — Replay ideas are not labelled in the trade-desk evidence
`/v1/market/ask` with `mode=replay` reads the TEST store (`app.py:799`) but `gather(...)` (`trade_desk.py:174-196`) puts
no mode in the evidence, and the system prompt says "MIA runs in SHADOW mode" only. A replay answer reads as live.
Fix: `gather(..., mode)` → `"data_mode": "REPLAY (historical test data, not live)"` and the prompt requires saying so;
test asserts the field for `mode="replay"`. (Live: REPLAYED_INTO_LIVE ideas are excluded by default — correct.)

### S6 — AIAD says "nothing is traded" but the user has real personal trades it cannot see
`trade_desk.SYSTEM` (`trade_desk.py:199-207`): "MIA runs in SHADOW mode: nothing is traded." Tracker
`/api/tracker/personal/day` on 8 Oct: 33 personal trades, 1 open leg. AIAD has no path to personal trades, risk-day
(one_r ₹1002.59, ADVISORY), carried legs (T-405/T-407), `rules_broken`, `exit_source`, or `fno_count_limits`; none of
tonight's new fields reach AIAD. That is acceptable scope, but the sentence is false for the user. Fix: reword to
"MIA's ideas are not traded by the system; your own trades are in the Trade Tracker and are not in this evidence";
if the desk should answer about personal trades, add a ticket (connector allowlist `/api/orchestrator/personal/closed`,
`/risk-day` with a field projection; never `/personal/positions` raw rows). The Tracker 'lots' bug (fixed tonight)
is **not** on any AIAD path (AIAD reads `/api/tracker/trades` via paper-trades, which has 0 rows and no lots field).

### S7 — Idea validations (M2) are judged STALE by construction; the advice guard rejects "BUY"
- `idea_context` sets `observed_at = event.at` (bar time) (`aiad_validation.py:314,319-320`); AIAD's freshness limit is
  120 s (`market.py:25`) and inference is serial (60–190 s each). 7 Oct rows: `dq STALE` "decision is 145 seconds old".
  So the best possible label is INCONCLUSIVE. Fix: send `constraints.freshness_seconds = bar_minutes*60 + 120`
  in `build_request` for idea contexts, or `observed_at = detected_at`. Test in `mia/orchestrator/tests`.
- The evidence carries `side: "BUY"` (`aiad_validation.py:323`, `trade_desk.py:164`); the guard rejects every "buy"
  (`safety.py:78-81`, known false positive, backlog `docs/backlog/2026-10-08-aiad-guard-redesign.md`). Live: validation
  `idea:e313…` and desk request #447 withheld for `trade_instruction: buy`. Fails closed (safe) but makes the path
  near-useless. Minimal evidence-side fix pending the redesign: map `side` to `"long premium"`/`"short"`-free wording
  (`"position": "option bought (long premium)"` → still contains "bought", acceptable to the guard) before sending.

### S8 — Provider labels are hard-coded
`ideas/router.py:280` writes `"… via AIAD (local; …)"` and `api.py:1563` `"provider": "AIAD"` regardless of
`model_path[].location`. If a machine opts into `AIAD_ANALYSIS_PROVIDERS=claude,…` the answer would be labelled local.
Live: every observed `model_path` was `location: local`, default is `local` (`cli_agents.py:42`), so latent. Fix: label
from `model_path[-1].location/model_id` in `aiad_text._model` (return both) and use it in both places; test with a
`location: "cloud"` result. (Also: `runner.py` docstring "Local only … never goes to a paid provider" is wrong when
cloud is opted in.)

### S9 — Smaller items
- Mixed time zones in one evidence: decision `time` is UTC (`…T09:44:38+00:00`), idea times IST (`…+05:30`); the model
  is not told to convert. Fix: `compact_decision` emits IST. `desk_material` matches UTC `created_at[:10]` to an IST day
  (`app.py:797`) — wrong only for 00:00–05:30 IST rows.
- `GLOSSARY` lacks the two most frequent 8 Oct blocks `OPTION_STOP_UNAVAILABLE`, `OPTION_TARGET_UNAVAILABLE` (200/200).
- `analyse_holding` (`ai_gateway.py:150-158`) turns missing indicators into `0.0` (`low52w` is nullable,
  `news_controller.py:219`): the model is told "RSI 0.0 / 52W range 0.00". Fix: print "n/a" for None; test.
- `MiaConnector.raw_items` docstring says credential-like rows are dropped; it does not call `check_context`
  (`mia.py:164-174`). The intake's field projection (`intake.py:18-24`) protects the store; add `check_context` anyway.
- `GET /api/orchestrator/decision` creates a decision when none is stored (`api.py:1426-1429`), so AIAD's
  "read-only" GET can write a row on an empty store. Low; make the endpoint return 404/empty instead.
- Intake `NOT_LIVE = {SIMULATED, DEMO, MOCK}` (`intake.py:26`) omits `REPLAY`/`TEST`; today's decisions are all
  `SHADOW`, so no leak observed. Add the two values.

## 3. What is correct
- **No credentials to AIAD:** AIAD's input guard rejects secret-looking keys/values (`safety.py:19-67`), the connector
  re-checks decisions and ideas (`mia.py:111-162`), Orchestrator strips token-like keys before Q&A (`explain.py:87-110`),
  Athena sends only headlines/technicals/allocations. Live scan of `/decision` and 189 ideas: no secret-like paths
  (`instrument_token` is Kite's public id and allow-listed). AIAD's Requests log keeps context for review only.
- **No write path into MIA approval/sizing/execution:** the connector is GET-only to an allowlist; AIAD has no POST
  to MIA; MIA treats AIAD output as advisory and never feeds it back into decisions (`engine.py:427-430` runs after
  the decision is saved; `aiad_validation` never raises). AIAD output schemas have no action/size/target field
  (`market.py:87-95`).
- **Advice guard** applies to every capability and every provider (`runner.py:120-123,240-248`), fails closed, and
  withheld answers are explained (`runner.py:322-338`). Live rows show it working.
- **Honest data quality:** AIAD recomputes freshness itself; `/v1/market/status` reported the 15:14 decision as
  STALE (27 888 s) with "fewer than two independent live sources" — correct.
- **Sessions:** `/v1/market/desk` resolves the IST day, falls back to the last session and states it (`session`).
- **Auth design:** hashed client tokens, browser session token kept server-side in the web proxy (`route.ts:29-45`).

## 4. Suggested ticket order
1. S1 token re-issue (user, tonight after the review, outside the freeze) + health check for AIAD 401.
2. S2 + S3 + S5 (one AIAD `trade_desk.py` change with tests) before tomorrow's CONTEXT cycles reach the desk.
3. S4, S6 wording, S7 freshness, S8 labels; S9 items as Codex-size tickets.
