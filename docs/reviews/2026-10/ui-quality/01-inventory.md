# Route and control coverage inventory (T-616 / T-617)

Status: T-617 route sweep, 9 Oct 2026. Each existing test covers only the named behavior, not every control on that route.
The new mocked browser sweep ran all Athena routes and AIAD views at both sizes; Athena home has a recorded 11.25 px font
finding (T-624). Screenshots are fixture-only under the ignored `test-results/t617/` folder.

## Athena client routes

| Route | Primary surface / important checks | Existing automated coverage | T-617 route sweep |
|---|---|---|---|
| `/` | Home shell, clock, health and navigation | `home-hydration.spec.ts`; `app-shell-nav.test.jsx` | 2 sizes tested; two visible `0` labels at 11.25 px (T-624) |
| `/dashboard` | Market state, alerts, current ideas, service health | `t552-dashboard-single-screen.spec.ts`; `dashboard-index-selection.spec.ts`; `dashboard-redesign.spec.ts` | PASS at both sizes |
| `/personal-trades` | Positions, trade list, summary and import | `t607-personal-trades-fit.spec.ts`; `personal-trades-v2-layout.spec.ts`; Personal Trades vitest files | PASS at both sizes |
| `/market-insight` | Insight cards, source and age, chart and selectors | `t595-market-insight-single-screen.spec.ts`; `t608-market-insight-layout.spec.ts`; Market Insight vitest files | PASS at both sizes |
| `/chart` | Live chart, timeframe and instrument controls | `t610-live-chart-layout.spec.ts`; chart interaction/history vitest files | PASS at both sizes |
| `/news` | Feed labels, ordering and pagination | `news-labels.spec.ts`; `new-pages.spec.ts` | PASS at both sizes |
| `/portfolio` | Kite holdings, allocation, imported holdings and summary | `t595-portfolio-single-screen.spec.ts`; `t595-portfolio-layout.test.jsx` | PASS at both sizes |
| `/session` | Session status, freshness and read-only checks | `session-v2.test.jsx` | PASS at both sizes |
| `/settings` | Readable settings, values, sources and validation | `settings-v2.test.jsx` | PASS at both sizes |
| `/system` | Service and data-source states | no route-level Playwright test found | PASS at both sizes |
| `/batches` | Batch list, progress and failure detail | `batch-health.test.js` | PASS at both sizes |
| `/development` | Version, branch/gate details, responsive columns | `t600-development-columns-scroll.test.js` | PASS at both sizes |
| `/ux-designs` | Design index, filters and proposal detail | `ux-designs.test.jsx` | PASS at both sizes |
| `/insight` | Original Insight surface and unavailable states | `module-insights.test.js` | PASS at both sizes |
| `/chat` | AIAD handoff and provider/availability states | `new-pages.spec.ts` checks the legacy link redirect; `ai-chip.test.jsx` | PASS at both sizes; redirected to isolated AIAD build |
| `/audit` | Audit evidence and status | no route-level Playwright test found | PASS at both sizes |
| `/backtesting` | Parameters, run results and provenance | `new-pages.spec.ts`; `t427-backtest-symbol-empty.test.jsx` | PASS at both sizes |
| `/ledger-maintenance` | Reconciliation and ledger maintenance controls | no route-level Playwright test found | PASS at both sizes |
| `/login` | Kite login state and callback link | no route-level Playwright test found | PASS at both sizes |
| `/kite-callback` | Callback success/failure and no credential display | no route-level Playwright test found | PASS at both sizes |
| `/orchestrator` | Embedded Orchestrator surface and unavailable fallback | `orchestrator-page.test.jsx`; `orchestrator-frame-fallback.test.jsx` | PASS at both sizes |

## AIAD web views

AIAD is a single Next route (`/`) with seven navigation tabs. Registry, Storage and Admission are sections inside Overview, not
independent URLs. T-617 must select every tab and verify those three Overview sections separately.

| View | Browser route / interaction | Existing automated coverage | T-617 route sweep |
|---|---|---|---|
| Overview | `/?tab=overview`; status, model, hardware, Registry, Storage, Admission | no browser suite found | PASS at both sizes |
| Chat | `/?tab=chat`; model selection and response states | no browser suite found | PASS at both sizes |
| History | `/?tab=history`; filter and request detail | no browser suite found | PASS at both sizes |
| Knowledge | `/?tab=knowledge`; search and result evidence | no browser suite found | PASS at both sizes |
| Market | `/?tab=market`; market explanation and availability | no browser suite found | PASS at both sizes |
| Registry | `/?tab=overview`; Registry section within Overview | no browser suite found | PASS at both sizes |
| Repository | `/?tab=repo`; indexed sources and local status | no browser suite found | PASS at both sizes |
| Requests | `/?tab=requests`; request status and detail | no browser suite found | PASS at both sizes |
| Storage | `/?tab=overview`; Storage and retention section within Overview | no browser suite found | PASS at both sizes |
| Admission | `/?tab=overview`; model admission section within Overview | no browser suite found | PASS at both sizes |

## Coverage limits

The existing Vitest tests validate components and selected behavior, but do not prove that each route loads in a real browser at
both required sizes. The prior Portfolio baseline also demonstrated that page-level route mocks can be bypassed by an active
service worker; browser coverage must block service workers and use an isolated build URL before asserting fixture-only behavior.

---

# Element-level inventory and coverage matrix (Claude, T-616 phase 2, 9 Oct 2026 ~21:15 IST)

The sections above are Codex's T-617 working inventory and are kept unchanged. This part adds every tab, modal, drawer, table,
chart and form, taken from the code at HEAD `b7d3964` and the rendered live pages (`00-baseline.md`). It also says which test
covers each one.

How the coverage was found:
- **Method.** Each test file was grepped for the component, file, function or endpoint name. Nothing was run for this table.
  "Covered" means a test renders or imports the element. "(src)" means the test only reads the source as text. "none" means
  nothing mentions it.
- **Default views.** Every `*Switch` now renders **v2 by default** (D-30, `components/*/switch.js`), and the inventory below is
  the v2 view. The comments in `*Switch.jsx` still say "the current page stays the default"; they are out of date.
- **Specs that no longer test the default page.** `dashboard-redesign.spec.ts`, `dashboard-index-selection.spec.ts` and
  `market-desk-readability.spec.ts` open `/dashboard` with no `?dash=v1`, so they now get Dashboard v2 while looking for v1 parts.
  They still match `/`, which renders the old dashboard directly. Separate ticket: they test the wrong page.

Abbreviations:
- **Paths.** `C/` = `mia/athena/app/client/`; `D/` = `mia/orchestrator/dashboard/`.
- **Test kinds.** vitest = `C/tests/*.test.*`; spec = `C/tests/e2e/*.spec.ts`; node = `mia/tests/*.js`; e2e = `tests/e2e/*.cjs`;
  py = `mia/orchestrator/tests/*.py`.

## A. Athena client (Next.js, :3000)

### Shared shell (every route; `C/app/layout.jsx` -> QueryProvider -> AppShell -> ShellV2)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Primary nav + More menu | nav / dropdown | `C/components/shell-v2/ShellV2.jsx`, `nav.js` | 1 s clock | vitest shell-v2 |
| Phone "More pages" sheet | modal | ShellV2.jsx | - | vitest shell-v2 |
| Keyboard-shortcuts help | modal | ShellV2.jsx | - | **none** |
| Status strip (why?, Learn, Tour, Refresh, density) | strip + buttons | `shell-v2/Strip.jsx` | shell status 15 s (`lib/use-shell-status.js`) | vitest shell-v2 |
| Global critical-alert banner (Acknowledge = write) | banner + form | `alerts-global/CriticalBanner.jsx`, `GlobalAlerts.jsx`, `useGlobalAlerts.js` | 15 s, paused while the desk frame is connected | vitest global-alerts; spec global-alert-sound |
| CardGuide / MetricHelp popovers | popover | `CardGuide.jsx`, `MetricHelp.jsx` | - | vitest app-shell-nav, global-alerts, shell-v2 |
| Request telemetry (POST `operations/events` from every page) | background write | `C/lib/telemetry.js` | flush 5 s | lib only; no browser test of the read-only refusal |
| v1 shell (AppShell + HeaderStatus) | nav + status bar | `AppShell.jsx`, `HeaderStatus.jsx` | 60 s + 5 s clock | vitest app-shell-nav, layered-header, ui-list-7oct |

### /dashboard -> DashboardV2 (`C/components/dashboard-v2/`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Phone sections Indices / Movers / Desk | tab | DashboardV2.jsx | - | vitest dashboard-v2, t552-dashboard-one-screen |
| TopBar Learn / Glossary / Tour | buttons | parts.jsx `TopBar` | - | vitest dashboard-v2 |
| GlossaryPanel | side panel | parts.jsx | - | vitest dashboard-v2 |
| TourBar | banner | parts.jsx | - | **none** |
| MarketLine index tiles + KPIs | cards | parts.jsx `MarketLine`, `IndexTile` | indices 5 s in session / 60 s | vitest dashboard-v2; spec t552 |
| RangeBar, BreadthBar | chart (CSS) | parts.jsx | - | vitest t533, t552; spec t552 |
| PreOpenCard | card | parts.jsx | premarket plan 300 s (pre-open only) | vitest dashboard-v2 (logic) |
| HeatBand: index select + By sector / By move | form + tab | parts.jsx `HeatBand` | universe 15 s / 60 s | vitest dashboard-v2 |
| SectorsCard | list (bar chart) | parts.jsx | - | vitest dashboard-v2 |
| MoversCard (vs prev close / vs open) | table + tab | parts.jsx | - | vitest dashboard-v2 |
| DeskCard: needs-you table, budget meter | table + meter | parts.jsx | monitor, acks, risk-budget, risk-day 60 s; session-today 300 s | vitest dashboard-v2, t552 |
| ResearchDrawer | drawer (dialog) | ResearchDrawer.jsx | one-shot | vitest dashboard-v2 |

Alternate v1 (`?dash=v1` and `/`): `SignalHeatmapDashboard.jsx` with `MarketResearchPanel` (dialog) and `DataSourceSelector`
(table + selects). Covered by vitest dashboard-layout, index-strip, research-rail-caveat and lan-links, and by spec home-hydration.

### /personal-trades -> PersonalTradesV2 (`C/components/personal-v2/`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Views Trades / Performance / Journal | tab | PersonalTradesV2.jsx | - | vitest personal-trades-v2, personal-day-discipline |
| Filter chips + date Range | form | PersonalTradesV2.jsx | reload on change | vitest personal-trades-v2; spec t607 |
| Summary band (foldable) | strip | PersonalTradesV2.jsx `Strip` | positions 5 s / 15 s; live prices 1 s with an open position; risk-day 60 s; test-mode 60 s | vitest personal-trades-v2, personal-live-prices; spec t607 |
| Trade list lanes + Closed toggle | list | PersonalTradesV2.jsx `Lane` | - | vitest personal-trades-v2; spec personal-trades-v2-layout, t607 |
| Page tour, Glossary popover | overlay / popover | PersonalTradesV2.jsx | - | **none** |
| TradeFile: fills table, rule checks table, price ladder | table + chart | TradeFile.jsx | - | vitest personal-trades-v2; spec personal-trades-v2-layout |
| Set my stop | form (write) | `personal/SetStopForm.jsx` | - | vitest personal-trades-v2 |
| Copy Kite symbol | button | `personal/CopyKiteSymbol.jsx` | - | vitest kite-copy |
| PerformanceV2: period buttons, bucket SVG, equity / bucket / adherence tables, calendar | tab + chart + tables | PerformanceV2.jsx | on demand | vitest personal-trades-v2 |
| Journal: tradebook import | form (file, write) | `personal/TradebookImport.jsx` | - | vitest personal-trades (lib only); component **none** |
| Manual trade journal (record / exit forms, table) | form + table | `ManualTradeJournal.jsx` | 30 s | vitest day-summary, ui-list-7oct, manual-journal |
| Sync now (PC only) | button (write) | PersonalTradesV2.jsx | - | **none** |

Alternate v1: `personal/PersonalTrades.jsx`, covered by vitest personal-blotter, personal-analytics, t535-personal-ui and
ui-list-7oct.

### /market-insight -> MarketInsightV2 (`C/components/market-insight/v2/`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| v1/v2 toggle ("Back to old page") | button | MarketInsightSwitch.jsx | - | vitest market-insight-v2 |
| Question tabs q1-q5 + Reference | tab (tablist) | MarketInsightV2.jsx | - | vitest market-insight-v2, market-insight-fields; spec t595-mi, t608 |
| Index group and symbol switch | tab | ContextBand.jsx | - | vitest market-insight-v2 |
| ContextBand cards + why popovers | cards + popover | ContextBand.jsx | session 15 s, indices 5 s, provider 30 s, config 300 s, test-mode 60 s | vitest market-insight-v2 |
| OI butterfly | chart (CSS) | Questions.jsx `OiButterfly` | OI 5 s | vitest market-insight-v2; spec t608 |
| Q1-Q4 answer tables, strike window, LiquidityVisual | table + tab + meter | Questions.jsx, parts.jsx | ATM / smart-money / chain / decision 5 s | vitest market-insight-fields, market-insight-v2 |
| ChartDrawer x9 (OI timeline, strike lab, smart OI, price vs OI, option chart, index chart, ATM matrix, chain, confluence) | drawer (modal) + svg / lightweight-charts + tables + selects | parts.jsx `ChartDrawer`; OiAnalyticsTab, StrikeLabTab, SmartOiTab, MultiLine, PriceVsOiTab, OptionChartTab, IndexChartTab, CandlesChart, AtmSignalsTable, OptionChainTab, OptionConfluenceTab | 5-60 s each, LIVE only | vitest market-insight-v2, market-insight-fields, market-insight-views; **CandlesChart none** |
| GlossaryCard, TourBanner, DrawerLauncher | popover / banner / button | parts.jsx | - | **none** by name |
| `market-insight/usePoll.js` | polling hook | - | key-based, pauses on a hidden tab | **none** |

### /chart -> ChartV2 (`C/components/chart-v2/`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Symbol rail + stock search ("My trades" list) | form + list | ChartV2View.jsx `Rail` | - | vitest chart-v2 |
| Toolbar Range / Timeframe / Show | tab | ChartV2View.jsx | - | vitest chart-v2 |
| Candle chart with levels and labels | chart (lightweight-charts) | ChartV2.jsx | candles 60 s / 1 h; positions 5 s; ideas 120 s; journal 120 s; 1 s clock (`poller.js`) | vitest chart-v2, chart-v2-display (src), personal-latency; spec t610 |
| Indicators card (chips + why?) | toggle chips | ChartV2View.jsx | - | vitest chart-v2, chart-v2-supertrend |
| Levels card, On-this-symbol card | list / panel | ChartV2View.jsx | - | vitest chart-v2 |
| CandleTable (levels + last 20 candles) | 2 tables | ChartV2View.jsx | - | vitest chart-v2 |
| Empty / frozen / closed banners | status | ChartV2View.jsx | - | vitest chart-v2 |
| `chart-v2/poller.js` | polling hook | - | visibility poller | **none** |

Alternate v1 (`LiveChartV1` in `app/chart/page.jsx`): covered only by spec all-pages-verification (canvas visible).

### /portfolio (`C/components/portfolio/PortfolioPage.jsx`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| HoldingsSummary | cards | PortfolioPage.jsx | live prices 60 s in market hours + on focus | vitest d31-portfolio-lan |
| All / Winners / Losers | tab | PortfolioPage.jsx | - | vitest d31-portfolio-lan |
| HoldingsTable (sortable) | table | PortfolioPage.jsx | - | vitest d31-portfolio-lan |
| KiteHoldingsTable / KiteHoldingsVisual (donut) | table + chart | PortfolioPage.jsx | - | vitest d31, t595-portfolio-layout; spec t595-portfolio (**failing, T-615**) |
| AddRowForm, CSV/XLSX upload, search | form (write) | PortfolioPage.jsx | - | **none** |
| PortfolioDecisionCard, red flags, analyst table | cards + table | PortfolioPage.jsx | - | **none** |
| StockAnalysisModal: 7 section tabs, CandleChart, RSI / MACD / Volume (recharts), StrategyPanel, PeerTable | modal + tabs + charts + tables | StockAnalysisModal.jsx, `holdings/*.jsx`, StockDecisionPanel.jsx | - | **none** (only the libraries: stock-decision, indicator-tally) |

### /session -> SessionV2 (`C/components/session-v2/SessionV2.jsx`)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Learn / Tour / Glossary (glossary table) | buttons + table | SessionV2.jsx | - | vitest session-v2 |
| Before-you-trade checks ("I read the checks"); ban-list paste + Retry NSE fetch | list + form (write) | SessionV2.jsx `Check` | 9 sources at 60 s, 6 at 300 s (`useDashV2.usePoll`) | vitest session-v2 |
| Risk settings today | read-only card | SessionV2.jsx | - | vitest session-v2 |
| Controls table + alert-cap select | table + form (write) | SessionV2.jsx | - | vitest session-v2 |
| Notes form (category, symbol, text) | form (write) | SessionV2.jsx `Notes` | - | vitest session-v2 |
| Screenshot upload (details) | drawer + file form | SessionV2.jsx | - | vitest session-v2 |

Alternate v1: `SessionControl.jsx` (vitest ui-list-7oct).

### /settings -> SettingsV2 (`/audit` and `/ledger-maintenance` redirect here)
| Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|
| Section nav Kite / Rules / Data / System | tab | `settings-v2/SettingsV2.jsx` | none (manual refresh) | vitest settings-v2 |
| Learn / Tour | buttons | SettingsV2.jsx | - | Tour: **none** |
| Kite: redirect URL copy, API key/secret form, Diagnostics table, Disconnect | form (write) + table | KiteSection.jsx | - | vitest settings-v2; **DiagnosticsTable none** |
| RiskChangePanel (input, quick picks, effect table) | form + table | RulesSection.jsx | - | vitest settings-v2 |
| RulesRegistry (group chips + tables) | tab + tables | RulesSection.jsx | - | vitest settings-v2 |
| DataSection (sources health) | table | OtherSections.jsx | - | **none** |
| SystemSection (broker accounts) | table | OtherSections.jsx | - | **none** |

Alternate v1: `app/settings/page.jsx` (3,309 lines), covered by vitest kite-credentials-guard (src), rules-and-limits and
ui-list-7oct.

### Smaller routes
| Route | Element | Kind | File | Polling | Covered by |
|---|---|---|---|---|---|
| /news | window select, search, region select | form | `C/app/news/page.jsx` | 90 s (15 s while ingesting) | spec news-labels, new-pages, market-desk-readability, global-alert-sound; vitest t402 (lib) |
| /news | feed list + Load more + refresh | list | page.jsx | - | same specs |
| /batches | job list | list / tab | `BatchWorkspace.jsx` | 30 s | spec all-pages-verification |
| /batches | job detail, runs (details) | panel | BatchWorkspace.jsx | - | spec all-pages-verification |
| /batches | ban-list paste | form (write) | `BanListPanel.jsx` | - | vitest ban-list |
| /development | owner / show selects, search, stage buttons | form + tab | `DevelopmentBoard.jsx` | 30 s | vitest t403-handoff; spec all-pages-verification |
| /development | kanban columns | board | DevelopmentBoard.jsx | - | vitest t600 (CSS), t593 |
| /development | task detail | modal | DevelopmentBoard.jsx | - | spec all-pages-verification |
| /backtesting | pane switcher | tab | `ResearchWorkspace.jsx` | - | spec all-pages-verification |
| /backtesting | run-a-backtest form | form (write) | ResearchWorkspace.jsx | - | vitest t427 (src), t399; spec new-pages |
| /backtesting | saved runs + Open run; Publish to AIAD | list + form (write) | ResearchWorkspace.jsx | 2 s publish re-check | **none** |
| /backtesting | error / loading boundary | state | `app/backtesting/{error,loading}.jsx`, RouteBoundaryState.tsx | - | **none** |
| /system | service link cards + refresh | list | `SystemLinks.jsx` | 30 s | spec all-pages-verification (heading only) |
| /ux-designs | design cards, review form, spec / history toggles, markdown tables | form (write) + tables | `ux/UxDesignReview.jsx`, SafeMarkdown.jsx | - | vitest ux-designs |
| /insight | Insight iframe (:4173) | embed | `InsightEmbed.jsx` | - | vitest lan-links; spec all-pages-verification |
| /orchestrator | desk iframe + down notice | embed | `app/orchestrator/page.jsx` | probe 30 s, swap after 2 failures | vitest orchestrator-page, orchestrator-frame-fallback; spec all-pages-verification; the desk itself is in section B |
| /chat | redirect to AIAD / LAN notice | redirect | `app/chat/page.jsx` | - | vitest t404-aiad-lan |
| /login | passcode form | form (write) | `app/login/page.jsx` | - | vitest web-access, lan-gateway, phone-readonly (gateway only); **no render test** |
| /kite-callback | status view + 3 s redirect | view | `app/kite-callback/*` | 1 s countdown | vitest settings-v2, kite-credentials-guard (src); spec all-pages-verification |

### Shared pieces (for the root-cause work)
- **Tables.** There is no shared table component. Every page has its own CSS-module `.table`/`.tbl`; `globals.css` `.data-table`
  is used only by `holdings/PeerTable.jsx`.
- **Tokens.** `C/app/globals.css` (2,837 lines, `:root`, `[data-theme='light']`, `[data-density]`). Module tokens are checked by
  vitest t416-tokens-v11 and t393-tokens-v11-rest.
- **Polling hooks:**
  - `dashboard-v2/useDashV2.js` `usePoll` (dashboard, personal trades, session): tested.
  - `dashboard/useDashboardData.js` (dashboard, ManualTradeJournal): tested.
  - `lib/use-shell-status.js`: tested.
  - `hooks/useTestMode.js`: gate logic tested.
  - `market-insight/usePoll.js` and `chart-v2/poller.js`: **untested**.
  - `hooks/useTickerUniverse.js` is imported by no route (dead).
- **Page header.** `ui/PageHeader.jsx` is used by batches, development, insight, orchestrator, news, backtesting, MI and
  PageFrame (vitest layered-header). `ui/IconButton.jsx` and `ui/Icon.jsx` have no test.

## B. Desk v2 (plain JS, :8001, also inside /orchestrator)

| Element | Kind | File | Polling / endpoint | Covered by |
|---|---|---|---|---|
| v1/v2 switch (`?desk=v1`, "Old layout") | switch | `D/index.html`, desk-v2.js | - | e2e desk-v2-ui; node test_t389_desk_model |
| `#desk-v2-failed` "could not start" alert | banner | index.html | - | **none** |
| Status strip `.dv-strip` | strip | desk-v2.js, desk-model.js | redraw 1 s; `/risk-day` 30 s, `/risk-budget` 60 s, `/session/mode` 30 s | e2e desk-v2-ui; node test_day_strip_discipline, test_t389_desk_model |
| Desk / Review switch; Live / TEST data | tab | desk-v2.js | - | e2e desk-v2-ui |
| Desk tabs Option buying / selling / Equity / Other / All (badges) | tab | desk-v2.js, desk-model.js `DESK_TABS` | - | node test_t603_desk_tabs; e2e desk-v2-ui |
| Filter chips (All / Critical / Action / Decide / Info, F&O / Stocks) | filter | desk-v2.js | - | node test_hidden_counts; e2e desk-v2-ui |
| Phone tabs My trades / Ideas / Watch | tab | desk-v2.js | - | e2e desk-v2-ui (phone) |
| Lanes mine / waiting / approve / watching / done (virtualised list) | list | desk-v2.js, desk-model.js | `/monitor` 15 s, `/picks` 10 s, `/observed-signals` 10 s, `/premarket-plan` 60 s, `/ideas` 60 s, `/inbox` 60 s, `/session-outcomes` 60 s, `/ideas/config` 300 s | node test_t389_desk_model, test_t606_desk_columns, test_hidden_counts; e2e desk-v2-ui |
| Lane fold toggles | toggle | desk-v2.js | - | node test_t606 only; **e2e none** |
| Case file `.dv-case` (7 steps, pinned decision bar) | side panel | desk-v2.js, desk-model.js `caseSteps` | - | node test_t389_desk_model, test_t389_review, test_desk_pick_plain; e2e desk-v2-ui (**T-527 block failing, D-01**) |
| Approve / Reject + override reason + "Confirm (recorded only)" | form (write) | desk-v2.js `decide()` | POST `/inbox/{id}/approve` or `/reject` | e2e desk-v2-ui (stubbed); node test_demo_already_approved; py test_demo_approve_track_e2e, test_ws_a_http |
| Acknowledge / Snooze alert | form (write) | desk-v2.js -> alert-acks.js | POST `/alerts/ack`, `/alerts/snooze` | e2e desk-v2-ui, alert-acks-ui (v1); py test_t283_alert_acks |
| Skip waiting idea (confirm dialog) / Link position | form (write) | desk-v2.js `postLink` | POST `/links/{id}/skip` or `/enter` | node test_demo_already_approved; py test_monitor_links (server); **e2e none** |
| Market-context card in the case file | card | desk-v2.js + context-panel.js | `/market-context` 30 s while shown | e2e desk-v2-ui |
| Chart overlay `.dv-overlay` (F key) | modal + chart | desk-v2.js | chart every 30 s while open | e2e desk-v2-ui; node test_t389_review |
| Watchlist card modal `.dw-modal` (2 charts + decision bar) | modal + charts | desk-v2.js `openCardModal` | 30 s while open | e2e desk-v2-ui; node test_desk_watch |
| Help / settings popover `.dv-pop` | popover | desk-v2.js | - | e2e desk-v2-ui |
| NIFTY context line + panel `#dv-ctxpanel` | drawer | desk-v2.js | `/nifty-context` 30 s | node test_t409; py test_t409_nifty_context; e2e desk-v2-ui |
| Sound controls `#dv-fxslot` + banners (adopted from alerts-fx) | controls / banner | desk-v2.js `adoptFx`, alerts-fx.js | `/monitor` 15 s (also when hidden) | e2e desk-v2-ui, alerts-fx-ui (v1); node test_t341_alerts_fx, test_t394_sound_owner (**overflow D-07 untested**) |
| NIFTY bias chip `#dv-watchslot` + why? popover | chip / popover | desk-watch.js | `/desk/watch` 15 s | node test_desk_watch; py test_desk_watch; e2e desk-v2-ui |
| Watchlist panel (cards, Track, Charts) | list | desk-watch.js | `/desk/watch` 15 s | same |
| AI assistant `#desk-ai` (explain / ask / debrief) | panel + form | desk-ai.js | GET explain / debrief, POST `/desk/ai/ask`; 2 s tick | node test_desk_ai, test_ai_chip; py test_desk_ai_router; e2e desk-v2-ui |
| Tour card `.dv-tour` | overlay | desk-tour.js | - | e2e desk-v2-ui; node test_t389_review |
| Review nav (12 sections) | tab | desk-review.js | - | e2e desk-v2-ui |
| Review > Today's summary | panel | desk-review.js | 60 s / 30 s / 300 s; redraw 15 s | node test_t389_review; e2e desk-v2-ui |
| Review > Session outcomes (date, CSV) | table + form | desk-review.js | 30 s | node test_t558; e2e desk-v2-ui |
| Review > Your closed trades (+1-min chart) | table + chart | desk-review.js | 30 s; redraw 5 s | node test_desk_review_closed_tracker, test_t553 |
| Review > Alert history (CSV) | table | desk-review.js | 60 s | e2e desk-v2-ui |
| Review > Day replay (moves the v1 replay panel in) | form + chart | desk-review.js + replay-view.js | POST `/replay/kite` | node test_orchestrator_chart_ui; py test_t254_desk, test_day_replay; **e2e none** |
| Review > TEST runs | form (write) | desk-review.js | POST `/replay/ideas`; 5 s | e2e desk-v2-ui; py test_dummy_data_gate |
| Review > Paper ideas | list | desk-review.js | 60 s | node test_t389_review |
| Review > Scanner | table | desk-review.js | 15 s | e2e desk-v2-ui |
| Review > Markets (moves the v1 markets panel in) | form + chart | desk-review.js, workspace.js, option-alerts.js, related-charts.js | on demand | e2e desk-v2-ui (no chart request before asked) |
| Review > Diagnostics (copies of v1 cards) | panel | desk-review.js | re-copy 10 s | node test_t560 |
| Review > Operations (copies; the button clicks the original) | panel + form (write) | desk-review.js -> operations.js | re-copy 5 s; POST `/api/operations/batch` | node test_v12_poll_visibility; **POST none** |
| Review > Where things moved | table | desk-review.js | - | e2e desk-v2-ui |

**Hidden v1 tree under v2.** It is `#app` with `display:none`, about 11,000 of 12,139 nodes (T-585). It still runs:
- `dashboard.js` `fetchAll` 30 s (6 GETs) + 1 s clock + 400 ms tour placer;
- trade-alarm.js EventSource + `/history/latest` 30 s (its `role=alert` panel is invisible but can sound);
- engine-strip.js 30 s;
- release-ui.js 60 s;
- context-panel.js `/market-context` x2 every 30 s (into a hidden strip);
- option-alerts.js `/personal/positions` 15 s and `/history` 60 s;
- workspace.js load-time `/watch/*` requests.

The v1 panel suites (alert-acks, alerts-fx, coach, ideas-view, observed, outcomes, picks, plan, scanner, smoke) **all load
`?desk=v1`**. Only desk-v2-ui loads the default layout. No test asserts that the legacy polls are absent under v2.

## C. AIAD web (:3100)

AIAD rows are left to **Codex T-617**: the AIAD table in the section above, and the route sweep. Measured facts for Codex are in
`00-baseline.md`:
- Market, Requests, History, Overview and Chat scroll at page level.
- Market has 11.56 px `code` text and the Trade desk table without units (D-18).
- Zero console or network errors.

| View | Element inventory | Covered by |
|---|---|---|
| Chat, Repository, Market, Knowledge, Requests, History, Overview (+ Registry, Storage, Admission inside Overview) | Codex T-617 | Codex T-617 |

## D. Root-cause groups (defects from `00-baseline.md` plus still-open T-529 items)

| Group | Shared cause | Defects | Fix once in | Regression test that would hold it |
|---|---|---|---|---|
| **G1 Shell header height and duplicated page controls** | `shell-v2/Strip.jsx` wraps to 2 rows (3 at 1280). Pages render their own Learn/Tour/header row under it (`dashboard-v2/parts.jsx` TopBar, `sections/PageFrame`, chart header, Session header, Personal trades toolbar). | D-08, D-09 (less height), D-03 (double header), D-02 (height part) | ShellV2 (T-607 on develop) + one page-header contract: pages do not repeat shell controls | spec per page at 1280x720 / 1366x768 / 1536x730 / 1673x908: header at most 1 row, content top under N px, one Learn/Tour control |
| **G2 Hidden or absolutely placed content escaping scroll boxes (T-607 family)** | Visually hidden / absolute children without a positioned ancestor push the document. Controls overflow fixed columns and get clipped. | D-02 (live), D-07 (fx controls clipped / overlapping), Market insight question buttons out to x=1,787 | A layout rule: every scroller and page root `position: relative; min-height: 0`; one shared `.sr-only` utility instead of per-component hidden fields | A generic probe (the `measure()` from this baseline: no page scroll, nothing outside the viewport unless clipped on purpose) run on mocks for every route |
| **G3 Fixed-height cards with nowrap / ellipsis on figures** | Cards size to the viewport, and numbers get `white-space: nowrap; text-overflow: ellipsis` or no `min-width: 0`. Money values are cut or overlap the next cell. | D-05 (PT band overlap), D-09 (Dashboard "+₹19,493…", movers %), T-529 D3 / D6 / D7 (desk rows, watch cards, context chip) | A token-level rule: **money and price cells never ellipsize**. Labels may; values wrap or shrink to the floor; grid cells get `min-width: 0` | A unit check over CSS modules (no ellipsis on number/money classes), plus a browser check that every money cell has scrollWidth at most clientWidth |
| **G4 Primary content below the fold / inner scroller instead of one screen** | Long help text and notes sit above the main object; the page root is used as the scroller. | D-03 (chart), D-12 (Session, Settings, UX designs, System, Development, News), T-529 D10 (case file) | Per-page IA (the T-612 desk review pattern): notes below the main object, sections as tabs or folds | Spec: the main object (chart canvas / list / case file) starts in the first 40 % of the viewport; the page root does not scroll at the 4 sizes |
| **G5 Desk legacy v1 tree and polling cost** | The v1 `#app` is hidden but alive (11k nodes, ~9 legacy polls, EventSource). Slow synchronous Orchestrator handlers (`market-context`, `premarket-plan`) delay even static files. | D-06, T-585, T-586; possibly D-01 (layout churn) | T-585 (remove v1 under v2) + T-566 / T-526 (handler cost) | e2e: DOM under 3,000 nodes, and the network log has no `/status`, `/signals`, `/market/nifty`, `/release` under v2. py: `market-context` under 500 ms with a warm cache |
| **G6 Desk strip and right-column chip layout (narrow right column after T-606)** | Pills and chips have no priority/overflow rule. alerts-fx controls are adopted into a 52 % slot. | D-01 (suspected), D-07, D-16, D-11 (strip font media query), T-529 D7 / D8 | `desk-v2.css` strip + `#dv-fxslot` / `.dw-slot` layout: priority order, a deliberate second line, minimum 12 px | e2e desk-v2-ui `stripFits` extended to 1280 / 1536 / 1673 and to the fx slot (the `#dv-fxslot` and `#dv-watchslot` boxes do not overlap) |
| **G7 Font floor exceptions** | A desk strip media query at 1600 px and wider shrinks text to 10.8-11 px. The AIAD `code` style is 11.56 px. Portfolio and Development leaves were below 12 px in T-583. | D-11, D-18 (AIAD), T-583 | A `--font-min: 12px` token used by every small/caption class | The font-floor probe (already in T-593 for the client) extended to the desk and AIAD |
| **G8 Two P&L / status builders for the same fact** | The desk case file and Personal trades compute closed-trade P&L and charges separately. Market insight chips take phase and Kite state from different vocabularies. | D-04, D-10 (KITE_CLOSED vs KITE ACTIVE), D-18 ("ACTIVE" after close in AIAD) | One closed-trade P&L source (Tracker + `costs.yaml`) used by both surfaces; one status vocabulary | Contract test: the same fixture trade gives identical gross / charges / net in the desk case file and in Personal trades |
| **G9 Test-harness gaps that let defects return** | v1-only desk suites; specs that target `/dashboard` v1 parts while v2 is the default; the precheck `/tmp` copy breaks the PowerShell ops test; desk-v2-ui aborts on its first failure and hides later checks. | D-01, the precheck ops failure, the "none" cells in A and B | `tests/e2e` panel suites re-pointed at v2 (or both layouts); dashboard specs pinned to `?dash=v1` or rewritten for v2; precheck stages its copy on `/mnt/c`, or the test skips | The gate itself, plus a route-sweep spec (T-617) |

Untested elements worth a ticket first (no test of any kind):
- **Portfolio:** StockAnalysisModal and all its tabs and charts, AddRowForm, upload.
- **Backtesting:** saved runs, Publish to AIAD.
- **Settings:** Data / System sections, Diagnostics table.
- **Personal trades:** tradebook import component, Sync.
- **Shell:** keyboard-shortcuts dialog.
- **Polling hooks:** `chart-v2/poller.js`, `market-insight/usePoll.js`.
- **Desk:** `#desk-v2-failed`, link Skip/Enter in the browser, POST `/api/operations/batch`, lane folds in the browser.
