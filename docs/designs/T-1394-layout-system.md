# T-1394 One layout for the whole app: layout system, components, pages, performance, freeze

Status: DRAFT for owner review (22 Oct 2026 evening). Docs and mockup only; no app code until the owner approves.
Mockup: `docs/designs/T-1394-mockup/index.html`. It opens on **Recommended** (the Desk in the recommended shell, why it
is best and the pixel budget); then every page at 1366x768 and 1920x1080, a Consistency view with all pages side by side,
Template + tokens, KPI card anatomy with the Market panel states, and Phone. Fixture data shaped like the real payloads.
Revision 22 Oct ~20:15-20:20 (owner): "I should be able to see indices prices always on screens ... remove repetitive display
of the same ... centralised common details to one place so it's visible all the time like alerts"; "refactor header footer
if needed and move things freely and show me the best mockup". Sections 2, 2.1, 3, 4 and 6 below are the revised version.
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

1. **One layout.** Every page is the same zones in the same place: header (pages + this page's tabs) · KPI strip · content
   (card grid, or list + card grid) · a full-height right rail with the **Market & status panel** on top and the **Alert
   box** under it. Only the content of the zones changes. A trader who knows one page knows all of them.
2. **Common facts in one place, always visible.** Index prices, session and time left, clock, SHADOW mode, Kite, data age
   and open risk live only in the Market & status panel. No page, header, chip or footer repeats them.
3. **The 3-second test** (T-1361): within 3 s the trader can say what he holds (risk line in the Market panel), what needs a decision
   (Alert box + Desk KPIs), what changed (Alert box newest first) and whether the data is fresh (ages everywhere).
4. **KPI first, detail second, history third.** The KPI strip answers the page's questions in numbers; cards hold the facts
   behind them; the drawer holds the full detail, the basis and the history. Nothing is shown twice on one screen.
5. **Every pixel earns its place.** No banners, no repeated counts, empty or unavailable states are one line, no blank
   reserved areas, at most 10 cards visible.
6. **Layout values live in one config**, read by the code and by the tests (owner 22 Oct: tests check behaviour and the
   trader's needs, not frozen pixels).

## 2. Shell (identical on every page, web and Desk) — recommended

| Zone | Size | Content | Rule |
|---|---|---|---|
| Header | `top-h` 36 px, one line, content width only | name · 8 page links · this page's tabs (right, after a divider) · at most one page control (Charts interval, News window) · right end: **IST clock** (HH:MM; the refresh age on hover and turning amber when stale) · Refresh icon · **? menu** (Help, Learn mode, Density compact/comfort, version) | the page bar of the first draft is merged in (-32 px); no status, no prices, no money here. Owner 22 Oct 19:05: "make sure we are not removing time from header" - the clock stays in the header |
| Market & status panel | top of the right rail, `mkt-h` 186 px, rail width (280 / 320) | session + time left · SHADOW · Kite · data age · **Open n · risk Rs x at stops** (never P&L) · NIFTY 50, BANK NIFTY, FIN NIFTY, MIDCAP, India VIX (last, change %, direction cue, age) | always visible, never scrolls; section 2.1 |
| Alert box | the rest of the rail | the one Alert box (T-1360 / T-1361 section 1.3) | at 1366 shows 4 alerts; unacknowledged CRITICAL pinned on top |
| Footer | none | deleted, nothing lost (owner 22 Oct 19:05): status pills -> Market panel; clock, Refresh + refreshed time, Help, Learn, Density, version -> header right end and its ? menu; Other pages links -> nav or System tabs | the B4 test asserts every old footer item is present at its new place |

Navigation (T-1361 section 1.2): Dashboard · Desk · Trades · Options · Charts · News · Backtest · System; Insight -> Options,
Portfolio -> Trades > Holdings, Paper ledger -> Backtest > Paper, AI health and Dev board -> System tabs; old URLs redirect.
Tab labels are short so the header fits at 1366 (System: Health · Kite · Settings · AI · Jobs · Dev board; Backtest: Idea
families · Paper · Test a day · Run a test). The Desk inside the web app hides its own header and rail (postMessage
handshake, T-1361 1.3); stand-alone (:8001) it renders them from the same component code.

**Why this is best (pixel budget, 1366x768):**

| | App today (Desk, measured) | T-1394 first draft | Recommended |
|---|---|---|---|
| Shell height above the page content | strip 40 + NOTE/CRITICAL banners 64 + chip row 34 = 138 px | top bar 36 + page bar 32 = 68 px | **36 px** |
| Footer | status bar + links | none | **none** |
| Index prices on screen | Dashboard cards, Desk header (NIFTY, BANKNIFTY), Options spot | Dashboard KPIs only | **every page: 4 indices + VIX, one place** |
| Session / Kite / mode / risk shown | top strip, Desk header, System page, footer | top bar | **Market panel only** |
| Card grid height (Dashboard) | - | 614 px | **646 px** (1920: 926 -> 958) |
| Desk at 1366: open trades / decisions visible | 1 of 12 / 2 | 3 / 3 | **3 / 3 + the Waiting head** |
| Alert list | banners | about 670 px | about 480 px: 4 alerts visible |
Not chosen: a ticker strip under the header (costs 28 px on every page and needs about 1,250 px for the indices plus status,
which does not fit at 1366); folding the indices into the top bar (no room beside 8 page links); keeping the status in the
header (that repeats what the panel shows).

### 2.1 Market & status panel (one place, always visible)
- **Content, top to bottom:** session chip ("IN SESSION · 3 h 19 m left" / "CLOSED · opens Fri 09:15" / "PRE-OPEN"); the clock is in the header, not repeated here;
  "SHADOW · Kite OK · Data 2 s" (Kite red "Kite logged out" when the session ends); the open-risk line with a red outline
  ("Open 3 · risk ₹16,394 at stops", click -> Trades; never a P&L figure); one row per index: name, last price (tabular),
  direction cue ▲/▼ + change % (blue up / orange down with a sign), age.
- **Indices actually served** (`GET /api/market/indices`, read 22 Oct): NIFTY (NIFTY 50), BANKNIFTY, FINNIFTY (NIFTY FIN
  SERVICE), MIDCPNIFTY (NIFTY MIDCAP SELECT) and `vix` (India VIX). **SENSEX is not served** by that endpoint (the app only
  knows SENSEX option contracts); adding it needs a Kite index quote in insight-data: a separate ticket if the owner wants it.
- **Honest states:** market closed -> values from the last session, ages say "close"; over the stale limit -> prices grey,
  ages amber, and one amber line "Index prices 2 min old: stops are still checked from the trade feed"; feed unreadable ->
  "Index prices not readable since 12:01", last values greyed; Kite logged out -> red Kite word + a line naming System › Kite.
  (Mockup: KPI card anatomy view shows live, closed, stale and Kite logged out.)
- **One data source, one poll:** the shell polls `GET /api/market/indices` once (React Query key `['shell','indices']`,
  15 s in session, 60 s outside; the same cadence `useDashboard.js` uses today) and shares it with every page. The
  Dashboard's breadth KPI reads the same answer (`breadth`). Session state comes from the existing shell status hook
  (`lib/use-shell-status.js`, `/api/shell/context`, `/api/shell/stream`), Kite from `/api/broker/kite/status` (only
  `connected`, never a token field), open risk from `/api/orchestrator/risk-day` `open_risk` (the Trades payload, no maths in
  the browser). The stand-alone Desk uses its shared poller for the same URL; inside the web app it reads the shell's copy
  (postMessage) and makes no request of its own.
- **Phone:** the indices become a sideways ticker under the header; open risk joins the Alert bottom bar.

### 2.2 Repeated displays removed (current app, file references)
| Today | File (current code) | After |
|---|---|---|
| Dashboard index KPI line (NIFTY 50 tile) and favourite index list | `core/web/components/dashboard/Dashboard.jsx` l.25 (`FAVOURITES`), l.54-121 (`indexRows`, KPI `nifty` l.108, gaps l.121) | prices deleted; KPIs page-specific (6.1); the index cards become "NIFTY 50 today" charts with low / high / previous close |
| Dashboard's own index polls | `dashboard/useDashboard.js` l.18 (`/api/market/indices`, 15 s), `dashboard/useDashboardData.js` l.58 `useInsightIndices` (second read of the same prices via the insight relay) | one shell poll; both page reads deleted |
| Top bar status pills: phase + countdown, Kite, WS, data source, SHADOW why | `core/web/components/shell/Strip.jsx` l.28-33, l.119-175 (`Pill` kite l.132, ws l.134, data l.172, mode l.175) | moved into the Market panel (WS folds into "Data 2 s", its detail behind "?"); the strip leaves only name + nav + tabs |
| Footer (status meta + links) | `core/web/components/shell/Shell.jsx` l.151-160 (`footer`, `footerMeta`, `footerItems` l.65) | deleted |
| Desk session strip (Kite, mode, refresh) and NIFTY / BANKNIFTY header quotes | `core/orchestrator/dashboard/desk-v2.js` l.188-199 (`dv-strip`), l.192 (`quote('NIFTY'…)`, `quote('BANKNIFTY'…)`), l.644-653 (Kite / mode text) | deleted from the Desk; the Market panel shows them. Kept: the NIFTY market-context line l.239-267 becomes the "NIFTY side" KPI and the Market card (context, not a price) |
| Options spot row / context band price | `core/web/components/market-insight/ContextBand.jsx` l.54-82 (index row and spot from `indices`), `InsightScreen.jsx` l.65 / l.84 (its own `indices` read) | spot price deleted (panel); KPI "At the money" strike + expiry; the page's indices read deleted |
| Charts rail "indices" section with prices | `core/web/components/chart/LiveChartView.jsx` l.54 (`railSection` `indices`) | picker keeps the index names to open a chart, no prices |
| System session block and Kite chips | `core/web/components/system/SystemWorkspace.jsx` l.9 / l.74 (`<Session compact />`) | session state deleted here (panel); the Kite login action stays on the Kite tab; KPI "Kite login good until" |
| Desk header "If every stop fills" risk pill (T-1382) | `desk-v2.js` header chips | already removed in the space-optimised List; risk only in the panel |

## 3. The page template

```
+--------------------------------------------------------------------------------+-----------+
| HEADER 36: MarketMind | Dashboard Desk Trades Options Charts News Backtest System | tab · tab | MARKET &  |
+--------------------------------------------------------------------------------+ STATUS    |
| KPI STRIP 60: [KPI][KPI][KPI][KPI][KPI](+[KPI] at 1920)   (this page only)     | session,  |
+------------------+-------------------------------------------------------------+ Kite, risk|
|                  |                                                             | indices   |
|                  |                                                             +-----------+
|                  |                                                             |  ALERTS   |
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

### 3.1 Page tabs (in the header)
The page bar of the first draft is gone. The current page's tabs sit at the right of the header after a divider (Trades
Today · History · Holdings; Backtest Idea families · Paper · Test a day · Run a test; System Health · Kite · Settings · AI ·
Jobs · Dev board; Desk List · Board · Review; Options NIFTY · BANKNIFTY; Charts Premium · Underlying; News India · World),
plus at most one small control (Charts "5 min · Today", News "Last 72 h · Search"). Honest data labels (LIVE / CLOSED /
STALE) are on the KPIs and cards they describe; the market state is in the panel. The KPI strip starts at the same y on
every page.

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
  an age and a colour rule; it is not repeated elsewhere on the screen (index prices, session, Kite and open risk are in the
  Market panel, so no page KPI shows them).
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
- `core/config/ui/tokens.json`: colours (section 3.2 of T-1361), type scale 12/14/16/20, radius, spacing step.
- `core/config/ui/layout.json`: the layout values below (the mockup's `LAYOUT` object is this file).
- `scripts/ui_tokens.py` generates `core/web/app/ui-tokens.css` and `core/orchestrator/dashboard/ui-tokens.css` (identical
  `:root` blocks, header "generated, do not edit") and `core/web/lib/ui-layout.js` (the layout numbers for code and tests).
- Guard `tests/ops/test_ui_tokens.py`: both CSS files equal the generator output byte for byte; no hex colour or px layout
  value outside the token files in `globals.css` / `desk-v2.css` (allow-list for legacy until each page is moved).

```json
{
  "topH": 36, "mktH": 186, "kpiH": 60, "gap": 8, "pad": 8, "radius": 8, "rows": 4, "maxCards": 10, "rowCard": 86,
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

| Component | Web (`core/web/components/ui/`) | Desk (`core/orchestrator/dashboard/`) | Contract |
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
| `Glossary "?"` | new `Glossary.tsx` | `desk-model.js` glossary | one file `core/config/glossary.yaml` (T-1359) |
| `ShowDetails` / "more" | new | `.dv-more` | grows the card one row or opens the drawer |
| `Drawer` | new `Drawer.tsx` | new `ui-drawer.js` | section 3.5; Esc, focus trap, one at a time |
| `EmptyState` / `StaleState` / `UnavailableState` | existing, aligned | `.dv-empty` | one line, reason in words, last good time |
| `AlertBox` | `alerts-global/AlertBox.jsx` | `alerts-fx.js` render target | T-1361 1.3 |
| `MarketPanel` | new `shell/MarketPanel.jsx` | new `ui-market.js` (stand-alone Desk) | section 2.1; one poll |
| `AiLabel` | `ui/AiChip.jsx` -> `AiLabel` | Desk AI note chip | "AI · model · local / provider" + "not advice" on every AI answer |

**Keeping the two identical.** (1) The packing and formatting logic (`layoutCards`, money, age, KPI state rules) is
plain ES modules in `core/web/lib/ui-core/*.js`, served to the Desk as static files and imported by React: one code, not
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
| Stocks up / down | shell copy of `/api/market/indices` `breadth.advances`, `declines`, `constituents_quoted` |
| Sectors up | `/api/broker/kite/dashboard/members` sector averages (count of sectors with a positive average) |
| NIFTY range today | `indices[NIFTY].high - low` (a range, not the price) |
| My day, net | Tracker `/api/tracker/personal/day` `closed_net`, `trades`, `wins`, `as_of` |
| News on your stocks | news `detail.ticker` in the trader's symbols |
| Gap at the open (6th) | `indices[NIFTY].open` vs `previous_close` |
Cards: NIFTY 50 today (chart, low / high / previous close, no price), NIFTY BANK today, Breadth through the day, Levels to
watch (`/api/orchestrator/premarket-plan` previous-day ranges), Sectors, Biggest moves, Market news (3 headlines), NIFTY 50
heatmap (wide). Drawer: an index's day chart and levels; My day's trades. Removed: index prices and the VIX / FIN NIFTY
cards (Market panel), the My day card (its KPI + drawer), "Needs you" block, "From the Desk" text, per-card "not a
recommendation" (one footer line), the separate index strip.

### 6.2 Desk (`/orchestrator`) — my open trades and the few ideas worth deciding on (space-optimised List, owner 22 Oct)
| KPI | Source |
|---|---|
| Open trades (state red if any at its stop) | Tracker positions `items`, Desk model position rows (`pastSl`, alerts) |
| Decide now | monitor queue rows in the "entry reached" section (T-1348 lane) |
| Waiting for entry (nearest %) | monitor rows waiting · `distPct` of the nearest |
| Losses in a row | `/api/orchestrator/risk-day` `pattern.facts.losses_in_a_row` (advisory, warns at the owner's preference) |
| NIFTY side | the Desk's NIFTY market-context / bias read (`desk-watch.js` bias chip source): "None since 10:35" (context, not a price) |
| Done today (6th) | Tracker closed legs today + ended ideas |
Layout: list column (My trades -> Decide now -> Waiting -> folded Done / Hard to exit / Held by backtest), 3-line case card
with the decision buttons, 8 half-height cards (Four questions, Money, Past results, AI note, Idea, Market, Events, Premium
today). The 30 px market line of T-1382 is gone: index prices are in the Market panel, NIFTY side and losses-in-a-row are
KPIs. At 1366 the list shows all open trades, all decisions and the Waiting head ("nearest JUBLFOOD 0.09% · all"). Drawer: Waiting
list (from its KPI), full Evidence, alert history. Board view: a page-bar tab, later (owner). Removed: banner rows, header
count chips, Decision card, phase chips on cards (T-1382 space budget).

### 6.3 Trades (`/personal-trades`, tabs Today · History · Holdings) — what my money is doing now, and how today went
| KPI | Source |
|---|---|
| Net today (after charges) | Tracker `personal/day.closed_net`, `trades` |
| Won / lost | `day.wins`, `day.losses` |
| Open now | `personal/positions?status=open` `items.length`, unrealised |
| Rule broken | journal rule checks; change "no stop: n" (the two red filter chips of T-1361 become this KPI) |
| Given back | `day.given_back_from_peak`, `peak_realised_net` |
| Losses in a row (6th) | `risk-day.pattern.facts.losses_in_a_row` |
Charges today move into the Net today drawer (`day.costs`, `charges_breakdown`). List: Open now (money at risk first) + Closed today; cards for the selected trade: Now, At the stop, Targets, Your plan and
GTT, Premium today, Journal, Events, How the money is counted. Holdings tab KPIs: Holdings value (`zerodha/holdings`
quantity x `ltp`), Total P&L (`pnl`), Today (`dayChangePct`), Holdings count, Cash (`risk-day.account.live_cash`),
Imported list. Removed: the 7 summary tiles (now the KPI strip), developer text (`net_today = ...`), filter row (two red
chips only: Rule broken, No stop).

### 6.4 Options (`/market-insight`, was Insight; tabs NIFTY · BANKNIFTY) — where option sellers and buyers are crowding
| KPI | Source (`/api/market-insight/oi/analytics/{symbol}`) |
|---|---|
| At the money | `atm_strike`, `expiry` (the spot price is in the Market panel; `spot_price` only feeds the cards) |
| Most puts at | `walls.support_strike`, `support_strength` (label "crowding, not a floor": `walls.caveat`) |
| Most calls at | `walls.resistance_strike`, `resistance_strength` |
| Puts vs calls | `pcr` (words: more puts / more calls) |
| ATM straddle | `straddle.combined_premium`, `decay_pct`, `status` |
| Writers (6th) | `pressure.call_writer_pressure_pct`, `put_writer_pressure_pct`, `dominant_side` |
Cards: Open interest by strike (tall; `strike_comparison`), Change in open interest today (wide; `timeline`), What this
means (words + caveat), Max pain (behind "?": descriptive only), Near-the-money signals (`signals/atm-signals`). Removed:
6 repeated tiles, STALE / CONFIG / DATED banners (card chips), "UNCALIBRATED band" first-line text.

### 6.5 Charts (`/chart`, tabs Premium · Underlying) — a trade's or idea's premium with my levels
KPIs: Premium now (candles last + age), To your stop (rupees for the lots), To Target 1, Day range, Underlying (a stock, never
an index price: when the chart is an index the KPI is left out and the panel shows it), Lots traded.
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
| Results through | `freshness.covered_through`, `freshness.state`, `run.finished_at`; amber "older rules" while `state` is `OLDER_VERSION` |
| Paper results (6th) | `/api/orchestrator/paper-ledger` `cells[].n` vs `min_n` ("too few to judge") |
Cards: one per family (rupees per trade after costs, trades, Target 1 rate vs break-even, certification), Held from alerts
today, How to read this, Rules version (`state: OLDER_VERSION` -> amber "Built for an older rules version", honest).
Removed: "Unproven" next to negative figures (say "Lost money in testing"), rule hashes in first lines (drawer).

### 6.8 System (`/system`, tabs Health · Kite login · Settings · AI service · Jobs · Dev board)
| KPI (Health) | Source |
|---|---|
| Overall | `/api/operations/board` `header.overall` (OK / DEGRADED -> words "Running" / "Slow") |
| Kite login good until | `/api/broker/kite/status` `connectedSince` + Kite's daily logout (never any token field); "Kite OK" itself is in the Market panel |
| Nightly jobs | `/api/orchestrator/batch-health` `jobs[].status` SUCCESS count |
| Incidents today | `header.incidents_today.count`, `needs_human` |
| Kite API use | `header.kite_usage.status`, quote rate |
| Data (6th) | `batch-health.minute_history_data.state`, `backtest_results.state` |
Cards: one per service (`cards[]`: health, p95, freshness, restarts), nightly jobs, backtest results. AI service tab KPIs:
AI (`ai.runtime.state`), Answer time (`latency.p50_seconds`), Slowest answers (`p95_seconds`), Errors 24 h
(`errors.error_rate`), Requests 7 days (`requests.total`), GPU memory free (`gpus[0].vram_free`). Removed: "GET
/api/operations/board" text, skeleton bars that never resolve, raw service ids.

### 6.9 AI screens (owner 22 Oct ~20:35: "redesign should handle aiad pages as well")

AIAD is backend only (T-1225; `ai/README.md` "Screens live in MIA"; a `tests/ops/architecture` guard fails if an HTML route
comes back to `ai/`). Its screens today are two MIA pages: `/ai` (AI board: `components/ai/AiBoard.tsx`,
`AiBoardParts.tsx`, `AiTabs.tsx`) and `/ai/news` (News & knowledge: `components/ai/news/NewsBoard.tsx`), plus AI answers
inside other pages (Desk AI note card, Dashboard "Ask about a stock" `components/dashboard/ResearchDrawer.jsx` via
`/api/knowledge/ask`, the `ui/AiChip.jsx` provider chip). In the one layout they become tabs of existing pages with the
same shell, KPI strip, cards and drawer. Rules on every AI surface: the answer carries its provider label ("AI · qwen3:8b ·
local", Claude / Codex only on machines that opt in via `AIAD_ANALYSIS_PROVIDERS`), "not advice", and no wording that the AI
approves, sizes or places a trade; when the AI is off the page still works and says "AI is off (on demand)".

**News › Knowledge** (new tab; was the "Feed & knowledge" section of `/ai/news`) — what the local AI knows, when it last
learned, and how often its answers pass the checks.
| KPI | Source (`/api/operations/board` `ai.*`) |
|---|---|
| Documents | `knowledge.documents` |
| Added today | `knowledge.indexed_today` |
| Last update | `knowledge.last_ingest_age_seconds` |
| Answers that pass | `usefulness.validation.pass_rate` (7 days) |
| Explaining ideas (pass rate) | `usefulness.validation.by_task[market-explain-decision].pass_rate` (29 % on 22 Oct: shown honestly, red) |
| Your ratings (6th) | `usefulness.ratings.state` (NOT_RECORDED) |
Cards: Ask the knowledge base (wide; the answer opens in the drawer, labelled, with its sources), What it has read
(`knowledge.source_types`), Checked answers by task, Added in the last hour, Where its answers appear, When the AI is off.

**System › AI** (was `/ai`) — is the local AI ready and how fast it answers. KPIs: AI (`runtime.state`), Answer time
(`latency.p50_seconds`), Slowest answers (`latency.p95_seconds`), Errors 24 h (`errors.error_rate`), Answers that pass
(`usefulness.validation.pass_rate`), GPU memory free (`runtime.gpus[0].vram_free`). Cards: Answer time by hour, Queue,
Requests per day, Model and GPU, Requests 7 days, What it does (`helped.by_task`), Errors 24 h, Where each task runs
(`runtime.admission`).

**News › India / World** (was the story list of `/ai/news`): section 6.6.

Removed or merged: the separate "AI" top tab and `AiTabs.tsx` (two tabs inside existing pages instead); the AI board's
header tiles Overall / Kite usage / Watchdog / Incidents (`AiBoardParts.tsx` l.17-43: they repeat System › Health KPIs);
the "Feed & knowledge" section and `PageHeader` of `NewsBoard.tsx` (l.84, l.104-127: feed state becomes the News KPI "Feed",
knowledge moves to the Knowledge tab); the Dashboard research drawer becomes the shared Drawer with the AI label; `AiChip`
becomes the shared `AiLabel` component. Routes: `/ai` -> `/system?tab=ai`, `/ai/news` -> `/news` (Knowledge: `/news?tab=knowledge`).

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
| KPI strip visible (all KPI values painted) | <= 800 ms on the owner's PC class (live PC, RTX 5070 Ti laptop), <= 1.5 s on the dev PC | Playwright: navigation start -> `[data-kpi-ready]` attribute set when every KPI has a value or a reason | new `core/web/tests/e2e/t1394-perf-budget.spec.ts`; Desk: `tests/e2e/desk-perf-ui.cjs` |
| LCP | <= 1.0 s (loopback) | PerformanceObserver `largest-contentful-paint` | same spec |
| CLS | **0** on load and across 3 polls (<= 0.001 measured) | `layout-shift` observer while the fake clock advances 3 poll intervals with changed fixture data | extend `tests/e2e/cls-check.cjs` (today it checks load only) |
| First-10-s transfer per web page | <= 330 KB (T-1283 B6), JS <= 230 KB, CSS <= 40 KB, data <= 60 KB | Playwright `request.sizes()` on mocked data | extend `core/web/tests/e2e/t1266-page-weight.spec.ts` with per-type budgets from `core/config/ui/perf-budget.json` |
| Desk first-10-s transfer | <= 600 KB now, <= 400 KB after the one-writer snapshot (T-1380) | same, `desk-fixture.cjs` | new `tests/e2e/desk-weight-ui.cjs` |
| Desk refresh (poll -> painted) | < 1 s p95 (with T-1380) | timestamp in the snapshot vs paint mark `desk:painted` | `desk-perf-ui.cjs` + live probe |
| Interaction latency | card "more" <= 100 ms; drawer first frame <= 100 ms (slide 200 ms); Alert box Seen <= 300 ms to visual (optimistic, server confirms) | Playwright: event -> `requestAnimationFrame` paint mark (`performance.measure`) | `t1394-perf-budget.spec.ts`, `desk-alert-review-ui.cjs` |
| API p95 a page depends on | decisions monitor/snapshot <= 500 ms; market-data <= 500 ms; trades <= 300 ms; server <= 500 ms | `/api/operations/board` `cards[].p95_ms` during a session | live check list + `scripts/precheck.sh ops` probe warning (gate warns, owner decides) |
| No duplicate reads | each URL at most once in the first 10 s; `/api/market/indices` exactly one request per poll for the whole app (today: Dashboard reads it twice, Options and the Desk once more) | request log in the weight spec | `t1266-page-weight.spec.ts` |
| DOM size | <= 1,500 nodes per page | `document.querySelectorAll('*').length` | weight spec |
| Heap | no growth > 20 % over 10 min of polls | `performance.memory` in a soak | existing client heap check (T-1121) |
Budgets live in `core/config/ui/perf-budget.json`; the specs read them. Over budget on the release gate = fail; the owner
can approve a thin, reasoned exception per page in the ticket (owner 22 Oct "gates warn, owner decides").

## 8. Freeze plan (after the owner approves the mockup)

> Retired 24 Oct 2026 (owner: "everything old should be removed"): the lock (`FROZEN.sha256`, its guard test and the
> commit-msg hook) was deleted; points 1-2 below and row F1 are history. Visual baselines and behaviour tests stay.

1. **Lock** `core/config/ui/tokens.json`, `layout.json`, `perf-budget.json`, the component contract (section 5) and the
   generated CSS. `core/config/ui/FROZEN.sha256` holds their hashes.
2. **Guard** `tests/ops/test_ui_freeze.py` (runs on every develop push and in the release gate): recomputes the hashes and
   fails when they differ from `FROZEN.sha256`. `FROZEN.sha256` may change only in a commit whose message contains
   `UI-CHANGE approved by owner (T-xxxx)`, checked by `.githooks/commit-msg` and again in the gate (`git log` of that file);
   the ticket row records the owner's words. Never `--no-verify`.
3. **Visual baselines** (fixture data only, fixed clock, never live P&L): the 8 pages + Trades > Holdings + System > AI at
   1366x768 and 1920x1080, Desk and Trades at 390x844, plus: drawer open, Alert box states (new stop, busy, empty, stale,
   unreadable), Market & status panel states (live, closed, stale, Kite logged out), KPI states (ok, stale, unavailable). Stored with the Playwright specs; a baseline update needs a stated
   reason and the lead's review, never to hide a diff.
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
| B0 | Tokens + layout + perf-budget config, generator, token guard | `core/config/ui/*.json`, `scripts/ui_tokens.py`, generated CSS x2, `core/web/lib/ui-layout.js` | one source; both CSS identical; no drift | `tests/ops/test_ui_tokens.py` |
| B1 | Shared core: `layoutCards`, money, age, KPI state rules as ES modules | `core/web/lib/ui-core/*.js` | pure, unit-tested, served to the Desk | `npx vitest run lib/ui-core` |
| B2 | Web components: PageBar, KpiStrip/KpiCard, Card, CardGrid, Drawer, states | `core/web/components/ui/*` | section 3 on a fixture page; no page scroll at 1366 | `t1394-components.spec.ts` (+ baselines) |
| B3 | Desk components (vanilla) on the same core and classes | `core/orchestrator/dashboard/ui-*.js`, `desk-v2.css` | parity within 1 px | `tests/e2e/ui-parity.cjs` |
| B4 | Shell: one header (pages + tabs), right rail = Market & status panel (one `/api/market/indices` poll) + Alert box, footer deleted, 8-page nav + redirects (absorbs W1/W2, D1) | `shell/Shell.jsx`, `Strip.jsx`, new `shell/MarketPanel.jsx` + Desk `ui-market.js`, `alerts-global/AlertBox.jsx`, `alerts-fx.js` | section 2; one indices request per poll for the whole app; no price / session / Kite / risk anywhere else (assert absent) | `t1394-shell.spec.ts`, `t1360-alert-box.spec.ts`, `desk-alert-box-ui.cjs` |
| B4b | Remove the repeated displays of section 2.2 page by page (lands with each page ticket) | files in 2.2 | none of the listed elements render | each page spec asserts their absence |
| B5 | Perf harness: budgets from config, CLS across polls, interaction marks, duplicate-read check | `t1394-perf-budget.spec.ts`, `cls-check.cjs`, `t1266-page-weight.spec.ts` | fails on today's numbers where over | itself |
| P1 | Desk: KPI strip + space-optimised List + case card + 8 half-height cards (absorbs D2, D3) | `desk-v2.js`, `desk-model.js`, `desk-v2.css` | open trades + decisions + Alert box without scroll at 1366; refresh < 1 s with T-1380 | `desk-case-cards-ui.cjs`, `desk-left-column-ui.cjs` |
| P2 | Trades + Holdings on the template (absorbs W5) | `components/personal/*`, `holdings/*` | 6 KPIs from day/positions; list + cards; 380 -> <= 330 KB | `t1394-trades.spec.ts` |
| P3 | Dashboard (absorbs W4) | `components/dashboard/*` | CLS 0.32 -> 0 | `t1394-dashboard.spec.ts` |
| P4 | Options (absorbs W6) | `components/market-insight/*` | one read of oi/analytics (692 -> <= 330 KB) | `t1394-options.spec.ts` |
| P5 | System + AI + Dev board tabs (absorbs W8 part) | `components/system/*`, `components/ai/*` | CLS 0.39 -> 0; settings read on its tab only | `t1394-system.spec.ts` |
| P6 | Backtest + Paper results + Test a day (absorbs W8 part) | `components/backtesting/*`, `paper-ledger/*` | CLS 0.18 -> 0; older-version label | `t1394-backtest.spec.ts` |
| P7 | News + Knowledge tab, System › AI tab (AI screens, section 6.9; absorbs W8 part) | `components/ai/*`, `components/ai/news/*`, `dashboard/ResearchDrawer.jsx`, `ui/AiChip.jsx`, `app/ai*` redirects | story cards, Knowledge KPIs, provider label on every answer, AI-off state | `t1394-news.spec.ts`, `t1394-ai.spec.ts` |
| P8 | Charts (absorbs W7) | `components/chart/*` | CLS 0.51 -> 0; one positions read; one chart | `t1394-charts.spec.ts` |
| F1 | Freeze: FROZEN.sha256 + guard + commit-msg hook + all visual baselines | `core/config/ui/FROZEN.sha256`, `tests/ops/test_ui_freeze.py`, `.githooks/commit-msg` | change without the owner note fails | itself |
| F2 | Live performance probe in the gate's post-deploy smoke (read-only) | `scripts/` probe from `t1394/perf.cjs` | report per page vs budget | smoke |
Order: B0 -> B1 -> B2 + B3 -> B4 -> B5 -> P1 (Desk first: owner's choice) -> P2 -> P3 -> P4 -> P5 -> P6 -> P7 -> P8 -> F1
(F1 can land right after the owner's freeze, before the pages, so every page lands on frozen tokens).

## 11. Points for the owner

1. KPI choice per page (section 6): the 6th KPI is hidden at 1366. Swap any KPI you would rather see.
2. Money in KPIs uses the ₹ sign (compact); sentences keep "Rs".
3. The Desk's market line (T-1382) is gone: index prices are in the Market panel. With the merged header the Desk list at
   1366 shows all open trades, all decisions and the Waiting head ("nearest JUBLFOOD 0.09% · all"); at 1920 three waiting
   cards show.
4. On days with little data (Holdings with one stock, AI with no traffic) cards grow to fill the grid and show their full
   detail; the alternative is visible empty grid space.
5. SENSEX is not served today; say if you want it added to the Market panel (separate ticket).
