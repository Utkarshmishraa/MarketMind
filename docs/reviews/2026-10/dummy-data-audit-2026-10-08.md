# Dummy / demo / test data audit — 8 Oct 2026 (for the live client demo, 9 Oct)

Rule (user + board, 8 Oct): no dummy, demo, mock, sample, placeholder, fixture or hard-coded example data on any screen
while the market is live. A TEST mode may stay. It works only outside market hours, is labelled TEST on screen while on,
and is switched OFF automatically during the session, with its button disabled and the reason shown. During the session
a screen with no live data shows an honest "no live data yet — reason" state.

**Market hours come from one source.** That source is the Orchestrator's `GET /api/orchestrator/test-mode`
(`orchestrator/test_mode.py`), built on the `MarketSessionEngine`, `config/session_schedule.yaml` and
`config/market_calendar.json`. Any of the sessions PRE_MARKET (pre-open 09:00), OPENING, ACTIVE, LATE_SESSION, CLOSING,
CLOSING_AUCTION (F&O trades to 15:40 in the CAS era) or UNKNOWN counts as live. The rule is stricter than "09:15–15:30"
in two places: the pre-open and the closing auction are live market phases in the schedule (D-004), and an unverified
day fails closed. Athena's own guard uses `market_state_service.get_market_state`, which reads the same schedule file.

**Method.**
- Grep across `mia/athena/app/client/{app,components,lib,hooks}`, `mia/orchestrator/dashboard`, the Orchestrator
  routes, `mia/athena/app/ai`, `mia/Project insight`, `mia/insight_data`, `mia/trade_tracker`, `mia/signal_engine` and
  `aiad/apps/web` plus `aiad/src`. Search terms: demo, mock, sample, dummy, fixture, placeholder, Math.random,
  hard-coded prices and symbols, test_mode, and replay.
- A read-only live check on 8 Oct at 23:40 IST, in session POST_MARKET.

## Inventory

**Counts.** 21 items: 5 HIGH, 6 MEDIUM, 10 LOW or no action.
- 11 fixed: removed or gated.
- 2 already gated: verified and covered by a test.
- 8 left as they are, with the reason given below.

| # | file:line | screen | what | live risk | fix |
|---|---|---|---|---|---|
| 1 | `mia/orchestrator/dashboard/desk-v2.js:334,339,441` | Desk v2 strip "Live / TEST data" | The TEST switch checked only `testMode.enabled` (true in settings), so it could be switched on during the session and replay rows were mixed into the live desk | HIGH | Shared gate `MIA_FMT.testGate` (desk-format.js). The switch is disabled during the session, with `disabled_reason` as its tooltip, and switches itself off. The TEST DATA banner is unchanged |
| 2 | `mia/orchestrator/dashboard/ideas-view.js:2411,2432` | Classic desk "Test data" | Same check on `enabled` only | HIGH | Same gate: disabled with the reason, and forced back to Live |
| 3 | `mia/orchestrator/dashboard/desk-review.js:582` | Review → TEST runs, "Show TEST data on the desk" | Enabled whenever TEST mode was enabled | MED | Same gate: disabled with the reason |
| 4 | `mia/orchestrator/ideas/router.py:134` (`store_for`) | `/inbox?mode=replay`, `/ideas?mode=replay`, `/ideas/{id}/review\|chart?mode=replay`, the replay decide and approve routes | Served replay rows during the session. Only a new replay *run* was refused | HIGH | Server guard: `replay_store(require_active=True)` returns 403 "Test mode unavailable: MARKET_SESSION_LIVE. …" |
| 5 | `mia/orchestrator/ideas/router.py:789` | `/replay/ideas/report` | Served the last replay report during the session | MED | Same guard |
| 6 | `mia/orchestrator/desk_ai_router.py:121` | Desk AI panel, replay mode | Replay store opened when TEST mode was merely enabled | MED | Now requires `active` |
| 7 | `aiad/apps/web/components/TradeDesk.tsx:134`, `aiad/src/aiad/api/app.py` (`desk_material`, `market_ask`) | AIAD Trade desk "Replay (test)" | Replay ideas could be selected live, including through a `?mode=replay` deep link | HIGH | New `aiad/api/test_gate.py` asks MIA's `/test-mode` (allow-listed GET) and fails closed. `/v1/market/desk` and `/v1/market/ask` with `mode=replay` return 409 with the reason. New `/v1/market/test-mode`. In the web app the option is disabled with the reason, the screen falls back to Live, and a TEST DATA banner shows while replay is on |
| 8 | `mia/athena/app/ai/src/controllers/fno_controller.py:120,128` | Athena `/fno/analytics` and `/fno/risk-gate` (no UI caller) | Fixed example chain (`mock-provider`, default expiry 2026-09-26) served at any hour. Live check: 200 `mock-provider` | MED | During the session or an unverified session it returns 503 "No live data … use :8004". Outside the session it stays labelled DEMO/UNAVAILABLE (`market_state_service.demo_data_allowed`) |
| 9 | `mia/athena/app/client/components/market-insight/v2/MarketInsightV2.jsx:134,152` | Market insight v2 | A DEMO/SIMULATED/REPLAY source rendered its values with only a "DEMO DATA" pill | MED | `lib/test-mode.js demoPolicy` and `hooks/useTestMode.js`. During the session (or with no status) a "NO LIVE DATA" banner replaces the panels. Outside the session the values show with the DEMO DATA label |
| 10 | `mia/athena/app/client/components/personal-v2/PersonalTradesV2.jsx:207-239` | Personal trades v2 | A DEMO-flagged positions body was rendered and labelled | MED | Withheld during the session. The positions error text says "No live data yet: …" |
| 11 | `mia/orchestrator/test_mode.py` | every TEST switch | `/test-mode` returned only `enabled` and `active` | MED | Adds `available`, `market_live` and `disabled_reason`, the one flag that every UI and route checks |
| 12 | `mia/orchestrator/api.py:611,1273` and `option_charts.py:86` | `/api/orchestrator/demo` (SIMULATED NIFTY 24,513.50 …) and `/demo/option-chart`, behind the "Load sample CE + PE charts" button (`index.html:255`) | Simulated snapshot and charts | already gated | `sample_availability` allows them only in CLOSED, HOLIDAY or POST_MARKET. Otherwise 403, the button is disabled with a reason, and panels are removed (`release-ui.js`). Labelled SIMULATED. Test added |
| 13 | `mia/athena/app/client/components/SignalHeatmapDashboard.jsx:109` | Dashboard "Test mode" pill | Follows `active`, so it is already off during the session | none | — |
| 14 | `mia/orchestrator/dashboard/dashboard.js:393-456` | classic header badge | `isDemo` is always false (dead branch), so the demo banner is never shown | LOW | left. Dead code; a candidate for clean-up |
| 15 | `mia/orchestrator/dashboard/desk-v2.js:518` | desk banner | Mirrors the demo banner above (never visible) | LOW | left |
| 16 | `mia/athena/app/client/components/ResearchWorkspace.jsx:31` | Backtesting | Symbol input prefilled with `RELIANCE` | LOW | left: a form default. Results come only from a run the user starts on real history |
| 17 | `mia/athena/app/client/app/settings/page.jsx:2959-3084` | Settings → holdings import | JSON *format* example (INFY/TCS) in the help text and placeholder | LOW | left: a format hint, not data |
| 18 | `mia/athena/app/client/app/api/zerodha/candles/integrity/route.js:15,22` | none (API only) | When offline it falls back to `0` counts with `offline: true` | LOW | left: no screen reads it. Follow-up: return UNAVAILABLE, not 0 |
| 19 | `aiad/apps/web/components/Chat.tsx:17` | AIAD Chat | Example *prompts* (coding questions) | LOW | left: suggestions, not data |
| 20 | `mia/orchestrator/api.py:660` `/replay/kite` | Review → Day replay | Real Kite candles of a chosen past session, loaded on click and labelled | LOW | left: real historical data, not on the Desk |
| 21 | `mia/Project insight/source/**`, `mia/insight_data`, `mia/trade_tracker`, `mia/signal_engine` | Insight and the services | Nothing found. The random-number generators there are seeded bootstrap statistics | none | — |

`mia/replay_lab/settings.yaml` keeps `test_mode.enabled: true`. This is now safe because every reader checks
`available`, not `enabled`.

## Live check (read-only GETs, 8 Oct 23:40 IST, POST_MARKET; the fixes are not deployed yet)

- `/test-mode` answered `enabled: true, active: true, reason: ENABLED`. That is correct outside hours.
- `inbox?mode=replay`, `ideas?mode=replay` and `/replay/ideas/report` answered 200 with `test: true` and the label. That
  is expected outside hours. Before this change they would also have answered 200 during the session.
- `/demo` and `/demo/option-chart` answered 200 SIMULATED (allowed in POST_MARKET). `/release` reported
  `OFF_MARKET_UI_TEST_ONLY`.
- Live data had no test flags: `inbox?mode=live` returned `test: false`, `market/nifty` returned LIVE ZERODHA, and `:8004`
  returned KITE / KITE_CLOSED.
- Athena `/fno/analytics` answered 200 `mock-provider`. This is item 8.
- Still to do after deploy: repeat during the session (09:15–15:30). The replay routes should return 403, `/demo` should
  return 403, `/fno/analytics` should return 503, and the TEST switches should be disabled.

## Tests

- Orchestrator: `orchestrator/tests/test_dummy_data_gate.py`.
- Desk JS: `mia/tests/test_dummy_data_gate.js`.
- Athena: `tests/test_dummy_data_gate.py`.
- Client: `tests/dummy-data-gate.test.js`, plus the updated `market-insight-v2.test.jsx` demo case.
- AIAD: `tests/test_dummy_data_gate.py`.
