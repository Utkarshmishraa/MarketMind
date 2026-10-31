# Athena and Orchestrator UI QA — 3 October 2026

## Scope and environment
Same checkout, branch `enable-notification`, WSL Ubuntu 22.04; frontend native build copy, Next 14.2.5, Playwright 1.56.1 Chromium 1194, lightweight-charts 5.2.0. Desktop 1440×900; mobile 390×844. Eighteen routes inspected: /, dashboard, news, portfolio, backtesting, chat, data, ai, settings, batches, development, chart, finance, orchestrator, insight, kite-callback, audit and ledger-maintenance. Source baseline e8ea4ef includes concurrent Claude changes; this report does not attribute those changes to Codex.

Tests exercise all page headers/viewport and record runtime exceptions, failed HTTP requests, HTTP errors, scroll regions and shell visibility latency. Additional populated fixtures check index selection, 25-company pagination, research freshness/source dialog, six-per-side shortlist, news pin deduplication/pagination, backtest metrics/grounded chat, Data content visibility and chart rendering. Accounts/settings are not screenshotted; request evidence excludes payloads and query strings. Writes are blocked in the all-page suite except read-only research requests; test telemetry is intercepted. Actual approval and Telegram forwarding are not exercised. The later real replay test permits only a read-only historical replay POST at the configured Orchestrator origin; it does not approve trades.

## Results
- Baseline full suite: 50 checks, **40 passed / 10 failed**. Additional populated Data check: desktop passed, mobile failed because cards clipped Overview.
- First deployed fix suite: 54 checks, **46 passed / 8 failed**. Zero uncaught browser exceptions across all eighteen routes. Failures were real integration failures, not suppressed assertions.
- After concurrent Orchestrator restart: chart endpoint 200 with 75 candles; watch chart 200 with 500 candles. Targeted live chart Playwright checks passed on both viewports. Dashboard quote 503 and Tracker/Insight/Notifier reachability remained failures.
- Scoped Python review tests: **22 passed** (eleven new no-entry/malformed-evidence checks plus eleven existing idea-engine checks).
- Native production build, TypeScript and build lint: passed. Final changed-page browser rerun is recorded below after completion.

Local JSON/PNG artifacts: `athena/app/client/test-results/page-verification-final.json` (baseline), `page-verification-after-fixes.json` (54 checks), `page-verification-live-recheck.json`, `new-{news,data,chart}-{desktop,mobile}.png`. Files contain only controlled public/fixture UI evidence but remain local; do not commit runtime/account artifacts. Repeated targeted checks are not added to the full-suite count as if unique tests.

## Route acceptance
| Page | Verified behavior | Remaining limitation |
|---|---|---|
| Dashboard / home | Index selection, 25 company tiles/pagination, source-backed research dialog and separate stale research labels pass; primary tile and mode badge visible; live dashboard checks pass | Earlier 503 resolved after reconnect/targeted reader fix; cross-consumer reconnect and net portfolio evidence remain pending |
| News | Compact header, two unique pins excluded from feed, source disclosures, publication window, server pagination retained on refresh | Visual review found long merged source labels crowding headlines; fixed with ellipsis/title and full attribution in disclosure |
| Data | Compact four metrics, aligned help controls, tabs and populated Overview reachable on mobile | Price-history backend availability remains explicitly unavailable; no fabricated coverage |
| Market Chart | v5 renderer, readiness, owned cleanup, request cancellation, truthful non-JSON failure, populated candles on desktop/mobile | Candle alias/duration and refresh-credential consistency remain Claude review items |
| Orchestrator | F&O first; distinct stop-approaching/active/target-hit groups; expandable trade details; compact price/header and consistent fonts; underlying/manual charts; real Kite replay verified | Service health integration incomplete; no live alert or replay financial-accuracy validation claimed |
| Backtesting / Chat | Shared research workspace, result fraction displays 50.0%, grounded citation and mobile pane navigation | Current backtest result is not automatically injected into chat; explicit limitation remains; backend regression work belongs to Claude |
| Settings / Portfolio / AI | Every section tab opens one visible section; viewport/header rules and private-account handling | Populated real account visual audit intentionally not captured; this is not broad recommendation accuracy validation |
| Batches | Job selection, stored report detail and honest unimplemented reference comparison | Daily external-reference comparison scheduler remains T-028; unavailable/loading must differ from no reports |
| Development | T-049 searchable/openable, owner filtering and canonical tracker rendering | Agent updates must be valid task rows, not only prose; no independent financial sign-off |
| Insight | Athena route and page shell render | Service :4173 refused; do not label embed as operational |
| Finance / callback / audit / ledger | Correct content/redirect or back-to-settings behavior, viewport | No financial/account mutations tested |

## Root causes and resolutions
| Severity | Finding | Resolution / owner |
|---|---|---|
| P0 | Chart page used removed addCandlestickSeries/addLineSeries APIs | Codex migrated to addSeries typed exports; populated fixture and live checks |
| P1 | Timeframe setter shadowed setInterval; async cleanup could remove newer chart | Codex renamed setter, explicit window timer, cancellation check after import, per-chart cleanup; independent reviewer caught these |
| P1 | Mobile Data pinned cards consumed main content | Archimedes scoped Data changes; main build/populated regression/visual inspection passed |
| P1 | Watch-only review divides by entry zero; planned ideas looked open | Codex targeted guard requires NEW_IDEA/ACTIVATED evidence; missing evidence separate; no return invented; dedicated UI rendering |
| P1 | Backend plain-text error shown as JSON token exception | Shared sanitized JSON reader and standalone chart content-type guard; failures visible/retryable |
| P1 | WSL Python 3.10 rejects Kite +0530 timestamp | Claude owns parser patch; fresh running chart probes succeeded after external restart |
| P1 | Expired auth and provider failures masked as empty candles | User reconnected; typed provider errors, interval aliases and rotating credentials need Claude review |
| P1 | Dashboard quote 503 persisted after connection | Targeted Athena credential-reader fix; repeated quote probes and final dashboard checks pass. Broader consumer reconnect review remains pending |
| P1 | Health path wrong; Tracker request fails; Insight/Notifier unreachable | Athena /health fixed; remaining integration assigned Claude; operations must show degradation |
| P2 | Long news source metadata crowds cards | Compact metadata with full disclosure; source attribution preserved |
| P2 | Loading/no reports labels after failed fetch | Development and batch status handling fixed; retained results remain visible with errors |
| P2 | Fetch-error handler referenced obsolete buyCol | Codex changed to current columns container and explicit inbox failure |

## Design basis
Reuse current React/CSS stack. Primary content stays visible; secondary attribution, diagnostics and research details use disclosures. Do not hide trade status, entry freshness, risk blocks or source quality to achieve density. Reference: [NN/g progressive disclosure](https://www.nngroup.com/articles/progressive-disclosure/), [Carbon grid guidelines](https://www.carbondesignsystem.com/building-blocks/foundations/2x-grid/guidelines), [official lightweight-charts v5 migration](https://tradingview.github.io/lightweight-charts/docs/migrations/from-v4-to-v5). No framework dependency added.

## Independent review and release limit
Anscombe (Codex read-only reviewer) initially BLOCKED timer/cleanup/clipping and watch-review semantics; fixes were reviewed again as APPROVED WITH NOTES. This is not Claude sign-off. Turing read-only backend diagnosis independently reproduced errors and subsequent populated chart recovery. Active Claude migrations/API/candle/store/contracts work was not overwritten. Frontend builds retained for rollback; only mia-client was restarted by this task. Live trade gates unchanged. Product-wide completion and live accuracy are not established.

Final changed-page rerun after final frontend build: **18/18 passed**, covering News, Data, Batches, Development and live Chart on both viewports; populated Data/chart error-recovery fixtures, grounded backtest/chat fixture and News pagination/pin regression. Final changed UI code compiles and passes build lint/type checking. Supplemental live recheck confirmed Chart passes after the concurrent Orchestrator restart; original full-suite failures remain historical evidence, not silently replaced.

Visual inspection of actual desktop News/mobile Data/mobile Chart screenshots confirmed readable shared headers, Data Overview visible beneath four compact metrics, live candles rendering and news source attribution crowding (subsequently compacted). Last candle timestamp now provides chart as-of, rather than the fetch request's end time. This is a display correction, not a provider freshness guarantee.

F-017: dashboard quote 503 independently diagnosed as stale Athena process environment credentials overriding the persisted reconnect token. Fresh process quote retrieval succeeds (STALE off-market). Targeted credential-reader precedence fix and three fake-token tests added; existing three auth tests also pass (**6/6**). No live credential values were inspected. Multi-worker reconnect/disconnect consistency remains a broader Claude reliability task until live verification.

Concrete Claude handoff (preserve active edits): verify canonical interval aliases (`5m` versus `5minute`), reconnect-without-restart for Orchestrator chart/replay config, watch-only review early return before option history fetching, no events[0] indexing without evidence, Caddy `/api/orchestrator/*` routing and Tracker browser CORS. Insight :4173 and Notifier :8003 need operational readiness separately. No source code inside Project Insight was modified.

After service restarts settled, independent probes report connected=true/tokenExpired=false; five stock/index reads and one 50-company read return 200/KITE/STALE. Actual dashboard and chart desktop/mobile Playwright recheck: **4/4 passed**. Earlier quote-503 and connection-reset failures remain recorded as transitional failures. Athena and Orchestrator restarted externally again during this period; the diagnosis does not establish reconnect-without-restart behavior of every consumer.

Auth scope now **7/7 tests**, including mocked HTTP cache fingerprint rotation. Stock modal now supplies selected quote/change/sector/time/quality, source documents, excerpts and limits without additional broker requests; native dialog focus containment/Escape/restoration. Independent source review APPROVED WITH NOTES; date-only/unknown-timezone precision corrected. Final full browser evidence pending last deployed modal build.

Real Kite replay browser verification: **2/2 passed** (desktop/mobile). A narrowly scoped replay test allows only `/api/orchestrator/replay/kite` POST, whose current implementation retrieves historical bars and computes an in-memory report; all other writes remain blocked. Verified default session chart, enabled report download, and 15-minute/hourly chart selection. This is functional replay verification, not validated trade/cost accuracy.

Rendered priority-lane browser verification: **2/2 passed**, actual iframe screenshot reviewed; three stop/active/target lanes now appear together above the fold on desktop. Expanded chart groups occupy full width; mobile can expand/scroll. New modal Tab/Shift+Tab tests initially failed (2 checks): fixed explicit first/last visible control wrap, then modal + rendered priority regression **4/4 passed**. Historical 48/54 run preserves those failures; final full-suite outcome is separate.

## Final acceptance snapshot — 3 October

The final full suite checked **56 cases: 52 passed / 4 failed** across eighteen routes at desktop and mobile sizes. The four remaining failures are Orchestrator and Insight integration checks on both sizes: Insight :4173 and Notifier :8003 refuse connections, and Tracker :8002 browser status fails. These are retained failures requiring service/CORS readiness work, not waived tests. All page checks recorded zero uncaught JavaScript exceptions. This supersedes earlier pending-result statements; earlier failures remain historical evidence.

A stronger dashboard visibility assertion initially failed on mobile even though all 25 tiles existed. Compact pinned cards/header/filter layout now keeps the first company tile in the initial viewport. Independent review then caught a hidden TEST MODE badge inside the scrolling status strip: it was moved to a permanently visible action column. The final production build passed compilation, lint and type checks. After deploying that final header, the affected live dashboard, index selection, modal keyboard/evidence and populated visibility checks passed **6/6**, including full badge intersection on both screen sizes. Repeated targeted checks are not additional unique full-suite cases.

Screenshots reviewed: mobile primary company tile and permanent TEST MODE badge; three rendered trade-priority lanes on desktop; compact News source metadata; populated Data Overview; live Market Chart. Native modal Tab/Shift+Tab, Escape and focus restoration passed. Real Kite replay default chart, 15-minute/hourly switching and downloadable report passed on both viewports. This verifies functionality, not financial accuracy, genuine option costs or live alert release.

Local evidence (ignored, no account bodies):
- page-verification-final-52of56.json SHA-256: 0E4FAE53194C7211D3EAFA46BB72ED2A0072D4BDB8952D87F40C2D40B6F12D46
- page-verification-final-dashboard.json SHA-256: CD79F48A69FE082D4812B169AA8DD2E1F9AFE6002D159BC72B51C85ED0897BA5
- dashboard-mobile-final.png; orchestrator-desktop.png; historical failing runs retained separately.

Anscombe independent Codex source review: APPROVED WITH NOTES after corrections, including final badge/accessibility review. Claude review remains required. No trade approval, order or Telegram message was produced. Source stayed on enable-notification; concurrent Claude changes were preserved. Only the frontend was redeployed for the final layout builds, with rollback builds retained. Dashboard browser opening was queued in Codex.

Remaining acceptance boundaries: private populated portfolio/settings appearance and broader latency/proxy refactoring are still open; successful section/tab checks do not establish those completed. Daily reference comparison scheduler T-028 remains unimplemented. Broader interval/typed provider errors, reconnect consistency across consumers, Insight/Tracker/Notifier readiness and actual signal validation remain Claude handoffs. Do not promote this UI pass into a financial release sign-off.
