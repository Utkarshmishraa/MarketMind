# Dead-code and duplicate-page audit — 12 Oct 2026

## Scope and method

This is a continuation of T-370, with the user's 12 Oct request expanding the review to repeated page and component implementations. The checkout contains 3,040 tracked files. The client has 21 App Router page files; the AIAD web app has one Next page whose tabs are selected inside the page. I reviewed tracked route files, navigation declarations, component imports, repository-wide references, the existing T-370 candidate inventory, and exact duplicated function bodies found by parsing tracked Python and client JS/JSX/TS/TSX source. Exact-match results are leads for review, not automatic deletion instructions: dynamic routes, tests, tools, user config, stored data and old bookmarks can all be intentional callers.

## Safe duplicate-route consolidation in this batch

| Finding | Evidence | Change |
|---|---|---|
| `/` and `/dashboard` both presented a Dashboard, but `/` directly rendered the legacy heatmap while `/dashboard` owns the configured Dashboard switch. | Root page imported `SignalHeatmapDashboard`; `/dashboard` imports `DashSwitch` and its server configuration. The shell's home link already targets `/dashboard`. | `/` redirects to `/dashboard` and preserves query parameters. |
| `/insight` presented a second Market Insight screen through an iframe to the standalone `:4173` UI; `/market-insight` is the native same-origin page and already links from the Orchestrator. | The shell listed both routes as separate “Market insights” and “Market insight” items. `InsightEmbed` had no caller outside `/insight`. T-387 was superseded by T-392 in the board archive. | `/insight` now redirects to `/market-insight` with its query parameters preserved. Removed the duplicate navigation entry, iframe component, and the now-unused `insightUrl`/`:4173` browser-link helpers. Existing URLs remain valid. |

The route regression covers both browser redirects and preservation of the Market Insight deep link. The V1 selector and 112-line V1 screen are now removed; old `?mi=v1` links mount only V2, and source-panel provenance labels remain available to the shared question components. Validation on candidate `26255bdb`: client Vitest 112 files / 1,418 tests passed; optimized Next build passed; mocked canonical-route check 1/1 passed; clean-copy client precheck passed with 250 E2E and 18 visual checks. T-608 mocked layout checks passed at four desktop sizes. Four Linux screenshots were refreshed and visually reviewed for the default-open OI table and panel-filling rows, plus the compact Chart overlay toolbar; per-image reasons are recorded in `docs/reviews/2026-10/ui-quality/00-baseline.md`.

### Follow-up: legacy-named Insight modules are shared by V2

A second import scan confirmed that the old screen is retired, while much of the folder named `components/market-insight` remains active implementation. `v2/MarketInsightV2.jsx` imports `InsightHeader`, `AtmSignalsTable`, the option-analysis tabs and `usePoll`; `v2/Questions.jsx` uses `TickerBar` and shared signal views; `chart-v2/IdeaCompareDialog.jsx` uses `CandlesChart`. The V2 page and chart comparison therefore depend on these files directly. Their names reflect the original module layout, not a second mounted page, so deleting them as “V1” dead code would break live V2 features. Further cleanup should move shared modules only with focused import and rendering regressions.

## Other duplicate candidates reviewed

These exact body matches were found by the source scan. They are candidates for shared helpers after behavior-specific tests are inspected:

| Candidate | Locations | Handling |
|---|---|---|
| Learn preference read/write | dashboard-v2, personal-v2, settings-v2, session-v2, shell-v2 `teaching.js` | Consolidated in this batch into `components/ui/learn-preference.js`; each page's storage key remains unchanged. |
| Timed JSON GET and error normalization | `dashboard-v2/useDashV2.js`, `session-v2/SessionV2.jsx`, `settings-v2/SettingsV2.jsx` | Consolidated into `lib/get-json.js`; retained the existing timeout and error-message behavior. |
| Accessible warning tooltip | `ManualTradeJournal.jsx`, `SessionControl.jsx` | Consolidated into `components/ui/WarningTooltip.jsx`; both pages retain their accessible description link and CSS hooks. |
| Nested YAML lookup | `personal-v2/server-config.js`, `session-v2/server-config.js` | Consolidated into `lib/nested-yaml-value.js`; exported aliases and missing-value behavior are covered by tests. |
| Chart option-line and preference helpers | `chart/LiveChartV1.jsx`, `chart-v2/ChartV2.jsx` | Series selection and merged preference loading are shared via `lib/chart-line-series.js` and `lib/load-merged-preference.js`; Chart and Insight focused suites pass. |
| Finite-number normalization | seven Orchestrator risk/idea modules | Keep separate until their accepted sentinel and failure semantics are compared. These feed risk and alert decisions. |
| Loopback URL parsing | `personal_closed_router.py`, `personal_prices_router.py`, `risk_budget_router.py` | T-725.7: removed three identical type-check wrappers; each retains its `_loopback` test seam as an alias to `is_internal_service_url`. The canonical guard now rejects non-string inputs before parsing. Regression asserts the three aliases share that exact guard and the existing hostile-host, loopback, and Compose-origin cases remain covered; affected suites: 73 passed. |
| SHA-256 file hashing | `market_observability.archive`, `insight_data.archive`, `scripts/runtime_state.py`, and `scripts/session_bundle.py` | T-725.8: the two identical archive implementations now import the shared streaming helper from `mia/file_integrity.py`; both still export `sha256_file` with the same call signature and error behavior. `session_bundle.py` already imports the Operations helper, so it had no duplicate implementation. `runtime_state.py` stays standard-library-only and standalone rather than depending on the MIA package tree. A large-file digest regression checks the shared alias and expected SHA-256. |

`docs/reviews/2026-10/T-370-dead-code-candidates.md` remains the authoritative detailed dead-code list. Its remaining findings include trading-config keys, the dormant-but-historic ALERT consumer chain, public/operator routes without repository callers, test seams, and APIs referenced by archived audit tools. Those are not safe to delete based on a local reference count. No settings, trading rules, public endpoint, stored-data reader, or security guard is removed in this batch.

## Naming note

“Athena” remains in the filesystem/package namespace because the current MIA UI and API grew from the earlier Athena app. Renaming those internal paths would touch imports, Docker builds, tests and operational references. The only user-facing Athena labels found in the active shell are in its legacy shell fallback and root document metadata; they are separate branding cleanup items, not dead-code findings.
