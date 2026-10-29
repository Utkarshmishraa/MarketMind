# Owner requests - live check, 29 Oct 2026 (03:15-03:30 IST, market closed)

Live app http://127.0.0.1:4000, build 776ac4f2, owner Chrome (Claude in Chrome), read-only (no Approve/Skip/Sync/write clicks, no Kite).

Method: the Chrome window would not resize (viewport stayed 1897x935), so every size was measured inside a same-origin
iframe sized exactly to the viewport (1366x768, 384x800, 1920x1080, 800x384); CSS media queries apply, a phone user
agent/touch is not emulated. Measurements are DOM (getBoundingClientRect, scrollHeight/clientHeight, computed styles).
Off-market: no idea cards and no alerts existed, so items 9, 10 and part of 12 could not be seen live.

Result: **5 PASS, 14 FAIL, 4 PARTLY, 2 not testable off-market.** No console errors on Dashboard, Desk, Trades,
Options, Charts, News, Backtest, System.

| # | Request | 1366x768 | 384x800 | 1920x1080 | Evidence | Ticket |
|---|---|---|---|---|---|---|
| 1 | Click outside an open modal/drawer closes it | PASS | n/t | n/t | Morning brief "more" opened `aside.ui-drawer`; pointer/mouse/click at (200,400) on the page closed it (0 open drawers after). | - |
| 2 | Drawers show readable KPI tiles, not raw data; not oversized | FAIL | n/t | n/t | Morning brief, NIFTY plan, Evening recap, NIFTY 50 today drawers are all 489x732 (full height) even for 3-line content ("NIFTY 50 today"); 0 KPI tiles; raw "KITE_CLOSED", "as of UNAVAILABLE (session date 2026-10-28; close time not recorded)". | T-1943 |
| 3 | Morning brief and NIFTY plan do not repeat details | FAIL | - | - | Both cards show "Bias · Trend up · Orchestrator regime snapshot · as of 28 Oct 15:14 IST". | T-1944 |
| 4 | Heatmap fresh at open; tiles readable (symbol + % change, >= 12 px, >= 44 px on phone) | FAIL | FAIL | FAIL | 50 tiles show symbol + price ("LT ₹3,801.30"), 0/50 show % change. Font 12-13 px OK. Phone tiles 150x28 px (< 44). Fresh-at-open not verifiable off-market (footer "last close · Wed 28 Oct"). | T-2120 |
| 5 | Backtest banner honest | PARTLY | - | - | Desk: "⚠ Backtest results from 28 Oct · not current"; Backtest page: "Results through 28 Oct · older rules". 28 Oct is the last session; the Desk banner gives no reason (older rules) and reads as stale data. | T-2079 |
| 6 | TEST data shows records | FAIL | - | - | TEST data pressed: every lane 0, lane head "WATCH ONLY · CHOOSE A RECORDED SESSION ON BACKTEST · TEST A DAY 0". | T-1946 |
| 7 | Charts: levels marked automatically; 15-minute default | FAIL | FAIL | - | Levels PASS: ORH/ORL, Swing H/L, 52W L labels drawn on the underlying chart. Default timeframe is 5m (select value `5minute`, no stored preference; `derive.js` default `timeframe = '5minute'`). | T-1947 |
| 8 | Desk: Options and Stocks (equity) separate | PASS | PASS | - | h2 "Options 3" and h2 "Stocks (equity) 0". | - |
| 9 | Desk: newest alert on top, trigger time on cards | n/t | n/t | n/t | 0 idea cards in Live, Review, Watching and TEST data off-market. | - |
| 10 | Ready to take / Watch only lanes; no Approve on watch | n/t | n/t | n/t | Lanes READY TO TAKE 0, WATCH ONLY 0; 0 Approve buttons on the page. | - |
| 11 | Legend colours green/orange where earned | FAIL | - | - | No legend element on the Desk. Row borders grey rgb(43,51,64) for NIFTY 22500 CE +1.12 R (in profit) and NIFTY 22700 CE −0.75 R (418.75 vs stop 400.65, 4 % away); only the R number is coloured. | T-2085 |
| 12 | Alert box: snooze, dismiss, clear all; closed-position alerts gone | PARTLY | PARTLY | PARTLY | 0 alerts, so controls not visible; the live build contains them (AlertBox.jsx T-2037 snooze/dismiss/"Clear all"). No alert of a closed position seen. | - |
| 13 | Expiry-aware exits for a carried monthly option | PASS | PASS | - | Trades: "Carried position: no 15:15 exit", "Monthly expiry 23 Nov · 17 sessions left", "Holding cost ≈ ₹441 per lot per day"; same line on Desk rows. | - |
| 14 | Profit levels per lot in Targets & stop | PASS | - | - | Trades "Targets & stop" table has a Per lot column (T1 43.05: +10,900 position, +5,450 per lot). | - |
| 15 | Every lane/section folds and remembers | FAIL | FAIL | - | Desk 1366: only FINISHED has aria-expanded; "My trades" lane head and the Options / Stocks h2 are not clickable. Desk 384: 0 fold controls. Trades: no fold. (Charts page lanes do fold.) | T-2114 |
| 16 | Cards as tall as content, side by side, reorderable | FAIL | - | FAIL | Desk detail cards fixed 327x102 px: "Market context" ("Context: not available") stretched, "My trade" text clipped ("22.40, market closed (last…"); no draggable/handle; trade list one column of 378x193 rows. | T-2115 |
| 17 | Right alerts rail CLOSED by default, opens from icon with count | FAIL | PASS | FAIL | 1366: rail open, 280 px wide at x=1086; 1920: 320 px; no localStorage key holds it open. 384: collapsed bottom bar "ALERTS 0 · Open 3 · risk not known". | T-2116 |
| 18 | Indices as a thin scrolling strip under the header, not in the rail | FAIL | PASS | FAIL | Desktop: NIFTY 50 / BANK NIFTY / FIN NIFTY / MIDCAP / India VIX rows inside the right rail; no strip. 384: `Shell_mkt` fixed strip y=88, h=28, scrollWidth 1358. | T-2116 |
| 19 | Left menu compact, important info not pushed down | PARTLY | - | - | No left nav (top nav). Desk left list: 193 px per trade with long orange holding-cost text; "Stocks (equity)" heading at y=930, below the 768 fold. | - |
| 20 | Phone chart fills width, reasons fold; timeframe change + scroll keeps page working | PARTLY | PARTLY | - | 384: chart canvas spans x 31-341 (310 of 384 px, 81 %). 5m→15m switch: page still scrolls to bottom and back, 0 horizontal overflow. Reasons are ⓘ disclosures (collapsed). | T-2118 |
| 21 | Page scroll works on every page | FAIL | PASS | FAIL | 1366: shell content clientHeight = scrollHeight = 732 on every page, while card bodies clip text: Dashboard 74 clipped / 50 below viewport, Desk 23, Trades 22, Options 28, Charts 72, System 85. 1920: Dashboard 66, System 29, Charts 31. 384: every page scrolls to bottom. /holdings is a 404 page; /ai opens System · AI. | T-2141 |
| 22 | My day net equal on Dashboard, Trades, Desk, with as-of time | FAIL | - | - | Dashboard "My day, net: Not available", Trades "Net today: Not available" (no as-of time), Desk has no net KPI at all. | T-2113 |
| 23 | One stop per position on Desk, Trades, Chart | FAIL | - | - | RELIANCE NOV 1200 CE: Trades shows "MIA's rule stop ₹33.90", "Stop 38.15 (MIA rule)", "Stop at entry 33.90" and a "My stop" field; Desk SL 38.15; Chart "To your stop 15.75 past" (38.15). | T-2050 |
| 24 | System: Data collection card; restart button for service-down alerts | PASS | - | - | "Data collection" card present. No service down, so no button visible; the live build carries `ServiceRestartControl` in AlertBox (ab6b4916, ancestor of 776ac4f2). | - |
| 25 | Phone landscape 800x384 readable, no desktop rows | FAIL | (800x384) | - | Desktop layout kept: rail 280 px, content height 296 px, Dashboard does not scroll (296/296) with 114 clipped text nodes, min font 10 px, heatmap hidden. | T-2078 |

## Also seen
- Raw code on Dashboard: "KITE_CLOSED" and "as of UNAVAILABLE" in Morning brief key levels (T-1949 covers it).
- Evening recap "Biggest mover KPITTECH · 2.328 R" (3 decimals).
- Trades RELIANCE: "STOP REACHED" with the stop (38.15) above entry (32.15), yet "If the price falls to MIA rule stop ₹38.15, the loss is not known" while the table shows +6,000 at that stop.
- KPI "+1" badges ("1 more in this drawer") read like a change value.
- No console errors on any page; no "undefined" / "NaN" text.
