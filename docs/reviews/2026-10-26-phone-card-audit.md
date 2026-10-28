# Phone card audit — 2026-10-26

## Scope and method

Read-only visual audit on physical Android phones using Chrome DevTools and ADB. No code changes, broker actions, approvals, sync actions, or commits were performed. Audit-time device widths were 384 CSS px (Samsung A04e, 720×1600 physical, DPR 1.875) and 411 CSS px (Samsung M11, 720×1560 physical, DPR 1.75). Both usable phones presented the tester view. The M11 was used as the second connected device per the user's direction after the OnePlus became busy/unavailable.

The OnePlus CPH2551 (`c42ac2e`) was only briefly reachable while still unlocked; its selected Desk card was read from DOM text around 15:17 IST. It then disappeared from ADB while locked/low battery. No other OnePlus pages were audited. Its partial observation is recorded separately and is not counted as full owner-phone coverage.

Screenshots named below were captured in a temporary scratch directory for comparison and removed at the end as requested. Names are evidence identifiers only; the image files are not retained in the repository.

Severity: **P1** prevents reading owner/trade data or makes a control unusable; **P2** clips or crowds content but key information remains readable; **P3** cosmetic. “No issue observed” means only that the named view was checked; it is not a claim that every individual card detail drawer was opened.

## Samsung A04e — tester — 384×723 CSS px

| Page / view | Element | Finding and measurement | Screenshot name | Severity |
|---|---|---|---|---|
| Dashboard / Indices | My day KPI | Owner data visible to tester: net **+₹2,186**, 24 trades. KPI card content is also clipped in the shared strip; representative cell 127×26 CSS px, text scrollHeight 42 vs clientHeight 26. | `TESTER-dashboard.png` | P1 data exposure; P2 clipping |
| Dashboard / Stocks up/down quick view | Drawer | Drawer content/source/as-of readable; body 436/436 px, no vertical overflow observed. Close control 92×23.5 CSS px, below target size. Outside tap closed it. | `A04e-kpi-drawer.png` | P2 control size |
| Dashboard / Movers | Subview | Not opened during this audit. | — | — |
| Desk / Live | KPI strip and controls | KPI cell clipping as above. Visible Desk control as small as 19.1×50.9 CSS px; below 44px width. Refresh/Help about 40×40. | `TESTER-desk.png` | P2 |
| Desk / selected idea detail | Detail content | Tester view only; no owner-only trade data observed in the selected visible item. Detail accordion heading about 19.6px high. Review/Watching subviews not opened. | `TESTER-desk.png` | P2 control size; subviews not covered |
| Trades / Today | Tabs and KPI strip | Today/History tabs about 26px high; KPI strip clips content. | `TESTER-trades.png` | P2 |
| Trades / History | Trade summary | HDFCBANK NOV 680 PE row shows P&L/status and time 14:08→15:06, but risk tail is ellipsized (`−0.05 trade R …`). Alert text exposes raw contract code `HDFCBANK26NOV680PE`. Selected detail DOM included entry/stop/targets, net, time and events when scrolled; not every card's drawer was opened. | `TESTER-trades.png` | P2 |
| Trades / History | Owner trade list | Tester can see 24 owner closed trades and individual P&L. | `TESTER-trades.png` | P1 |
| Options / NIFTY | Tabs, KPI strip, OI ladder | Tabs ~26px high; KPI strip clipped. Calls displayed gold/orange and puts purple, matching the visible legend. No invalid values or raw codes observed. | `TESTER-options.png` | P2 tabs/strip |
| Options / BANKNIFTY | OI ladder | Subview opened. Legend colors aligned with call/put values; numeric figures appeared at least 12px. | `TESTER-subviews-options-banknifty.png` | No issue observed |
| Charts / 5m | Search | Search input rect x=230.5, y=396.6, w=210.1, h=36; right edge 440.7 > 384 viewport. Go rect x=446.7, y=396.6, w=40.6, h=36; entirely offscreen by 62.7px. | `TESTER-charts.png` | P1 control unusable |
| Charts / 5m | Quote status | Text `Last 22,717.05 · FROZEN (closing auction) · as of …` scrollWidth 408 vs clientWidth 218; state/time tail clipped. | `TESTER-charts.png` | P2 |
| Charts / controls | Timeframe/toggles | Controls about 36px high; below 44px target. Not every timeframe was selected. | `TESTER-charts.png` | P2 |
| Backtest / Idea families | KPI strip and tabs | KPI strip clipped; tabs about 26px high. | `TESTER-backtest.png` | P2 |
| Backtest / Paper, Tuning, Test a day, Run a test | Subviews | All opened. Figures and labels inspected; some `—` placeholders corresponded to unavailable/missing values, with no known hidden value established. | `TESTER-subviews-backtest-paper.png`, `TESTER-subviews-backtest-tuning.png`, `TESTER-subviews-backtest-test-day.png`, `TESTER-subviews-backtest-run.png` | No confirmed defect |
| AI / `system?tab=ai` | KPI strip and Start AI | KPI strip clipped; Start AI control about 67.7×36 CSS px, below target height. Only AI system tab is available to tester. | `TESTER-ai.png` | P2 |
| Trades / Holdings route | `/portfolio` | Tester receives “Not available on this screen”; no owner holdings displayed. | `TESTER-subviews-holdings.png` | No issue observed |
| News routes | India, World, Knowledge | Routes denied with “Not available on this screen”. | `TESTER-subviews-news-india.png`, `TESTER-subviews-news-world.png`, `TESTER-subviews-news-knowledge.png` | No issue observed |
| System routes | Health, Checks, Kite, Jobs, Storage | Owner-only routes denied with “Not available on this screen”. | `TESTER-subviews-system-health.png`, `TESTER-subviews-system-checks.png`, `TESTER-subviews-system-kite.png`, `TESTER-subviews-system-jobs.png`, `TESTER-subviews-system-storage.png` | No issue observed |
| Shared header / bottom navigation | Refresh, Help, nav controls | Refresh and Help about 40×40 CSS px. Small tabs/controls elsewhere can fall under the bottom navigation/browser bar; no independent overlap found in the inspected initial view. | `TESTER-dashboard.png` | P2 |

## Samsung M11 — tester — 411×743 CSS px

| Page / view | Element | Finding and measurement | Screenshot name | Severity |
|---|---|---|---|---|
| Dashboard / Indices | My day KPI | Owner net **+₹2,186**, 24 trades visible to tester. Shared KPI rail still cuts subsequent card/content at 411px. | `M11-dashboard.png` | P1 data exposure; P2 clipping |
| Dashboard / Stocks up/down quick view | Drawer | Body 500/500 px; text/source/as-of readable. Outside physical tap closed drawer. Close control about 92×23.5 CSS px. | `M11-kpi-drawer.png`, `M11-before-tap.png`, `M11-after-tap.png` | P2 control size |
| Dashboard / Movers | Subview | Not opened during this audit. | — | — |
| Desk / Live | KPI strip and controls | Shared KPI clipping. Desk control as small as 19.1×50.9 CSS px; header refresh/Help about 40×40. | `M11-desk.png` | P2 |
| Desk / selected idea detail | Detail content | Tester view; no owner-only figures observed in selected visible item. Review/Watching subviews not opened. | `M11-desk.png` | P2 control size; subviews not covered |
| Trades / Today | Tabs and KPI strip | Today/History tabs about 26px high; KPI strip clips content. | `M11-trades.png` | P2 |
| Trades / History | Trade summary | HDFCBANK NOV 680 PE risk tail ellipsized; raw symbol `HDFCBANK26NOV680PE` present in alert text. Detail fields were present in selected card DOM; not all drawers were opened. | `M11-trades.png` | P2 |
| Trades / History | Owner trade list | 24 owner closed trades and per-trade P&L visible to tester. | `M11-trades.png` | P1 |
| Options / NIFTY | Tabs, KPI strip, OI ladder | Tabs ~26px high; KPI clipping. Calls gold/orange and puts purple matched legend. | `M11-options.png` | P2 tabs/strip |
| Options / BANKNIFTY | OI ladder | Subview opened; legend colors matched displayed values. | `M11-subviews-options-banknifty.png` | No issue observed |
| Charts / 5m | Search | Go rect x=446.9, y=396.8, w=40.7, h=36; entirely offscreen by 35.9px at 411px viewport. | `M11-charts.png` | P1 control unusable |
| Charts / 5m | Quote status | `Last 22,753.20 · market closed · …` scrollWidth 242 vs clientWidth 218; freshness/status tail clipped. | `M11-charts.png` | P2 |
| Charts / controls | Timeframe/toggles | About 36px high, below 44px target. Not every timeframe selected. | `M11-charts.png` | P2 |
| Backtest / Idea families | KPI strip and tabs | Shared KPI clipping and ~26px tabs. | `M11-backtest.png` | P2 |
| Backtest / Paper, Tuning, Test a day, Run a test | Subviews | All opened; no confirmed hidden value or invalid number observed. | `M11-subviews-backtest-paper.png`, `M11-subviews-backtest-tuning.png`, `M11-subviews-backtest-test-day.png`, `M11-subviews-backtest-run.png` | No confirmed defect |
| AI / `system?tab=ai` | KPI strip and Start AI | KPI strip clipped; Start AI about 67.7×36 CSS px. | `M11-ai.png` | P2 |
| Trades / Holdings route | `/portfolio` | “Not available on this screen”; no owner holdings. | `M11-subviews-holdings.png` | No issue observed |
| News routes | India, World, Knowledge | “Not available on this screen”. | `M11-subviews-news-india.png`, `M11-subviews-news-world.png`, `M11-subviews-news-knowledge.png` | No issue observed |
| System routes | Health, Checks, Kite, Jobs, Storage | “Not available on this screen”. | `M11-subviews-system-health.png`, `M11-subviews-system-checks.png`, `M11-subviews-system-kite.png`, `M11-subviews-system-jobs.png`, `M11-subviews-system-storage.png` | No issue observed |
| Shared header / bottom navigation | Refresh, Help, nav controls | Refresh/Help about 40×40 CSS px. No additional overlap confirmed in inspected views. | `M11-dashboard.png` | P2 |

## OnePlus CPH2551 — owner — 698×616 CSS px

Owner audit resumed on 26 Oct after the phone reconnected. In portrait, Chrome's viewport measured 698×616 CSS px (physical 2268×2440, density 520); a later landscape pass measured 750×563 CSS px. All checks were after the 15:30 IST market close (about 16:11–16:37 IST). Therefore this pass cannot verify in-session price updates; it verifies closed/stale labels only. The browser was already authenticated to the owner app. No authentication page, credentials, or secrets were opened. Safe read-only tabs, routes, KPI cards, collapsible summaries, and card detail views were inspected; write, broker, job-start/restart, upload, sync, acknowledgement, and login controls were not activated.

The route scan covered Dashboard (Indices, Movers, Desk), Desk (Live), Trades (Today, History, Holdings), Options (NIFTY, BANKNIFTY), Charts, News (India, World, Knowledge), Backtest (Idea families, Paper, Tuning, Test a day, Run a test), System (Health, Checks, Kite settings, Accounts, Jobs, Storage, AI, Dev board). For pages with KPI cards, every rendered KPI quick view was opened programmatically, scrolled to its bottom, then closed. A second action pass in both dark and temporary light DOM themes opened every visible `button[data-card-more]` / `.ui-card-more` detail (19 per theme), scrolled each open drawer to its bottom, and verified it closed; it also toggled and restored all 36 visible native fold sections per theme. The KPI detail close path and one representative detail drawer were checked for outside-tap close. Dark was the phone's live default. A temporary, non-persistent `data-theme="light"` DOM override was applied across the same routes to inspect the light palette and contrast; visible light rendering was readable, including chart labels and controls. The app exposed no user-operated theme switch, so a user-selectable light-theme workflow could not be exercised. Route screenshots were taken to a temporary folder and removed after recording evidence names.

| Page / view | Element | Finding and measurement | Screenshot name | Severity |
|---|---|---|---|---|
| Dashboard / Indices, Movers, Desk | Shared KPI strip | KPI cells 126.3×26 CSS px; sample value text scrollHeight 42–45 vs clientHeight 26 (14px font). Rail is horizontally scrollable; long values wrap into the clipped second line. | `OWNER-dashboard-indices.png` | P2 |
| Dashboard / all KPI quick views | Quick-view drawers | Six cards opened and content scrolled to bottom. Close controls measured 74–94×19–24 px before the sheet transition settled; the prior 90ms sample was transitional, so close target geometry needs a settled recheck. Outside-tap close was confirmed in a separate manual drawer check. | `OWNER-dashboard-indices.png` | P2 (small close target) |
| Desk / Live | Shared KPI strip, manual-watch summary | KPI clipping as above. Desk state showed closed/no open trades and 115 ideas. Some page-local controls remained under 44px (Review ~49.6×19.8; Watching ~62.9×19.8; Live 41.6×36). | `OWNER-desk-live.png` | P2 |
| Trades / Today, History, Holdings | Shared KPI strip and tabs | KPI values clip to one 26px line. Today/History/Holdings tabs are about 26px high. History trade rows include full P&L/time but one contract appears as raw code `HDFCBANK26NOV680PE`; this is the same prohibited Trades-page source as T-2047 and is handed back. | `OWNER-trades-today.png`, `OWNER-trades-history.png`, `OWNER-holdings.png` | P2; T-2047 handback |
| Holdings / SHIPWAVES | Holding detail | Card details and position values fit at 698px. `more` control measured 40.5×19.8 px. | `OWNER-holdings.png` | P2 target |
| Options / NIFTY, BANKNIFTY | OI ladder, tabs, KPI strip | Contract and OI content present; no `undefined`/`NaN`. Calls/puts matched gold-orange/purple legend. Tabs ~26px high, `ⓘ` 24×24; `more` around 45×21. KPI values clip as above. | `OWNER-options-nifty.png`, `OWNER-options-banknifty.png` | P2 |
| Charts / NIFTY 50, 5m | Manual watch rail | At 698px, `Add current chart to manual watch` button measured 67.85×131.13; its text wrapped one word per line over the empty-state copy. Parent watch-tools width was 0. Not usable as laid out. | `OWNER-charts.png` | P1 |
| Charts / NIFTY 50, 5m | Last-price freshness | Text scrollWidth 362 vs clientWidth 223.86, 13px font; visible status ends in ellipsis before full as-of/age. | `OWNER-charts.png` | P2 |
| Charts / search and controls | Search, timeframe/toggles | Search Go 41.73×36; chart controls generally 36px high. Search fits horizontally at 698px but misses the 44px touch floor. Chart rail/KPI row also creates document horizontal overflow (doc scrollWidth 1417 vs viewport 698). The final required mocked coarse-pointer touch-floor spec also finds the `Midcap NIFTY` indicator button's 44px box clips 620px of text; this is assigned to the Charts-indicator phone-button owner and was not changed here. | `OWNER-charts.png`; `t1951-touch-targets.spec.ts` | P2 |
| News / India, World, Knowledge | Shared KPI strip | KPI text clips/wraps inside 26px cells. Story headings themselves wrapped and remained readable in inspected first screen. | `OWNER-news-india.png`, `OWNER-news-world.png`, `OWNER-news-knowledge.png` | P2 |
| Backtest / Families, Paper | Shared KPI strip | Long values (for example trades-tested, paper results, stored-state counts) wrap under 26px cells; underlying long page is vertically scrollable. | `OWNER-backtest-families.png`, `OWNER-backtest-paper.png` | P2 |
| Backtest / Tuning, Test a day, Run a test | Forms and folds | All three route views opened. No `undefined`/`NaN`; two internal environment-key codes appeared in Tuning (`ORCH_QUOTE_TAPE_DIR`, `INSIGHT_QUOTE_TAPE_DIR`) as configuration labels, not secret values. No form submission or run action. | `OWNER-backtest-tuning.png`, `OWNER-backtest-test-a-day.png`, `OWNER-backtest-run-a-test.png` | P3 copy |
| System / Health, Checks, Kite settings, Accounts, Jobs, Storage, AI, Dev board | Owner-only views | All routes opened. No invalid numbers found. Small tabs/info controls under 44px are common (tabs ~26px, info 23.8×36). Read-only fold sections were opened; no restart, research job, log-in, account add/switch, recheck, ack, or job action used. | `OWNER-system-health.png`, `OWNER-system-checks.png`, `OWNER-system-kite-settings.png`, `OWNER-system-accounts.png`, `OWNER-system-jobs.png`, `OWNER-system-storage.png`, `OWNER-ai.png`, `OWNER-system-dev-board.png` | P2 targets |

The owner's dashboard visibly showed their net/P&L and 24-trade summary; this is expected for the owner and differs from the tester privacy failure T-1981. The tester routes continue to deny Holdings, News, and owner System pages. Owner routes surfaced live account/portfolio details only to the already authenticated owner session.

| Page / view | Element | Finding and measurement | Screenshot name | Severity |
|---|---|---|---|---|
## Live-session observations

The A04e was checked during the market session through 15:30 IST. Its quote/alert state was observed changing during the session; alert count changed from 7 to 3 between approximately 15:17 and 15:26. Quotes then showed the closing-auction/frozen state. A04e checks continued after the 15:30 close for non-live routes/subviews. The M11 checks were after close (about 15:36–15:46 IST), showing “After auction”, “market closed”, last-price and update-time states; they do not establish in-session update behavior on that device. No `undefined`, `NaN`, internal IDs in the inspected market values, or unexplained missing values were observed. Only dark theme was checked; light-theme contrast was not covered.

## Findings and tickets

| Severity | Distinct defect | Ticket |
|---|---|---|
| P1 | Tester Dashboard and Trades expose owner’s net/P&L and 24 closed trades | T-1981 (existing ticket updated with confirmed evidence) |
| P1 | Charts search Go control fully offscreen on both tester devices | T-2044 |
| P2 | Shared KPI strip clips labels/values and partial cards across tester pages | T-2045 |
| P2 | Interactive controls/tabs/drawer close targets below 44×44 CSS px | T-2046 |
| P2 | Trades summary truncates risk tail and shows raw contract code | T-2047 |
| P2 | Charts quote/status/freshness string is ellipsized | T-2048 |
| P1 | Owner Charts manual-watch action collapses to a 68×131 px vertical button and overlaps its empty state at 698px | T-1939 (existing Codex-owned Charts ticket) |
| P2 | Owner KPI values clip inside 126×26 px cards when text wraps beyond one line | T-2045 |
| P2 | Owner tabs, drawer close buttons, and local controls often measure 20–36px high | T-2046 (shared/page-local touch-target follow-up; send to Claude where a shared rule is needed) |
| P1 | Mobile Charts plot and Levels are unreachable on both phones because the chart page clips both axes; level crowding itself is not visually confirmed | T-2074 (new, Claude-owned; T-2056 is already used by develop) |

## Coverage limits

The tester-device coverage limitations listed above still apply: A04e Dashboard Movers and Desk Review/Watching were not opened; not all chart timeframes were exercised; not every non-KPI card detail drawer was opened; light theme was not checked on those phones. On OnePlus, every listed route/tab, rendered KPI quick view, visible `data-card-more`/`.ui-card-more` detail, and visible fold was exercised in both palettes, but individual Desk idea rows were not all selected one by one and not every chart timeframe was selected. The light palette was inspected with a temporary DOM override because the app exposed no live theme switch. Destructive, broker, account, upload, restart, job-start, acknowledgement, and submit/run actions were not activated. Screenshot files were temporary and removed after recording their names.

## Re-audit: full-page scroll and safe actions on both phones (26 Oct, after close)

This section supersedes the earlier coverage-limit summary above where it gives new evidence. These checks were after the 15:30 IST market close; they cannot verify in-session price updates. Only view-changing/read-only actions were used. Approve, Skip, Sync, trade, broker, account, job-start, submit, and run actions were not activated. The tester has no theme selector; only its dark theme could be checked. The owner app was checked in dark and light palettes.

### A04e tester — Samsung SM-A042F — 384×723 CSS px

| Page / subview | Full scroll and safe actions | Finding / measured evidence | Screenshot / severity |
|---|---|---|---|
| Dashboard / Indices, Movers, Desk | Each nested `MAIN` scrolled to exact max (about 3,203–3,238px); safe sub-tabs activated. All six KPI details opened, scrolled to their full 484px content, and explicitly closed; Sectors detail also closed by outside tap. | Tester can see `My day, net +₹2,186`; KPI card at x=498, 150×76 in a 336px rail; `9 of 24 won` is clipped from visible card. Full History screen independently shows `Net today +₹2,186`, 24 trades, and Won/Lost 10/13. Detail close target is 92×23.5 CSS (<44px). | `mm-a04e-dashboard-mydayscroll.png`, `mm-a04e-trades-history.png`, `%TEMP%\\mm-a04e-final-dashboard.png`; **P1 privacy, P2 target** |
| Desk / Review, Watching, Live/TEST, Trades/Ideas | Desk page reached bottom. Review drawer scrolled 9,154/512 to max 8,642 and closed by outside tap; Today, Why no alert, Alert history tabs opened. Watching view opened; TEST switched on then restored to Live; Trades/Ideas switched. Ideas list reached 8,646/350 max and showed 85 inline cards; Skip children untouched. | Watching wraps `22,753.20` as `22,7 / 53.2 / 0`, and `PLAN` onto two lines. Review close target and Desk tabs are under 44px (Review 50.9×19.1; Watching 63.2×19.1; Live 41.7×36). | `mm-a04e` Desk captures; **P2** |
| Trades / Today, History | History rows were inspected; deep repeated swipe caused Chrome “Aw, Snap”. Reload recovered. True bottom not verified; row tap only showed focus, no details opened. Sync/date filters untouched. | 24 closed rows and owner P&L visible to tester. Visible row tail clips at `14:08→15:06 · −0.05 tra…`. History tab appears above the global nav in device capture (page tabs y≈156–220, nav y≈237–316, market strip y≈327–371); no pixel overlap confirmed. | `mm-a04e-trades-history.png`, `mm-a04e-trade-detail2.png`; **P1 privacy, P2 clipping/order** |
| Options / NIFTY, BANKNIFTY, FINNIFTY analytics | NIFTY and BANKNIFTY pages reached max (1,738px and 1,815px). Six KPI details per route individually opened and closed. OI timeline, OI table, Build-up lab, Price vs OI, Option chart, ATM±2 matrix, Index chart, Full chain, Confluence, Smart OI trends reached each drawer's bottom; safe tabs/filters toggled and restored. | Some controls/close targets 92×23.5, intervals 41.2×36, ±5 36.4×36, All 37×36. OI table has horizontal overflow 555/270 (285px), internal table 324/270 (54px). | Temporary `mm-a04e-options-*`; **P2 targets/overflow** |
| Charts / search, timeframes, levels | HTML reached only 56px max; search-result list reached 753px max. Safe Your levels toggle restored; 1m selection restored to 5m. | `.ui-page` 9,087/559 with `overflow-y:clip`; chart plot and Levels control at y≈7,788 cannot be reached by touch scroll. The requested level crowding cannot be visually verified because the plot is absent from the visible area. | `mm-a04e-chart.png`, `mm-a04e-chart-scroll1.png`, `mm-a04e-chart-level-toggle.png`; **P1 chart inaccessible** |
| Backtest / Families, Paper, Tuning, Test a day, Run test | Families reached bottom (935px); all four family detail panels were opened and closed. Paper reached bottom (7,288px); Replay/Live scores and Show session used as read-only controls; labelled paper/simulated. Tuning reached max 4,835px. Test a day opened; “No day tested yet” fitted the page. | Run test tab remained inaccessible: tab strip clipped Test day to “Tes”, clock text overlapped at `Tes18:03`, Run test was not visible, and horizontal swipe did not reveal it. Recorded day / Load session from Kite / download / submit / Run were not activated. | `mm-a04e-backtest-*`; **P2 clipped tab; partial route** |
| AI | Reached bottom; visible What it does, Checked answers by task, AI jobs, Where each task runs. Start AI untouched. | What it does is a static card with no visible fold control; one attempted header tap blanked the pane, which recovered on navigation. No further tap was made. | `mm-a04e-ai-*`; anomaly unresolved |
| System / other owner routes | `/system` correctly showed “Not available on this screen”. | No owner page/figures shown there. | `mm-a04e-system-denied.png`; no issue |

The A04e global header is at y=0–88 (z=60), market strip y=88–116, Dashboard sub-tabs y≈126.5; no overlap on Dashboard. Dashboard's H1 is visually hidden at 1×1. The user-reported ordering appears in Trades: page-local tabs precede the global nav/market strip, without confirmed overlap. All A04e checks were dark-theme only. Trades true-bottom scroll and Run test remain incomplete/inaccessible. Test a day was opened and fit the viewport; AI reached bottom, though its static-card tap briefly blanked the pane before recovery. The chart plot remains inaccessible; do not treat this phone audit as fully complete.

### OnePlus owner — CPH2551 — 698×616 CSS px, DPR 3.25

Dark-mode full-page actual-wheel scroll covered all 24 route/subviews: Dashboard Indices; Desk Live; Trades Today/History; Holdings; Options NIFTY/BANKNIFTY; Charts search list; News India/World/Knowledge; Backtest Families/Paper/Tuning/Test a day/Run a test; System Health/Checks/Kite settings/Accounts/Jobs/Storage/AI/Dev board. Light-theme full-scroll was completed for all scrollable routes; Desk and Test a day fit the 452px content viewport without vertical overflow. All actual `overflow-y:auto|scroll` containers reached `scrollHeight-clientHeight`. The Dev board was reloaded after its initial unavailable state and then scrolled to its full loaded content.

Across both themes, 210 rendered safe KPI/card/detail triggers were opened independently. Every active detail was scrolled through its content and closed; no failed opens, bottom checks, or closes remained. One representative detail on each of Dashboard, Desk, Trades, Options, Holdings, Charts, News, Backtest, System, and AI was closed by tapping outside; outside tap closed successfully. Read-only folds were toggled/restored. Sensitive Kite/account/job detail triggers were deliberately not opened. Settled Close controls fit within the viewport (for example Trades x=595.5–689.8, 94.3×24.2); earlier offscreen measurements were taken during animation and were false positives. At the bottom of long detail views, the Close control moves above the viewport and returns after scrolling to top; page scrolling exposes the content.

| Page / element | Re-audit result | Evidence / severity |
|---|---|---|
| Charts / plot and Levels | `.LiveChart_page` 9,179px tall and 1,417px wide versus 452px-high app content and 698px viewport; both axes clipped. Actual swipe only moves document 0→96px. Chart frame (656×300) is around y=7,590; 17 level rows (656×36, 39px spacing) start around y=8,352. Timeframes 1m/5m/15m/1h/1D/1W and MIA/Your levels toggles were exercised and restored. The plot and levels are not actually reachable/visible, so “levels crowd the chart” is not visually confirmed; the verified defect is that the chart and levels are inaccessible. | `OWNER-charts.png`, `mm-owner-fullscroll.json`; **P1 chart inaccessible** |
| Charts / More 6 on | Opens a 358×162 panel over its own control; outside tap/Escape closes. | **P2** overlap |
| Header stack | On all owner routes, shell bar y=0–88 z=60, market strip y=88–116 z=55, content begins y=116; no overlap/sticky collision at tested scroll positions. | No issue observed |
| Data / themes | No undefined/NaN observed; owner P&L/holdings appeared only in owner session. Dark and light palettes rendered. All checks were after close; quote state was closed/stale. | In-session freshness not checked |

## Re-audit outcome

Both phones independently confirm the Charts mobile page clipping issue; it prevents reaching the chart plot and Levels on either device. The user's level-crowding report remains unverified visually because neither phone can scroll to the chart. A04e still has a confirmed tester privacy leak (T-1981); this audit did not modify code. The re-audit does not claim every action was exercised: unsafe/write controls were intentionally untouched, and the A04e limitations above remain explicit. Screenshots listed here were saved in the local temporary folder, not in the repository.

## Fix and regression-test handoff (26 Oct)

The small, in-scope presentation fixes are on `codex/phone-card-fixes`; develop was merged before these changes. T-2047 and the tester privacy leak remain with Claude because Trades / T-1981 is protected. The chart-scroll fix makes Charts reachable but does not verify the level crowding itself; that still needs a visual pass now that the plot is scrollable.

| Ticket | Fix / evidence | Commit |
|---|---|---|
| T-1949 | Morning Brief calendar source time uses readable IST wording; fixed-clock calendar spec passes. | `78a89a66` |
| T-1992 | Breadth without a source age no longer claims LIVE; fixed-clock Market Insight status spec passes. | `62e67a12` |
| T-2044 | Phone Charts search stacks so Go stays in the viewport; chart-search spec passes. | `1e3de864` |
| T-2045 | Phone KPI cards can grow to show their full values; KPI spec and touch-target suite pass. | `7a45543e` |
| T-2048 | Phone Charts freshness text wraps instead of hiding the as-of time; freshness spec passes. | `6c458f8f` |
| T-2074 | Charts page scrolls vertically on phones; plot and Levels become reachable at 384×723 and 698×616. | `11bf8acc` |
| T-2075 | Desk Watching Value and State columns remain on one line and fit their cells at 384×723; all table rows are asserted in the regression. | `48a9b06f` |
| T-1951 | Updated the T-2009 unit guard to verify the shared touch floor and retained Desk button centring after the Desk-specific touch-size rule was removed. This is test-maintenance only; the broader page-control audit remains open. | `70f8b413` |

Verification after the merge: 109/109 tests passed across the eight requested Desk rebuild suites and seven phone specs; 23/23 passed for T-1949, T-1992 and T-895; 74/74 passed across `t617-route-coverage` and `t1394-shell`. These are mocked Playwright runs in the disposable Linux checkout. The previously intermittent T-1933/T-1934 failures did not reproduce in that run, so no speculative timing change was made. The first exact-SHA client precheck ran guards (539 passed, 76 warnings), dashboard JS, orchestrator dashboard, production build, 1,201 E2E tests and e2e node tests successfully. Vitest found the stale Desk touch-floor guard (fixed in the follow-up below) plus a separate `t1181-monitor-feed` failure in alert rule ownership. Alert files are protected / Claude-owned; that failure is handed back without changes. The final exact-SHA precheck result will be reported in the handoff message.

## 27 Oct session continuation — provisional, verification still running

Live reads and A04e checks below were in session, approximately 11:05–11:25 IST. They inspected the deployed app, not the new branch. The owner identified its web build as `49f47ed1` and decisions build as `e2d17931`. No live write action was used. The current branch is `codex/ui-handover-27-28`; develop through `14acda4a` was merged into it. Browser builds and the final precheck are reserved for after the market freeze. Follow-ups are scheduled for 16:00 IST on 27 and 28 Oct; production deployment remains unauthorised.

### Six-ticket Desk queue

| Ticket | Measured root / candidate | Verification so far |
|---|---|---|
| T-2082 | Live queue stock has `idea_status.status=SKIP` while its approval action is `OK`; the UI classified by action availability and ignored its displayed verdict. `sectionOf` now places the stamped Skip row in Watch only. Numeric R:R thresholds are not recalculated. Candidate `678830b4`. | Anonymised live-shaped fixture: old code fails lane assertion, new Vitest 2/2 passes. Four requested browser widths authored, not run yet. |
| T-2083 | `entryLaneView` explicitly used a zero-card cut for breakpoint `1366` or a missing breakpoint. It now retains the first three ordered rows; expanding reveals the rest. Candidate `36edea56` plus comment cleanup. | Old code fails two breakpoint cases; new Vitest 5/5 passes. Existing shared Desk test updated to the new first-three contract and passes. Browser cases pending. |
| T-2086 | Shell template wrapper sets both `overflow:hidden` and `overflow:clip`, while nested lists receive the constrained scroll area. Candidate `c98c8f2f` gives the shell one vertical scroll surface and lets template tracks grow with content. | Old shell contract fails, candidate unit check passes. Ten real routes × four requested viewports have browser scroll regressions authored. This shared-layout candidate requires the browser and existing layout regressions before review. |
| T-2084 | Below-entry copy was inferred solely from current price, independently of the trigger timestamp shown on the same row. Candidate `f2bc16ef` uses that same recorded trigger state: `Below entry now - wait for …` after triggering; pending triggers retain the not-triggered wording. | Old code fails the contradictory-copy case. New and existing T-2039 unit coverage: 5/5 passes. Browser cases pending. |
| T-2085 | Position dot follows alert tier only, so positive R without an alert has no green dot. Candidate `b450773e` plus follow-up maps existing R/verdict and T1/STOP_NEAR/critical events into the Desk's `ok/act/crit` tones; T1 chip is green. No new distance or money rule. | Red then green unit regressions, including critical precedence, stale/unknown R and server `good` verdict. Existing T-2009 coverage also passes. Browser cases compare against the app's colour tokens in both themes; pending execution. |
| T-2087 | The exact strings reported are assistive duplicates: the `Desk` h1 has intentional `srTitle` styling; `Critical: …` is emitted only into `global-alert-announcer`, an assertive screen-reader region. A04e visible Desk nav link is **55×44 CSS px**, `scrollWidth=clientWidth=55`. Hidden h1 is **1×1**, clip `rect(0,0,0,0)`. | No speculative duplicate visual title or announcement added. Two accessibility unit checks pass. Four-width visible title/critical-card regressions authored to distinguish actual clipping from screen-reader-only text. |

Focused verification after these changes: **29/29 Vitest cases** across eight relevant files and **42/42 existing Desk model/shared tests**. These results do not establish browser layout correctness. No production service has been deployed.

### Connected hardware and live A04e portrait coverage

ADB currently exposes only A04e `R9ZWC03M49H` (**384×723 CSS px**). M11 `R9ZR30E7APD` and owner OnePlus `c42ac2e` are unavailable for this pass. Windows detects laptop **1707×1067** and attached portrait display **1080×1920**; visual branch verification on those displays remains pending. The earlier Windows Computer Use attempt stopped because it could not establish the current browser URL; no desktop visual check is claimed from that attempt.

| A04e page / subview | Read-only detail views opened and explicitly closed | Scroll evidence / limits |
|---|---:|---|
| Dashboard | 16 | Touch-source scroll changes a scroll container; every measured vertical container reaches its exact bottom. |
| Desk initial My trades view | 8 KPI/Review/Watching views | No idea case selected in this sweep; initial view has no cards. Every individual idea case remains a separate pending check. |
| Trades Today / History | 0 / 0 | Owner-data privacy notice; no trade cards exposed. |
| Options NIFTY / BANKNIFTY / FINNIFTY | 15 / 15 / 15 | Touch-source scroll changes the page container; all measured vertical containers reach bottom. Includes card More views. |
| Charts | 6 | Both measured vertical containers reach bottom; the chart/Levels area is reachable. All timeframes and crowded-level usability still need a dedicated pass. |
| Backtest Families / Paper | 13 / 5 | Vertical containers reach bottom. |
| Backtest Tuning / Test a day / Run | 0 / 0 / 4 | Tuning and Run have scrollable content that reaches bottom. No run/submit action used. |
| AI | 13 | Vertical container reaches bottom. |

This is **110 opened detail views**, including KPI, card-title and More views, with no failed explicit close among those attempts. Portrait outside-tap closure was not included in this sweep and is not claimed. Landscape, light-theme, remaining nested tabs, individual Desk cases, owner phone and M11 checks are still pending. The DOM scanner now excludes intentionally clipped screen-reader text. It found no `undefined` or `NaN` in this sweep. Freshness/price update continuity was not measured by a timed comparison in this pass.

Additional candidates requiring element-level confirmation: Options expiry warning measures **798px scroll width inside 347px**; context detail lines also clip (for example **199px inside 160px**). These are provisional DOM findings until the visible element and its drawer are checked; screen-reader/help text is not automatically treated as a defect. Scratch DOM measurements were used; no screenshot is claimed for these new rows.

### A04e landscape continuation — incomplete

The seven completed route/subview checks were Dashboard, Desk, Trades Today, Trades History, and Options NIFTY/BANKNIFTY/FINNIFTY at **781×304 CSS px**. Dashboard and all three Options views had **zero vertical page scrollers**; Desk had only its inner list. This confirms the shared T-2086/T-2078 root during the session. All 41 detail-view attempts in those completed routes explicitly closed; outside taps closed 34 and left 7 open. Some open More/case drawers put the close control at **y=-8.13 or -18.13**, so it was partly offscreen. The exceptions need a focused check against intentional typed-text/selection retention before assigning a separate outside-close defect.

The run then stopped with a 30-second `Runtime.evaluate` timeout on Charts. The phone remained awake, but even a later simple state read did not complete; no later landscape route or case is claimed as verified. Only the owned waiting diagnostic process was stopped. Portrait lock (the setting observed at the start of this pass) was restored. The temporary JSON measurement files are retained only until the after-close continuation has incorporated the useful evidence, then must be deleted.

T-2086 now also bounds drawers to the measured visible shell content area, so natural page height cannot put a drawer head above the viewport. This adds no guessed header/rail dimensions. Candidate follow-up `64689c42`: **42/42 Shell unit cases and 1/1 scroll contract case pass**. A four-viewport browser case specifically opens a detail below the fold and checks close visibility and bottom reachability; execution is pending after the freeze.

Follow-up `509929d0` makes selecting a Desk row below the fold reveal its case by moving only the shell content scroll position. This retains the previous visible-case behaviour while the list now grows with the page; it avoids `scrollIntoView` panning clipped outer ancestors. The ticket changes three production files in total: Shell.jsx, Shell.module.css and DeskApp.jsx. Existing React Desk/part-B checks plus Shell and scroll contract checks pass **57/57**. Across the focused runs there are **85 distinct passing Vitest cases and 42 passing existing Node model cases**. Browser execution and final precheck remain pending; the branch is not ready for release. The laptop Chrome browser connector is also unavailable, so no desktop visual verification is claimed from the connector attempt.



## 27 Oct in-session continuation and 28 Oct release preparation

Phone testing was paused at the owner's request on 28 Oct. Coverage below is evidence of completed checks, not a claim that every action, palette or orientation passed. Live app interaction remained read-only; no Approve, Skip, Sync, acknowledgement, broker action or Kite login was used.

### OWNER — OnePlus CPH2551 (c42ac2e)

In-session dark portrait sweep: 27 Oct 14:19–14:21 IST, 698×616 CSS px, DPR3.25, visual viewport scale1. Initial theme override absent and initial rotation free. The saved sweep contains25 route/subview records and198 detail-opener records. Some controls were unreachable or navigated rather than opening;198 is not a successful-open count. Dashboard/card data also hydrates after initial navigation, so an initial zero-card count does not prove an empty page. No light/landscape completion is claimed. The phone was absent from ADB during the later candidate verification.

| Owner page/subview | Recorded opener attempts | Measured finding | Severity / disposition | Screenshot |
|---|---:|---|---|---|
| System overview |17|9 recorded drawer close controls above visible viewport|P1; T2086 candidate, not signed off|DOM only|
| System checks/settings/accounts/jobs |0 each|Routes inspected; no successful card-detail coverage established|Coverage limit|None|
| System storage |4|Detail attempts recorded; no final candidate owner verification|Coverage limit|None|
| News headlines/world/knowledge |12/9/10|4/1/1 close controls offscreen respectively|P1; same T2086 root|DOM only|
| Holdings/Portfolio |12|Market value figure10px; quote-age line10px|P2; font finding remains open|DOM only|
| Dashboard |16|Heatmap numeric legend11px; plan timestamps10px;8 close controls offscreen|P2 figures; P1 close reachability|DOM only|
| Desk initial view |8|KPI/Review/Watching attempts; does not cover every owner position case|Coverage limit|None|
| Trades Today |12|Contract/status line220px scrollWidth inside203px clientWidth;6 close controls offscreen|P2 clipping; P1 close reachability|DOM only|
| Trades History |12|History detail379px inside41px;6 close controls offscreen|P2 clipping; T2047 candidate needs real owner retest|DOM only|
| Options NIFTY/BANKNIFTY/FINNIFTY |15 each|Context190–198px inside137px; expiry warning759px inside660px; each8 close controls offscreen|P2 clipping; P1 close reachability|DOM only|
| Charts |6|No clipped text in inspected body; full settings/timeframe combinations not established|Coverage limit|None|
| Backtest Families/Paper |13/5|Families6 close controls offscreen; Paper timestamp11.6667px|P1 close; P2 figure font|DOM only|
| Backtest Tuning/Test a day/Run |0/0/4|Run2 close controls offscreen; no submit/run actions used|P1 close; partial coverage|DOM only|
| AI |13|4 close controls offscreen|P1; same T2086 root|DOM only|

### A04e in-session individual Desk cases

27 Oct13:55–14:15 IST,384×723, dark. Combined live cohort95:94 cases selected by verified native touch and1 row left the live feed.956 detail views opened, with2 additional native taps failing to open within the observation window. The scanner found no clipped figures, figures below12px, `undefined` or `NaN` in the inspected case/detail bodies; measured scroll containers reached bottom. This is not proof of every possible state.

A native Idea opener at y653,h44 opened a drawer whose close control was y−271.73; predecessors measured y−663.7 and−1140. Only actual auto/scroll ancestors were scrolled in this corrected harness, so this independently confirms the original T2086 drawer placement problem. Three stock Skip rows remained in Ready on the undeployed live build. Tester showed7 navigation pages and0 owner-position rows; Trades remained private.

Live UI quote update samples:13:58:42 IST NIFTY22693.70,fresh4s;14:00:13 IST NIFTY22697.20,fresh12s. Other displayed index quotes changed too. This demonstrates in-session updates, not full source provenance for every displayed figure.

### After-close localhost candidate (cb056c29)

Only the dev web service was rebuilt through the unchanged official runner. `/api/shell/machine` reported buildcb056c29, roledev, accessowner. Local smoke passed10 pages and its official probe. The dev profile exposes owner pages even on tester hardware; it must not be counted as a tester-privacy check. Missing quotes are explicitly unavailable/dev-no-Kite; no login was attempted. Production had rested at17:12 IST on27 Oct and only dev containers were running.

A04e dark portrait:17 route/subview records,113 successfully inspected detail bodies, plus unreachable/unopened controls recorded separately. Backtest Run had4/4 detail openers and reachable close controls. All inspected opened drawer close controls were reachable in this sweep, but outside closure and later header panning remain unresolved. Horizontal KPI rails and late hydration make the sweep incomplete.

| Device/page | Candidate measurement | Severity / next action | Screenshot name (temporary, not retained artifact) |
|---|---|---|---|
| A04e Dashboard |Cards start atx24,width336; neighboring single-column card gaps8px. Heights vary120–1712.73px because heatmap content is long.|No exterior gap defect in this column; desktop packing is separate T2094|mm-candidate-a04e-dashboard.png|
| A04e Dashboard |Heatmap title116px inside90px; numeric legend11px; recap timestamp10px|P2; unresolved, shared typography/card-content review|same|
| A04e Charts |Instruction359px inside343px; six44px switches wrap into two rows before picker/plot|P2; crowding not resolved|mm-candidate-a04e-chart.png|
| A04e Backtest |Unavailable-cache message598px inside347px|P2; unresolved copy wrapping|DOM only|
| A04e Options |Context358px inside201px; related line318px inside259px; BANK breadth520px inside203px|P2; unresolved text wrapping|DOM only|
| A04e Desk |Unavailable option-feed explanation1133px inside367px|P2; unresolved text wrapping|DOM only|
| A04e News |Headline scrollHeight55px inside36px; publisher43px inside34px|P2; verify intended summary vs full drawer|DOM only|
| A04e Portfolio |Unavailable holdings message649px inside347px|P2; unresolved wrapping|DOM only|
| M11 Dashboard |411×743: shell client563,total3777,scrollTop3213.71 reaches bottom; inspected close y140,h44|Page scroll/close improved, not full sign-off|mm-m11-candidate-current.png|
| M11 header/Trades |HTMLscrollTop56; bodyheight799.43 vsinner743; header y−56,h88; native screenshot confirms main nav offscreen|P1; header/root panning unresolved|mm-m11-native-current.png|
| M11 Desk drawer |Raw INSIGHT_UNREACHABLE and NO_CONTEXT_YET visible|P2; plain-language copy remains open|mm-m11-candidate-current.png|
| External Chrome1080×1920 Dashboard |Native visual check: natural-height candidate reduces total tall canvas, but unavailable-data cards still stretch and leave large internal blanks|P2; T2094 handed to Claude for shared card packing|Native screenshot observation only|

External Chrome was inspected using the computer-use skill after its existing window became accessible. Browser DOM connector remained unavailable. No complete laptop/external-display all-page action pass, browser-zoom matrix, candidate owner-phone pass, or all-orientation/palette pass is claimed. Separate Chrome audit-window launch had earlier been rejected by automatic approval review as blocked by policy; it was not retried through another launch mechanism.

### Release evidence and blockers (28 Oct)

Initial exact cb056c29 checks:1601 Vitest passed; production build passed;539 guard tests passed across48 manifest entries. Full client browser precheck FAILED:1226 passed,55 failed (1212/54 non-timing;14/1 timing). These failures prevent release sign-off. Controlled live-base49f47ed1 comparison found two chase-warning test failures already present in that base; other listed regressions require correction, not assertion removal.

T2086 follow-up019cb0e3 fixes fixed-drawer percentage width: viewport-relative45% had added125.9875px at1366 because of the280px rail. Widths now derive from measured page width and generated layout percentages;47 Shell unit cases pass. Subsequent bounded-desktop work preserves the established card-fit contract; its final results are recorded in the later ticket notes.

T2082/e60a78eb,T2083/c68e777e,T2084/e1f3d705 correct phone fixture setup to open Ideas before waiting for visible idea rows. All unchanged lane/preview/trigger assertions pass at384×800 coarse,1197×900,1366×768,1920×1080:12/12 browser cases.

Official deployment attempt `mm.ps1 hotfix019cb0e3 web` was REFUSED:2 services(decisions,web) relative to recorded last-good e2d17931. No production deployment occurred. In addition to preserving that live decisions commit in the release ancestry, the required mia/tests node regression file is classified as decisions by the unchanged lane. T2095 records this release blocker for Claude. Protected runner/config/test guards were not changed, and no tests were removed to fit the lane. The bundle is not ready for a success handover until its exact-SHA checks pass and an authorized release lane accepts it.


### Checked follow-ups prepared on 28 Oct before the freeze

T2086/17200695 retains bounded desktop card tracks, prevents flex shrinking of the page canvas when long neighboring content appears, and uses overflow:clip on non-user shell ancestors so focus cannot pan hidden containers. Phone page height remains natural. It changes no shared layout configuration. Existing components, News, quick-view, Holdings fit and heatmap assertions plus all48 new scrolling cases pass:77/77 browser cases;47 unit cases pass. Tests use actual long read-only content, fixed clocks and behavioral geometry, without forced clicks, retries or sleeps.

T2096/e912a869 fixes the two baseline chase-test assumptions by observing the real chip/disclosure state and opening extra warnings when folded. All exact money/tone/age/advisory assertions remain. Full t1607 suites32/32 pass. The Charts scrolling regression now inspects the common #shell-content surface while retaining plot/Levels reachability and horizontal-overflow assertions, matching T2086's explicitly requested scroll owner.

Merge48afcafb preserves already-live decisions e2d17931 in release ancestry; backend files exactly match that recorded live version. No backend was deployed. Remaining unchanged hotfix classification blocker: the required mia/tests regression file belongs to decisions, while this bundle also changes web. T2095 remains a Claude handback; T2094 covers independent content-sized desktop card packing. Initial failed precheck results remain disclosed above. The next exact-SHA full client precheck is required before any readiness claim.

Canonical patch commits: T2047 baa66d1c; T2076 83d8712b; T2082 f4163c5e + e60a78eb; T2083 593d7ccf + c68e777e; T2084 8356cc20 + e1f3d705; T2085 c59ba240; T2086 a774ec3e + 019cb0e3 + 17200695; T2087 b76f2b4c; T2088 cb056c29; T2096 e912a869. Tickets are IN REVIEW with implementation SHAs; the release bundle's final checks and production deployment remain separate pending work.
