# T-337 - Today's game plan (pre-market plan)

Decision support - not orders. A standard professional routine: plan before the open, then trade the plan.

## Endpoint

`GET /api/orchestrator/premarket-plan` (schema `premarket_plan/1`). Read model only; never calls Kite, approves, alerts or orders.
Built by `core/orchestrator/premarket_plan.py` (pure `build_plan` + `PremarketPlanService`, 15 s cache, each source guarded with an
8 s timeout so one failure becomes null + reason). Wiring: `premarket_plan_router.py`, included from `api.py` with one line.

| Section | Source (already held by the Orchestrator) |
|---|---|
| `backdrop.indices.NIFTY/BANKNIFTY` | `MarketContext.get` (previous close, spot, PCR, OI support/resistance walls, max pain), engine `/scanner` context row (PDC, gap %; PDH/PDL only if the row carries them) |
| `backdrop.regime` | stored regime snapshot, mapped by `regime_vocab.to_canonical` (TREND_UP / TREND_DOWN / RANGE / UNAVAILABLE) |
| `backdrop.india_vix` | `manager.fetch_kite_indices()` (Insight data service, loopback), else null |
| `risk` | `risk_budget` (T-400: 1R = `risk_pct` x the capital base, daily budget = `daily_limit_r` x 1R, capital base = Kite start-of-day cash capped by `trading_capital_cap_rupees`; no rupee ceilings) + `config/risk.yaml` (trades allowed, open trades, consecutive losses). Plain-words sentence in `words`, shown as "YOUR LIMITS AT A GLANCE". Base unknown -> "UNAVAILABLE: Kite margins not read yet." |
| `calendar` | `config/event_calendar.yaml` entries for today (ships empty), F&O ban list (`null` when no list was loaded - unknown is not "no bans"), holiday-adjacent from `market_calendar.json` |
| `watch` | picks board state (entry / stop / targets as already computed), scanner top rising / falling with tags |
| `yesterday` | `session_outcomes.build` for the previous trading day; LIVE rows only; total R over rows with a computable R |
| `checklist` | Kite token state (Insight `/health`), latest `/var/log/marketmind/verify/go-no-go-*.md` verdict, engine mode, exchange session mode, alert quiet window (alerts.yaml / risk.yaml) |
| `session_plan` (T-1448) | the brief's bias (`as_of`, `stale`, `stale_reason` when the snapshot is not today's) + today's `INDEX_PLAN:NIFTY:<date>` inbox row read by its event id (`Inbox.get`, never the paged feed): `set_at`, `status` PENDING / LAPSED (stored or window passed) / APPROVED / REJECTED, `window_closes_at` from the approval_lapse rule (`monitor.cutoff_for`), `lapsed_at`, levels, contracts; `history` = the last 5 sessions' plans; `status: UNAVAILABLE` + `reason` when no row or the inbox is unreadable. Shown by the Dashboard's NIFTY plan card in every phase and the Desk's NIFTY side drawer |

## Null rule

Every unknown is `null` with a sentence in the block's `reasons` map. Nothing is estimated. Index PDH/PDL are null unless the
scanner row carries them (the scanner keeps them for stocks).

## Trigger text

Only existing levels are restated: pick entry / stop / T1; stock PDH / PDL / PDC. No new rule, threshold or signal.
First line per row is visible; remaining lines are in the row tooltip.

## UI

`dashboard/plan-panel.js`: `<details id="plan-panel">` mounted directly above Active trades. Open by default only when the server
session mode (`/api/orchestrator/session/mode`) is PRE_OPEN (clock fallback: weekday before 09:15 IST); otherwise collapsed.
Persistent DOM nodes patched in place, refresh every 60 s while the tab is visible, textContent only, nothing stored in the
browser, missing-endpoint and error states.

## Tests

`orchestrator/tests/test_premarket_plan.py` (all-unknown, full data, triggers, go/no-go reader, failing sources),
`orchestrator/tests/test_t337_plan_ui.py` (static), `tests/e2e/plan-ui.cjs` (headless Chromium, 1366x768 and 390x844,
screenshots in `evidence/private/ui-review/plan/`).

## Limits

Index PDH/PDL and gap depend on the scanner; before the open they are usually null. PCR / walls need the Insight option data.
The go/no-go file is readable only on the live machine (WSL path); elsewhere the item reads unknown.
