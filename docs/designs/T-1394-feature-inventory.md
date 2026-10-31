# T-1394 feature inventory: what today's app has, and where each thing goes in the one layout

Status: checklist for the T-1394 redesign (23 Oct 2026), ticket T-1425. Source: the code at commit `9cb70069` (read with `git show`),
the spec `docs/designs/T-1394-layout-system.md` (sections 2, 2.1, 2.2, 3, 5, 6.1-6.9) and the mockup
`docs/designs/T-1394-mockup/index.html`. Owner, 23 Oct: "Make sure entire UI changes are made including AIAD screen, no
duplicate information on multiple screens, layout should be followed, no existing feature should be removed."

Guard: none since 30 Oct 2026. `core/web/tests/e2e/t1394-feature-inventory.spec.ts` read `t1394-feature-inventory.json`
next to it and checked the key controls and facts below on the app (mocked backends, fixed clock); the Playwright slimming
of 30 Oct (commit `a4695626`) deleted the spec although `docs/reviews/2026-10-30-playwright-inventory.md` marked it KEEP.
The JSON is still kept current: as each page moves, update the selector in the JSON to the item's new place. Never delete an item: an item leaves only with an owner decision recorded
in this file.

Status words:
- **KEPT**: the same thing, on the same page, in the new zone named.
- **MOVED**: it goes to another page, tab, zone or drawer, as named.
- **MERGED**: shown in more than one place today; the copy is removed and the survivor is named.
- **MISSING IN SPEC**: the spec does not place it. It needs an owner decision or a spec addition before its page is
  rebuilt.

Zones (spec section 2): header (page links, page tabs, one control, IST clock, Refresh, ? menu) · Market panel (session,
SHADOW, Kite, data age, open risk, indices) · Alert box · KPI strip · card · drawer · list column.

## Summary

### Totals

| Page | Items | KEPT | MOVED | MERGED | MISSING IN SPEC |
|---|---|---|---|---|---|
| Shell: header, strip, footer, keys (SHELL) | 30 | 4 | 10 | 9 | 7 |
| Dashboard `/dashboard` (DASH) | 32 | 6 | 7 | 9 | 10 |
| Desk web page `/orchestrator` (DESKW) | 5 | 3 | 0 | 1 | 1 |
| Stand-alone Desk `:8001` (DESK) | 58 | 14 | 8 | 17 | 19 |
| Trades `/personal-trades` (TRD) | 38 | 7 | 13 | 8 | 10 |
| Portfolio `/portfolio` (PORT) | 22 | 0 | 5 | 3 | 14 |
| Insight `/market-insight`, `/insight` (INS) | 30 | 1 | 11 | 8 | 10 |
| Charts `/chart` (CHART) | 25 | 4 | 9 | 3 | 9 |
| AI board `/ai` (AI) | 13 | 0 | 8 | 2 | 3 |
| AI news `/ai/news` (NEWS) | 18 | 3 | 8 | 2 | 5 |
| Backtesting `/backtesting` (BT) | 17 | 0 | 8 | 2 | 7 |
| Paper ledger `/paper-ledger` (PAPER) | 8 | 0 | 7 | 1 | 0 |
| System `/system` and its views (SYS) | 45 | 0 | 23 | 7 | 15 |
| Development `/development` (DEV) | 8 | 0 | 8 | 0 | 0 |
| Kite callback `/kite-callback` (KCB) | 6 | 5 | 1 | 0 | 0 |
| **Total** | **355** | **47** | **126** | **72** | **110** |

### MISSING IN SPEC: needs an owner decision or a spec addition

These features exist today, and the spec gives them no place. Each needs either a line in the spec (page, tab, zone) or
the owner's written "remove".

**Shell**
1. SHELL-06: Alert sound on/off/Enable button. The header right end lists only clock, Refresh and ?. Suggest the Alert
   box head (T-1361 1.3).
2. SHELL-15: System health pill ("System OK · 2 incidents today", links to System). The Market panel list (2.1) has no
   system-health line. Suggest one word in the panel status line.
3. SHELL-21: Tour of the status strip. The ? menu lists Help, Learn, Density, version, but no Tour.
4. SHELL-26: `g` + letter page shortcuts (g d, g t, g i, g h, g c, g a, g n). They must be remapped to the 8 new pages
   (g i → Options, g a → System › AI, g n → News).
5. SHELL-27: `?` keyboard-shortcut dialog. It could sit in ? menu › Help, but the spec does not say so.
6. SHELL-29: "Skip to content" link (accessibility).
7. SHELL-30: Phone "Pages" menu dialog. Spec 3.6 covers the phone layout but not page navigation on a phone.

**Dashboard**
8. DASH-05: Morning brief (bias, key levels, India VIX, PCR, today's calendar, F&O ban list, sector leader/laggard, top
   movers, yesterday's recap; pre-open phases). Only "Levels to watch" is placed.
9. DASH-06: Evening recap (ideas, hits, stops, total R, biggest mover; after the close).
10. DASH-07: Pre-open card (indicative pre-open vs previous close, NIFTY futures pre-open, GIFT Nifty unavailable note,
    events today). Only the "Gap at the open" KPI is placed.
11. DASH-12: Click an index tile to load that index's companies in the heatmap.
12. DASH-17: Heatmap index chooser (NIFTY 50 / NIFTY BANK / NEXT 50 / 100 / more indices, remembered). The spec names
    only a "NIFTY 50 heatmap".
13. DASH-18: Heatmap order toggle "By sector" / "By move".
14. DASH-23: Movers basis "vs prev close" / "vs open".
15. DASH-26: "To approve" table (idea, premium now vs entry, CHASE / DECIDE). The "From the Desk" card is removed, and
    the Desk KPI "Decide now" gives only the count.
16. DASH-28: Research drawer actions: "Open in Live chart" and "More in News & knowledge" links, the price and since-close
    facts, and cited sources. The spec says only "the shared Drawer with the AI label".
17. DASH-30: Phone section tabs Indices / Movers / Desk.

**Desk web page**
18. DESKW-05: "Orchestrator unreachable since HH:MM · positions UNKNOWN" notice. It is not in the honest-states list of
    2.1.

**Stand-alone Desk**
19. DESK-06: Insight provider pill ("Insight …").
20. DESK-09: Advisory entries pill "Entries n/limit !".
21. DESK-10: Alert load pill "Load GREEN n/m".
22. DESK-12: Desk alert-sound control.
23. DESK-14: Live / TEST data switch and the TEST banner (DESK-31).
24. DESK-17: Desk tour (6 steps).
25. DESK-19: Alerts-per-day cap select. It is also in System › Checks (SYS-27). It needs one place.
26. DESK-23: "Kept for review (not sent to you): N" popover.
27. DESK-35: "Opening quiet" rule line ("new ideas are collected silently; CRITICAL still interrupts").
28. DESK-41: List width grip (drag, arrow keys, double-click reset).
29. DESK-42: Key-hint footer and the Desk keyboard (j/k, Enter, 1-7, a, Shift+A, s, c, f, g 1-3 since T-2507 B2, ?, Esc).
30. DESK-45: Copy Kite symbol / Open Kite / Chart buttons on the case header.
31. DESK-47: Fact cards "My trade" (I took this → Link position, Skip; Track with this plan left with the trades lane, T-2507 B2) and "Outcome". The 8 cards
    of 6.2 do not include them.
32. DESK-49: Score card "Score X / 100 · how it is made". The spec invariant says no score wording. The owner must
    confirm its removal.
33. DESK-51: AI assistant "Debrief my day" and "Ask the AI". The AI note card covers only the explanation.
34. DESK-52: Chart overlay (1m-1D, reference only, key f).
35. DESK-53: Review sections "Day replay", "TEST runs", "Markets (watch)", "Scanner", "Diagnostics", "Operations". The
    Review tab is named, but its content is not. Several overlap Backtest › Test a day and Charts (see the duplicates).
36. DESK-55: Browser tab title with the alert count and the "(!)" flash while hidden.

**Trades**
37. TRD-14: "Sync now" (a Tracker write). The header has only the read-only Refresh.
38. TRD-18: Reconcile pill + "Kite versus MIA by contract" breakdown table.
39. TRD-25: Row underlying spot for stock underlyings. Index underlyings MERGE into the Market panel.
40. TRD-29: "Open <UNDERLYING> chart (F)" link and the F key.
41. TRD-30: Copy Kite symbol.
42. TRD-34: Performance view (Period Today/Week/Month/All, Net P&L, win rate, expectancy, profit factor, drawdown,
    "What to fix", equity and drawdown chart, rule adherence, R buckets, calendar). Trades has tabs Today · History ·
    Holdings only.
43. TRD-35: Console tradebook import (CSV).
44. TRD-36: Manual trade journal (record a trade outside Kite, add its exit).
45. TRD-37: "Why am I seeing this?" note on the trade file.
46. TRD-38: Deep link `?trade=<id>`.

**Portfolio**
47. PORT-04 to PORT-12: the manual holdings tracker: Upload CSV / Excel, + Add Stock form, filter by ticker, All /
    Winners / Losers, Clear All, Refresh Live Prices, holdings table (qty, avg cost, LTP, invested, value, P&L, net and day
    change), Remove row. The spec gives only an "Imported list" KPI on Trades › Holdings.
48. PORT-14: Allocation donut.
49. PORT-15 to PORT-17: Insights ("⚡ Run Insights": beta, PE, forecast, red flags, position actions), and Portfolio
    summary (best performer, biggest drag, concentration risk, portfolio health).
50. PORT-18: Stock analysis modal (Decision, Position, Price chart, Indicators, Strategies, Fundamentals, Peers;
    "⚡ AI" per row).
51. PORT-22: Note that the manual data is stored in the browser.

**Insight → Options**
52. INS-02: FINNIFTY and MIDCAP pair. The Options tabs are NIFTY · BANKNIFTY only.
53. INS-17: Question q3 "Liquidity & cost" (contract, premium, spread, 1-lot cost, model IV, quotes ATM ±2).
54. INS-19: Rules · Reference question (rules met, agreement, confluence, cut-offs, radar score breakdown). Only
    "Near-the-money signals" is placed.
55. INS-20 to INS-26: the analysis drawers: OI table (ATM ±4/±10/±20), OI timeline, Build-up lab, Smart OI trends, Full
    option chain, Price vs OI (historical, alert-pinned), 5-minute option chart, Index chart, ATM ±2 signals matrix,
    Option confluence. Spec 3.5 has one generic drawer, but no launcher list.
56. INS-29: Deep links `?index=&q=&strike=&view=pvo&date=&at=`. Alerts and the Desk link to them.

**Charts**
57. CHART-05: Indicators menu (EMA 9/20/50/200, Supertrend, VWAP, Bollinger, Volume, RSI, ATR, ADX).
58. CHART-06: Level-groups menu (previous day, opening range, swings, trend lines, 20-day / 52-week, visible range).
59. CHART-07: "Show" menu (levels, indicators, labels, sessions, my trades, ideas on the chart).
60. CHART-12: Stock search (Ctrl K) for any NSE stock.
61. CHART-16: Candle readout and ← → stepping.
62. CHART-17: "Levels and last 20 candles" table.
63. CHART-21: "On this symbol" card: position, averages, stops, P&L, fills, links to Trades and the Desk. Only the KPIs
    "To your stop" and "Lots traded" are placed.
64. CHART-23: Older-candle paging (scroll back loads `before=`).
65. CHART-25: Replay deep link `?symbol=&at=&entry=&stop=&t1=&t2=&replay=`.

**AI board**
66. AI-04: "Start AI" button (warm the local model) and the "why" line.
67. AI-12: AI jobs table (job, status, last run, every).
68. AI-13: "Show details" / last start failure.

**AI news**
69. NEWS-05: "NSE-linked stories" filter.
70. NEWS-07: Pinned India-context stories.
71. NEWS-10: Per-story "Summary & India context" and "Read original source". The generic card drawer could hold them, but
    the spec does not say.
72. NEWS-15: Source / feed error details (the spec says "System > AI service", but the System › AI cards do not list
    them).
73. NEWS-17: "Load more stories" paging beyond the 10 cards. The "More" card is named; paging is not.

**Backtesting**
74. BT-06: Per-family evidence examples (wins / stops table with chart links).
75. BT-09: Replay result detail (alerts vs rules table, every idea that day). "Test a day" is the T-1390 run; it is
    not said whether the alert-check replay lives there.
76. BT-10 to BT-12: My strategies (builder, conditions, save version, activate/deactivate, run results). Backtest tabs
    have no My strategies.
77. BT-16: Saved runs (search by symbol, history limit, open run).
78. BT-17: Run result detail (full result and trades, run settings, engine label).

**System**
79. SYS-12: F&O ban-list loader. It shows on 3 views today: Overview, Jobs and Checks (paste) (see the duplicates).
80. SYS-13: Today's checks / readiness tiles (Kite, ban list, calendar, data, cash, services, SHADOW, recorder).
81. SYS-16: Research scans ("Run research scan", progress, service health list).
82. SYS-21, SYS-22, SYS-23, SYS-25, SYS-26: Checks and notes view: machine status, routine line, "Before you trade" with "I read the
    checks", per-check fix / retry (Retry NSE fetch, paste list), notes for the evening review (category, symbol,
    text), screenshot upload, tour, glossary.
83. SYS-27: Controls table (read-only settings, alert cap). The alert cap is also on the Desk.
84. SYS-37 to SYS-41: Accounts and imports view: broker accounts (add, edit MCP, sync holdings, switch, remove),
    manual holdings JSON import, mutual funds, system status. There is no Accounts tab.
85. SYS-08: Watchdog tile ("checked N ago").

### Duplicates today ("one fact, one place")

| Fact | Shown today on | Survivor (spec) |
|---|---|---|
| Index prices (NIFTY, BANKNIFTY, FINNIFTY, MIDCAP, VIX) | Dashboard index tiles + VIX KPI (DASH-11, DASH-13), Morning brief VIX (DASH-05), Pre-open VIX (DASH-07), Desk NIFTY / BANKNIFTY / VIX quotes (DESK-03..05), Insight spot card + q5 all indices (INS-10, INS-18), Charts last price when an index (CHART-08), Trades row underlying spot (TRD-25) | **Market panel** (2.1). Dashboard index cards become day charts with no price. |
| Session / market phase, frozen auction | Shell phase pill (SHELL-08), Desk phase (DESK-02), Insight INDEX FROZEN / SPOT FROZEN (INS-03, INS-08), Charts freeze note (CHART-19), Dashboard frozen notes (DASH-02), System board "Market <session>" (SYS-05), Trades fills pill "market closed" (TRD-16) | **Market panel** session chip |
| IST clock | Shell clock (SHELL-12), Desk strip clock (DESK-02) | **Header** right end (HH:MM, refresh age on hover) |
| Kite status | Shell Kite pill (SHELL-09), Desk Kite pill (DESK-07), Trades Open P&L sub + fills pill (TRD-07, TRD-16), Portfolio Kite broker status (PORT-13), System Kite login tag + Today's checks + Settings strip (SYS-09, SYS-13, SYS-29), Dashboard heatmap Kite notice (DASH-20), Charts Kite empty state (CHART-18) | **Market panel** "Kite OK / logged out". The login action stays on System › Kite (SYS-10). Page errors stay one line in their card. |
| Stream / data source / data age | Shell WS pill (SHELL-10), data-source pill (SHELL-13), Refresh "refreshed N s ago" (SHELL-23), Desk refreshed time (DESK-16), Dashboard "Index prices · …" age pill (DASH-02) | **Market panel** "Data 2 s" (WS folded in). The refresh age goes on clock hover. Each KPI and card keeps its own age. |
| SHADOW mode | Shell mode pill + why (SHELL-14), Desk mode pill (DESK-08), System readiness "SHADOW mode" tile (SYS-13), Settings "System status · Trading mode" (SYS-36), Checks Controls row (SYS-27) | **Market panel** "SHADOW". The why moves behind the panel "?". |
| Open risk at the stops | Dashboard open-risk (DASH-25), Desk risk pill (DESK-11), Trades "Loss if every stop fills" (TRD-08), System Account facts on Health and on Checks (SYS-14, SYS-24) | **Market panel** risk line (click → Trades) |
| Alerts waiting / CRITICAL | Shell Alerts link + count (SHELL-11), global CRITICAL banner (SHELL-16..18), Dashboard "Needs you" KPI + chips (DASH-15, DASH-24), Desk day line (DESK-22), loose-alerts chip (DESK-28), CRITICAL banners (DESK-29, DESK-30), URGENT fx-banner (DESK-36), entry alarm (DESK-37) | **Alert box** (one per app, unacknowledged CRITICAL pinned) |
| Kite cash / start-of-day cash | Trades kite-cash line (TRD-10), System Account facts "Kite cash now" (SYS-14, SYS-24), Settings "Today's start-of-day cash" + Account facts (SYS-30, SYS-31), Kite login card "Start-of-day cash" (SYS-10) | **Trades › Holdings KPI "Cash"** (6.3). Start-of-day cash: System › Kite only. |
| Learn / Tour / Glossary / Help | Shell Learn + Tour + Help (SHELL-20..22), Dashboard Help › Glossary (DASH-03), Desk ? popover Learn / Tour / Glossary (DESK-18), Trades Learn / Tour / Glossary (TRD-15), Insight Learn / Tour (INS-06), System Checks Learn / Tour / Glossary (SYS-21), Settings Learn / Tour (SYS-29), page "?" CardGuide (SHELL-19) | **Header ? menu** (Help, Learn) plus the per-KPI glossary "?" (one file, T-1359). Tour needs a decision (SHELL-21). |
| Display density | Shell Comfort / Compact (SHELL-24), Desk popover density (DESK-18) | **Header ? menu** Density |
| Refresh | Shell Refresh (SHELL-23), Desk ↻ (DESK-15), Insight Refresh (INS-05), Charts Refresh (CHART-10), News "Refresh news" (NEWS-02), Portfolio "Refresh Live Prices" (PORT-08), Dev board "Refresh board" (DEV-02) | **Header** Refresh icon (refreshes the page's reads). The News feed force-refresh (`refresh=true`) is a write-like action: keep it behind Refresh on News only. |
| Alert sound control | Shell Sound (SHELL-06), Desk alert sound (DESK-12) | one control, place **MISSING IN SPEC** (suggest the Alert box head) |
| Alerts per day cap | Desk ? popover (DESK-19), System Checks Controls (SYS-27) | one place, **MISSING IN SPEC** (suggest System › Settings) |
| F&O ban-list loader | System Overview (SYS-12), System Jobs (SYS-43), System Checks paste (SYS-23) | one place, **MISSING IN SPEC** (suggest System › Health, ban-list card) |
| Paper scores (LIVE / REPLAY) | Backtesting "Paper evidence" cards (BT-13), Paper ledger page (PAPER-*) | **Backtest › Paper** tab |
| Trade Tracker P&L contract details | Dashboard "Closed-leg P&L details" (DASH-27), Portfolio "Personal trade P&L" (PORT-02), Trades P&L contract figures (TRD-33) | **Trades** ("How the money is counted" card; My day drawer on the Dashboard opens Trades) |
| Closed trades list | Trades History (TRD-21), Desk Review "Your closed trades" (DESK-54) | **Trades › History**. The Desk Review entry links to it. |
| Day replay / test a day | Desk Review "Day replay" + "TEST runs" (DESK-53), Backtesting "Replay a day" (BT-07..09) | **Backtest › Test a day**. The spec is silent on the Desk Review copies (MISSING IN SPEC item 35). |
| Watch chart | Desk Review "Markets (watch)" + chart overlay (DESK-52, DESK-53), Charts page (CHART-*) | **Charts**. The Desk opens Charts. |
| NIFTY direction | Desk NIFTY context line (DESK-24), Desk NIFTY bias chip (DESK-25), Morning brief bias (DASH-05) | **Desk KPI "NIFTY side"** + Desk Market card |
| Ops board header (overall, Kite usage, incidents) | System Platform operations (SYS-05..08), shell System pill (SHELL-15) | **System › Health KPIs** |
| AI model status | AI board Local model card (AI-03), Model & GPU card (AI-06) | **System › AI** KPI "AI" + card "Model and GPU" |
| Holdings import | Portfolio Upload CSV (PORT-04), System Accounts manual JSON import (SYS-39) | one place, **MISSING IN SPEC** |
| Backtest freshness | Desk backtest pill (DESK-13), Backtesting nightly "Not current" (BT-04), System batch-health `backtest_results` | **Backtest KPI "Results through"**. Spec 6.8 also lists it under the System KPI "Data": pick one. |

**Duplicates the spec itself adds (need one survivor):**
- "Losses in a row": Desk KPI (6.2) and Trades 6th KPI (6.3).
- "Answers that pass": News › Knowledge KPI and System › AI KPI (6.9).
- `backtest_results.state`: System KPI "Data" (6.8) and Backtest KPI "Results through" (6.7).

---

## 1. Shell (every page): header, footer status strip, keys

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| SHELL-01 | Brand "MarketMind" (`shell-brand`) | header | header, name | KEPT |
| SHELL-02 | Page tabs nav: Dashboard, Desk, Trades, Insight, Charts, AI, Backtest, System, Dev board (local) | header | header: 8 page links Dashboard · Desk · Trades · Options · Charts · News · Backtest · System; AI → System › AI; Dev board → System › Dev board; old URLs redirect | MOVED |
| SHELL-03 | Active tab `aria-current=page` | header | header | KEPT |
| SHELL-04 | Document title "<Page> · MarketMind" | browser tab | browser tab | KEPT |
| SHELL-05 | Header status link to /system (phase · Kite · WS) | header | Market panel (click → System) | MERGED (Market panel) |
| SHELL-06 | Sound button On / Off / Enable | header | not placed | MISSING IN SPEC |
| SHELL-07 | Content region `#shell-content` | page | content zone | KEPT |
| SHELL-08 | Phase pill (EARLY … CLOSED, UNVERIFIED, countdown) | header | Market panel session chip | MERGED (Market panel) |
| SHELL-09 | Kite pill (connected, quotes age, expired, dev PC) | header | Market panel "Kite OK / logged out" | MERGED (Market panel) |
| SHELL-10 | WS pill (stream, symbols, last tick) | header | Market panel "Data 2 s"; detail behind "?" | MERGED (Market panel) |
| SHELL-11 | Alerts link + count → /orchestrator?focus= | header | Alert box | MERGED (Alert box) |
| SHELL-12 | IST clock HH:MM:SS · day | header | header right end (HH:MM, refresh age on hover) | MOVED |
| SHELL-13 | Data-source pill "Data: …" + why | footer | Market panel "Data …" | MERGED (Market panel) |
| SHELL-14 | Mode pill "SHADOW · no orders" + why | footer | Market panel "SHADOW" | MERGED (Market panel) |
| SHELL-15 | System health pill (OK / DEGRADED, incidents, checked) → /system | footer | not in the Market panel list; the System › Health KPI "Overall" is on System only | MISSING IN SPEC |
| SHELL-16 | Global CRITICAL banner on a held trade (URGENT / STOP NEAR) | under header | Alert box, CRITICAL pinned on top | MERGED (Alert box) |
| SHELL-17 | Banner Acknowledge / "read-only: acknowledge on the PC" / "Show on the desk" | under header | Alert box Seen / ack | MOVED |
| SHELL-18 | Live announcer + "Sound blocked" note | under header | Alert box | MOVED |
| SHELL-19 | Page "?" CardGuide ("Explain this information") + card tooltips | page | per-KPI / card glossary "?" (one glossary, T-1359) + ? menu Help; the page explanation is "About this page" in the right rail foot beside "Checked HH:MM" (T-1576, 24 Oct) | MOVED |
| SHELL-20 | Learn ON / OFF | footer | header ? menu › Learn mode | MOVED |
| SHELL-21 | Tour of the status strip | footer | not in the ? menu list | MISSING IN SPEC |
| SHELL-22 | Help (keyboard dialog toggle) | footer | header ? menu › Help | MOVED |
| SHELL-23 | Refresh this page's data + "refreshed N s ago" | footer | header Refresh icon; age on clock hover | MOVED |
| SHELL-24 | Display density Comfort / Compact | footer | header ? menu › Density | MOVED |
| SHELL-25 | Version | footer | header ? menu › version | MOVED |
| SHELL-26 | `g` + letter page shortcuts | keyboard | not placed (must remap to the 8 pages) | MISSING IN SPEC |
| SHELL-27 | `?` "Keyboard shortcuts" dialog, Esc closes | keyboard | not placed (? menu › Help likely) | MISSING IN SPEC |
| SHELL-28 | Footer "Other pages": Portfolio, Paper ledger | footer | Trades › Holdings tab, Backtest › Paper tab | MERGED (nav tabs) |
| SHELL-29 | "Skip to content" link | top | not placed | MISSING IN SPEC |
| SHELL-30 | Phone "Pages" menu dialog | header (phone) | not placed (3.6 phone) | MISSING IN SPEC |

## 2. Dashboard `/dashboard` (and `/` redirect)

Endpoints: `market/indices`, `broker/kite/dashboard/{indices,members,quotes}`, `orchestrator/monitor`, `risk-day`,
`premarket-plan`, `zerodha/candles/history`, `POST /api/knowledge/ask`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| DASH-01 | `/` redirects to `/dashboard` | route | route | KEPT |
| DASH-02 | "Index prices · age / frozen / close" pill (`kite-age`) | page top | Market panel ages + "close" state | MERGED (Market panel) |
| DASH-03 | Help › Glossary (10 terms) | page top | shared glossary "?" + ? menu Help | MERGED (? menu) |
| DASH-04 | Hidden h1 "Dashboard" | page | header page name | KEPT |
| DASH-05 | Morning brief (bias, levels, VIX, PCR, calendar, F&O ban, sectors, movers, recap) | top card, pre-open | not placed (only the "Levels to watch" card) | MISSING IN SPEC |
| DASH-06 | Evening recap (ideas, hits, stops, total R, biggest mover) | top card, after close | not placed | MISSING IN SPEC |
| DASH-07 | Pre-open card (indicative pre-open, gap, futures, GIFT Nifty note, events) | card, pre-open | only the KPI "Gap at the open" (6th) | MISSING IN SPEC |
| DASH-08 | Market line group "The market in one line" | top | KPI strip | MOVED |
| DASH-09 | Index tile spark (5-min closes) | index tile | cards "NIFTY 50 today", "NIFTY BANK today" (chart) | MOVED |
| DASH-10 | Index day range bar, open marker, L / H, from open | index tile | same cards (low / high / previous close) + KPI "NIFTY range today" | MOVED |
| DASH-11 | Index last price + change (NIFTY 50, BANK, FIN, MIDCAP) | index tiles | Market panel | MERGED (Market panel) |
| DASH-12 | Click an index tile → heatmap of its companies | index tile | not placed | MISSING IN SPEC |
| DASH-13 | KPI India VIX | KPI line | Market panel | MERGED (Market panel) |
| DASH-14 | KPI Breadth + bar (advancing / declining / unchanged) | KPI line | KPI "Stocks up / down" + card "Breadth through the day" | MOVED |
| DASH-15 | KPI "Needs you" (critical · to decide) → Desk | KPI line | Alert box + Desk KPI "Decide now" | MERGED (Alert box) |
| DASH-16 | KPI "Your day" | KPI line | KPI "My day, net" + drawer | KEPT |
| DASH-17 | Heatmap index chooser (NIFTY 50 / BANK / NEXT 50 / 100 / more) | heatmap card | not placed | MISSING IN SPEC |
| DASH-18 | Heatmap order "By sector" / "By move" | heatmap card | not placed | MISSING IN SPEC |
| DASH-19 | Heatmap of companies (sector groups, tiles, frozen, last close) | card | card "NIFTY 50 heatmap" (wide) | KEPT |
| DASH-20 | Heatmap notices (Kite needs refresh, no verified list) | card | card one-line unavailable state | KEPT |
| DASH-21 | Sectors card (avg % per sector, best / worst) | card | card "Sectors" + KPI "Sectors up" | MOVED |
| DASH-22 | Movers card (rising / falling) | card | card "Biggest moves" | MOVED |
| DASH-23 | Movers basis "vs prev close" / "vs open" | movers card | not placed | MISSING IN SPEC |
| DASH-24 | Needs-you chips (critical, to decide, active, waiting) | From the desk card | Alert box + Desk KPIs | MERGED (Alert box) |
| DASH-25 | Open risk at the stops | From the desk card | Market panel risk line | MERGED (Market panel) |
| DASH-26 | "To approve" table (idea, premium vs entry, CHASE / DECIDE) | From the desk card | not placed (the card is removed) | MISSING IN SPEC |
| DASH-27 | "Closed-leg P&L details" (P&L contract) | From the desk card | Trades "How the money is counted"; My day drawer | MERGED (Trades) |
| DASH-28 | Research drawer (price, since close, sector, cited sources, links to chart and news) | drawer | shared Drawer with the AI label; links and facts not listed | MISSING IN SPEC |
| DASH-29 | "Open the desk" link | From the desk card | header nav Desk | MERGED (nav) |
| DASH-30 | Phone tabs Indices / Movers / Desk | phone | not placed | MISSING IN SPEC |
| DASH-31 | Footer "Decision support only. MarketMind never places …" | page foot | one footer line (6.1) | KEPT |
| DASH-32 | News on your stocks (no card today) | – | new KPI "News on your stocks" + card "Market news" | MOVED (new) |

## 3. Desk web page `/orchestrator`

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| DESKW-01 | Page root + sr-only title "Desk" | page | Desk page in the shell | KEPT |
| DESKW-02 | "Open Orchestrator standalone" link | page top | deleted: owner 23 Oct "no standalone application opening"; a direct visit to the Desk page redirects to /orchestrator | REMOVED (owner decision 23 Oct, T-1401) |
| DESKW-03 | Desk iframe (`/orchestrator-ui`), postMessage gesture and alert focus | page | T-1645 (owner 24 Oct "everything old should be removed"): the React Desk drawn in the page (`[data-testid="react-desk"]`), no iframe (DESKW-03b); the shell plays its sounds and reads the gesture itself; the frame only at `?desk=old` until the 26 Oct live check (docs/designs/old-desk-removal.md) | MOVED (T-1645) |
| DESKW-04 | `?focus=<id>` alert focus → card flash / "No active alerts" | iframe | Alert box → Desk | MERGED (Alert box) |
| DESKW-05 | "Orchestrator unreachable since HH:MM · positions UNKNOWN" | page | kept on the Desk page (one line instead of the frame); T-1645: on the React Desk it is the state line "Orchestrator DOWN · rows as of HH:MM · retrying" over the last rows (`t1607-react-desk-reads.spec.ts`) | KEPT (T-1401) |

## 4. Desk (`core/orchestrator/dashboard/index.html` + `desk-*.js`; T-1401: only inside the web shell, the stand-alone mode is retired, owner 23 Oct)

Endpoints: `monitor?view=desk`, `picks`, `observed-signals`, `premarket-plan`, `session/mode`, `risk-budget`, `risk-day`,
`ideas`, `ideas/config`, `inbox`, `test-mode`, `alerts/history`, `desk/day-policy`, `nifty-context`, `family-evidence`,
`session-outcomes`, `desk/watch`, `desk/ai/*`, SSE `events`.

**T-1645 (owner 24 Oct 2026: "everything old should be removed", "retire and delete old screen now"):** the old Desk
page (`index.html`, `desk-v2.js`, its CSS and panel scripts) is deleted; every DESK row below now lives in the React Desk
at `/orchestrator` (`core/web/components/desk`). The guard `core/web/tests/e2e/t1394-feature-inventory.json` checks each
item there; an item drawn only in its own state (the alert-load, entries, backtest and loose-alerts lines, the tour chip,
read-only, the list foot, the alert cap) names the React Desk spec that proves it (`provenBy`). DESK-06 (the Insight pill)
is retired: its source, the old layout's provider badge, was never updated after 21 Oct, so it never showed; the
Insight data status is the shell's Market and status panel. The facts of each card are pinned against the old Desk's
own output, captured before it was deleted (`core/web/tests/fixtures/t1645-old-desk-*.json`).

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| DESK-01 | Desk root, boot mask, "desk could not start" | page | page | KEPT |
| DESK-02 | Phase + clock "HH:MM:SS IST" | strip | Market panel session chip + header clock | MERGED (Market panel / header; T-1401 guard "Desk in the shell") |
| DESK-03 | NIFTY quote | strip | Market panel | MERGED (Market panel) |
| DESK-04 | BANKNIFTY quote | strip | Market panel | MERGED (Market panel) |
| DESK-05 | VIX | strip | Market panel | MERGED (Market panel) |
| DESK-06 | Insight pill | strip | Desk tools line (case column top right), shown only when the Insight check is not OK | KEPT (T-1401) |
| DESK-07 | Kite pill (quote age, STALE, closed) | strip | Market panel | MERGED (Market panel) |
| DESK-08 | Mode pill "SHADOW · no orders" | strip | Market panel | MERGED (Market panel) |
| DESK-09 | Advisory entries pill "Entries n/limit !" | strip | Desk tools line, shown when the advisory entry count is reached | KEPT (T-1401) |
| DESK-10 | Alert load pill "Load GREEN n/m" | strip | Desk tools line when AMBER / RED; the full figure in the "Decide now" KPI drawer | KEPT (T-1401) |
| DESK-11 | Open-risk pill | strip | Market panel risk line | MERGED (Market panel) |
| DESK-12 | Alert sound control | strip | the shell header sound control (the one control; the Desk has none of its own) | MERGED (header, T-1401) |
| DESK-13 | Backtest freshness pill "Backtest results from … not current" | strip | each idea's Past results chip in the case header says "· not current" while results are not current (T-2507 design 8.1 replaced the Desk banner; Backtest KPI "Results through" is the Backtest page's) | KEPT (T-1401; moved T-2507; proved by t2516-desk-states.spec.ts, T-2516) |
| DESK-14 | Live / TEST data switch | strip | Desk tools line Live | TEST data | KEPT (T-1401) |
| DESK-15 | Refresh now ↻ | strip | header Refresh | MERGED (header) |
| DESK-16 | Refreshed time "↻ HH:MM:SS" | strip | header clock hover | MERGED (header) |
| DESK-17 | Tour (6 steps) | strip / ? | Desk tools line "Tour after the close" chip + Desk ? sheet "Take the tour" | KEPT (T-1401) |
| DESK-18 | ? popover: keys, Learn, density, glossary | strip | Desk ? sheet (keys, glossary, Learn, alert settings); density in the header ? menu | KEPT (T-1401) |
| DESK-19 | Alerts-per-day cap select | ? popover | Desk ? sheet | KEPT (T-1401) |
| DESK-20 | Desk / Review switch | strip | Desk tools line Desk | Review (header page tabs need the shell, a follow-up) | KEPT (T-1401) |
| DESK-21 | READ-ONLY pill (phone, remote host) | strip | READ-ONLY chip in the case header (phone, remote host); no decision buttons | KEPT (T-1401; proved by t2516-desk-states.spec.ts, T-2516) |
| DESK-22 | Day line "n open · n to decide · n alerts today" + why | under strip | KPIs "Open trades", "Decide now"; the alert counts in the Decide now drawer | MERGED (KPI strip, T-1401) |
| DESK-23 | "Kept for review (not sent to you): N" + Alert history | header popover | "Decide now" KPI drawer: Today, kept for review, info alerts + Alert history | KEPT (T-1401) |
| DESK-24 | NIFTY context line + details panel (direction, levels, option-chain levels, staged ideas) | under strip | KPI "NIFTY side"; its drawer holds the context line, age and the details | MOVED (T-1401) |
| DESK-25 | NIFTY bias chip + truth checks | under strip | KPI "NIFTY side" value; the bias chip with contract and truth checks in its drawer | MERGED (KPI NIFTY side, T-1401) |
| DESK-26 | Loss warning chip | under strip | the Desk's advisory loss-warning line over the case ("⚠ Losing streak: …"); the count of losses in a row is a Trades fact (T-2507 wave 2, design 8.2 Desk, owner 31 Oct 2026: the KPI left the Desk strip) | MOVED (T-1401, T-2507) |
| DESK-27 | Discipline facts in loss popover | under strip | KPI "Losses in a row" drawer | MOVED (T-1401) |
| DESK-28 | Loose-alerts / flood chip + Acknowledge | under strip | one state line over the case card ("n alerts not on a row · show"); the list + Acknowledge in the drawer | KEPT (T-1401; CRITICAL stays in the Alert box) |
| DESK-29 | CRITICAL banners (max 3) Show / Acknowledge | alert bar | Alert box, CRITICAL pinned | MERGED (Alert box) |
| DESK-30 | "+N more CRITICAL" dialog | alert bar | Alert box | MERGED (Alert box) |
| DESK-31 | TEST DATA banner | alert bar | one state line over the case card (hatched) | KEPT (T-1401) |
| DESK-32 | Orchestrator DOWN banner | alert bar | one state line over the case card; KPI values say "Not available" with the reason | MOVED (T-1401) |
| DESK-33 | Tracker down "Positions UNKNOWN" | alert bar | one state line + the Open trades KPI reason + the My trades empty line | MOVED (T-1401) |
| DESK-34 | Option quotes unavailable / prices STALE, stop alerts paused | alert bar | one state line over the case card | MOVED (T-1401) |
| DESK-35 | Opening quiet rule line | alert bar | one state line over the case card | KEPT (T-1401) |
| DESK-36 | URGENT / STALE PRICE / WARNING / NOTE fx-banner, Acknowledge all | alert bar | Alert box | MERGED (Alert box) |
| DESK-37 | Entry alarm "Acknowledge / stop sound" | overlay | Alert box | MERGED (Alert box) |
| DESK-38 | List lanes: My trades, Ideas (Decide now / Waiting), Hard to exit, Held by backtest | list column | list column: My trades, Decide now, Waiting for entry (head + nearest, rows on "all" at 1366), folded Done today · Hard to exit · Held by backtest | KEPT (T-1401); T-1580: Hard to exit and Held by backtest are one Take with care section (chips HARD TO EXIT, BACKTEST SAYS THIS LOSES); T-2507 B2: My trades MOVED to Trades (one link line "n open trades ›" on the Desk); lanes Ready, Not takeable now, Done today |
| DESK-39 | Lane folds, More / Show fewer, cap line, ended summary, new-rows pill | list column | list column | KEPT |
| DESK-40 | Row card (glyph, distance, weak entry, chips, PAST SL) | list column | list column 4-line card | KEPT |
| DESK-41 | List width grip | list column | kept on the list edge; the default width is the layout token (400 / 480), double-click resets to it | KEPT (T-1401) |
| DESK-42 | Key hint footer + Desk keyboard (j/k, Enter, 1-7, a, Shift+A, s, c, f, g 1-4, ?, Esc) | list foot / keys | Desk ? sheet "Keys" (g then 1-3 since T-2507 B2); the key hint line under the list on narrow screens | KEPT (T-1401) |
| DESK-43 | Case ticket (name, direction, status, horizon, age, measured / UNPROVEN) | case column | 3-line case card | KEPT |
| DESK-44 | Levels E / SL / T1-T3 / NOW | case column | case card / "Premium today" card | KEPT |
| DESK-45 | Copy Kite symbol, Open Kite, Chart, why? | case header | case card line 3 (Copy, Open Kite, Chart, why?) | KEPT (T-1401) |
| DESK-46 | Decision bar (Track / Track anyway with reason / Reject; recorded only) | case column | case card decision buttons | KEPT |
| DESK-47 | Fact cards "My trade" (I took this, Link position, Skip, Track with this plan) and "Outcome" (T-2507 B2: Track with this plan left with the trades lane) | case column | card grid cards "My trade" and "Outcome" (with their buttons) | KEPT (T-1401) |
| DESK-48 | Fact cards Alert, Idea, Evidence, Risk and size, Decision; plain "Four questions", "Money" | case column | card grid: Four questions, Money, Decision, Trade, Evidence, AI note, Idea, Alert, Risk, Outcome, Market context, Events, ranking (at most 10, the rest behind More (n)) | KEPT (T-1401) |
| DESK-49 | Score card "Score X / 100" | case column | card "How the engine ranked this idea" ("Ranking points x of 100: an ordering aid, not a rating and not advice") | KEPT (T-1401, plain wording) |
| DESK-50 | Row events + "Market context (Insight)" cards | case column | cards Events, Market | KEPT |
| DESK-51 | AI assistant: Debrief my day, Ask the AI | case column | card grid "AI assistant" (Debrief my day, Ask the AI), labelled AI | KEPT (T-1401) |
| DESK-52 | Chart overlay (1m-1D, reference only) | overlay | chart overlay on demand (F / Chart), reference only | KEPT (T-1401) |
| DESK-53 | Review: Day replay, TEST runs, Markets (watch), Scanner, Diagnostics, Operations, Paper ideas, Where things moved | Review | Review (Desk | Review on the tools line), every section kept | KEPT (T-1401) |
| DESK-54 | Review: Today's summary, Results by day, Why no alert, Your closed trades, Your day vs MIA, Alert flaws & tuning, Alert history (CSV) | Review | Review tab; "Your closed trades" → Trades › History; Alert history → Alert box drawer | KEPT |
| DESK-55 | Tab title "(n) Orchestrator desk" + "(!)" flash | browser tab | kept (the Desk sets its document title; framed, the web page names the tab) | KEPT (T-1401) |
| DESK-56 | Phone list tabs Trades / Ideas, phone back | phone | phone (3.6) | KEPT |
| DESK-57 | Waiting count / nearest distance | list column | KPI "Waiting for entry" (nearest %) + the Waiting head "nearest … · all (n)" | KEPT (T-1401) |
| DESK-58 | Done today folded | list column | KPI "Done today" (6th; in the 5th KPI's drawer at 1366) + folded Done today section | KEPT (T-1401) |

## 5. Trades `/personal-trades`

Endpoints: Tracker `personal/positions`, `personal/prices`, `personal/trades`, `analytics`, `personal/sync`,
`positions/{id}/plan`, `manual-trades`; `orchestrator/risk-day`; server `broker/kite/positions`,
`broker/kite/tradebook/import`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| TRD-01 | Page root `pt-page` + placeholder | page | Trades page | KEPT |
| TRD-02 | Day band "Today" (fold toggle, folded summary) | top | KPI strip (no fold) | MERGED (KPI strip) |
| TRD-03 | Realised today | day band | KPI "Net today (after charges)" | MOVED |
| TRD-04 | Gross today | day band | Net today drawer | MOVED |
| TRD-05 | Charges today | day band | Net today drawer (`day.costs`, charges breakdown) | MOVED |
| TRD-06 | Trades today / entries | day band | Net today change "n trades" + KPI "Won / lost" | MOVED |
| TRD-07 | Open P&L (n open, Kite age) | day band | KPI "Open now" (unrealised) | MOVED |
| TRD-08 | "Loss if every stop fills" | day band | Market panel risk line | MERGED (Market panel) |
| TRD-09 | Given back from peak | day band | KPI "Given back" | KEPT |
| TRD-10 | Kite cash line | day band | Trades › Holdings KPI "Cash" | MERGED (Holdings KPI) |
| TRD-11 | Views: Trades / Performance / Journal | toolbar | tabs Today · History · Holdings (Performance and Journal: see TRD-34..36) | MOVED |
| TRD-12 | Filter chips All / Open / Closed | toolbar | list sections Open now / Closed today + History tab | MERGED (list sections) |
| TRD-13 | Filter chips Rule broken / No stop | toolbar | two red chips + KPI "Rule broken" | KEPT |
| TRD-14 | Sync now | toolbar | not placed | MISSING IN SPEC |
| TRD-15 | Learn / Tour / Glossary | toolbar | header ? menu | MERGED (? menu) |
| TRD-16 | Fills sync pill (synced, STALE, market closed) | status pills | KPI ages | MOVED |
| TRD-17 | Live prices pill | status pills | KPI / card ages | MOVED |
| TRD-18 | Reconcile pill + Kite vs MIA breakdown | status pills | not placed | MISSING IN SPEC |
| TRD-19 | DEMO DATA badge, positions errors, sync warning | page | honest labels + card unavailable lines | KEPT |
| TRD-20 | Lanes Open now / Open · carried | list | list column "Open now" (money at risk first) | KEPT |
| TRD-21 | History toggle → Closed today / Earlier · range | list | History tab | MOVED |
| TRD-22 | Range chip (From / To) | toolbar | History tab (not named) | MOVED |
| TRD-23 | Trade row (levels, product, REVIEW READY) | list | list column 4-line card | KEPT |
| TRD-24 | Empty "No open positions…" | list | one-line empty state | KEPT |
| TRD-25 | Row underlying spot | list row | index: Market panel; stock: not placed | MISSING IN SPEC |
| TRD-26 | Trade file summary (key figures, price ladder, GTT, reconciliation) | trade file | cards Now, At the stop, Targets, Your plan and GTT | MOVED |
| TRD-27 | Set my stop form | trade file | card "Your plan and GTT" | MOVED |
| TRD-28 | Flow steps (rule levels, risk and size, my trade, outcome; fills, execution, slip, square-off, rule checks) | trade file | cards Journal, Events, Premium today | MOVED |
| TRD-29 | "Open <UNDERLYING> chart (F)" + F key | trade file | not placed | MISSING IN SPEC |
| TRD-30 | Copy Kite symbol | trade file / footer | not placed | MISSING IN SPEC |
| TRD-31 | Events of this trade + Charges | trade file | card Events; charges → Net today drawer | MERGED (card Events) |
| TRD-32 | N/A steps (alert none, not an MIA idea…) | trade file | removed with the step layout (space budget) | MERGED (cards) |
| TRD-33 | P&L contract figures | trade file | card "How the money is counted" | MERGED (survivor for DASH-27, PORT-02) |
| TRD-34 | Performance view (period, results, what to fix, equity, adherence, R buckets, calendar) | Performance view | not placed | MISSING IN SPEC |
| TRD-35 | Console tradebook import | Journal view | not placed | MISSING IN SPEC |
| TRD-36 | Manual trade journal | Journal view | not placed | MISSING IN SPEC |
| TRD-37 | "Why am I seeing this?" | trade file | not placed | MISSING IN SPEC |
| TRD-38 | Deep link `?trade=` | URL | not placed | MISSING IN SPEC |

## 6. Portfolio `/portfolio` (→ Trades › Holdings)

Endpoints: `/api/zerodha/holdings/manual`, `/api/broker/kite/status`, `/api/zerodha/holdings`, Tracker
`personal/trades`, `/api/zerodha/live-prices` + SSE, `POST /api/zerodha/portfolio/insights`,
`/api/zerodha/holdings/{sym}/analysis`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| PORT-01 | Section tabs Holdings / Insights / Portfolio summary | page | Trades › Holdings tab | MOVED |
| PORT-02 | "Personal trade P&L · Trade Tracker contract" | page | Trades "How the money is counted" | MERGED (Trades) |
| PORT-03 | Summary tiles (invested, value, P&L, day gain, winners / losers) | page | Holdings KPIs (value, total P&L, today, count) | MOVED |
| PORT-04 | Upload CSV / Excel | holdings | not placed | MISSING IN SPEC |
| PORT-05 | + Add Stock form | holdings | not placed | MISSING IN SPEC |
| PORT-06 | Filter by ticker | holdings | not placed | MISSING IN SPEC |
| PORT-07 | All / Winners / Losers | holdings | not placed | MISSING IN SPEC |
| PORT-08 | Refresh Live Prices + live chip | holdings | header Refresh (MERGED); live chip → KPI age | MERGED (header) |
| PORT-09 | Clear All | holdings | not placed | MISSING IN SPEC |
| PORT-10 | Manual holdings table | holdings | only the KPI "Imported list" | MISSING IN SPEC |
| PORT-11 | Row "⚡ AI" analyse / Remove | holdings | not placed | MISSING IN SPEC |
| PORT-12 | Empty-import prompt | holdings | not placed | MISSING IN SPEC |
| PORT-13 | Kite holdings overview + broker status | aside | Holdings cards (one per holding) + Market panel Kite | MOVED |
| PORT-14 | Allocation donut | aside | not placed | MISSING IN SPEC |
| PORT-15 | Insights: Run Insights | Insights | not placed | MISSING IN SPEC |
| PORT-16 | Insight results (beta, PE, forecast, red flags, position actions) | Insights | not placed | MISSING IN SPEC |
| PORT-17 | Portfolio summary (best, drag, concentration, health) | summary | not placed | MISSING IN SPEC |
| PORT-18 | Stock analysis modal (7 tabs) | modal | not placed | MISSING IN SPEC |
| PORT-19 | Kite holdings table (quote age, market value) | aside | Holdings cards | MOVED |
| PORT-20 | Link "Personal trades" | aside | Trades tabs | MERGED (tabs) |
| PORT-21 | Cash (no tile today; risk-day live cash) | – | Holdings KPI "Cash" | MOVED (new) |
| PORT-22 | "Data is stored locally in your browser" note | holdings | not placed | MISSING IN SPEC |

## 7. Insight `/market-insight` (→ Options; `/insight` redirects)

Endpoints: `/api/market-data/{context, market/session, market/indices, fyers/status, oi/analytics/{SYM},
signals/atm-signals, signals/smart-money/{SYM}, market/option-chain, signals/decision, buildup-lab, smart-oi,
price-vs-oi, option-chart, confluence}`, `orchestrator/contract-facts`, `zerodha/candles/history`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| INS-01 | `/insight` → `/market-insight` redirect | route | `/market-insight` → Options (old URLs redirect) | MOVED |
| INS-02 | Index pair NIFTY & BANKNIFTY / FINNIFTY & MIDCAP | header | tabs NIFTY · BANKNIFTY (FIN / MIDCAP not placed) | MISSING IN SPEC |
| INS-03 | INDEX FROZEN pill | header | Market panel session | MERGED (Market panel) |
| INS-04 | Data source pill (LIVE / RECORDED) | header | KPI / card honest labels | MOVED |
| INS-05 | Refresh | header | header Refresh | MERGED (header) |
| INS-06 | Learn / Tour / Kite-derived term | header | ? menu + glossary "?" | MERGED (? menu) |
| INS-07 | Context index NIFTY / BANKNIFTY | header | header tabs NIFTY · BANKNIFTY | MOVED |
| INS-08 | Banners STALE LIMIT, CONFIG, SPOT FROZEN, EXPIRY DAY, DATED | banners | card chips (6.4) | MOVED |
| INS-09 | NO LIVE DATA (demo) | page | honest label | KEPT |
| INS-10 | Context band Spot (+ range bar) | context band | Market panel | MERGED (Market panel) |
| INS-11 | Context band Expiry (+ dots) | context band | KPI "At the money" (strike + expiry) | MOVED |
| INS-12 | Context band PCR (OI) | context band | KPI "Puts vs calls" | MOVED |
| INS-13 | Context band Largest OI | context band | KPIs "Most puts at", "Most calls at" | MOVED |
| INS-14 | Context band Max pain | context band | card "Max pain" (behind ?) | MOVED |
| INS-15 | Context band Build-up ±2 | context band | KPI "Writers" + card "Change in open interest" | MERGED (KPI Writers) |
| INS-16 | OI ladder ±N | ladder | card "Open interest by strike" (tall) | MOVED |
| INS-17 | Question q3 Liquidity & cost | questions | not placed | MISSING IN SPEC |
| INS-18 | Question q5 Index move (all indices, sparks) | questions | Market panel + Dashboard index cards | MERGED (Market panel / Dashboard) |
| INS-19 | Question Rules · Reference (cut-offs, readings, radar, confluence) | questions | partly "Near-the-money signals" | MISSING IN SPEC |
| INS-20 | Questions q1 OI concentration, q2 Who is building (facts, PCR by window, ΔOI) | questions | cards "What this means", "Change in open interest today" | MOVED |
| INS-21 | Drawer OI table / OI timeline | drawer | not placed | MISSING IN SPEC |
| INS-22 | Drawer Build-up lab / Smart OI trends | drawer | not placed | MISSING IN SPEC |
| INS-23 | Drawer Full option chain | drawer | not placed | MISSING IN SPEC |
| INS-24 | Drawer Price vs OI | drawer | not placed | MISSING IN SPEC |
| INS-25 | Drawer Option chart / Index chart | drawer | not placed | MISSING IN SPEC |
| INS-26 | Drawer ATM ±2 matrix / Confluence | drawer | not placed | MISSING IN SPEC |
| INS-27 | Glossary cards / ⓘ popovers | page | shared glossary "?" | MERGED (glossary) |
| INS-28 | Questions tablist (arrows, Home, End) | panel | replaced by cards | MERGED (cards) |
| INS-29 | Deep links `?index=&q=&strike=&view=pvo` | URL | not placed | MISSING IN SPEC |
| INS-30 | Straddle (no tile today) | – | KPI "ATM straddle" | MOVED (new) |

## 8. Charts `/chart`

Endpoints: Tracker `personal/positions`, `orchestrator/ideas` + SSE, `zerodha/candles/history`, SSE
`zerodha/prices/stream`, `broker/kite/trade-journal`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| CHART-01 | Chart root + toolbar title | page | Charts page | KEPT |
| CHART-02 | Range select (1D … MAX) | toolbar | header control "5 min · Today" | MOVED |
| CHART-03 | Timeframe select (1m … 1W) | toolbar | header control | MOVED |
| CHART-04 | Price basis Premium / Underlying | toolbar | header tabs Premium · Underlying | MOVED |
| CHART-05 | Indicators menu | toolbar | not placed | MISSING IN SPEC |
| CHART-06 | Level-groups menu | toolbar | not placed | MISSING IN SPEC |
| CHART-07 | Show menu | toolbar | not placed | MISSING IN SPEC |
| CHART-08 | Last price pill (LIVE / STALE / FROZEN / closed) | toolbar | KPI "Premium now" (index: Market panel) | MOVED |
| CHART-09 | Refresh | toolbar | header Refresh | MERGED (header) |
| CHART-10 | Rail Indices (names) | rail | picker list, names only | KEPT |
| CHART-11 | Rail Ideas / My trades | rail | picker list | KEPT |
| CHART-12 | Stock search, Ctrl K | rail | not placed | MISSING IN SPEC |
| CHART-13 | Chart stage (price pane, canvas) | main | one wide chart card | MOVED |
| CHART-14 | Paired panes (underlying + option) | main | removed (two stacked charts, 6.5) | MERGED (one chart + tabs) |
| CHART-15 | Empty / error banner (Kite, holiday, weekend, early) | main | card one-line state | KEPT |
| CHART-16 | Readout + ← → stepping | below chart | not placed | MISSING IN SPEC |
| CHART-17 | Levels and last 20 candles table | below chart | not placed | MISSING IN SPEC |
| CHART-18 | Legend, About · not a signal, disclaimer | below chart | legend icon | MOVED |
| CHART-19 | Freeze / closed notes | below chart | Market panel session + card chip | MERGED (Market panel) |
| CHART-20 | Shown session card (open, high/low, close, range, volume) | context | card "Session facts" + KPI "Day range" | MOVED |
| CHART-21 | On this symbol (position, averages, stops, P&L, fills, links) | context | KPIs "To your stop", "Lots traded"; the rest not placed | MISSING IN SPEC |
| CHART-22 | Levels card (focus a level) | context | card "Levels" | MOVED |
| CHART-23 | Older candles paging | chart | not placed | MISSING IN SPEC |
| CHART-24 | Missing-contract note for ideas | main | card state | MOVED |
| CHART-25 | Replay deep link | URL | not placed | MISSING IN SPEC |

## 9. AI board `/ai` (→ System › AI)

Endpoints: `server/ai/model` (GET, POST warm), `operations/board` `ai.*`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| AI-01 | AI tabs AI / News & knowledge | page | removed: System › AI and News › Knowledge tabs | MERGED (page tabs) |
| AI-02 | h1 "AI" + About | page | System › AI tab | MOVED |
| AI-03 | Local model card (Loaded / Idle / Loading, checked at) | card | KPI "AI" (`runtime.state`) | MOVED |
| AI-04 | Start AI button + why line | card | not placed | MISSING IN SPEC |
| AI-05 | Board loading / error / stale states | page | KPI and card states | MOVED |
| AI-06 | Model & GPU (VRAM free, busy, installed) | card | card "Model and GPU" + KPI "GPU memory free" | MERGED (survivor for AI-03 model names) |
| AI-07 | Queue & admission | card | card "Queue" + "Where each task runs" | MOVED |
| AI-08 | Answers (n, p50, p95, errors) | card | KPIs "Answer time", "Slowest answers", "Errors 24 h" | MOVED |
| AI-09 | Usefulness (pass rate, verdicts by task) | card | News › Knowledge KPIs + card "Checked answers by task" | MOVED |
| AI-10 | Where AI helped (calls by task) | card | card "What it does" | MOVED |
| AI-11 | AI off card ("Activity figures not available") | card | "AI is off (on demand)" state | MOVED |
| AI-12 | AI jobs table | card | not placed | MISSING IN SPEC |
| AI-13 | Show details / last start failed | card | not placed | MISSING IN SPEC |

## 10. AI news `/ai/news` (→ News, tabs India · World · Knowledge)

Endpoints: `/api/news` (window, offset, refresh), `operations/board` `ai.knowledge`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| NEWS-01 | h1 "News" + About | page | News page | KEPT |
| NEWS-02 | Refresh news (force feed refresh) | toolbar | header Refresh (News only: force refresh) | MERGED (header) |
| NEWS-03 | Publication window (3 / 7 / 30 days) | toolbar | header control "Last 72 h" | MOVED |
| NEWS-04 | Search headlines | toolbar | header control "Search" | MOVED |
| NEWS-05 | NSE-linked stories filter | toolbar | not placed | MISSING IN SPEC |
| NEWS-06 | Region (All / India / others) | toolbar | tabs India · World | MOVED |
| NEWS-07 | Pinned · India context | section | not placed | MISSING IN SPEC |
| NEWS-08 | Story card (headline link, ticker match, source, region, time) | section | one story per card (source tag + headline + tone chip) | KEPT |
| NEWS-09 | Matching count | toolbar | KPI "Stories today" | MOVED |
| NEWS-10 | Summary & India context, Read original source | story card | not placed (generic drawer) | MISSING IN SPEC |
| NEWS-11 | Feed status card (updated at, AI off note) | Feed & knowledge | KPI "Feed state" | MOVED |
| NEWS-12 | Knowledge (RAG) card: documents, chunks, indexed today, last ingest | Feed & knowledge | News › Knowledge KPIs | MOVED |
| NEWS-13 | Knowledge sources | Feed & knowledge | Knowledge card "What it has read" | MOVED |
| NEWS-14 | Ask the knowledge base (today on the Dashboard drawer only) | – | Knowledge card "Ask the knowledge base" | MOVED (new) |
| NEWS-15 | Source / feed errors (n errors) | Feed & knowledge | "System > AI service" named, not in its card list | MISSING IN SPEC |
| NEWS-16 | Stored-headlines / AI-off chips | Feed & knowledge | "AI is off (on demand)" state | MERGED (AI-off state) |
| NEWS-17 | Load more stories | foot | "More" card (paging not named) | MISSING IN SPEC |
| NEWS-18 | Loading / empty / error states | page | card states | KEPT |

## 11. Backtesting `/backtesting` (→ Backtest, tabs Idea families · Paper · Test a day · Run a test)

Endpoints: `orchestrator/backtest/families`, `replay/alert-check`, `strategy-lab/user-strategies{,/catalogue,/results}`,
`paper-ledger?kind=`, `/api/backtest/run`, `/api/backtest/runs`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| BT-01 | h1 "Backtest" + About, "News & knowledge" link | page | Backtest page; the link goes (nav) | MOVED |
| BT-02 | Tabs Nightly results / My strategies | page | header tabs | MOVED |
| BT-03 | Nightly results card (families table) | Nightly | Idea families tab: one card per family + KPIs | MOVED |
| BT-04 | Not current / OLDER VERSION | Nightly | KPI "Results through" amber "older rules" + card "Rules version" | MOVED |
| BT-05 | Family row: side, trades, net per trade, T1 hit, status, sessions | Nightly | family card + KPIs Made / Lost money, Trades tested | MOVED |
| BT-06 | Evidence examples (wins · stops, chart links) | Nightly | not placed | MISSING IN SPEC |
| BT-07 | Replay a day: day select | Nightly | Test a day tab | MOVED |
| BT-08 | Replay this day (outside market hours) | Nightly | Test a day tab | MOVED |
| BT-09 | Replay result (alerts vs rules, every idea that day) | Nightly | not said | MISSING IN SPEC |
| BT-10 | My strategies: builder form | My strategies | not placed | MISSING IN SPEC |
| BT-11 | My strategies: cards, activate / deactivate, versions | My strategies | not placed | MISSING IN SPEC |
| BT-12 | My strategies: run results | My strategies | not placed | MISSING IN SPEC |
| BT-13 | Paper evidence: LIVE paper scores / REPLAY studies | page | Paper tab | MERGED (Paper tab; survivor for PAPER-*) |
| BT-14 | Run a backtest form (symbol, label, dates, JSON config) | Backtesting pane | Run a test tab | MOVED |
| BT-15 | Run error / result tiles | Backtesting pane | Run a test tab | MERGED (Run a test) |
| BT-16 | Saved runs (search, limit, open) | Backtesting pane | not placed | MISSING IN SPEC |
| BT-17 | Full result & trades, run settings, engine label | Backtesting pane | not placed | MISSING IN SPEC |

## 12. Paper ledger `/paper-ledger` (→ Backtest › Paper)

Endpoint: `orchestrator/paper-ledger?kind=LIVE|REPLAY`, `paper-ledger/sessions/{date}`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| PAPER-01 | Page + PAPER / SIMULATED banner, scores built at | page | Backtest › Paper tab; label on its KPI | MOVED |
| PAPER-02 | "Decision support only…" banner text | page | one footer line | MERGED (footer line) |
| PAPER-03 | Score source Live / Replay | toolbar | Paper tab (control not named) | MOVED |
| PAPER-04 | Session date + Show session | toolbar | Paper tab | MOVED |
| PAPER-05 | Summary "n live paper rows · minimum sample" | page | KPI "Paper results" (`n` vs `min_n`) | MOVED |
| PAPER-06 | Cells grid (family × rule, hit rate, Wilson CI, expectancy) | page | Paper tab cards | MOVED |
| PAPER-07 | Session rows | page | Paper tab drawer | MOVED |
| PAPER-08 | States (loading, unavailable) | page | card states | MOVED |

## 13. System `/system` (tabs Health · Kite · Settings · AI · Jobs · Dev board)

Endpoints: `operations/board`, `broker/kite/status`, `risk-budget`, `risk-day`, `batch-health`, ban-list
endpoints, `settings-overview`, `session/today`, `session/notes`, `ui-prefs/alert-cap`, `strategy-register`,
`/api/data-sources`, `/api/broker/accounts`, `zerodha/holdings/*`, `operations/batches`, `batch/daily`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| SYS-01 | Header "System" + read-only badge | Overview | System page | MOVED |
| SYS-02 | System views nav (Overview, Checks and notes, Kite rules and data, Accounts and imports, Job details) | page | header tabs Health · Kite · Settings · AI · Jobs · Dev board | MOVED |
| SYS-03 | Platform operations section (as of, stale chip) | Overview | Health tab | MOVED |
| SYS-04 | Service cards (health, p95, freshness, restarts, sparkline) | Overview | Health cards, one per service | MOVED |
| SYS-05 | Board Overall (+ "Market <session>") | Overview | KPI "Overall"; session → Market panel | MERGED (KPI Overall) |
| SYS-06 | Board Kite usage | Overview | KPI "Kite API use" | MOVED |
| SYS-07 | Board Incidents today / need you | Overview | KPI "Incidents today" | MOVED |
| SYS-08 | Board Watchdog | Overview | not placed | MISSING IN SPEC |
| SYS-09 | Kite login card tag (CONNECTED / EXPIRED …) | Overview | Market panel Kite + KPI "Kite login good until" | MERGED (Market panel) |
| SYS-10 | Kite login actions (Open Kite login, Log in again, dev PC warning) | Overview | Kite tab | MOVED |
| SYS-11 | Kite notice `?kite_error=` / oauth result | Overview | Kite tab | MOVED |
| SYS-12 | Load F&O ban list panel | Overview | not placed | MISSING IN SPEC |
| SYS-13 | Health and readiness: Today's checks (8 tiles) | Overview | not placed (session block deleted, 2.2) | MISSING IN SPEC |
| SYS-14 | Account facts today (capital, cash, open risk) | Overview | cash → Holdings KPI; risk → Market panel | MERGED |
| SYS-15 | Nightly jobs list + Kite API use rows | Overview | Jobs tab + KPI "Nightly jobs" | MOVED |
| SYS-16 | Research scans (Run research scan, progress, service health) | Overview | not placed | MISSING IN SPEC |
| SYS-17 | Settings search + groups | Overview | Settings tab | MOVED |
| SYS-18 | Data KPI (minute history, backtest results) | – | KPI "Data" (6th) | MOVED (new) |
| SYS-19 | `?view=` deep links | URL | `?tab=` (not named) | MOVED |
| SYS-20 | Kite callback result shown | Overview | Kite tab | MOVED |
| SYS-21 | Checks: strip, machine status, routine line, Learn / Tour / Glossary | Checks | not placed (Learn → ? menu) | MISSING IN SPEC |
| SYS-22 | Checks: Before you trade + "I read the checks" | Checks | not placed | MISSING IN SPEC |
| SYS-23 | Checks: per-check fix / retry / paste ban list | Checks | not placed | MISSING IN SPEC |
| SYS-24 | Checks: Account facts today | Checks | Market panel / Holdings KPI | MERGED |
| SYS-25 | Checks: Notes for the evening review | Checks | not placed | MISSING IN SPEC |
| SYS-26 | Checks: screenshot upload | Checks | not placed | MISSING IN SPEC |
| SYS-27 | Checks: Controls table (alert cap) | Checks | not placed | MISSING IN SPEC |
| SYS-28 | Settings: section nav | Settings | Settings tab | MOVED |
| SYS-29 | Settings: strip (machine, Kite tag, Learn, Tour, Accounts link) | Settings | Kite → Market panel; Learn → ? menu | MERGED |
| SYS-30 | Settings: Kite connection (session, API key, user, start-of-day cash) | Settings | Kite tab | MOVED |
| SYS-31 | Settings: key + secret, redirect URL copy, log in, run checks, disconnect | Settings | Kite tab | MOVED |
| SYS-32 | Settings: Account facts (`settings-kite-cash`) | Settings | Holdings KPI "Cash" | MERGED |
| SYS-33 | Settings: Rules and limits registry | Settings | Settings tab | MOVED |
| SYS-34 | Settings: Rules and strategies (strategy register, links to Backtest / Paper) | Settings | Settings tab (not named) | MOVED |
| SYS-35 | Settings: Market data sources table | Settings | Settings tab | MOVED |
| SYS-36 | Settings: System status (machine, trading mode, signal engine) | Settings | SHADOW → Market panel; rest Settings tab | MERGED |
| SYS-37 | Accounts: broker connections (add, edit MCP, activate, remove) | Accounts | not placed | MISSING IN SPEC |
| SYS-38 | Accounts: Sync holdings | Accounts | not placed | MISSING IN SPEC |
| SYS-39 | Accounts: Manual holdings JSON import | Accounts | not placed | MISSING IN SPEC |
| SYS-40 | Accounts: Mutual funds note | Accounts | not placed | MISSING IN SPEC |
| SYS-41 | Accounts: System status list | Accounts | not placed | MISSING IN SPEC |
| SYS-42 | Jobs: job list + selected job detail, recorded runs | Jobs | Jobs tab | MOVED |
| SYS-43 | Jobs: incidents and warnings + ban panel | Jobs | Jobs tab; ban panel see SYS-12 | MOVED |
| SYS-44 | Settings: glossary + foot | Settings | glossary "?" | MOVED |
| SYS-45 | Broker accounts (MCP, read-only) list in Settings | Settings | Settings tab | MOVED |

## 14. Development `/development` (→ System › Dev board)

Endpoint: `server/development/board`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| DEV-01 | Board root, summary "n/m tasks reported done" | page | System › Dev board tab | MOVED |
| DEV-02 | Refresh board | header | header Refresh | MOVED |
| DEV-03 | Owner / Show selects, Search tasks | toolbar | Dev board tab | MOVED |
| DEV-04 | Target architecture nav + detail views | toolbar | Dev board tab | MOVED |
| DEV-05 | Stage filter (All, To do, In progress, …) | toolbar | Dev board tab | MOVED |
| DEV-06 | Stage columns + "Show n more", standing rules | page | Dev board tab | MOVED |
| DEV-07 | Task dialog (Copy agent handoff, Esc) | dialog | Dev board drawer | MOVED |
| DEV-08 | Footer source / last fetch | page | KPI / card age | MOVED |

## 15. Kite callback `/kite-callback` (outside the shell)

Endpoints: `GET /api/broker/kite/status`, `POST /api/broker/kite/complete`.

| ID | Feature | Today where | After where | Status |
|---|---|---|---|---|
| KCB-01 | Card with phase (reading, connecting, success, failed, none) | page | same page (no shell) | KEPT |
| KCB-02 | Heading (processing / connected / did not complete) | page | same | KEPT |
| KCB-03 | Message (token used once and discarded, cancelled) | page | same | KEPT |
| KCB-04 | Countdown "Returning to Settings in 3s" → /system | page | → System › Kite tab | MOVED |
| KCB-05 | "Open Kite login again" link | page | same | KEPT |
| KCB-06 | "Back to System" + "Log in only on the live desk PC" warning | page | same | KEPT |

## 16. T-2507 one job per page (owner 31 Oct 2026, docs/designs/T-2507-one-job-per-page.md section 8)

Moves and deletions of wave 2. Each deletion is the owner's design decision (one home per fact); the fact stays on its home.

| ID | Feature | Was | Now | Status |
|---|---|---|---|---|
| INS-18 | "<index> today" card (day range, gap, breadth, spot timeline) | Options card | Dashboard index cards (index-day, the Dashboard's fact) | DELETED (owner, T-2507) |
| INS-19 | Rules · Reference | Options card | "Rules and reference" drawer, from the Find a contract card | MOVED |
| INS-31 | Near-price signals in plain words ("Calls being written at 25,050", lib/option-context) | Near-the-money counts card | Options card "Near-price signals" | MOVED (new words) |
| INS-32 | Find a stock or option contract ("nifty nov 23000 ce") | picker above the page | Options card "Find a contract" | MOVED |
| INS-33 | News on the symbol | research "News" card | link "News on <symbol> ›" to /news?symbol= | MOVED (link) |
| INS-34 | Price card, Key levels card (walls, max pain, idea levels), Options picture card, Max pain card, OI share KPI | Options research / cards | header (price), Charts and Desk (levels), Options KPIs and ladder marker (walls, max pain, puts vs calls) | DELETED (owner, T-2507) |
| CHART-06 | Level groups | toolbar groups | the "Lines" menu (three menus: Lines, Indicators, Options lines) | MOVED |
| CHART-26 | Last candle time | KPI "Last candle" | the chart corner, with its age | MOVED |
| CHART-27 | Ideas on this symbol | "On this symbol" card | card "Past ideas on this symbol" | MOVED |
| CHART-28 | Option chain card (walls, max pain, PCR), "Levels drawn" table, On this symbol fills / P&L / MIA levels, Learn card | Charts cards | Options (walls), the one Trade levels list, Trades trade file ("Open in Trades ›"), the Help fold under the chart | DELETED (owner, T-2507) |
| NEWS-19 | Market-wide stories (was "India effect, no stock named" + "Market-wide") | two News cards | one card and KPI "Market-wide" | MERGED |
| NEWS-20 | Biggest move / Newest on yours / India effect / Newest story KPIs | News KPI strip | the row's move; KPIs Your trades and holdings, Watchlist and ideas, Market-wide, Newest, Feed | DELETED (owner, T-2507) |
| TRD-16 | Fills sync | status pill | "Fills synced HH:MM" card footer (data-testid=fills-sync) | MOVED |
| TRD-18 | Reconcile | status pill | a `<summary>` in the Trades list footer (data-testid=reconcile-state) | MOVED |
| TRD-39 | Evening notes with screenshots | System › Checks notes form | Trades › History › "Journal and evening notes" (#evening-notes, data-testid=evening-notes) | MOVED |
| PORT-23 | Holdings "Needs a look" KPI | – | Holdings KPI (data-kpi=needs) | NEW |
| PORT-21 | Holdings Cash and Imported-list KPIs | Holdings KPI strip | cash: Desk › Size (money needed per lot); the imported list stays on its card | DELETED (owner, T-2507) |
| DASH-16 | "My day, net" KPI and its drawer | Dashboard KPI | Trades KPI "Net today" (the home of net today) | DELETED (owner, T-2507) |
| DASH-26 | "To approve on the Desk" card rows | Dashboard card | one line "N waiting ›" (data-testid=desk-waiting, DASH-41) linking the Desk | MOVED (link) |
| DASH-29 | "Open the desk" link | Dashboard card | the "N waiting ›" line (DASH-41) | MERGED |
| DASH-33..36 | KPIs Opening gap, Market trend, Next event, News on your trades | – | Dashboard KPI strip (data-kpi gap, trend, event, news) | NEW |
| DASH-37..40 | Cards NIFTY plan, Bank NIFTY today, Events, phase card (Morning brief / Yesterday's result / Evening recap) | Morning brief, Levels to watch, Evening recap | Dashboard cards (data-card niftyplan, bank, events, phase) | MOVED |
| DASH-41 | Ideas on the Desk ("N waiting ›", hidden at 0) | To approve card | Dashboard card line | NEW |
| BT-03 | Idea families ranked | Backtest | "Idea types, ranked"; KPIs Make money, Lose money, Passed all tests, Trades tested, Results as of; Paper "Hit Target 1 before the stop" | RENAMED |
| SHELL-14, DESK-08 | Mode chip "SHADOW · no orders" | header strip | the Ready chip ("Ready" / "1 to fix: …", opens Health); "No orders, decision support only" in the ? menu | DELETED (owner, T-2507 8.1) |
| SHELL-15 | System health chip | header strip | the Ready chip | DELETED (owner, T-2507 8.1) |
| SYS-02, SYS-21..27, SYS-13b | System › Checks tab (before you trade, evening notes, controls) | System tab | every check is a Health item with its fix in the drawer; evening notes in Trades › History › Journal (TRD-39); the alerts-per-day cap in Every setting | DELETED (owner, T-2507 8.1) |
| SYS-13 | Health "Trading readiness" link to Checks | Health card | the card's own items and their drawers | DELETED (owner, T-2507) |
| SYS-06 | Kite API use | Services KPI | System › Kite and accounts KPI "Kite API use" and card (`?view=kite`) | MOVED |
| SYS-37 | Broker accounts and holdings import | `?view=accounts` | System › Kite and accounts (`?view=kite`) | MOVED |
| SYS-12, SYS-42, SYS-43 | Jobs tab (job list, F&O ban-list loader) | `?view=jobs` | System › Services and jobs (`?view=services`) | MERGED |
| SYS-16 | Research scans | Services "Jobs" card | the "Through the day" card's footer button (`data-card=jobs-other`) | MOVED |
| SYS-17, SYS-28 | Every setting and its search | Services / `?view=settings` | System › Storage and settings card "Every setting" (`?view=storage`) | MOVED |
