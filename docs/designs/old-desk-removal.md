# Removing the old framed Desk (T-1645)

Owner, 24 Oct 2026: "everything old should be removed", then "dont wait for monday retire and delete old screen now
after chrome testing". The React Desk is the Desk at `/orchestrator`; the old framed Desk (the Orchestrator's own page
in an iframe at `/orchestrator-ui`) is deleted. This is the record of what went, what replaced each test, and what was
kept on purpose. The lead runs the React Desk in Chrome on the local copy before it goes live.

## Kept on purpose: the shared Desk logic

`core/orchestrator/dashboard/` keeps the 12 pure modules the web app imports (the web image copies the folder for them;
`tests/ops/test_client_image_copies_desk_modules.py`): `alerts-fx.js` (the shell's alert rules and sound),
`desk-model.js`, `desk-view.js`, `desk-format.js`, `desk-quick-view.js`, `desk-ai.js`, `desk-review.js`, `desk-watch.js`,
`context-panel.js`, `desk-tour.js` (the React Desk, through `components/desk/desk-core.js`), `desk-rows.js` (the Charts
list) and `desk-poll.js` (the app's one data layer). `core/orchestrator/desk_day.py` reads two of them.
`core/orchestrator/tests/test_t229_dashboard.py` pins that only these 12 files are left in the folder.

Done (T-1745, 24 Oct): the 12 modules are in `core/web/lib/desk-logic/`; the browser halves only the old page used
(`window.MIA_*` registration, `desk-review.js` BUILDERS, the DOM paint of `desk-watch.js` / `context-panel.js` /
`desk-tour.js`, `desk-ai.js` boot, the `alerts-fx.js` browser layer, the `desk-poll.js` / `data-hub.js` frame bridge) are
deleted; the folder, its compose COPY lines, the `services.json` `also_copies` concept and the `dev-gate.sh` /
`hotfix_plan.py` mappings are gone. `tests/ops/test_t1745_web_imports_stay_in_image.py` replaces
`test_client_image_copies_desk_modules.py`: every web import resolves inside `core/web` or `core/config`.

## Deleted

| What | Where |
|---|---|
| The old Desk page and its own files (21) + the vendored chart library | `core/orchestrator/dashboard/`: `index.html`, `desk-v2.js`, `desk-v2.css`, `dashboard.js`, `dashboard.css`, `desk-watch.css`, `desk-live-prices.js`, `alert-acks.js`, `alerts-fx.css`, `coach.js`, `coach.css`, `coach-content.json`, `option-alerts.js`, `related-charts.js`, `replay-view.js`, `trade-alarm.js`, `ui-drawer.js`, `ui-grid.js`, `ui-kpi.js`, `ui-tokens.css`, `workspace.js`, `vendor/` |
| Its 15 static routes | `core/orchestrator/api.py` (`/chart-library.js`, the panel scripts, the CSS, `/coach-content.json`, `/ui-tokens.css`, `/ui-layout.js`, `/ui-core/{name}`, the `/{name}.js` allow-list, the no-cache middleware); `/` and `/dashboard` now always redirect to the web Desk |
| The frame and the trial switch | `core/web/components/desk/FramedDesk.jsx`, `desk-switch.js`, `lib/orchestrator-frame.js`, `backend-transport.js` `orchestratorDashboardUrl` |
| The frame's routes | `lib/front-door-routes.json` `desk_frame` (the page, its 35 root files, `/ui-core`), `front-door.cjs` page/root-file matchers, `orchestrator-routes.cjs` page/file rewrites, `service-write-routes.js` frame branch; recorded under `removed` |
| The frame's sound protocol | `components/alerts-global/coordinator.js` (desk hello, verdict posts, frame wait), `useGlobalAlerts.js` (frame audio requests, gesture relay, `tellFrames`), `early-messages.js`, `desk-audio.js`, the early-message wiring in `GlobalAlerts.jsx` / `LiveAlerts.jsx` |
| The Desk's copy of the token CSS | `scripts/ui_tokens.py` / `scripts/regen.py` output `core/orchestrator/dashboard/ui-tokens.css` |
| The old Desk's gate jobs | `scripts/release-gate.sh`: the O-08 "browser panels (e2e)" block (`ui_one`, `ui_aggregate`, the `*-ui.cjs` loop, the `uiagg` job), the "browser smoke (Orchestrator dashboard)" job, their `area_of` / `FAIL_ORDER` / `FIRST` / slot-weight entries; the `nodetest` guard now checks `core/tests/*.js` instead of a deleted file |

Kept for now: the same-origin API prefixes (`/api/orchestrator|operations|market|providers`, route table
`same_origin_api`) are still proxied to decisions. The React Desk never uses them (`t1645-react-desk-proxy.test.js`);
whether any other page still names them without `/mia-backend/orchestrator` needs its own check before they go.
T-1745 check (24 Oct): one caller is left, so the prefixes stay: the Paper ledger page's session read
(`components/paper-ledger/PaperLedger.jsx` `fetchLedgerSession(fetch, ...)` -> `/api/orchestrator/paper-ledger/sessions/...`
on the page's own origin). Once it reads through the proxy (`backendFetch` / the orchestrator base), `same_origin_api` and
its middleware branch can be deleted.
T-1757 (24 Oct): done. The Paper ledger's reads (`components/paper-ledger/model.js`, both the scores and the session read)
use the orchestrator base `/mia-backend/orchestrator`; `same_origin_api`, `orchestrator-routes.cjs`, its next.config.js
rewrites and the middleware / write-route / backend-unavailable branches are deleted (route table `removed`).

## Tests: deleted, and what replaces each

Every old Desk behaviour has a React Desk behaviour test (Playwright on mocks, fixed clock, run by the gate's client e2e).
The old Desk's own words for the shared fixture were captured from the old page before it was deleted and are pinned:
`core/web/tests/fixtures/t1645-old-desk-facts.json` (KPI strip, list, every card of 5 rows; `t1574-react-desk-parity`)
and `t1645-old-desk-context-review.json` (context card, NIFTY bias, 12 Review sections; `t1601-react-desk-context-review`).

| Deleted | Replaced by |
|---|---|
| `tests/e2e/desk-v2-a/b/c-ui.cjs`, `desk-v2-cases.cjs` | `t1574-react-desk-parity`, `t1607-react-desk-suites` (T-652, T-856, T-863, T-590, T-1061), `t1601-react-desk-part-b` (chart, TEST, cap, flood, phone, sound) |
| `desk-act-now-ui.cjs` | `t1574-react-desk-parity` (act-now facts in the case header) |
| `desk-alert-focus-ui.cjs` | `t1574-react-desk-suites` desk-alert-focus |
| `desk-alert-review-ui.cjs` | `t1601-react-desk-context-review` (Review sections), `t1607-react-desk-review` |
| `desk-card-format-ui.cjs`, `desk-case-cards-ui.cjs`, `desk-case-order-ui.cjs` | `t1607-react-desk-suites` desk-card-format, `t1574-react-desk-suites` case-cards / case-order |
| `desk-chase-warning-ui.cjs`, `desk-sizing-facts-ui.cjs`, `desk-reramp-ui.cjs`, `desk-left-column-ui.cjs`, `desk-list-below-ui.cjs`, `desk-lanehead-contrast-ui.cjs`, `desk-ctx-close-ui.cjs` | the same-named cases in `t1607-react-desk-suites` |
| `desk-context-unavailable-ui.cjs`, `desk-nifty-plan-ui.cjs` | `t1601-react-desk-context-review` |
| `desk-held-families-ui.cjs`, `desk-loss-warnings-ui.cjs`, `desk-no-timers-ui.cjs`, `desk-plain-words-ui.cjs` | `t1574-react-desk-suites`; `t1473-plain-words-sweep` (its Desk entry is the React Desk) |
| `desk-service-alert-kinds-ui.cjs` | `t1607-react-desk-alert-kinds` |
| `t978-backtest-freshness-ui.cjs` | `t1607-react-desk-reads` (backtest results STALE / UNAVAILABLE / current) |
| `tests/e2e/smoke.cjs`, `run-smoke.sh`, `smoke-policy.cjs` (+ its test, `tests/ops/test_smoke_policy.py`) | `t1645-react-desk-ports` "the browser smoke, ported" (newest first, stable across a re-read, rows kept, no approve control in a row); the chart-wheel check has no counterpart: the React Desk draws no chart in the page (the quick view drawer) |
| web specs `t650-orchestrator-frame`, `t864-desk-frame`, `t1324-standalone-link`, `t726-desk-css-readiness`, `t1394-ui-parity` | `t1574-react-desk-parity` (no frame), `t1394-feature-inventory` (DESKW-03 / 03b) |
| `global-alert-sound.spec.ts`; the frame cases of `t803-shell-sound`, `t909-sound-button`, `t586-one-poller`, `t1475-contract-quick-view` | `t1645-react-desk-default` (two tabs one sound in the Desk tab, the Alert box mute, the ideas delta re-read), `t803-shell-sound` (rewritten: gesture, before hydration, saved mute, from another page), `t1601-react-desk-part-b` (sound, chart) |
| `t1048-adopt-personal-trade`, `t1119-desk-family-backtest`, `t1120-desk-risk-facts`, `t758-desk-data` | `t1645-react-desk-ports` (the same SIMULATED answers on the React Desk) |
| vitest `orchestrator-frame-fallback`, `t1398-desk-ui-routes`; frame cases of `global-alerts`, `t1655-alerts-after-paint`, `t1601-desk-part-b`, `t1575-front-door`, `t1190-service-token`, `backend-transport`, `ist-format-guard`, `t1473-plain-words`, `ui-core`, `t1637-page-tokens` | the React halves stay; `t1637` checks the React Desk's CSS modules; `global-alerts` pins that no frame protocol is left |
| node `core/tests`: `test_coach.js`, `test_orchestrator_chart_ui.js`, `test_t954_supertrend_parity.js`, `test_desk_live_prices.js`, `test_t938_ist_timestamps.js`, and the cases of 23 files that read the deleted page files | the shared-module cases stay in those files; the page-wiring cases went with the page |
| Python: `test_desk_one_layout.py`, `test_t1398_ui_static.py`, `test_t340_coach.py`, `test_orch_polish_ui.py`, `test_t886_desk_view_script.py`, `tests/ops/test_t883_desk_v2_split_guard.py`; the old-page cases of `test_r101_alert_history`, `test_release`, `test_t254_desk`, `test_t283_alert_acks`, `test_t586_change_events`, `test_t978_night_schedule`, `test_ws_a_http`, `test_t1050_one_palette`, `test_t1561_gate_fail_closed` | `test_t1401_desk_framed_only` (every visit redirects, the old files 404), `test_runtime`; guards now over the shared modules and the React Desk: `test_t229_dashboard`, `test_t386_copy_fallback`, `test_t566_monitor_desk_diet`, `test_t887_served_labels`; gate guards pin the old jobs gone (`test_t929_gate_selection_guard`, `test_t1531_precheck_is_the_gate`) |

The T-1394 no-loss inventory (`t1394-feature-inventory.json`) runs every DESK item on the React Desk; items drawn only in
their own state name the spec that proves them (`provenBy`); DESK-06 (the Insight pill, never shown since 21 Oct) is
retired with its reason (`docs/designs/T-1394-feature-inventory.md` section 4).
