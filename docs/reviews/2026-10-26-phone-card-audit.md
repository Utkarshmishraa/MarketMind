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

## OnePlus CPH2551 — owner — partial observation only

| Page / view | Element | Finding and measurement | Screenshot name | Severity |
|---|---|---|---|---|
| Desk / selected idea detail | SHREECEM option card | DOM text showed the full option contract title and entry, stop, T1/T2/T3, P&L per lot, status, and events. The phone then became unavailable while locked. No geometry/screenshot or other page checks were completed. | No retained screenshot | Incomplete |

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

## Coverage limits

The two fully audited connected phones were A04e and M11, both showing tester access. The requested OnePlus owner phone was unavailable after the partial Desk inspection, so owner-only News, Holdings, System, full page/card detail coverage, and a true owner-vs-tester comparison remain incomplete. Dashboard Movers and Desk Review/Watching were not opened; not all chart timeframes were exercised; individual detail drawers were not opened for every card; light theme was not checked. Screenshot files were temporary and removed after recording their names.

