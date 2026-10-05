# 11a - Test committee 5 Oct 2026: status of areas 6, 7 and 4 (dashboard UI, pages and Orchestrator UI, ideas and approval inbox)

Branch `product-review-2026-10`, working tree on 5 Oct 2026 evening. Source: `evidence/testing/2026-10-05/06-dashboard-ui.md`,
`07-pages-orchestrator-ui.md`, `04-ideas-inbox.md`. Every finding was checked against the CURRENT code, not against the report.
"Committed" means already on the branch; "this change" means edited in the working tree by this task (not committed).

Statuses: FIXED, STILL OPEN, NOT A CODE DEFECT (operational), WON'T FIX (reason).

Tests added in this change:
- `mia/athena/app/client/tests/committee-ui.test.js` (vitest): card tooltips, telemetry sampling, chart window, unambiguous dates.
- `mia/orchestrator/tests/test_committee_status_ui.py` (pytest): one Kite-login wording, personal-event message.
- `mia/orchestrator/tests/test_operations.py` (3 added): batched telemetry, deferred Notifier, Insight probe URL.
- `mia/tests/test_orchestrator_chart_ui.js` (1 added): Replay default session and empty state.

## Area 6 - Dashboard UI

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F6-01 contradictory breadth/VIX (remote feed relabelled NSE_LIVE) | FIXED (committed) | `5142cac` T-213: strip reads the Kite-built Insight via `/api/market/indices` with the Orchestrator verdict; header breadth uses the same figure (T-256 `f6950ee`, `HeaderStats.jsx`, `IndexStrip.jsx stripVerdict`) | `tests/index-strip.test.js` |
| F6-02 TEST MODE pill on a live SHADOW day | FIXED (this change) | The pill now follows `test_mode.active` (replay is inactive while the market session is live), falls back to `enabled` for old payloads; tooltip says live alerts are not affected. `SignalHeatmapDashboard.jsx`. The replay store is a separate database and replay items are never forwarded (04 check 4.12), so it could not taint live. | Playwright fixture `market-desk-readability` still expects the pill with `enabled:true`; no new unit test |
| F6-03 Kite status valid while journal fails; `configured` rendered red | FIXED for /health (committed `5142cac`: states connected/expired/unverified from the real last Kite call). This change: the System dot treats `unverified` as neutral (not red), `expired` stays red (`HeaderStats.jsx`). Athena `/broker/kite/status` keeps its 5-minute live-check cache by design | WON'T FIX the 5-minute cache (lag at most 5 min, Athena auth service is outside this task) | `test_health_kite_indices.py` |
| F6-04 live spec guard misses the proxied telemetry path | FIXED (this change) | `tests/e2e/all-pages-verification.spec.ts` now `path.endsWith('/api/operations/events')` | the spec itself (needs the live stack) |
| F6-05 VIX and Breadth tiles not stale-flagged | FIXED (committed `5142cac`/`f6950ee`): all strip tiles carry `data-stale` from the same verdict | | `index-strip.test.js` |
| F6-06 stale tooltip shows time without date | FIXED (this change): heatmap tile and mover tooltips use `istShort` (date added when not today); the strip tooltip already showed date and time | `Heatmap.jsx`, `Movers.jsx` | none (display) |
| F6-07 heatmap needs inner scrolling at 1366x768 | FIXED, needs a browser check (this change): denser tiles for `max-height: 800px` viewports in `Dashboard.module.css` (tile 34 px instead of 46 px, tighter gaps) | | not verified in a browser (no Playwright run); see open items |
| F6-08 generic tooltips and internal file names | FIXED (this change): card tooltips are metric-specific or absent, never the page sentence or `SignalHeatmapDashboard.jsx`; the page "?" popover says "Where it comes from" in plain language. New `lib/card-guide.js` | `CardGuide.jsx`, `MetricHelp.jsx` | `committee-ui.test.js` |
| F6-09 telemetry chattiness | FIXED (this change): client samples fast successful GETs at 20 percent (errors, network failures, writes and requests of 1 s or more always kept, same rule as the server middleware), sends one JSON array of up to 25 events every 5 s (paused while the tab is hidden, flushed on hide); Orchestrator `POST /api/operations/events` also accepts an array (max 100, 256 KB; a single object still works) | `lib/telemetry.js`, `orchestrator/operations.py` | `committee-ui.test.js`, `test_operations.py::test_browser_telemetry_batch...` |
| F6-10 full Kite apiKey returned to the browser | FIXED (committed `17a90b0` T-147/T-083): only `apiKeyHint` is returned (`kite_auth_service.get_status`) | | `athena tests` |

## Area 7 - Pages and Orchestrator UI

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F7-01 every chart needs today's Kite login | NOT A CODE DEFECT (operational, daily Kite login, area 10 owns login) | | |
| F7-02 different messages for the same expired token | FIXED (this change): one text `KITE_LOGIN_MESSAGE` ("Kite session expired or not logged in today. Log in from MIA Settings -> Connect Zerodha ...") in new `orchestrator/kite_messages.py`, used by chart-data (both 503 paths), the candle fetch (403), provider TOKEN_EXPIRED/UNCONFIGURED, the Zerodha quotes error (replaces "Provider authentication failed") and the provider interpretation. The Orchestrator top-bar Zerodha dot shows "LOGIN NEEDED" with the same text. Insight's own `insight_data/kite.py` message already starts "Kite session expired" and is mapped by the Orchestrator | `candles.py`, `providers.py`, `api.py`, `dashboard.js` | `test_committee_status_ui.py`, `test_health_kite_indices.py` |
| F7-03 failed batch invisible on the Batch page | FIXED (committed `4d3b8c1` T-216, `30b6224`) | | `test_batch_health.py`, `tests/batch-health.test.js` |
| F7-04 /development counts differ from BOARD.md; `board_summary --check` fails | NOT MINE: `docs/BOARD.md` is the scribe's (rule 1); the board parser itself was fixed (FT-11). Regenerate the status block | | |
| F7-05 Insight probe uses the remote URL | FIXED (this change): Operations probes `INSIGHT_OPTION_BASE_URL` or `http://127.0.0.1:8004` `/api/runtime` | `api.py` | `test_operations.py::test_insight_probe...` |
| F7-06 "live" chips in Replay, mode persisted | FIXED (committed `f6950ee` T-254): chips read "N to approve - M paper", `mode` always starts `live` (no persisted Replay) | `ideas-view.js` | |
| F7-07 Replay default session today, empty box | FIXED (this change): default is the last COMPLETED session (today only after 15:30 IST, up to 10 days back); when Kite is unavailable or no candles exist the chart box is replaced by an explanation (log in, press Load, recorded sessions are under Triggered -> Replay) | `replay-view.js` | `test_orchestrator_chart_ui.js` |
| F7-08 holdings and OAuth secrets in localStorage | Kite secret/request token: FIXED (committed `17a90b0`, legacy keys purged in Settings). Manual portfolio holdings in `athena_portfolio_holdings`: WON'T FIX tonight (user-entered rows, needs a server-side store; area 10) | | |
| F7-09 Evidence tab stretched, "STUB" wording | FIXED (this change): evidence cards are content-height (`auto-fit` grid, smaller padding); the breadth card is wired to the stored NIFTY-50 snapshot (A/D, % above VWAP, coverage, "not a live tick") or says plainly that none exists; no "STUB". "Technical shows values while Regime says UNAVAILABLE" is two different stored records, left as is | `dashboard.css`, `index.html`, `dashboard.js` | `node --check` only |
| F7-10 Notifier a red failure | FIXED (this change): Operations reports `NOT_DEPLOYED` and the row reads "not deployed (forwarding deferred)" while `NOTIFICATION_FORWARDING_ENABLED` is off; a required service that is down is still UNAVAILABLE | `operations.py`, `api.py`, `operations.js` | `test_operations.py::test_deferred_service...` |
| F7-11 NO TRADE rows written every few seconds | FIXED (committed `757c173` T-250: the server schedules the pipeline, tabs only read) | | |
| F7-12 /finance route | FIXED (this change), simplest safe option: the page `app/finance/page.jsx` is removed from the build (it was not in the nav, took over 6 s and had write buttons: create account, salary credit). The `/api/finance/*` proxy routes and Athena backend stay untouched. Restore with `git checkout -- mia/athena/app/client/app/finance/page.jsx` | `all-pages-verification.spec.ts` route list updated | spec |
| F7-13 background tab never loads | FIXED: Development board already had `visibilitychange` and `focus` handlers (committed); Batch jobs now has them too (this change) | `BatchWorkspace.jsx` | none (needs a browser) |
| F7-14 small items | FIXED (this change): D/M dates now "5 Oct 2026" on the Live chart (axis crosshair, "as of"), Batch page, batch alert times, Orchestrator chart crosshair and Operations (`lib/ist-format.js`); red volume "0" tag hidden (volume series has no last-value tag); "Live chart" link now says FINNIFTY (Athena `system_controller.py`); duplicate NOT_IMPLEMENTED "External reference comparison" card removed; the chart asks once for the wide window when no candle can exist (weekend, before 09:20 IST), otherwise base then wide, and the wide window is capped at 60 days (the old `day` interval asked for 184 and got HTTP 422) | `chart/page.jsx`, `lib/chart-window.js`, `BatchWorkspace.jsx` | `committee-ui.test.js` |

## Area 4 - Ideas and approval inbox

| Finding | Status | Evidence | Test |
|---|---|---|---|
| F4-1 risk gate BLOCKs every entry idea (R:R) | NOT A CODE DEFECT: user decision on 5 Oct (T-217, board `eb55128`: keep the Liquide-derived levels and the 1.5 minimum; revisit as D-18 after 20 labelled sessions). Not changed (build rule 4) | | |
| F4-2 personal option card "BUY - stock", wrong entry | FIXED (committed `9afbcd4` T-218, then T-253 `e9b775f`, T-254 `f6950ee`): personal events carry the contract and average price; personal trades are alerts and Active-trades rows, never approval cards; the queue shows entry ideas only | | `test_personal_levels.py` |
| F4-3 "MIA rule levels" printed twice, levels null | FIXED for the duplicate (this change): the label is no longer appended a second time to the message. Null levels while Kite is down are shown as "-" and are an operational dependency (Kite login), not a defect | `ideas/router.py accept_personal_event` | `test_committee_status_ui.py` |
| F4-4 tab text "live" in Replay | FIXED (committed `f6950ee`) | `ideas-view.js renderCounts` | |
| F4-5 optimistic exit fills (gap through stop; same-bar stop move) | STILL OPEN, deliberately not changed: it alters recorded replay statistics (trading evidence) and needs the T-187 validation route and the architect's decision; it does not affect forwarding safety | `ideas/lifecycle.py` | |
| F4-6 backtest look-ahead on replay cards | FIXED for the scoreboard holdout (committed `78f1889` T-219: calibration sessions excluded). The per-card `historical_expectancy` for replayed sessions still uses the same window: STILL OPEN, non-blocking, replay cards only | | |
| F4-7 backtest UNAVAILABLE on two update events | WON'T FIX: informational on exit events, which do not use the backtest; harmless | | |
| F4-8 minor API/UX | `/ideas/top` ignoring `mode=replay` and the 100-row default: WON'T FIX (harmless, live daily scan). Watch PASS chip: FIXED (this change, reads "Risk gate PASS - watch only"). Marker price 0: NOT A DEFECT (`MIA_OVERLAYS.markers` uses time, never price). Daily-loss "limit" field carries the remaining amount: STILL OPEN, label only (area 3) | `ideas-view.js gateBlock` | `node --check` |

## Could not fix, and why
- F6-07 and F7-13: no browser run was possible here (no Playwright against the Windows-served stack), so the 1366x768 heatmap fit and background-tab loading need one look in the browser.
- F4-5, F4-6 (per-card part): change the recorded replay statistics; need the architect/validation route, not a tonight patch.
- F7-04: `docs/BOARD.md` belongs to the scribe.
- F7-08 (portfolio holdings in localStorage): needs a server-side store; policy item for area 10.
- F6-03 (Athena 5-minute token-check cache): left; `/health` and the System dot are now correct.

## Notes for the lead
- Shared files touched with minimal edits after re-reading: `orchestrator/api.py` (probe URL, deferred Notifier, Kite message, import), `orchestrator/dashboard/index.html` (breadth card text), `ideas-view.js` (gate chip, chart time format), `dashboard.css` (intel grid), `ideas/router.py` (one line).
- `scanner-panel.js` and `engine-strip.js` were not touched.
- The Orchestrator accepts the new telemetry array only after it is deployed; an older collector answers a batched POST with 422 and the client then resends that batch one event at a time (so the order of deployment does not matter).
