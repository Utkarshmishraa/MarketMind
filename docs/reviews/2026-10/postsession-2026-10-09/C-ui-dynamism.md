# C - UI dynamism, refinement and one-screen layout (post-session 9 Oct 2026)

Date: 9 Oct 2026, 15:43-16:10 IST, after the close. Reviewer: Claude (senior trading-UI / UX review agent), read-only.
Inputs: the client's feedback after the live demo ("UI is not dynamic and still lots of refinement needed", "too laggy"),
the user's ask for a desk that feels live, and the coordinator's T-552 lens: one screen per page, visuals instead of
paragraphs, no wasted space. Baseline: `docs/reviews/2026-10/t529-live-ui-audit.md` (T-529).
Companion: `B-performance.md` in this folder covers server latency (`/monitor` p50 5.8 s in session, `/inbox` 2.5 MB).
This review does not repeat it. It covers what the screen does with the data and how live it looks.

How it was done:
- Headless Chromium from the repo's Playwright (`mia/athena/app/client/node_modules/playwright`) against the live stack:
  the desk on :8001 and the Athena client on :3000.
- Every non-GET request was aborted, so nothing could write. No clicks were made.
- The desk tour was pre-marked as seen (localStorage `mia.desk.tour`), so it did not cover the strip.
- Two viewports: 1366x768 and 1673x908 (the live machine). Dark scheme.
- Each page got a 25-30 s capture and a separate 60 s probe. The probe recorded API requests and bytes, DOM mutations by
  target, long tasks and DOM node counts.
- Empty space was measured on an 8 px grid. A cell counts as filled when it holds text (padded by 3 px), a
  canvas/svg/img, a control, or a small coloured element such as a tile, chip or bar. The tables show the largest empty
  rectangle and the share of the viewport above the first useful datum. The raw "% of cells empty" figure is inflated by
  line spacing, so the estimates read from the screenshots are what to use.
- Screenshots: `docs/designs/screens/2026-10-09-postsession/<page>-<width>.png` (plus `-1673-full.png`). **They show
  personal P&L. Do not git add them.**

Market state: CLOSED. Prices do not tick after the close, so the tick behaviour below comes from the code and the
cadences, not from watching prices move. The live machine is on the T-546 three-column desk and the T-531 cards.

---

## 0. Top findings (read this first)

1. **The desk polls; nothing is pushed.**
   - New ideas and alerts reach the screen only on the 15 s `/monitor` poll. In session, `/monitor` itself took a p50 of
     5.8 s (B-performance), so a new idea lands 6-21 s after it exists.
   - An SSE stream already exists (`GET /api/orchestrator/events`, `mia/orchestrator/events.py`). Only `trade-alarm.js`
     uses it, and only for ALERT_CE/PE decisions.
   - Only open-position prices move every second (`desk-live-prices.js`, 1 s poll of `/personal/prices`).
2. **No price-change feedback anywhere.**
   - No tick flash, no up/down tick arrow, and no transition on any number on any page.
   - The only change cues are on the desk: `is-new` (a 3 px inset bar for 2 s, `decide` tier only) and `is-pulse`
     (critical rows).
   - When a number changes it just swaps, so the eye cannot tell what moved. This is the main reason the UI "is not
     dynamic", even on pages that refresh every 5 s (Market insight).
3. **Dashboard v2 index levels and the heatmap refresh every 60 s** (`useInsightIndices`, `useIndexUniverse`). The two
   headline tiles (NIFTY 50, India VIX) and the whole heatmap are a minute old by design, while the shell header beside
   them counts seconds. That reads as "frozen". T-635 pins the existing intended cadence: 5 s for indices and 15 s for
   the heatmap while in session; 60 s each while closed.
4. **The desk page carries the old dashboard underneath.**
   - The hidden `#app` holds 11,004 DOM nodes out of 12,139; desk v2 itself is 1,073. Its section-12 budget is 3,000.
   - The hidden v1 code still polls (`dashboard.js` `fetchAll` every 30 s: status, history, signals, market/nifty,
     indices) and patches its hidden tables (`#audit-tbody` changed 42 times a minute after the close).
   - A forced desk render took 7.8 ms (budget 4 ms). The strip rewrites pill attributes about 1,300 times a minute
     (`.dv-pill`, every 1 s, even when nothing changed).
   - The desk downloads about 5 MB per minute after the close (probe: 67 API calls per minute, 5.0 MB).
   - In the Athena frame (`/orchestrator`), the shell's own polls come on top (80 calls per minute, 5.0 MB).
5. **One-screen fails on every page (T-552).** Roughly 25-45 % of each first screen is chrome or empty. The worst cases:
   - **Market insight 1366:** the first answer starts at y≈490 px (64 % of the height); the OI table is below the fold.
   - **Personal trades 1366:** the summary band and tabs end at y≈330 px (43 %); only 1.5 trade rows show.
   - **Dashboard v2:** a doubled status header takes about 230 px (30 % at 1366). At 1673, about 12 % of the viewport
     is empty under Indices and about 11 % is empty right of the heatmap tiles.
   - **Desk:** the right rail is empty below y≈355 (about 16-18 % of the viewport). Four "N/A" case-file steps take
     about 13 %.
   - **Desk in the Athena frame:** 200 px (26 %) of shell, "About" bar and duplicate strip come before the first desk row.
   - **Portfolio:** about 80 % empty (empty state, and the Kite holding is never drawn).
6. **The cards are honest but drawn as prose.**
   - Entry, stop, T1-T3 and invalidation are correct and labelled. UNPROVEN, "edge NONE SHOWN", backtest n and
     after-cost expectancy are present (`desk-model.js:903-935`).
   - All of it is key-value text. A beginner cannot see at a glance where the price sits between stop and target, or how
     thin the evidence is.
   - Lane rows still clip the levels ("E 24.85 · SL 19.00 · T1 31...").
   - The fix is visual (a price ladder bar, an evidence meter, check dots), not more words.

---

## 1. Dynamism per page

### 1a. Refresh mechanism, staleness and change cues

| Page | What refreshes, and how | Visible age / staleness | Prices tick? | New items appear | Change animation |
|---|---|---|---|---|---|
| **Desk v2** (:8001 `/dashboard?desk=v2`) | Shared poller `desk-poll.js` (pauses hidden tabs, backoff). Cadences in `desk-v2.js:54`: monitor 15 s, picks 10 s, observed 10 s, riskDay 30 s, niftyCtx 30 s, ideas / history / alerts 60 s, config and dayPolicy 300 s. Watch cards: `desk/watch` every 15 s (`desk-watch.js:219`); that endpoint took 3.0 s just now. Open-position prices: 1 s while a position is open, else 15 s (`desk-live-prices.js:12`). A new Tracker `alert_seq` triggers an immediate monitor refresh. SSE: only `trade-alarm.js` (decision events). | Strip clock and `↻ hh:mm:ss` tick every 1 s. Position quote age counts up (good). NIFTY context "47 min old · STALE" and "Insight STALE" after the close: honest, but they read as faults post-close. First paint: lanes left "Loading..." after 1.6 s here; T-529 saw more than 12 s in session. | Position LTP and P&L yes (1 s). Watch-card underlying and premium only every 15 s. Lane rows only every 15 s. | New `decide` rows: 3 px left bar for 2 s (`desk-v2.css:98`). Critical: dot pulse ×6. New rows never land under the pointer (good). Watch cards: stable order (T-525). | None on numbers. No P&L colour transition, no tick arrow. |
| **Desk in Athena frame** (:3000 `/orchestrator`) | The same desk in an iframe, plus the shell's polls (session/mode, indices, monitor, data-sources). | Shell "refreshed 24 s ago" and the desk's own clock: two clocks. | Same as the desk. | Same. | Same. |
| **Dashboard v2** (`?dash=v2`) | `usePoll` (pauses hidden tabs): monitor 60 s, acks 60 s, riskBudget 60 s, riskDay 60 s, plan 300 s, session 300 s. Indices: **5 s** and heatmap universe: **15 s** during OPENING/SESSION/AUCTION; both **60 s** otherwise (`components/dashboard/useDashboardData.js`). | Ages count up with a 1 s `useNow` (the `phoneAge` text mutated 244 times a minute). "as of 15:44:27" stamps on each card. | **Yes**, index levels refresh every 5 s in session. | "Needs you 0 critical · 0 to decide" changes with its 60 s poll. | None. The heatmap tiles recolour silently. |
| **Personal trades v2** (`?pt=v2`) | Positions 5 s in session or with a position open, else 15 s. Live prices 1 s while a position is open (`live-prices.js`). Risk-day 60 s. **The closed-trades list loads once** (on mount and on manual refresh only). | After T-636, the fills chip says `closed · last 15:30 · fills synced 15:39:58` in the muted tone; before the close stale fills remain amber. Live line "live / delayed, N s" counts up. | Open LTP and P&L yes (1 s). | A trade closed during the session appears in "Closed" only after a reload or the shell refresh. | None. |
| **Market insight v2** (`?mi=v2`) | `usePoll` 5 s for indices, OI analytics, ATM signals and smart money; chain / decision 5 s when open; session 15 s; provider 30 s. About 72 calls (1.8 MB) a minute. | T-636 renders the DataStateBar as neutral `closed · last 15:30` once the session closes; a stale-age amber label remains during the live session. The context band carries its own closed-time age. | Spot yes (5 s), in session. | n/a | None. Numbers swap in place, so a 5 s refresh is invisible. |
| **Portfolio** | Kite WS subscription for imported rows when the market is open (`PortfolioPage.jsx:956`), plus a 60 s REST refresh. | "Data is stored locally..." | Only for imported rows (none here). | n/a | None. |
| **Shell (all client pages)** | `HeaderStatus` 60 s poll; the clock 1 s. | T-636's Kite pill shows muted `closed · last 15:30` after close even when its last quote exceeds the stale threshold; in-session age remains amber when stale. The shell's own "refreshed 24 s ago" continues to show poll age. | n/a | n/a | None. |

### 1b. Why it feels "not live" even when data is fresh

- **The refresh is invisible.** Market insight refreshes every 5 s and Personal trades every 1 s, but no number marks its
  own change, so the user cannot tell that anything happened.
- **The cadences on the surfaces people look at are slow.** The Dashboard headline tiles and heatmap move every 60 s. The
  desk ideas move every 15 s, plus a 5-8 s server build in session.
- **Two kinds of clock disagree.** Second-ticking clocks sit next to minute-old numbers, which makes the numbers look
  stuck.
- **Staleness has the wrong tone after the close.** "Insight STALE" and "47 min old · STALE" in amber after 15:30 read as
  faults.
  - Kite and TradingView show a "Closed" session label instead.
  - The desk already knows the phase: `CLOSED 15:49:56`.
- **First paint shows "Loading..." text** instead of the final layout with skeletons, so the page visibly jumps when the
  data arrives.
- **Actions do not answer at once.**
  - Acknowledge, Track and a stop save wait for the next poll. Some refresh at +300 to 800 ms (`desk-v2.js:1151-1161`).
  - Nothing is optimistic, so a click looks ignored for up to one poll.

### 1c. What professional terminals do (sources checked 9 Oct 2026)

| Platform | Behaviour | Source |
|---|---|---|
| Zerodha Kite (Connect API) | Market data is **streamed over WebSocket** (binary; LTP / quote / full modes; up to 3,000 instruments per connection, 3 connections per key). Kite's own UI is built on this stream, not on polling. | https://kite.trade/docs/connect/v3/websocket/ (read 9 Oct 2026) |
| Zerodha Kite (watchlist colour) | The watchlist colour is **fixed against the previous day's close** ("by popular request"); only the tick direction changes intraday. The lesson: colour carries the day's direction (stable); a small tick cue carries the last change (transient). | Nithin Kamath (Zerodha), tradingqna.com/t/index-color-is-not-changing-red-to-green/36240, 28 Mar 2018 (read 9 Oct 2026) |
| Zerodha Kite (watchlist settings) | Change shown as absolute, %, or both; optional change from the open instead of the previous close; settings hide or show price change, %, direction. | https://support.zerodha.com/category/trading-and-markets/kite-web-and-mobile/kite-mw/articles/days-change-in-absolute-value and .../articles/new-marketwatch (read 9 Oct 2026) |
| TradingView | Real-time NSE F&O data by default for non-professional users. Optional **"Countdown to bar close"** on the price axis, a constant live element tied to the candle. | https://vn.tradingview.com/support/solutions/43000777677/ ; https://www.tradingview.com/blog/en/countdown-on-any-time-interval-16488 (read 9 Oct 2026) |
| Sensibull | **Live positions drawn on the option chain** next to the analysis widget: positions are shown in the context of the chain, not as a separate text table. | https://blog.sensibull.com/2023/06/02/ (feature updates, May 2023; read 9 Oct 2026) |

The public help pages do not document a "flash on tick" duration for any of the three. The pattern MarketMind should copy
is the Kite one: **stable colour by day direction, and a brief cue on the changed digit only**, never whole-row flashing.
Whole-row flashing turns into noise across 50 heatmap tiles or 180 desk rows. The 150-400 ms cue length proposed below is
a design choice, not a sourced number.

---

## 2. Refinement per page (layout, typography, alignment, density, hierarchy) and the T-552 one-screen lens

The empty-space estimates are read from the screenshots and cross-checked with the grid measure; they are rough. "Chrome"
means headers, strips, tabs and banners above the first datum.

### 2a. Desk v2, three columns (T-546), at the close

Screens: `desk-v2-1366.png`, `desk-v2-1673.png`.

| # | Finding | Measure |
|---|---|---|
| DK1 | **The right rail is empty below the F&O-today box** after 14:30, when the watchlist is hidden (`shown: false`, "shown 08:00-15:00"). The column holds only the NIFTY-context chip, the sound row, one loose alert and a 5-line text box. | Empty 450x410 px at 1366 (≈18 %) and 440x540 at 1673 (≈16 %). |
| DK2 | **Case-file steps 2-5 show "N/A · Not applicable to this row"** for a closed personal trade: four dashed boxes, about 230 px tall. The real content (My trade, Outcome) is below the fold at 1366. | ≈13 % of the viewport. |
| DK3 | **The strip wraps to 2 rows at 1673** (Desk / Review / ↻ / ? drop to row 2). It also has 11 pills of prose ("Net +₹19,438 · risk 0.00 R · budget used 0 %", "Back ₹7,415.38 · Entries 12/10 !"). | 77 px for the strip. |
| DK4 | **The "Alert sound" label collides with the NIFTY-context "N" and "why?"** in the right rail at both widths: the label wraps to 2 lines under the chip. | Visible defect. |
| DK5 | **Lane rows still ellipsize the facts:** "closed 15:14 · 123...", "NIFTY 13th w O...". The left column at 1366 is 268 px wide. | 1366 and 1673. |
| DK6 | **The F&O-today block is a paragraph** ("F&O today: 135 alerted, 0 failed a gate (kept for review), 0 duplicates · Stock ideas today: 10 alerted ... 42 info alerts"). | Text instead of a 4-number tile row. |
| DK7 | **The "My trade" summary is one long sentence** ("You bought 260 qty ... loss ₹1,036.75 before charges (charges UNKNOWN; trade R UNKNOWN ...)"). The numbers are buried. | |
| DK8 | Post-close, "Insight STALE" and "47 min old · STALE" in amber. | Tone issue. |
| DK9 | In the frame: shell (140 px) + "About" bar (50 px) + the desk's own strip, so 2 rows of status. The list shows 2 closed rows at 1366. | 200 px ≈ 26 % before the desk. |

**One-screen layout proposal: desk (1366 and 1673)**

```
┌ strip, ONE row: phase·clock │ NIFTY ▲ spark │ BANKNIFTY ▲ spark │ VIX │ Kite·age dot │ SHADOW │ P&L tile │ risk bar │ ↻ ? ┐
├ LEFT 22% ───────────┬ CENTRE 52% ─────────────────────────────┬ RIGHT 26% ───────────────────────┤
│ filter chips (1 row)│ header: contract · stage chip · Copy     │ NIFTY context tile: bias chip,   │
│ TO APPROVE  n       │ PRICE LADDER (visual, full width):       │  regime, PCR gauge, S/R levels   │
│  row: name  R:R tag │  stop ── entry ── now● ── T1 ─ T2 ─ T3   │ WATCHLIST cards (in window) or,  │
│  E│SL│T1 mini-cols  │ EVIDENCE strip: gate dots ●●●○ · n bar · │  after 14:30, TODAY TILES:       │
│ MY TRADES · OPEN    │  expectancy chip · UNPROVEN chip         │  ideas 10 · F&O 135 · gated 0 ·  │
│ CLOSED (fold) P&L   │ steps that apply (N/A steps collapsed    │  info 42 (tiles, not text)       │
│  bar per row        │  into one line "Not applicable: 2-5")    │ DAY P&L sparkline + closed-trade │
│ keys hint (1 line)  │ My trade: 6 key tiles + outcome chips    │  win/loss bars                   │
│                     │ AI panel only when asked (collapsed)     │ sound row (icons, 1 line)        │
└─────────────────────┴──────────────────────────────────────────┴──────────────────────────────────┘
```

Text-heavy blocks to turn into visuals:
- the strip prose pills, as value tiles with a label above;
- F&O today, as 4 number tiles;
- the My-trade sentence, as key tiles (entry, exit, P&L, R, charges, rules) with the sentence in a tooltip;
- the N/A steps, as one collapsed line;
- the context chip, as a tile with a bias arrow and a PCR mini-gauge;
- the closed-today list, with an inline P&L bar per row (length ∝ |P&L|, colour by sign).

### 2b. Dashboard v2 (T-552 owns the re-layout: findings only, no implementation here)

Screens: `dashboard-v2-1366.png`, `dashboard-v2-1673.png`.

| # | Finding | Measure |
|---|---|---|
| DB1 | **Double header:** the shell (session · Kite · SHADOW · Learn · Tour · refreshed · density) and then a page strip repeating session, Kite indices, Checks, Learn, Glossary, Tour and "Current dashboard". Two "Learn OFF" and two "Tour" buttons are visible at once. | ≈230 px at 1366 (30 %), ≈215 px at 1673 (24 %). |
| DB2 | **Empty under Indices** (the 5-row table ends at y≈636). | 660x270 px at 1673 ≈ 12 %; 585x80 at 1366 ≈ 4.5 %. |
| DB3 | **Empty right of the heatmap tiles:** groups have 1-5 tiles in rows that fit 9 at 1673. | ≈405x420 px at 1673 ≈ 11 %. At 1366 the heatmap scrolls internally. |
| DB4 | **"Day range" clipped at 1673** ("Day r") once the "From open" column appears. B1 (T-533) is fixed at 1366 but regressed at the wider width. | |
| DB5 | **KPI tiles are text:** "Best / worst sector: Information Technology / Telecommunication" wraps to 2 lines in bold; "Breadth 46 ▲ · 4 ▼" carries a sentence of basis text; each tile has a "why?" button the same weight as the value. | |
| DB6 | The heatmap tiles are nearly one colour (all ▲ today; the shade spread is small). They are grouped by sector with 1-tile groups (Construction: LT), which wastes rows. | |

One-screen layout proposal for T-552:
- **Row 1, 64 px.** The KPI tiles as value tiles: NIFTY with an intraday sparkline, VIX with a sparkline, a breadth bar
  (46 green / 4 red stacked bar), best/worst sector as two coloured chips, Your day with a P&L sparkline, and Needs you
  as count badges. Basis text moves to the tooltip.
- **Row 2, fills the rest (`calc(100vh - shell - row1)`).**
  - Left 40 %: Indices, one row per index with a day-range bar (prev close → low/high, now marker), plus a NIFTY
    intraday chart filling the space under the table (today's empty 12 %).
  - Right 60 %: a squarified treemap heatmap (tile area by weight, colour by % with a diverging scale), not sector rows
    of fixed tiles. It fills the box with no right-side gap.
- The page strip goes. Checks moves into the shell as a dot.

### 2c. Personal trades v2 (T-532 shipped)

Screens: `personal-trades-v2-1366.png`, `personal-trades-v2-1673.png`.

| # | Finding | Measure |
|---|---|---|
| PT1 | **Chrome before the first trade:** shell 140 + summary band 115 + tabs 55 = about 330 px at 1366 (43 %). The list shows 1.5 rows; the trade file shows the key cards only. | |
| PT2 | **The document scrolls** (height 7,926 px), so the shell and summary scroll away with the trade file. The list has its own scroller as well. Not one screen. | |
| PT3 | **The summary band is 7 text cells plus 2 sentence lines** ("12th entry today — your advisory limit is 10; trades 11+ lost ₹25,386.26 ...", "Daily budget ADVISORY ₹4,886.07 ..."). Sub-labels are ellipsized ("net · incl. partial exits ·...", "from peak +₹26,853.87 at 14:17 · 27.6% of t..."). | |
| PT4 | **Key cards wrap 5 + 1 at 1673** (an orphan "TRADE R" card on row 2), leaving ≈420x180 px empty right of them (≈5 %). At 1366 they wrap 3 + 3. | |
| PT5 | A glossary block (Trade R / Stop at entry / Charges / MAE-MFE definitions, about 150 px) shows with Learn mode OFF. | |
| PT6 | "Range 09/09 – 09/10" (DD/MM, `PersonalTradesV2.jsx:29`) reads as US dates to many users. | "9 Sep – 9 Oct". |
| PT7 | Post-close "STALE · fills synced 15:39:58 (6 min)" in amber. | Tone, as DK8. |
| PT8 | The Tracker payload carried `underlying_ltp`, `underlying_as_of` and `underlying_source`, but option rows still omitted the spot and the trade file had no spot age. | T-639 adds a source-backed spot age to the trade file and a compact spot/age line beneath the premium in each option row; missing quotes or timestamps remain unavailable with the Tracker reason. Mocked browser checks cover both states at 1366×768 and 1673×908. |

One-screen layout proposal:
- **Top row, 56 px.** 6 value tiles: realised net with a day sparkline, gross, charges, open P&L, given-back (a bar from
  the peak), and entries 12/10 (a segmented 10-cell meter with 2 overflow cells red). The two sentences become one
  advisory chip with a tooltip.
- **Left 30 %: the list.** Filters on one row, then each row: name, a P&L bar, and rule chips.
- **Right 70 %: the trade file, in its own scroller.**
  - Header row.
  - A price ladder on the right (stop / entry / exit / targets on one vertical scale).
  - 6 key tiles in a 3x2 grid on the left.
  - An MAE/MFE bar (how far against, how far in favour, entry at 0).
  - Events as a timeline strip.
  - The glossary only in Learn mode.
- The page body never scrolls (`height: calc(100vh - shell)`).

### 2d. Market insight v2

Screens: `market-insight-v2-1366.png`, `market-insight-v2-1673.png`.

| # | Finding | Measure |
|---|---|---|
| MI1 | **Four stacked header rows:** the shell, "v2 · Back to old page", the provenance sentence, and the control bar (group, phase, Kite, Refresh, symbol, "Kite-derived" link, plus Learn and Tour again at 1673). | The first answer starts at y≈490 px at 1366 (64 %), y≈490 at 1673 (54 %). |
| MI2 | **The six context tiles are text:** "PCR BY WINDOW 1.43 · 1.11 / ATM ±2 strikes corridor · recorded ATM ±20 window", "BUILD-UP C SC 5 \| P SB 5". Each value has 2-3 lines of basis prose. | |
| MI3 | **The OI-by-strike table (the best visual on the page) is below the fold at 1366.** At 1673 only 4 rows show. | |
| MI4 | "Where is OI concentrated?" is answered in a 3-line paragraph, while the bars in the table below answer it visually. | |
| MI5 | The left question list is 250 px wide and repeats subtitles for every question. | |

One-screen layout proposal:
- One header row: symbol toggle · phase chip · Kite dot · Refresh · v2/old link.
- Row 1: 6 tiles, each a value with a micro-visual:
  - spot with a sparkline and ATM marker;
  - expiry as a session-count pill;
  - PCR as a gauge (0.5-1.5) with the window as a chip;
  - largest OI as two strike chips with a margin bar;
  - build-up as 4 small coloured counters (LB/SB/SC/LU);
  - flow agreement as a 0-100 meter.
- Row 2:
  - Left 60 %: an OI butterfly chart (CE bars left, PE bars right, strike axis in the middle, spot line).
  - Right 40 %: the question list as compact tabs, with the answer as 2 lines plus "why these readings?".
- Raw tables go behind a "Table" toggle.

### 2e. Portfolio

Screens: `portfolio-1366.png`, `portfolio-1673.png`.

- About 80 % of the viewport is empty. The empty state is a centred paragraph with a monospace column list.
- "Kite holdings available (1)" is announced but not drawn (T-529 F2 is still open).
- Proposal: draw the Kite holdings, read-only and labelled "from Kite", as tiles (value, day %, P&L bar) above the
  imported list. Add an allocation donut on the right. The empty state shrinks to one line with the Upload button.

### 2f. Live chart v2 (T-610 / T-641)

T-610 moved explanation text below the chart but left a multi-row toolbar inside the center column. At 1536×730 the
mocked chart measured 385 px high. T-641 places the controls in one compact full-width row above the grid while the
status strip stays on one row; the chart now measures 543 px at 1536×730, 491 px at 1280×720, 721 px at 1673×908 and
893 px at 1920×1080. The controls retain their labels and disabled reasons, and the canvas and surrounding pages have
no vertical or horizontal overflow. The 1366×768 and 1673×908 visual fixtures were updated because the control row
moved above the grid, giving the chart more height.

### 2g. Market insight drawers and Reference (T-640)

The option chain's 13-column table and confluence's 23-column table overflowed their drawer panels; the Reference seller
matrix and paper-trade journal repeated the same problem. T-640 (`15c0a48`) keeps the chain in its compact metric/side
selection, adds Key/Calls/Puts choices for confluence with the strike column sticky, and wraps the Reference matrix and
journal into panel-width layouts. Fixture Playwright checks every selectable state at 1280 and 1673 px, refuses sideways
scrolling, and compares four screenshots. The baselines changed because the table columns and journal card layout changed.

### 2h. Dashboard v2 market cadence (T-635)

The interval config was already correct, but the existing test only asserted the returned values. T-635 (`3ac662d`)
extracts the scheduler shared by both quote hooks and uses fake timers to prove three index refreshes and one heatmap
refresh per 15 seconds in session, then one each per 60 seconds after close. This is interaction timing only; no page
geometry changed and the visual baseline stays as recorded.

---

## 3. Information quality on cards (entry, stop, targets, "why", evidence)

What is right (keep it):
- **Watch cards (T-531)** follow the T-529 section 9 spec: details on the left, a levels column on the right (Stop, T1,
  T2, T3, Invalid.) with the unit in the column title ("LEVELS · INDEX PTS"), and "not in plan" instead of hiding a
  missing level (`2026-10-09-t531/after-card-1920.png`). Premium and underlying are labelled separately (D1 fixed).
- **Idea case file:**
  - Step 2 states the entry condition as a stop-limit rule, the SL/T1-T3 facts with R, the invalidation on the
    underlying, the horizon, and up to 5 "why:" reasons.
  - Step 3 shows the quality checks ("n of m evaluated · k UNAVAILABLE (INCOMPLETE) · edge NONE SHOWN") and the backtest
    ("n N · ₹X/lot after costs · real / modelled option prices · UNPROVEN · LOSES MONEY in this backtest").
  - It also shows the backtest gate, quote, spread vs limit, volume/OI vs limit, premium now and the chase limit
    (`desk-model.js:884-935`).
  - That is honest and complete. An UNAVAILABLE check never counts as PASS, and the chip reads "RULE-MATCH UNPROVEN"
    rather than "DECIDE".
- **Watch rows:** the evidence step states "Selection rule UNPROVEN; no gate runs on watch rows". The context card says
  "Rule-based (UNPROVEN), not advice" and "Context, not a signal".

What is weak:

| # | Issue | Where | Fix |
|---|---|---|---|
| IQ1 | **Levels are prose in the case file.** Step 2's headline is a sentence ("enter only if the premium trades above ₹24.85. Stop ₹19.00, first target ₹31.00 ..."). There is no visual of where the premium sits now between stop and T1. | `desk-model.js:884-899`, `desk-v2.js` case render | A horizontal price ladder at the top of the case file: stop (red) · entry · now marker · T1/T2/T3 (green), with R ticks. It uses the same data as `levelFacts`. |
| IQ2 | **Evidence strength is not visible at a glance.** n=12 and n=480 look the same in text; the UNPROVEN chip is the same size and tone for "no backtest" and "backtest loses money". | step 3 | An evidence strip: gate checks as dots (● pass, ✕ fail, ○ unavailable), a sample-size bar against a minimum-n marker, an expectancy chip (red when < 0), and a source chip (REAL / MODELLED prices). Use only the existing fields; add no new thresholds. The minimum-n marker uses the configured gate value, or none if it is not configured (no assumed numbers). |
| IQ3 | **Lane rows clip E / SL / T1** ("E 24.85 · SL 19.00 · T1 31...."). | `desk-v2.css` `.dv-rsub` | T-531 D6 mini-columns. Confirm on live 1366 (still clipped in the rehearsal screens). |
| IQ4 | **The "why" is up to 5 "why:" text lines** in the notes, after the levels. | step 2 notes | Show reasons as chips (trend ▲, VWAP above, OI build-up...) under the ladder, full text on hover. |
| IQ5 | **A closed personal trade shows "trade R UNKNOWN" and "charges UNKNOWN"** in sentence form, twice (case file and summary). | step 6 | Key tiles with an explicit UNKNOWN state (hatched tile + reason tooltip). |
| IQ6 | The AI assistant panel shows "Asking the AI assistant..." with about 150 px of empty box inside the case file (rehearsal 17a). | `desk-ai.js` | A skeleton of 3 lines; collapse to one line until the answer arrives. The answer stays labelled with its provider. |

---

## 4. Ranked refinement backlog

Size: S ≤ half a day, M 1-2 days, L 3+ days. Lane: CSS = CSS only; LOGIC = JS/JSX/config. **[CODEX-OK]** = small and
fully specified (named files, acceptance, test command), fit for Codex's small model. Every item becomes a board ticket
before work (ticket-first rule).

| Rank | Page | Problem | Fix | Size | Lane | Codex |
|---|---|---|---|---|---|---|
| 1 | Desk | Hidden v1 dashboard (11,004 nodes) mounted and polling under desk v2 | When `desk=v2` is active, do not start `dashboard.js` `fetchAll` / countdown, ideas-view, picks-, plan-, observed-, outcomes-, scanner-panel or related-charts timers. Remove `#app` children or gate them behind the v1 switch. Acceptance: DOM ≤ 3,000 nodes on desk v2; no `/api/orchestrator/history`, `/signals`, `/status` or `/market/nifty` requests in 60 s. | M | LOGIC | no (touches many panels; needs the lead) |
| 2 | All | No change cue on numbers | Tick-flash utility (live-feel package A) | S-M | LOGIC + CSS | [CODEX-OK] per page (spec in package A) |
| 3 | Desk | New ideas and alerts wait for the 15 s poll plus the 5-8 s build | Push invalidation over the existing SSE (package E) | M | LOGIC | no |
| 4 | Dashboard v2 | Index tiles and heatmap 60 s | Indices 5 s in session (`useInsightIndices` 60_000 → 5_000 when the session phase is open; 60 s otherwise). The heatmap universe 15 s in session. The endpoint is light (1.3 KB, 0.22 s). Acceptance: vitest with a fake clock asserts 5 s in session and 60 s closed. | S | LOGIC | [CODEX-OK] once T-552 lands (same files; wait for it) |
| 5 | Desk | Strip rewrites pill attributes every second | In `renderStrip`, set `className`, `title` and text only when they differ (compare with the last value). Acceptance: about 0 `.dv-pill` attribute mutations per minute when the data is unchanged; e2e layout-shift test unchanged. Test: `node --test mia/tests/test_t389_desk_model.js`, then `node tests/e2e/desk-v2-ui.cjs` (WSL). | S | LOGIC | [CODEX-OK] |
| 6 | Desk / PT / MI | "Loading..." text and a jump on first paint | Skeletons (package C) | S each | CSS + small JSX | [CODEX-OK] |
| 7 | All | Post-close STALE in amber | Next.js Insight, Personal trades and shell now render muted `closed · last 15:30` after close (T-636). The desk niftyCtx chip remains with Claude. Acceptance: fixed closed-session fixtures show no amber STALE; at 11:30 with old data it remains STALE. Tests: client Vitest + mocked Playwright; desk check stays with Claude. | S | LOGIC | [CODEX-OK] |
| 8 | Desk | Right rail empty after 14:30; F&O-today paragraph | Today tiles (4 numbers) and a day-P&L sparkline in the rail when the watchlist is hidden | M | LOGIC + CSS | no |
| 9 | Desk | N/A steps take 13 % of the case file | Collapse consecutive N/A steps into one line "Not applicable here: Idea, Evidence, Risk, Decision". Acceptance: a closed personal trade shows My trade at y < 400 px at 1366. Test: `node --test mia/tests/test_t389_desk_model.js` (new case). Files: `desk-model.js` (steps), `desk-v2.js` (render), `desk-v2.css`. | S | LOGIC | [CODEX-OK] |
| 10 | Desk | Price ladder and evidence strip in the case file (IQ1, IQ2) | New render block from the existing `levelFacts` and backtest fields | M | LOGIC + CSS | no (design review first) |
| 11 | Desk | "Alert sound" label collides with the context chip (DK4) | `desk-v2.css`: `.dv-soundlabel { white-space: nowrap }` and give the soundbar its own row in the rail, or drop the label for an icon with `aria-label`. Acceptance: no overlap at 1366/1673 (e2e bounding-box check). | S | CSS | [CODEX-OK] |
| 12 | Desk | Strip 2 rows at 1673 (DK3) | Value tiles with short labels; the budget and back pills cap at 28ch with tooltips (T-529 D8) | S | CSS | [CODEX-OK] |
| 13 | Frame | 200 px chrome in `/orchestrator` | Hide the "About" bar in the frame (move it into the "?" menu); the frame fills `100vh - shell` (T-529 D5 remainder) | S | CSS + JSX | [CODEX-OK] |
| 14 | PT | Page scrolls (7,926 px), 43 % chrome at 1366 | One-screen layout (2c): fixed-height grid, tiles band, trade file scroller | M | CSS + JSX | no |
| 15 | PT | Closed list loads once | Resolved in T-637 (`9b995b1`): poll `getPersonalTrades` at 30 s in session (paused while hidden; refresh on return), keyed by range. Fake-timer Vitest covers cadence and hidden/closed states; mocked Playwright proves a newly closed trade appears without reload. | S | LOGIC | [CODEX-OK] |
| 16 | PT | Orphan key card, glossary shown with Learn OFF, US-looking dates | Resolved in T-638 (`b816f73`): key cards use a 3×2 grid at 1366/1673, glossary closes with Learn OFF, and trade dates use `9 Sep`. Mocked Playwright at both sizes plus glossary/date behavior passes. Four T-607 fixture screenshots refreshed because the card geometry changed. | S | CSS + JSX | [CODEX-OK] |
| 17 | MI | First answer at 64 % of the height | One header row; tiles with micro-visuals; OI butterfly chart above the fold (2d) | M | CSS + JSX | no |
| 18 | Dashboard | DB1-DB6 | For T-552 (already in progress) | — | — | — |
| 19 | Portfolio | 80 % empty; the Kite holding not drawn | Kite holdings tiles plus an allocation donut (2e; T-529 F2) | M | LOGIC | no |
| 20 | Desk | `/inbox?limit=200` (2.5 MB) every 60 s for the history lane | Server work is in B-performance. Client side: pass `since=` or `If-None-Match` (ETag) so unchanged polls cost 304s | M | LOGIC | no |

---

## 5. "Live feel" package

Order of value: A, B and C are cheap and change the perception the most; D removes the "my click did nothing" lag; E
removes the polling latency at the source.

| Item | What | How (files) | Effort | Risk / notes |
|---|---|---|---|---|
| **A. Tick flash on changed numbers** | When a displayed number changes between renders, briefly tint the changed value: green background for up, red for down, fading over about 400 ms. Colour by day direction stays stable (the Kite pattern). Only the changed cell flashes, never the row; no flash on first render or on a symbol switch. `prefers-reduced-motion`: a 1 px underline instead. | Desk: a `flashIfChanged(node, oldVal, newVal)` helper in `desk-format.js` called from `paintRow` and the watch-card paint, plus `.tick-up` / `.tick-down` keyframes in `desk-v2.css`. Client: a `<Tick value>` component (`components/ui/Tick.jsx`) used for LTP, P&L, index Last/Chg and OI cells. | S (desk) + S (client component) + S per page wiring | Throttle: at most one flash per cell per 1 s (1 s position polls would otherwise strobe). A sign-agnostic tint (neutral flash) is safer for P&L. Acceptance: a fake-data test changes a value and asserts the class is added and then removed (`node --test`; vitest). [CODEX-OK] per page. |
| **B. Relative-time counters everywhere** | Every datum shows its age, counting up: "3 s", "1 m". The colour goes muted → amber at the configured stale limit; post-close it reads "closed · 15:30". The Dashboard and the desk already partly do this. Missing: watch cards (age is in the payload), Market insight tiles (10 s granularity), and the PT summary. | Shared `ageText(seconds, limit, phase)` in `desk-format.js` and `lib/` (client). Drive it from one 1 s clock per page (the existing `useNow` and desk interval); never one timer per element. | S | Never derive "live" from the age alone: keep the T-550 "stream live / delayed" wording. [CODEX-OK] |
| **C. Skeletons instead of "Loading..."** | Render the final layout at first paint with grey shimmer blocks at the exact row and tile sizes (fixed heights already exist: 52 px rows, 116 px cards), so nothing jumps when the data arrives. "Loading..." stays as visually hidden text for screen readers. | Desk `desk-model.js:541` empty-state branch, `.dv-skel` in `desk-v2.css`. Client `parts.jsx:129,201`, `PerformanceV2.jsx:110`, the AI panel. | S | Keep the honest rule: a skeleton never shows numbers or "0". After the T-529 B2 timeout, show "unavailable · retry", not an endless shimmer. [CODEX-OK] |
| **D. Optimistic updates for user actions** | Acknowledge, Snooze, Track/Untrack, stop save and the closed-fold toggle update the UI at once, with a "saving..." mark that resolves on the server answer or rolls back with the error. | `desk-v2.js` (ack / snooze / link actions at 1140-1165), `desk-watch.js` Track, PT `onStopSaved`. | M | Only for bookkeeping actions. **Never for Approve**: Approve stays click-only and server-confirmed (decision support; no order). Rollback must be visible. |
| **E1. SSE invalidation for desk data** | Extend the existing `/api/orchestrator/events` stream with small "changed" events (`{type:'ideas'\|'monitor'\|'alerts', seq}`), published where the inbox and alert rows are written. The desk calls `POLL.refreshNow(url)` on the event, so new ideas appear about 1 s after the write instead of 15-21 s later. Polls stay as the fallback at a slower cadence (monitor 30 s). | Server: `events.py` (typed events), publish points in the ideas/alerts writers. Client: one `EventSource` in `desk-poll.js` mapping event type to source URL. `http_perf.py` already bypasses `text/event-stream`. | M | One stream per tab (the frame and the desk share the origin only if the frame is same-origin; it is not, :3000 vs :8001, so the frame tab uses 1 SSE plus the shell polls). Payload-free events avoid a second source of truth. The poll still renders the data. |
| **E2. Price streaming to the browser** | Push position LTP and P&L from the Tracker's Kite WebSocket tick (it already has it) over SSE instead of the 1 s HTTP poll in two places (desk, PT). Optionally add index LTP for the strip and the Dashboard tiles. | Tracker: an SSE endpoint fed by its tick handler, coalesced to ≤ 4 updates/s per instrument. Desk `desk-live-prices.js`, client `live-prices.js` switch to `EventSource` with the poll as fallback. | M-L | Kite allows one session per key: the stream must come from the live machine's existing Tracker session, never a new login (and never on the dev machine). Keep "delayed" labelling when the stream is down. |
| **E3. WebSocket instead of SSE** | Not recommended now. SSE is one-way (enough for read-only decision support), already deployed, auto-reconnects and goes through the existing proxies. A WebSocket adds a protocol and infrastructure for no gain while the browser never sends trading actions over it. | — | L | Revisit only if bidirectional low-latency needs appear. |
| **F. Payload diet (supports all of the above)** | ETag / `since=` cursors on `/inbox`, `/ideas` (890 KB/60 s), `/alerts/history` (470 KB/60 s) and `/history` (283 KB). Drop the hidden v1 polls (backlog 1). | Server routers + `desk-poll.js` conditional GET | M | Overlaps with B-performance; one ticket, owned by the lead. |

Suggested sequence:
1. Release 1, about 2 days: A, B, C, backlog 5, 7, 9, 11.
2. Release 2: backlog 1 and E1.
3. Release 3: D, then E2.

Re-measure after each release with the probe in this review (requests per minute, MB per minute, DOM nodes, mutations,
time to first non-skeleton). In session, also measure idea-written → row-visible latency (target under 2 s with E1).

---

## Appendix: probe numbers (60 s, after the close, 1673x908)

| Page | DOM nodes | API calls / min | Bytes / min | Mutations / min (top) | Long tasks |
|---|---|---|---|---|---|
| Desk v2 :8001 | 12,139 (desk 1,073; hidden `#app` 11,004) | 67 | 5.0 MB | 2,573 (`.dv-pill` attributes 1,302) | 0 |
| Desk in frame :3000 | 98 (+ iframe) | 80 | 5.0 MB | 237 (shell) | 0 |
| Dashboard v2 | 633 | 21 | 0.40 MB | 485 (`phoneAge` 244) | 0 |
| Personal trades v2 | 1,407 | 21 | 0.48 MB | 642 (`INPUT` attributes 402) | 0 |
| Market insight v2 | 322 | 72 | 1.8 MB | 226 | 0 |

There were no long tasks after the close. The desk lag the client felt in session is mostly the server (B-performance:
`/monitor` 5.8 s p50) plus payload parsing (about 12 MB per minute in session per B). The UI-side items above (hidden v1,
strip churn) add to it but are not the main cause.

Endpoint timings measured now (single run, after the close):

| Endpoint | Time | Size |
|---|---|---|
| `desk/watch` | 3.04 s | 1.4 KB |
| `market-context` | 2.90 s | 1.1 KB |
| `premarket-plan` | 1.79 s | 9.6 KB |
| `inbox?mode=live&limit=200` | 0.84 s | 2.5 MB |
| `monitor?mode=live` | 0.52 s | 24 KB |
| `ideas?limit=400` | 0.42 s | 890 KB |
| `market/indices` | 0.22 s | 1.3 KB |
