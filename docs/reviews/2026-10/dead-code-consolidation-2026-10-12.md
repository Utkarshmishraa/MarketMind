# Dead-code and duplicate-page audit — 12 Oct 2026

## Scope and method

This is a continuation of T-370, with the user's 12 Oct request expanding the review to repeated page and component implementations. The checkout contains 3,040 tracked files. The client has 21 App Router page files; the AIAD web app has one Next page whose tabs are selected inside the page. I reviewed tracked route files, navigation declarations, component imports, repository-wide references, the existing T-370 candidate inventory, and exact duplicated function bodies found by parsing tracked Python and client JS/JSX/TS/TSX source. Exact-match results are leads for review, not automatic deletion instructions: dynamic routes, tests, tools, user config, stored data and old bookmarks can all be intentional callers.

## Safe duplicate-route consolidation in this batch

| Finding | Evidence | Change |
|---|---|---|
| `/` and `/dashboard` both presented a Dashboard, but `/` directly rendered the legacy heatmap while `/dashboard` owns the configured Dashboard switch. | Root page imported `SignalHeatmapDashboard`; `/dashboard` imports `DashSwitch` and its server configuration. The shell's home link already targets `/dashboard`. | `/` redirects to `/dashboard` and preserves query parameters. |
| `/insight` presented a second Market Insight screen through an iframe to the standalone `:4173` UI; `/market-insight` is the native same-origin page and already links from the Orchestrator. | The shell listed both routes as separate “Market insights” and “Market insight” items. `InsightEmbed` had no caller outside `/insight`. T-387 was superseded by T-392 in the board archive. | `/insight` now redirects to `/market-insight` with its query parameters preserved. Removed the duplicate navigation entry, iframe component, and the now-unused `insightUrl`/`:4173` browser-link helpers. Existing URLs remain valid. |

The regression coverage includes unit assertions for canonical URL construction and a mocked Playwright check for both browser redirects and the Market Insight deep link. Focused client Vitest: 43 passed. The Playwright check is added but could not be run in this environment: WSL returned `Wsl/E_ACCESSDENIED`; a Windows Next dev launch stopped when Next tried to install TypeScript packages. No install was allowed to continue, and no live service was contacted.

## Duplicate implementations to consolidate next

These exact body matches were found by the source scan. They are candidates for shared helpers after behavior-specific tests are inspected:

| Candidate | Locations | Handling |
|---|---|---|
| Learn preference read/write | dashboard-v2, personal-v2, settings-v2, session-v2, shell-v2 `teaching.js` | Extract one helper while keeping each page's existing storage key. |
| Timed JSON GET and error normalization | `dashboard-v2/useDashV2.js`, `session-v2/SessionV2.jsx`, `settings-v2/SettingsV2.jsx` | Share implementation; preserve the 8 s / 10 s timeouts and existing error text. |
| Accessible warning tooltip | `ManualTradeJournal.jsx`, `SessionControl.jsx` | Extract one shared component with per-page CSS class props; preserve the `aria-describedby` relationship. |
| Nested YAML lookup | `personal-v2/server-config.js`, `session-v2/server-config.js` | Extract one parser and preserve exported aliases used by existing tests. |
| Chart option-line and preference helpers | `chart/LiveChartV1.jsx`, `chart-v2/ChartV2.jsx` | Compare caller options before sharing; one exact series call and preference reader repeat. |
| Finite-number normalization | seven Orchestrator risk/idea modules | Keep separate until their accepted sentinel and failure semantics are compared. These feed risk and alert decisions. |
| Loopback URL parsing | three Orchestrator routers | Compare against the shared `loopback_url` guard before deleting wrappers; security-sensitive. |
| SHA-256 file hashing | two archive modules and two operator transfer scripts | Review file streaming and error contracts before extracting. |

`docs/reviews/2026-10/T-370-dead-code-candidates.md` remains the authoritative detailed dead-code list. Its remaining findings include trading-config keys, the dormant-but-historic ALERT consumer chain, public/operator routes without repository callers, test seams, and APIs referenced by archived audit tools. Those are not safe to delete based on a local reference count. No settings, trading rules, public endpoint, stored-data reader, or security guard is removed in this batch.

## Naming note

“Athena” remains in the filesystem/package namespace because the current MIA UI and API grew from the earlier Athena app. Renaming those internal paths would touch imports, Docker builds, tests and operational references. The only user-facing Athena labels found in the active shell are in its legacy shell fallback and root document metadata; they are separate branding cleanup items, not dead-code findings.
