# T-529 live-data UI audit (step 1, read-only)

Date: 9 Oct 2026, 11:54-12:05 IST, market live. Reviewer: Claude UX review agent. Ticket: T-529 in `docs/BOARD.md`.

How it was done:
- Headless Chromium (repo Playwright, `mia/athena/app/client/node_modules/playwright`) at 1366x768 and 1920x1080 against
  the live machine: desk on :8001, Athena client on :3000, Tracker on :8002.
- Every non-GET request was aborted in the browser, so nothing could write. No Approve, Reject, ack or keyboard shortcut was
  used. The only clicks selected a trade in the Personal trades v2 list, which is read-only.
- DOM metrics were collected per page: text under 13 px, elements clipped by `overflow:hidden` or an ellipsis, document
  height, and horizontal scroll.
- Screenshots are in `docs/designs/screens/2026-10-09-t529-audit/` as `<page>-<width>.png` and `-full.png`. **They show
  personal P&L and must not be git-added.**

What was live: the desk on :8001 runs `main` (T-509 fonts e73a1da and T-520 three regions 8af273a are deployed). T-525
(5590e58) and T-527 (de7dd8f) are on develop only, so the live watchlist cards are the T-520 version (see the T-525
section at the end).

Severity: **HIGH** = information hidden, wrong or misleading; **MED** = readable with effort or layout breaks the
grid; **LOW** = polish. Lane: **CSS** = CSS only (hotfix lane OK); **LOGIC** = JS, JSX, markup or config change (after
15:45).

## Pages covered

| Page | URL | Live data | Screens |
|---|---|---|---|
| Desk v2 (direct) | http://localhost:8001/dashboard?desk=v2 | ideas, my trades, watchlist, case file | `desk-v2-1366/1920` |
| Desk inside the Athena frame | http://localhost:3000/orchestrator | the same | `orchestrator-frame-1366/1920` |
| Personal trades v1 (default) | http://localhost:3000/personal-trades?pt=v1 | open positions, KPIs | `personal-trades-v1-1366/1920` |
| Personal trades v2 + trade file | http://localhost:3000/personal-trades?pt=v2 | trade list, trade file, ladder | `personal-trades-v2-*`, `trade-file-open-v2-*`, `trade-file-open-position-v2-*` |
| Portfolio | http://localhost:3000/portfolio | holdings (imported), Kite holdings note | `portfolio-1366/1920` |
| Dashboard v1 (default) | http://localhost:3000/dashboard?dash=v1 | indices, heatmap, movers, research | `dashboard-v1-1366/1920` |
| Dashboard v2 | http://localhost:3000/dashboard?dash=v2 | indices, heatmap, your day, from the desk | `dashboard-v2-1366/1920` |
| Market insight v2 (default since 9 Oct) | http://localhost:3000/market-insight?mi=v2 | spot, PCR, OI by strike | `market-insight-v2-1366/1920` |
| F&O analytics | http://localhost:3000/fno/analytics | none (404) | `fno-analytics-1366/1920` |
| Tracker | http://localhost:8002/ | API only: `/` is JSON 404, `/docs` is Swagger. No UI to audit | `tracker-8002-*` |

There is no separate positions page. Open positions live in Personal trades (v1 table, v2 list and trade file) and in the
desk's "My trades · open" lane. Portfolio shows only imported holdings.

---

## 1. Desk v2: http://localhost:8001/dashboard?desk=v2

Screens: `desk-v2-1366.png`, `desk-v2-1366-full.png`, `desk-v2-1920.png`, `desk-v2-1920-full.png` (taken after a 35 s
wait; a first pass at 12 s still showed every lane as "Loading...").

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| D1 | HIGH | **Watchlist cards do not label the price they show.** The title is an option contract (e.g. "UJJIVANSFB OCT 62 PE") but the mono line shows `₹61.50`, which is the **underlying** spot, next to "0.24% (₹0.15) beyond". The option premium is not on the card. A beginner reads ₹61.50 as the PE premium. | `desk-watch.js` card build (`.dw-trig` / mono line), live build | Fixed on develop by T-525 (5590e58), which labels "Underlying (stock)" and "Premium" on separate lines. Deploy it after 15:45. | LOGIC |
| D2 | HIGH | **Watchlist cards have no levels.** No stop, T1/T2/T3 or invalidation, only the trigger level and the distance. That does not meet the user's "targets on the other side" request. | `desk-watch.js` live build | T-525 adds Stop and Target 1 only. T2/T3 and invalidation are still missing; see the spec in section 9. | LOGIC |
| D3 | HIGH | **Watchlist text is clipped on every card at 1920.** The trigger sentence ends in "..." (`span.dw-trig`, 12 cards). The mono distance line is cut mid-token ("0 s c", "0 s olc"). The "Check:" line wraps to 2 lines and only fits by luck. | `desk-watch.css` `#desk-v2.dv-3col .dw-trig { white-space: nowrap }`, `.dw-rtop > * { max-height: 18px; overflow: hidden }` | Two-column card (section 9). Give the distance or age its own right-aligned cell instead of a run-on mono string. | CSS (layout); text split is LOGIC |
| D4 | HIGH | **At 1366x768 the watchlist is collapsed by default.** Only a one-line header shows ("Watchlist 12 Entry window ... Check the price yourself..." with an ellipsis). The 12 approaching ideas are hidden while about 120 px beside it holds the "F&O today" notice. | `desk-watch.js:160` `collapsed = savedCollapsed === null ? shortScreen() : savedCollapsed` | Show it expanded with one row of cards plus "+N more", or move the F&O-today notice into the rail so the watchlist gets the width. | LOGIC |
| D5 | HIGH | **Inside the Athena frame (1366) the desk loses about 200 px** to the shell header plus the desk strip. The ideas list shows 3 rows and the case file shows only step 1. Two session/Kite/SHADOW strips repeat the same facts. | `app/orchestrator/page.jsx` (frame) + `desk-v2.css .dv-strip` | In the frame, hide the shell's second status row (or the desk's duplicate pills) and make the frame fill `100vh - shell`. | CSS (hide duplicate row); frame height is LOGIC |
| D6 | MED | **Lane rows truncate the key facts.** "My trades": `1 lot · opened 11:51 · LTP 154.70 · ...` with no average price, stop, target or R. "To approve": `11:44 · E 8.40 · SL 6.75 · T1 9.60 · no live qu...` and the name "HINDPETRO OCT 325 PE · ex...". 34 `.dv-rsub`/`.dv-rname` elements are clipped at 1366 and 30 at 1920. | `desk-v2.css:100-101` `.dv-rname`, `.dv-rsub { white-space: nowrap; text-overflow: ellipsis }`; fixed `--dv-row: 52px` | Put the levels (E / SL / T1) in a right-aligned mini-column under the R:R tag (`.dv-rside`), drop "exp 27th Oct" from the name (it is in the case file), and allow 2 sub-lines (row 64 px). | CSS mostly; row height affects the CLS test (LOGIC test update) |
| D7 | MED | **Context and bias chips are cut to a few letters at 1366** ("NIF...", "NIFTY ...· Checks: 2 failed (QUOTE_FRESH, ..."). | `desk-v2.css:313 .dv-ctxtext`; `desk-watch.css .dw-slot { max-width: 52% }`, `.dw-chiptext` | Give the context/bias line its own row at 1366 or below 1600 (`flex-basis: 100%`) and move the sound controls to the right. | CSS |
| D8 | MED | **The status strip wraps to 2 rows at 1920** ("Tour" and "?" drop to row 2) once the long "Daily budget used UNAVAILABLE: no stop set on ..." pill is present. That breaks the T-389.4 "one row at 1600+" promise. | `desk-v2.css` `@media (min-width:1600px) .dv-strip > * { flex-shrink: 0 }` | Cap the budget pill (`max-width: 28ch; text-overflow: ellipsis`, full text in title) or move it below the strip. | CSS |
| D9 | MED | **First paint shows "Loading... (waiting for the first Orchestrator answer)" in all three lanes for more than 12 s.** `/monitor?mode=live` took 2.4 s when timed alone. | `desk-poll.js` first cycle, `/api/orchestrator/monitor` | Separate ticket: render lanes as each source arrives, and profile the first-cycle fan-out (related to the T-526 load issue). | LOGIC |
| D10 | MED | **1366: the case file is cut at the bottom** (step 4 "Risk and size" half visible) and the document is 965 px tall in a 768 px viewport, so the page itself scrolls under a layout meant to be fixed. | `desk-v2.css .dv-desk` / `.dv-casebody` heights | Find the element pushing the body to 965 px (the rail notice) and contain it with `min-height: 0; overflow: auto`. | CSS |
| D11 | LOW | 130 `.dv-tag` labels (BLOCKED, HOLD, PICK, OBSERVED) and the key hints are 12 px; strip quotes are 11-11.5 px at 1600+. This is within the T-509 caption floor but below the 13 px body ask. | `desk-v2.css .dv-tag`, strip media query | 13 px for `.dv-tag`; keep the strip exception as documented. | CSS |
| D12 | LOW | The AI assistant input placeholder is cut ("Ask the AI about this row or toda"). | `desk-ai.js` panel input | Shorter placeholder: "Ask about this row or today". | LOGIC (string) |

Pattern check (details left, levels right):
- Watch cards (live): **no**. There is no levels column.
- Lane rows: **partly**. The R:R tag and status sit on the right, but the levels are inline in the truncated sub-line on the left.
- Case file: levels are in step 4 and the key-value list, not in a side column.

## 2. Personal trades v1 (default): http://localhost:3000/personal-trades?pt=v1

Screens: `personal-trades-v1-1366.png`, `personal-trades-v1-1920.png`.

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| P1 | MED | **KPI tiles have uneven heights and leave an orphan.** "Given back from ..." has a clipped title and a 5-line body, so the whole row stretches to its height. At 1366 "Max drawdown" wraps alone onto row 2. "This Month:" is a bare label floating in a tile-sized gap. | `components/personal/KpiStrip.jsx` + its CSS | Two labelled groups ("Today" / "This month") each with `grid-template-columns: repeat(auto-fit, minmax(150px,1fr))`; clamp the subtext to 2 lines with the full text in a title. | CSS |
| P2 | MED | **Open-positions table: "T2" (right-aligned) and "VERDICT" (left-aligned) collide** at 1920 ("10.00 HOLD", and "— —" on the no-stop row). | `components/personal/OpenPositionsTable.jsx` header/cell alignment | Add `padding-left: 16px` on the Verdict column, or centre Verdict and Size. | CSS |
| P3 | MED | **Missing fields in the positions table:** no R (open R), no T3, no invalidation. LTP is not labelled as premium for options, and the underlying price is absent. | `OpenPositionsTable.jsx` | Add an "R now" column. Rename "LTP" to "LTP (premium)" for options with the underlying in the expand row. Add T3 and invalidation when the levels exist. | LOGIC |
| P4 | LOW | "Try the new Personal trades layout" is a 12 px default-blue link half under the border line at the top. | `components/personal-v2/PersonalTradesSwitch.jsx:17` | Restyle as a token-coloured pill button with margin. | CSS |
| P5 | LOW | The row expand (▸) could not be opened by the audit script: the first matching `<td>` is not visible (a duplicate hidden table?). Check for an invisible duplicate row in the DOM. | `OpenPositionsTable.jsx` | Verify; remove the hidden duplicate if it exists. | LOGIC |

Pattern: a table, with instrument, side, qty, avg, LTP and P&L on the left and SL / T1 / T2 on the right. It is **close in
spirit**, but it is not cards and lacks R, T3 and invalidation.

## 3. Personal trades v2 and trade file: http://localhost:3000/personal-trades?pt=v2

Screens: `personal-trades-v2-1366/1920.png`, `trade-file-open-v2-1366(-scrolled)/1920.png` (closed FEDERALBNK),
`trade-file-open-position-v2-1366/1920.png` (open NIFTY 22550 PE).

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| V1 | HIGH | **At 1366x768 the first screen shows almost no trade detail.** The summary band takes about 270 px and the tabs, filters and date pickers about 200 px, so one list card and only the first two key cards of the trade file are visible. The rest sits behind **two nested scrollers** (`.root` 607/2222 px and `.list` 518/6722 px). | `PersonalTradesV2.module.css` `.list { max-height: calc(100vh - 250px); min-height: 420px }`, summary band, filter block | Compress the summary into one row of 6 KPI cells (label above value, sub-text in a tooltip) at 1366. Put the date range behind a "Range" chip. One scroller: make `.grid` `height: calc(100vh - header)` and scroll the list and the file independently, not the page as well. | CSS |
| V2 | MED | **At 1366 the price ladder drops below the key cards** (`.sumGrid` is two columns only from 1500 px), so the "levels on the right" pattern is lost on the laptop. The right column (Events, Charges) ends early, leaving a tall empty strip. | `PersonalTradesV2.module.css:142,177` | Lower the breakpoint to 1280 px with `minmax(0,1fr) minmax(280px, 340px)` and move Charges under the ladder, so the side column is levels then events then charges. | CSS |
| V3 | MED | **List cards for open trades do not show the levels:** "BUY · 1 lot · LTP 152.60 · +0.17 trade R". There is no average price, stop or T1. The default selection is a closed trade even when a trade is open. | `PersonalTradesV2.jsx` list row (`.row`) | Card spec (section 9): a right cell with Stop / T1. Select the first OPEN trade by default. | LOGIC |
| V4 | MED | **The header "Open P&L +₹578.50 · 1 open" disagreed with the trade file "open profit ₹143.00"** for the only open trade, in the same screenshot (12:05). It may be a timing or basis difference (Kite net vs average), but the user sees two numbers. | Summary band vs `TradeFile.jsx` | Separate data ticket: state the basis on both, or use one source. | LOGIC |
| V5 | LOW | "NOW ₹ 152.60 · Kite 12:04" is the option premium but is not labelled as premium; the underlying NIFTY spot is not shown in the trade file. | `TradeFile.jsx` key cards | Label "Premium now ₹"; add "NIFTY spot" as a muted line. | LOGIC |
| V6 | LOW | The 1920 summary band has a wide empty gap between "Trades today" and the "fills synced" chip, and its chips (Prices, Reconcile, Sync now, Learn, Tour) sit on a second line. | summary band | Put the chips on the same baseline, right-aligned. | CSS |

Pattern: the **trade file at 1920 is the closest page to the request**. Key cards (entry, now, stop, target, P&L, R) sit
on the left and the price ladder (T2, T1, now, entry, stop) on the right. It lacks T3 and invalidation, and at 1366 it
stacks (V2).

## 4. Portfolio: http://localhost:3000/portfolio

Screens: `portfolio-1366/1920.png`.

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| F1 | HIGH | **The header status contradicts every other page.** It shows red "UNVERIFIED · no new alerts · the exchange calendar (Orchestrator session mode) could not be read", "quote age UNAVAILABLE" and "mode not reported", while the other pages loaded at the same minute show IN SESSION, quotes 9-13 s and SHADOW. | shell status provider on `/portfolio` (`app/portfolio/page.jsx` or the layout's status fetch) | Separate ticket: the Portfolio route does not get the session/mode feed (wrong base URL or the page opts out). | LOGIC |
| F2 | MED | "Kite holdings available (1)" is reported but the table is empty: the Kite holding is never shown and the user must import a CSV. | `app/portfolio/page.jsx` | Show the Kite holding read-only, labelled "from Kite", above the imported list. | LOGIC |
| F3 | LOW | The empty-state "Supported columns" is a long `code` run that wraps over 3 lines in the centre. | portfolio empty state | Render as a short list. | CSS |

No position cards on this page, so the pattern does not apply.

## 5. Dashboard v2: http://localhost:3000/dashboard?dash=v2 (v1 is the default: `?dash=v1`)

Screens: `dashboard-v2-1366/1920.png`, `dashboard-v1-1366/1920.png`.

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| B1 | HIGH | **1366: the Indices table is clipped horizontally.** The "Day range" column shows as "Da" behind `.scrollX`, and index names wrap to 3 lines ("NIFTY FINANCIAL SERVICES"). | `DashboardV2.module.css:75-77` `.scrollX`, `.table`; `parts.jsx:134` | At 1366 or below 1440, drop the "From open" column into the row title (tooltip) or give the Indices panel `minmax(560px, 1fr)`; `white-space: nowrap` on index names. | CSS |
| B2 | MED | **1366: "Your day" and "Needs you" show UNAVAILABLE · timed out** at 12 s; at 1920 (loaded later) they show values. | `useDashV2.js` fetch timeout | Show "loading" until the first timeout plus a retry, not a red UNAVAILABLE. | LOGIC |
| B3 | MED | **The heatmap panel scrolls inside a 28vh box** ("Power" is cut at the bottom at 1920) while the Indices card beside it leaves about 150 px empty. The two cards in the row are uneven. | `DashboardV2.module.css:95 .heatScroll { height: 28vh }` | `align-items: stretch` on the row with the heatmap `flex: 1; min-height: 0`, so it uses the row height. | CSS |
| B4 | MED | **Double header:** the shell row (session, Kite, SHADOW, Learn, Tour) is repeated by the in-page strip (session, Kite indices, Learn OFF, Glossary, Tour). That is about 90 px lost. | `DashboardV2.jsx` top strip | Keep only "Checks 5/6" and "Glossary" in the page strip. | LOGIC |
| B5 | LOW | The "Best / worst sector" tile and the "From the desk" budget text use the bold mono face for words, wrapping to 3 lines. Index-name cells sit lower than their numbers (baseline misalignment). | `DashboardV2.module.css .kpi b`, `.table td { vertical-align: top }` | Sans face for words; `vertical-align: middle`. | CSS |
| B6 | LOW | Heatmap tile symbols are 12 px (`.tileSym`). | `DashboardV2.module.css:108` | 13 px. | CSS |
| B7 | LOW | v1: the heatmap is cut at the fold (Healthcare tiles half visible) above the Indices, Movers and Research cards; the "Try the new dashboard layout" link is 12 px. | v1 dashboard CSS | Low priority while v2 is the candidate. | CSS |

## 6. Market insight v2: http://localhost:3000/market-insight?mi=v2

Screens: `market-insight-v2-1366/1920.png`.

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| M1 | MED | **1366: about 390 px of chrome before the first answer.** Three stacked headers (shell, the "New layout ... Back to the old page" banner, the provenance line), and the control bar wraps "Learn OFF / Tour" to a second row. The OI-by-strike table is entirely below the fold. | `MarketInsightSwitch.jsx:47-51` banner, `MarketInsightV2.module.css` control bar | Fold the banner into the provenance line ("v2 · Back to old page" link); keep the control bar to one row (Learn and Tour are already in the shell). | CSS + small JSX |
| M2 | MED | **Mixed units in one column:** the "PE OI (L)" column shows "66.30 L" next to "1.75 Cr", and the CE column does the same, so values cannot be compared by eye. | `components/market-insight/v2/parts.jsx` OI formatter | One unit per column (all lakh) as the header promises. | LOGIC |
| M3 | LOW | The Spot card says "LIVE · no data stamp", which reads as a contradiction. | `ContextBand.jsx` | "LIVE · time not reported by source". | LOGIC |
| M4 | LOW | The fixed "?" help button overlaps the last table cell at bottom right ("+6.42 L"). The same happens on Personal trades and Dashboard. | shell help button | `bottom: 16px; right: 16px` plus `padding-bottom: 56px` on the main scroller. | CSS |

## 7. F&O analytics: http://localhost:3000/fno/analytics

| # | Sev | What | Where | Suggested fix | Lane |
|---|---|---|---|---|---|
| A1 | MED | **The route is a 404 with Next's default white page** inside the dark shell, which is glaring. `/fno` redirects to `/dashboard` (`next.config.js:29-31`) but `/fno/analytics` does not. | `next.config.js` redirects; no `app/not-found.jsx` | Add `/fno/:path*` to the redirect list and a themed `app/not-found.jsx`. | LOGIC (config) |

## 8. Tracker :8002

API only: `GET /` returns `{"detail":"Not Found"}` and `/docs` is Swagger. There is no UI. Tracker data is shown through
Personal trades and the desk, so nothing to audit here.

---

## 9. Proposed common position/idea card spec (all pages)

The goal is one card anatomy everywhere a trade or idea is shown: desk watch cards, desk lane rows (compact variant), the
Personal trades v2 list, and position cards. Instrument and position details go on the left, levels on the right. Rows
are aligned and the same height within a row.

```
┌──────────────────────────────────────────────┬───────────────────────┐
│ [STAGE chip]  NIFTY 13 OCT 22550 PE   [Track]│  Stop     98.00  -2.1R│  ← levels column
│ Underlying NIFTY (index)     22,466.30       │  T1      191.00  +1.0R│    right-aligned numbers,
│ Premium (CE/PE)  152.60   avg 150.40   1 lot │  T2      230.00  +1.8R│    one row per level,
│ P&L  +₹143.00   R now +0.17   Kite 4 s       │  T3           —       │    "—" when absent
│ Check: price 0.24% beyond the level · 14:30  │  Invalid. 22,599.05 ▲ │    (never hidden)
└──────────────────────────────────────────────┴───────────────────────┘
```

- **Grid:** `display: grid; grid-template-columns: minmax(0, 1fr) minmax(150px, 34%); column-gap: 12px;`. The levels
  column is separated by `border-left: 1px solid var(--dv-line)` (desk) or `var(--line)` (client) with `padding-left: 10px`.
- **Rows:** both columns use `grid-template-rows: repeat(5, 20px)` (`line-height: 20px`), so each left line lines up with
  a level on the right. Card height is `5 × 20 + 2 × 8 padding = 116px`, fixed, which keeps CLS 0 under polling. The
  compact desk-lane variant uses 3 rows (name; qty·avg·LTP·P&L; R) by 3 levels (Stop, T1, T2), 64 px.
- **Card grid:** `grid-template-columns: repeat(auto-fill, minmax(340px, 1fr)); grid-auto-rows: 116px; gap: 8px;`.
  Every card in a row has the same height (`grid-auto-rows`), and nothing grows on poll.
- **Left column, fixed order:**
  1. stage chip, symbol and contract (nowrap, ellipsis, full text in the title), Track;
  2. underlying name, kind and price;
  3. premium (options) or LTP (stock) with avg and qty/lots;
  4. P&L, R now and quote age;
  5. the one-line check sentence.

  Every value carries a visible label. **An option premium and the underlying are never shown unlabelled** (D1, P3, V5).
- **Right column, fixed order:** Stop, T1, T2, T3, Invalidation (underlying level, with ▲/▼). Each row is
  `display:grid; grid-template-columns: 52px 1fr auto;` with label, value (`text-align:right`, tabular mono) and R
  multiple (muted). Missing levels show "—", or "NO STOP" in `--dv-act`. The unit (premium / index points / ₹ stock) goes
  in the column title.
- **Type, from the T-509 scale (e73a1da):**
  - contract/name: 14.5 px semibold (`.dv-rname`);
  - values: 14 px (`--dv-mono` / IBM Plex Mono, tabular-nums);
  - labels: 13 px `--dv-mu` / `--mu`;
  - chips: 12 px uppercase (caption floor);
  - no text under 12 px; body 13-14 px.
- **Colours:** existing tokens only:
  - stop `--dv-down` / `--down`;
  - targets `--dv-up` / `--up`;
  - stage tones `--dv-act`, `--dv-dec`, `--dv-info`;
  - surfaces `--dv-s2` (desk) or `--s2` (client).
- **Breakpoints:** at 1366 or wider the two columns stay side by side. Below 900 px (phone) the levels column moves under
  the details as a 5-cell row, and the card height becomes auto (phone is read-only).
- **Overflow:** only the contract name and the check sentence may ellipsize, with the full text in `title` and the
  modal/case file. Numbers never ellipsize: they are `flex: none; white-space: pre`.

## 10. Does T-525 (5590e58, develop, not deployed) meet the layout request?

**Partly; it is not the requested pattern.** From `desk-watch.css` and `desk-watch.js` at 5590e58, the card is a single
vertical stack, 122 px on the wide desk:
1. a chip, contract and Track line;
2. the trigger line (nowrap);
3. "Underlying (stock/index) price" on its own line;
4. "Premium" on its own line;
5. a "Stop · Target 1" row (`.dw-vals`, nowrap, `overflow:hidden`);
6. a one-line Check (`line-clamp: 1`).

What it fixes and what it lacks:
- It fixes **D1**: the underlying and the premium are labelled separately (MAZDOCK report).
- It adds Stop and Target 1 and a modal with two charts, where the underlying chart carries the invalidation.
- It lacks a left/right split: the levels are a horizontal row under the prices.
- It lacks T2, T3 and invalidation on the card, and has no P&L or R (not applicable to watch ideas, but needed for held
  positions).
- The trigger and Check lines still clip on a 280 px card.

Recommendation: deploy T-525 after 15:45 for the labelling fix (D1). Then restyle the same DOM to the two-column grid in
section 9:
- the `.dw-prices` and `.dw-instr` lines stay on the left;
- `.dw-vals` becomes the right column, extended with T2, T3 and invalidation from the idea payload.

The grid restyle is CSS-only on top of T-525. The T2, T3 and invalidation values need a JS change.

## 11. Top 10 (ranked)

| Rank | ID | Sev | Finding | Lane |
|---|---|---|---|---|
| 1 | D1 | HIGH | Desk watch cards show the underlying price unlabelled under an option contract title (premium missing) | LOGIC: deploy T-525 |
| 2 | V1 | HIGH | Personal trades v2 at 1366: summary and filters push the trade list and trade file behind two nested scrollers | CSS |
| 3 | D2 | HIGH | Desk watch cards have no levels (stop, T1-T3, invalidation); not the details-left / levels-right pattern | LOGIC (+CSS grid) |
| 4 | D4 | HIGH | Desk at 1366x768: watchlist collapsed by default, 12 approaching ideas hidden | LOGIC |
| 5 | F1 | HIGH | Portfolio header says UNVERIFIED, quote age UNAVAILABLE and mode not reported, contradicting every other page | LOGIC |
| 6 | D5 | HIGH | Desk in the Athena frame at 1366: double header, 3 list rows, case file shows step 1 only | CSS (+frame height LOGIC) |
| 7 | B1 | HIGH | Dashboard v2 at 1366: Indices "Day range" clipped behind horizontal scroll, names wrap 3 lines | CSS |
| 8 | D3 / D6 | HIGH/MED | Desk watch-card trigger lines and lane sub-lines (E / SL / T1, LTP) truncated with ellipsis at both widths | CSS |
| 9 | V2 | MED | Trade file at 1366: price ladder stacks under the key cards (breakpoint 1500), losing levels-right | CSS |
| 10 | P1 / P2 | MED | Personal trades v1: uneven KPI tile heights with an orphan tile; T2 and Verdict columns collide | CSS |

Also notable: D8 (desk strip 2 rows at 1920, CSS), B3 (heatmap inner scroll beside empty space, CSS), M2 (mixed L/Cr
units, LOGIC), V4 (two open-P&L numbers, LOGIC data ticket), A1 (white 404 on /fno/analytics, LOGIC config), D9 (lanes
"Loading..." for more than 12 s on first paint, LOGIC).

### CSS-only (hotfix-lane eligible)

D3 (layout part), D5 (hide the duplicate strip row), D6, D7, D8, D10, D11, P1, P2, P4, V1, V2, V6, F3, B1, B3, B5, B6, B7,
M4. M1 is CSS plus a small JSX change.

### Logic (after 15:45)

D1 (deploy T-525), D2, D4, D9, D12, P3, P5, V3, V4, V5, F1, F2, B2, B4, M2, M3, A1.

New tickets suggested (not part of the T-529 layout scope): F1 (Portfolio status feed), V4 (open-P&L basis), D9 (desk
first-paint latency), M2 (OI unit per column), A1 (/fno/:path* redirect and themed 404).
