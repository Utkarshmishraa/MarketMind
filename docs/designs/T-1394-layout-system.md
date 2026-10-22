# T-1394 One layout for the whole app: layout system, components, pages, performance, freeze

Status: DRAFT for owner review (22 Oct 2026 evening). Docs and mockup only; no app code until the owner approves.
Mockup: `docs/designs/T-1394-mockup/index.html` (every page at 1366x768 and 1920x1080, a Consistency view with all pages side
by side, Template + tokens, KPI card anatomy, Phone). Fixture data shaped like the real payloads read on 22 Oct.
Owner asks (22 Oct ~19:40, ~19:45): "convert entire application in one UI layout format so no two pages look different in
layout and then details can be shown in cards with KPI like display"; "make changes such that I can look at it and freeze
the UI ... no compromise on user experience and page performance". Owner choice tonight: the space-optimised List is the
Desk default (with the Desk Alert box); the Board comes later.
Builds on: T-1361 spec (`docs/designs/T-1361-ux-redesign.md`: rules R1-R9, Alert box section 1.3, colour language 3.2),
T-1382 (space budget, space-optimised List), T-1377 (half-height expandable cards), T-1348 (Desk 4-line card).
Invariants kept: decision support only (no order is ever placed; no "buy now" wording), honest labels (LIVE / DELAYED /
STALE / CLOSED / REPLAY / PAPER / SIMULATED / MODELLED), every live number has an age, no score / rating / STRONG BUY
wording, open risk only in the top bar (never a P&L figure there), personal limits are advisory, type scale 12/14/16/20.

---

## 1. Principles

1. **One layout.** Every page is the same five zones in the same place: top bar · page bar · KPI strip · content (card grid,
   or list + card grid) · Alert box. Only the content of the zones changes. A trader who knows one page knows all of them.
2. **The 3-second test** (T-1361): within 3 s the trader can say what he holds (top bar risk pill), what needs a decision
   (Alert box + Desk KPIs), what changed (Alert box newest first) and whether the data is fresh (ages everywhere).
3. **KPI first, detail second, history third.** The KPI strip answers the page's questions in numbers; cards hold the facts
   behind them; the drawer holds the full detail, the basis and the history. Nothing is shown twice on one screen.
4. **Every pixel earns its place.** No banners, no repeated counts, empty or unavailable states are one line, no blank
   reserved areas, at most 10 cards visible.
5. **Layout values live in one config**, read by the code and by the tests (owner 22 Oct: tests check behaviour and the
   trader's needs, not frozen pixels).

## 2. Shell (identical on every page, web and Desk)

| Zone | Size | Content | Rule |
|---|---|---|---|
| Top bar | `top-h` 36 px, one line | name · 8 page links · **Open n · risk Rs x at stops** pill · one status group (mode SHADOW, session, Kite, data age) · clock | open risk only, never P&L (owner 22 Oct); red outline when an open trade is within 10 % of its stop; click -> Trades |
| Navigation | in the top bar | Dashboard · Desk · Trades · Options · Charts · News · Backtest · System | T-1361 section 1.2: Insight -> Options, News its own item, Portfolio -> Trades > Holdings, Paper ledger -> Backtest > Paper results, AI health and Dev board -> System tabs; old URLs redirect |
| Alert box | `box` 280 px at 1366, 320 px at >= 1600; full height right | the one Alert box (T-1360 / T-1361 section 1.3) | never hides, never overlaps; collapse to a 40 px strip; phone: bottom bar |

The Desk uses the same shell. Inside the web app the Desk frame hides its own top bar and Alert box (postMessage
handshake, T-1361 1.3); stand-alone (:8001) it renders them from the same component code.

## 3. The page template

```
+--------------------------------------------------------------------------------+-----------+
| TOP BAR 36: MarketMind | 8 pages | Open 3 · risk Rs 16,394 at stops | SHADOW · IN SESSION · Kite OK · Data 2 s | 12:03 |
+--------------------------------------------------------------------------------+-----------+
| PAGE BAR 32: Page name | tab · tab · tab                      page controls -> |  ALERTS   |
+--------------------------------------------------------------------------------+  box      |
| KPI STRIP 60: [KPI][KPI][KPI][KPI][KPI](+[KPI] at 1920)                         |  280/320  |
+------------------+-------------------------------------------------------------+           |
| LIST (optional)  | [case card, Desk only, 3 lines]                             |           |
| 400 / 480 px     | CARD GRID: cols x 4 equal half-height rows, <= 10 cards     |           |
| 4-line cards     |  [card][card][card]                                         |           |
|                  |  [card][card][tall ]                                        |           |
|                  |  [ wide card ][tall ]                                       |           |
|                  |  [card][card][More (n)]                                     |           |
+------------------+-------------------------------------------------------------+-----------+
                         DRAWER (45 % of the content area) slides over from the right, left of the Alert box
```

### 3.1 Page bar (`bar-h` 32 px)
Page name (16 px bold) + the page's tabs (T-1361 section 2: Trades Today · History · Holdings; Backtest Idea families ·
Paper results · Test a day · Run a backtest; System Health · Kite login · Settings · AI service · Jobs · Dev board; Desk
List · Board · Review; Options NIFTY · BANKNIFTY). Right side: the page's own controls and its one honest label (LIVE · Kite,
CLOSED · last session, filters, search). Pages without tabs still show the bar (the page name), so the KPI strip never
moves between pages.

### 3.2 KPI strip and the KPI card
- **How many:** 5 at 1366 (about 205 px each), 6 at 1920 (about 260 px), on a phone a sideways-scrolling row (150 px each,
  2.5 visible). A page defines 6 KPIs in priority order; at 1366 the 6th (least important) is not shown and stays one click
  away in the drawer of the 5th. Never more than 6.
- **Anatomy (`kpi-h` 60 px, two lines):**
  - line 1: label in plain words (12 px muted) + "?" (glossary: what it is + which field it comes from) + **age** right
    (12 px, "7 s", amber "STALE 3 min" over the stale limit);
  - line 2: **value** (20 px bold, tabular figures) + unit (12 px) + **change** right (12 px, with a sign; up/down blue/orange
    for price direction, green/red for money in or against your favour);
  - **state**: a 3 px left stripe in the one colour language (green fine, amber careful / stale, red money at risk, purple
    to decide, grey information). Text always says it too (never colour alone).
  - States: stale -> value greyed, age amber; unavailable -> the value slot says why in words ("Not available"), line 1
    keeps the last good time; never a blank, never a spinner over 10 s.
  - Click / Enter -> the drawer with the KPI's basis, source field, history today and the rule behind its colour.
  - Text budget: value <= 10 characters, change <= 12 characters at 1366 (the guard test checks for truncation).
- **What makes a good KPI here:** it answers one of the trader's questions in one number he can act on (money now, what to
  decide, is the data fresh, is something broken); it comes from one field of a real payload (named in section 6); it has
  an age and a colour rule; it is not repeated elsewhere on the screen (open risk is in the top bar, so no page repeats it).
  Not KPIs: counts of internal events, config values, ids, anything without an age.

### 3.3 Card grid
- **Columns:** full-width pages 3 at 1366, 4 at 1920; pages with a list column 2 at 1366, 3 at 1920; phone 1.
- **Rows:** always 4 equal half-height rows that fill the grid area (owner T-1377: half-height cards, expandable). At
  1366x768 a row is about 125-150 px, at 1920x1080 about 200-225 px.
- **Packing (one algorithm, both implementations):** cards are placed in reading order, first fit; a card takes 1 slot, a
  tall card 2 rows, a wide card (chart, OI ladder, table) 2-3 columns and 2-3 rows (R3 exception). **At most 10 cards**;
  when more exist the last slot is a "More (n)" card listing the rest. Then each card **grows down** into free cells below
  it, so no slot stays blank and nothing scrolls the page. (The mockup implements this as `layoutCards`.)
- **Expand:** "more" on a card grows it one row in place (only into a free cell, else it opens the drawer); a card's body
  scrolls inside, never grows the page.
- **Card anatomy:** header line (14 px bold title in plain words, state chip or age right, "more"), body (14 px, the
  first line is the answer, R4), optional footer (12 px source / age). Click on the title -> drawer. Padding 10, radius 8.
- **Empty / stale / unavailable:** one 12 px line in the card ("Not available: Tracker not read since 12:01 · last good
  12:01"); stale cards grey their numbers and show an amber "STALE 2 min" chip. A card that is empty for the whole session
  is not shown at all (its slot goes to the next card).

### 3.4 List column (Desk, Trades, Charts)
A scrolling list on the left, `list` 400 px at 1366 / 480 px at 1920 (Charts picker 260 / 300). Desk and Trades use the
T-1348 4-line card (86 px) or the 2-line row (46 px); sections in priority order (money at risk first), each section head
says its count once; folded lines at the foot (Done today · Hard to exit · Held by backtest). A section that does not fit
shows its head only; its KPI opens the full list in the drawer.

### 3.5 Drawer
Slides over the content from the right, left of the Alert box, `drawer` 45 % of the content area; Esc or "Close · Esc"
closes it; focus moves into it and back. Content: the item's title + state, then its full detail, the basis (source field,
rule, as-of time) and today's history. Opened from a card title, a KPI, or a list row (Board). One drawer at a time.

### 3.6 Breakpoints
| Width | Alert box | KPIs | Grid cols (full / with list) | List | Notes |
|---|---|---|---|---|---|
| 1366x768 (owner laptop class) | 280 | 5 | 3 / 2 | 400 | the design target; nothing scrolls the page |
| 1600-1919 | 320 | 6 | 4 / 3 | 440 | |
| 1920x1080 | 320 | 6 | 4 / 3 | 480 | |
| < 780 (phone, read-only) | bottom bar + sheet | scroll row | 1, natural height | list first | never sounds, no Seen button (T-1361) |

## 4. Layout tokens and config (one source)

One source, two outputs, one guard:
- `mia/config/ui/tokens.json`: colours (section 3.2 of T-1361), type scale 12/14/16/20, radius, spacing step.
- `mia/config/ui/layout.json`: the layout values below (the mockup's `LAYOUT` object is this file).
- `scripts/ui_tokens.py` generates `mia/web/app/ui-tokens.css` and `mia/orchestrator/dashboard/ui-tokens.css` (identical
  `:root` blocks, header "generated, do not edit") and `mia/web/lib/ui-layout.js` (the layout numbers for code and tests).
- Guard `tests/ops/test_ui_tokens.py`: both CSS files equal the generator output byte for byte; no hex colour or px layout
  value outside the token files in `globals.css` / `desk-v2.css` (allow-list for legacy until each page is moved).

```json
{
  "topH": 36, "barH": 32, "kpiH": 60, "gap": 8, "pad": 8, "radius": 8, "rows": 4, "maxCards": 10, "rowCard": 86,
  "rowLine": 46, "drawerPct": 45, "kpiMax": 6,
  "bp": {
    "1366": {"box": 280, "list": 400, "picker": 260, "cols": {"full": 3, "list": 2}, "kpis": 5},
    "1600": {"box": 320, "list": 440, "picker": 280, "cols": {"full": 4, "list": 3}, "kpis": 6},
    "1920": {"box": 320, "list": 480, "picker": 300, "cols": {"full": 4, "list": 3}, "kpis": 6},
    "phone": {"maxWidth": 779, "kpiWidth": 150, "cols": 1}
  },
  "text": {"kpiValueMax": 10, "kpiChangeMax": 12}
}
```

Tests read these values (e.g. "the grid has `rows` equal rows", "at most `maxCards` cards", "KPI count = `bp[w].kpis`")
instead of literal pixels, so a reviewed layout change is one config edit.

## 5. Shared components (Desk vanilla JS + web React)

One spec, two thin implementations, the same CSS classes and tokens, one parity test.

| Component | Web (`mia/web/components/ui/`) | Desk (`mia/orchestrator/dashboard/`) | Contract |
|---|---|---|---|
| Tokens | `ui-tokens.css` (generated) | `ui-tokens.css` (generated) | section 4 |
| `Shell` (top bar, nav, risk pill, status group) | `shell/Shell.jsx`, `Strip.jsx` | `desk-shell.js` (stand-alone only) | section 2 |
| `PageBar` | new `PageBar.tsx` | `desk-v2.js` header | name, tabs, controls, label |
| `KpiStrip` / `KpiCard` | new `KpiCard.tsx` | new `ui-kpi.js` | section 3.2; props `{label, value, unit, change, changeTone, ageS, staleAfterS, state, help, source}` |
| `Card` | `Card.tsx` (extend) | `.dv-card` | section 3.3 anatomy; `state: ok/stale/na` |
| `CardGrid` | new `CardGrid.tsx` | new `ui-grid.js` | the packing algorithm of 3.3 as one pure function `layoutCards(cards, cols, layout)` |
| `Chip` | `StatusChip.tsx` | `.dv-chip` | word + tier colour, never colour only |
| `Money` | new `Money.tsx` | `desk-format.js` | `₹42,264`, `-₹2,161`, `+₹4,821`; per lot and total; sentence form "Rs" allowed in prose |
| `Age` | `StatusChip` variant | `.dv-age` | "8 s", amber over the stale limit, red over 3x |
| `Glossary "?"` | new `Glossary.tsx` | `desk-model.js` glossary | one file `mia/config/glossary.yaml` (T-1359) |
| `ShowDetails` / "more" | new | `.dv-more` | grows the card one row or opens the drawer |
| `Drawer` | new `Drawer.tsx` | new `ui-drawer.js` | section 3.5; Esc, focus trap, one at a time |
| `EmptyState` / `StaleState` / `UnavailableState` | existing, aligned | `.dv-empty` | one line, reason in words, last good time |
| `AlertBox` | `alerts-global/AlertBox.jsx` | `alerts-fx.js` render target | T-1361 1.3 |

**Keeping the two identical.** (1) The packing and formatting logic (`layoutCards`, money, age, KPI state rules) is
plain ES modules in `mia/web/lib/ui-core/*.js`, served to the Desk as static files and imported by React: one code, not
two copies. (2) Both render the same class names on the same tokens. (3) `tests/e2e/ui-parity.cjs` renders the same
fixture KPI strip and card grid in the web (Playwright on `/` fixture route) and the Desk (`desk-fixture.cjs`) and compares
computed boxes and styles per component (heights, paddings, font sizes, colours) within 1 px. (4) The token guard of
section 4.

## 6. Pages

Every KPI below names its source field in a payload read on 22 Oct (read-only GETs on :3300). "Removed" lists what leaves
the page (it moves to a card, the drawer, System, or is deleted).

### 6.1 Dashboard (`/dashboard`) — how is the market moving today, in one look
| KPI | Source |
|---|---|
| NIFTY 50 | `/api/market/indices` `indices[NIFTY].last`, `percent_change`, `age_seconds`, `orchestrator.status` (LIVE / DELAYED / CLOSED) |
| NIFTY BANK | same, `indices[BANKNIFTY]` |
| India VIX | `vix.current`, `vix.percent_change` |
| Stocks up / down | `breadth.advances`, `breadth.declines`, `breadth.constituents_quoted` |
| My day, net | Tracker `/api/tracker/personal/day` `closed_net`, `trades`, `wins`, `as_of` |
| FIN NIFTY (6th) | `indices[FINNIFTY]` |
Cards: NIFTY 50, NIFTY BANK, My day, Breadth, Sectors, Biggest moves, Market news (3 headlines), India VIX, FIN NIFTY,
NIFTY 50 heatmap (wide). Drawer: an index's day chart and levels; My day's trades. Removed: "Needs you" block, "From the
Desk" text, per-card "not a recommendation" (one footer line), the separate index strip.

### 6.2 Desk (`/orchestrator`) — my open trades and the few ideas worth deciding on (space-optimised List, owner 22 Oct)
| KPI | Source |
|---|---|
| Open trades (state red if any at its stop) | Tracker positions `items`, Desk model position rows (`pastSl`, alerts) |
| Decide now | monitor queue rows in the "entry reached" section (T-1348 lane) |
| Waiting for entry (nearest %) | monitor rows waiting · `distPct` of the nearest |
| Losses in a row | `/api/orchestrator/risk-day` `pattern.facts.losses_in_a_row` (advisory, warns at the owner's preference) |
| NIFTY | `/api/market/indices` |
| Done today (6th) | Tracker closed legs today + ended ideas |
Layout: list column (My trades -> Decide now -> Waiting -> folded Done / Hard to exit / Held by backtest), 3-line case card
with the decision buttons, 8 half-height cards (Four questions, Money, Past results, AI note, Idea, Market, Events, Premium
today). The 30 px market line of T-1382 folds into the KPI strip (NIFTY and losses-in-a-row become KPIs). Drawer: Waiting
list (from its KPI), full Evidence, alert history. Board view: a page-bar tab, later (owner). Removed: banner rows, header
count chips, Decision card, phase chips on cards (T-1382 space budget).

### 6.3 Trades (`/personal-trades`, tabs Today · History · Holdings) — what my money is doing now, and how today went
| KPI | Source |
|---|---|
| Net today (after charges) | Tracker `personal/day.closed_net`, `trades` |
| Won / lost | `day.wins`, `day.losses` |
| Open now | `personal/positions?status=open` `items.length`, unrealised |
| Charges today | `day.costs` (breakdown in the drawer: `charges_breakdown`) |
| Given back | `day.given_back_from_peak`, `peak_realised_net` |
| Losses in a row (6th) | `risk-day.pattern.facts.losses_in_a_row` |
List: Open now (money at risk first) + Closed today; cards for the selected trade: Now, At the stop, Targets, Your plan and
GTT, Premium today, Journal, Events, How the money is counted. Holdings tab KPIs: Holdings value (`zerodha/holdings`
quantity x `ltp`), Total P&L (`pnl`), Today (`dayChangePct`), Holdings count, Cash (`risk-day.account.live_cash`),
Imported list. Removed: the 7 summary tiles (now the KPI strip), developer text (`net_today = ...`), filter row (two red
chips only: Rule broken, No stop).

### 6.4 Options (`/market-insight`, was Insight; tabs NIFTY · BANKNIFTY) — where option sellers and buyers are crowding
| KPI | Source (`/api/market-insight/oi/analytics/{symbol}`) |
|---|---|
| Spot · ATM | `spot_price`, `atm_strike`, `timestamp`, `source` (KITE / KITE_CLOSED) |
| Most puts at | `walls.support_strike`, `support_strength` (label "crowding, not a floor": `walls.caveat`) |
| Most calls at | `walls.resistance_strike`, `resistance_strength` |
| Puts vs calls | `pcr` (words: more puts / more calls) |
| ATM straddle | `straddle.combined_premium`, `decay_pct`, `status` |
| Writers (6th) | `pressure.call_writer_pressure_pct`, `put_writer_pressure_pct`, `dominant_side` |
Cards: Open interest by strike (tall; `strike_comparison`), Change in open interest today (wide; `timeline`), What this
means (words + caveat), Max pain (behind "?": descriptive only), Near-the-money signals (`signals/atm-signals`). Removed:
6 repeated tiles, STALE / CONFIG / DATED banners (card chips), "UNCALIBRATED band" first-line text.

### 6.5 Charts (`/chart`, tabs Premium · Underlying) — a trade's or idea's premium with my levels
KPIs: Premium now (candles last + age), To your stop (rupees for the lots), To Target 1, Day range, Underlying, Lots traded.
Picker list left (my trades, ideas, indices); one wide chart card (2 cols x 3-4 rows), Levels, Session facts. Removed: two
half-visible stacked charts, legend sentences (legend icon), duplicated contract footer; fix the 0x0 "?" (shared Glossary).

### 6.6 News (`/ai/news`, tabs India · World) — what news could move the market today
KPIs: Stories today, About your stocks (`detail.ticker` in my symbols), Newest (max `timestamp`), Negative tone
(`detail.sentiment`), Outlets (`sourceCount`), Feed state. Cards: one story per card (source tag + headline + tone chip),
10 visible, More. Removed: knowledge document counts and feed errors (System > AI service), match-tag lines.

### 6.7 Backtest (`/backtesting`, tabs Idea families · Paper results · Test a day · Run a backtest)
| KPI | Source |
|---|---|
| Idea families | `/api/orchestrator/backtest/families` `families.length` |
| Made money / Lost money | `families[].expectancy_rs` sign |
| Trades tested | sum `families[].trades`, `from_session` / `to_session` |
| Results through | `freshness.covered_through`, `freshness.state`, `run.finished_at` |
| Paper results (6th) | `/api/orchestrator/paper-ledger` `cells[].n` vs `min_n` ("too few to judge") |
Cards: one per family (rupees per trade after costs, trades, Target 1 rate vs break-even, certification), Held from alerts
today, How to read this, Rules version (`state: OLDER_VERSION` -> amber "Built for an older rules version", honest).
Removed: "Unproven" next to negative figures (say "Lost money in testing"), rule hashes in first lines (drawer).

### 6.8 System (`/system`, tabs Health · Kite login · Settings · AI service · Jobs · Dev board)
| KPI (Health) | Source |
|---|---|
| Overall | `/api/operations/board` `header.overall` (OK / DEGRADED -> words "Running" / "Slow") |
| Kite | `/api/broker/kite/status` `connected`, `connectedSince` (never any token field) |
| Nightly jobs | `/api/orchestrator/batch-health` `jobs[].status` SUCCESS count |
| Incidents today | `header.incidents_today.count`, `needs_human` |
| Kite API use | `header.kite_usage.status`, quote rate |
| Data (6th) | `batch-health.minute_history_data.state`, `backtest_results.state` |
Cards: one per service (`cards[]`: health, p95, freshness, restarts), nightly jobs, backtest results. AI service tab KPIs:
AI (`ai.runtime.state`), Answer time (`latency.p50_seconds`), Slowest answers (`p95_seconds`), Errors 24 h
(`errors.error_rate`), Requests 7 days (`requests.total`), GPU memory free (`gpus[0].vram_free`). Removed: "GET
/api/operations/board" text, skeleton bars that never resolve, raw service ids.

## 7. Performance budget (enforced by the gate)

### 7.1 Measured today (read-only, :3300 live, 22 Oct ~18:15 IST, market closed, 1366x768, first 10 s, headless Chromium on the live PC)
| Page | LCP ms | CLS | JS KB | CSS KB | Data KB | Total KB | Requests | Notes |
|---|---|---|---|---|---|---|---|---|
| /dashboard | 172 | **0.322** | 212 | 41 | 55 | 316 | 41 | layout shift on load |
| /orchestrator (Desk) | 132 | 0.002 | 561 | 95 | 315 | **984** | 81 | ideas 85 KB, session-outcomes 58 KB, inbox 39 KB |
| /personal-trades | 132 | 0.032 | 251 | 44 | 77 | **380** | 37 | 30-day trades read 44 KB on load |
| /market-insight | 84 | 0.025 | 260 | 48 | 375 | **692** | 44 | `oi/analytics/NIFTY` 135 KB read **twice**, atm-signals twice |
| /chart | 96 | **0.506** | 294 | 41 | 113 | **459** | 39 | positions read twice |
| /ai/news | 684 | 0.015 | 216 | 34 | 42 | 299 | 36 | |
| /backtesting | 128 | **0.181** | 218 | 36 | 27 | 289 | 37 | |
| /paper-ledger | 172 | 0.084 | 198 | 36 | 17 | 257 | 30 | |
| /system | 168 | **0.385** | 253 | 42 | 100 | **406** | 51 | settings-overview 56 KB on load, 3,175 DOM nodes |
| /ai | 152 | 0.007 | 216 | 34 | 21 | 277 | 36 | |
| /portfolio | 68 | 0.021 | 224 | 37 | 60 | 328 | 37 | |
Service p95 from `/api/operations/board` (last hour): decisions 1,729 ms, server 1,305 ms, market-data 425 ms, trades 267
ms, AI answers 29.9 s (p50 4.5 s). Script: scratchpad `t1394/perf.cjs` (no clicks, GET only); to be committed as the gate
probe in ticket F2.

### 7.2 Budget per page (targets; the gate fails above them)
| Metric | Budget | How measured | Test to extend |
|---|---|---|---|
| KPI strip visible (all KPI values painted) | <= 800 ms on the owner's PC class (live PC, RTX 5070 Ti laptop), <= 1.5 s on the dev PC | Playwright: navigation start -> `[data-kpi-ready]` attribute set when every KPI has a value or a reason | new `mia/web/tests/e2e/t1394-perf-budget.spec.ts`; Desk: `tests/e2e/desk-perf-ui.cjs` |
| LCP | <= 1.0 s (loopback) | PerformanceObserver `largest-contentful-paint` | same spec |
| CLS | **0** on load and across 3 polls (<= 0.001 measured) | `layout-shift` observer while the fake clock advances 3 poll intervals with changed fixture data | extend `tests/e2e/cls-check.cjs` (today it checks load only) |
| First-10-s transfer per web page | <= 330 KB (T-1283 B6), JS <= 230 KB, CSS <= 40 KB, data <= 60 KB | Playwright `request.sizes()` on mocked data | extend `mia/web/tests/e2e/t1266-page-weight.spec.ts` with per-type budgets from `mia/config/ui/perf-budget.json` |
| Desk first-10-s transfer | <= 600 KB now, <= 400 KB after the one-writer snapshot (T-1380) | same, `desk-fixture.cjs` | new `tests/e2e/desk-weight-ui.cjs` |
| Desk refresh (poll -> painted) | < 1 s p95 (with T-1380) | timestamp in the snapshot vs paint mark `desk:painted` | `desk-perf-ui.cjs` + live probe |
| Interaction latency | card "more" <= 100 ms; drawer first frame <= 100 ms (slide 200 ms); Alert box Seen <= 300 ms to visual (optimistic, server confirms) | Playwright: event -> `requestAnimationFrame` paint mark (`performance.measure`) | `t1394-perf-budget.spec.ts`, `desk-alert-review-ui.cjs` |
| API p95 a page depends on | decisions monitor/snapshot <= 500 ms; market-data <= 500 ms; trades <= 300 ms; server <= 500 ms | `/api/operations/board` `cards[].p95_ms` during a session | live check list + `scripts/precheck.sh ops` probe warning (gate warns, owner decides) |
| No duplicate reads | each URL at most once in the first 10 s | request log in the weight spec | `t1266-page-weight.spec.ts` |
| DOM size | <= 1,500 nodes per page | `document.querySelectorAll('*').length` | weight spec |
| Heap | no growth > 20 % over 10 min of polls | `performance.memory` in a soak | existing client heap check (T-1121) |
Budgets live in `mia/config/ui/perf-budget.json`; the specs read them. Over budget on the release gate = fail; the owner
can approve a thin, reasoned exception per page in the ticket (owner 22 Oct "gates warn, owner decides").

## 8. Freeze plan (after the owner approves the mockup)

1. **Lock** `mia/config/ui/tokens.json`, `layout.json`, `perf-budget.json`, the component contract (section 5) and the
   generated CSS. `mia/config/ui/FROZEN.sha256` holds their hashes.
2. **Guard** `tests/ops/test_ui_freeze.py` (runs on every develop push and in the release gate): recomputes the hashes and
   fails when they differ from `FROZEN.sha256`. `FROZEN.sha256` may change only in a commit whose message contains
   `UI-CHANGE approved by owner (T-xxxx)`, checked by `.githooks/commit-msg` and again in the gate (`git log` of that file);
   the ticket row records the owner's words. Never `--no-verify`.
3. **Visual baselines** (fixture data only, fixed clock, never live P&L): the 8 pages + Trades > Holdings + System > AI at
   1366x768 and 1920x1080, Desk and Trades at 390x844, plus: drawer open, Alert box states (new stop, busy, empty, stale,
   unreadable), KPI states (ok, stale, unavailable). Stored with the Playwright specs; a baseline update needs a stated
   reason and the owner's "UI-CHANGE approved" note, never to hide a diff.
4. **Behaviour tests stay layout-free** (owner 22 Oct): they read `layout.json` (count of KPIs, rows, max cards) and check
   the trader's needs (KPI values present with ages, open trades visible without scroll at 1366, drawer opens and closes).

## 9. Review path

1. **Mockup** (this): owner reviews `docs/designs/T-1394-mockup/index.html` at 1366 and 1920, the Consistency view and the
   KPI selection per page; changes go into the mockup until he says freeze.
2. **Freeze**: tokens + layout + perf budgets + component contract locked (section 8, F1).
3. **Real preview on the dev stack** (`localhost:3000`, T-1137 two stacks) with real data, page by page as each ticket lands;
   the dev stack never logs in to Kite. The owner looks at it in his Chrome at 1366 and 1920.
4. **Gate** (full release gate incl. the perf budget and visual baselines) -> deploy to `:3300` outside 08:15-15:45 ->
   live check in the owner's Chrome, evidence in the day's check list -> DONE.

## 10. Build order (small tickets; Claude builds web and Desk; each ticket: Playwright test that fails on the old behaviour, FUNCTIONAL + UX acceptance, precheck)

| # | Ticket | Files | Acceptance | Test |
|---|---|---|---|---|
| B0 | Tokens + layout + perf-budget config, generator, token guard | `mia/config/ui/*.json`, `scripts/ui_tokens.py`, generated CSS x2, `mia/web/lib/ui-layout.js` | one source; both CSS identical; no drift | `tests/ops/test_ui_tokens.py` |
| B1 | Shared core: `layoutCards`, money, age, KPI state rules as ES modules | `mia/web/lib/ui-core/*.js` | pure, unit-tested, served to the Desk | `npx vitest run lib/ui-core` |
| B2 | Web components: PageBar, KpiStrip/KpiCard, Card, CardGrid, Drawer, states | `mia/web/components/ui/*` | section 3 on a fixture page; no page scroll at 1366 | `t1394-components.spec.ts` (+ baselines) |
| B3 | Desk components (vanilla) on the same core and classes | `mia/orchestrator/dashboard/ui-*.js`, `desk-v2.css` | parity within 1 px | `tests/e2e/ui-parity.cjs` |
| B4 | Shell: top bar (risk pill, status group), 8-page nav + redirects, Alert box mount (absorbs W1/W2, D1) | `shell/*`, `alerts-global/AlertBox.jsx`, `alerts-fx.js` | T-1361 1.1-1.3 | `t1361-shell-nav.spec.ts`, `t1360-alert-box.spec.ts`, `desk-alert-box-ui.cjs` |
| B5 | Perf harness: budgets from config, CLS across polls, interaction marks, duplicate-read check | `t1394-perf-budget.spec.ts`, `cls-check.cjs`, `t1266-page-weight.spec.ts` | fails on today's numbers where over | itself |
| P1 | Desk: KPI strip + space-optimised List + case card + 8 half-height cards (absorbs D2, D3) | `desk-v2.js`, `desk-model.js`, `desk-v2.css` | open trades + decisions + Alert box without scroll at 1366; refresh < 1 s with T-1380 | `desk-case-cards-ui.cjs`, `desk-left-column-ui.cjs` |
| P2 | Trades + Holdings on the template (absorbs W5) | `components/personal/*`, `holdings/*` | 6 KPIs from day/positions; list + cards; 380 -> <= 330 KB | `t1394-trades.spec.ts` |
| P3 | Dashboard (absorbs W4) | `components/dashboard/*` | CLS 0.32 -> 0 | `t1394-dashboard.spec.ts` |
| P4 | Options (absorbs W6) | `components/market-insight/*` | one read of oi/analytics (692 -> <= 330 KB) | `t1394-options.spec.ts` |
| P5 | System + AI + Dev board tabs (absorbs W8 part) | `components/system/*`, `components/ai/*` | CLS 0.39 -> 0; settings read on its tab only | `t1394-system.spec.ts` |
| P6 | Backtest + Paper results + Test a day (absorbs W8 part) | `components/backtesting/*`, `paper-ledger/*` | CLS 0.18 -> 0; older-version label | `t1394-backtest.spec.ts` |
| P7 | News (absorbs W8 part) | `components/ai/news*` | story cards, 6 KPIs | `t1394-news.spec.ts` |
| P8 | Charts (absorbs W7) | `components/chart/*` | CLS 0.51 -> 0; one positions read; one chart | `t1394-charts.spec.ts` |
| F1 | Freeze: FROZEN.sha256 + guard + commit-msg hook + all visual baselines | `mia/config/ui/FROZEN.sha256`, `tests/ops/test_ui_freeze.py`, `.githooks/commit-msg` | change without the owner note fails | itself |
| F2 | Live performance probe in the gate's post-deploy smoke (read-only) | `scripts/` probe from `t1394/perf.cjs` | report per page vs budget | smoke |
Order: B0 -> B1 -> B2 + B3 -> B4 -> B5 -> P1 (Desk first: owner's choice) -> P2 -> P3 -> P4 -> P5 -> P6 -> P7 -> P8 -> F1
(F1 can land right after the owner's freeze, before the pages, so every page lands on frozen tokens).

## 11. Points for the owner

1. KPI choice per page (section 6): the 6th KPI is hidden at 1366. Swap any KPI you would rather see.
2. Money in KPIs uses the ₹ sign (compact); sentences keep "Rs".
3. The Desk KPI strip replaces the T-1382 market line; it costs 28 px of list height at 1366, so the Waiting section shows
   only its head there (its KPI opens the full list in the drawer). At 1920 three waiting cards show.
4. On days with little data (Holdings with one stock, AI with no traffic) cards grow to fill the grid and show their full
   detail; the alternative is visible empty grid space.
