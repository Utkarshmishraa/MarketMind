# 04 - UI/UX review and the one-application proposal (T-232 UI/UX track; R-074, R-081, R-082)

Reviewer role: UI/UX Reviewer. Date: Mon 5 Oct 2026, 17:40-18:30 IST (after the close). Branch `product-review-2026-10`.
Status: **REVIEW ONLY.** No code, config or service was changed. Nothing here is built until the PMO go-ahead is on
`docs/BOARD.md`; the architect's decision is final. Decision support only: no design below places, modifies or
cancels an order, forwards to Telegram, or lets AI approve anything.

## 0. How this review was done, and its limits

- Read: the brief, the user's session notes, `docs/designs/T-229-monitoring-focus.md`, BOARD R-074 / R-081 / R-082,
  all of `mia/orchestrator/dashboard/*` and the Athena client pages and components.
- Looked at the live pages with headless Chromium (Playwright from `/opt/marketmind/.../node_modules`) at
  **1366x768** and **390x844**. Every non-GET request was blocked in the browser (the page's own
  `POST /api/orchestrator/replay/kite` on load was blocked, so no Kite replay fetch was caused by this review).
  Screenshots and the two scripts are in `evidence/private/ui-review/` (gitignored): `d-*.png` desktop, `m-*.png`
  phone, `report.json`, `report2.json`.
- Limits: the market was closed, so the live approval queue was empty. Queue rows, the index plan card and the
  approval chart were examined in the page's TEST / HISTORICAL REPLAY mode (same components, same code path).
  Reshuffling during a session was assessed from code and the T-229 root-cause table, not watched live. No account
  figures (quantities, prices, P&L of personal trades) are reproduced here, by the repo rule.
- Measured facts are marked **[measured]**; conclusions from code are marked **[code]**.

## 1. Verdict in one paragraph

T-229 batch 2 fixed the worst of the Orchestrator page: positions first, keyed rows, no wholesale re-render. What
remains is structural. The product is still **four applications and thirteen left-nav entries**, the same position
is drawn in **five places with five layouts**, the chart the user needs is **never next to the row it belongs to**
(it is on another tab, in an accordion, or 430 px below the Approve button), the wheel is hijacked by every chart,
the approval queue lists **events instead of ideas** (the same contract up to four times, each with Approve /
Reject), and on a phone the Active trades table shows the name column only. The recommendation is one screen, the
**Trading desk**, hosted in the Next.js app: a blotter on the left, one large docked chart on the right that follows
the selected row, a three-tier alert system, and fixed regions that never move.

## 2. Heuristic evaluation

Severity: **P0** blocks safe monitoring in a live session; **P1** serious, fix in the same release; **P2** should
fix; **P3** polish. "N#" = Nielsen heuristic (1 status visibility, 2 real-world match, 3 control, 4 consistency,
5 error prevention, 6 recognition, 7 efficiency, 8 minimalism, 9 error recovery, 10 help). Trading-specific:
**G** glanceability, **S** stability, **H** hierarchy, **D** density, **C** cross-UI consistency.

### 2.1 Orchestrator page (:8001) - Triggered tab ("Trade monitor")

| # | Sev | Issue | Evidence | Fix |
|---|-----|-------|----------|-----|
| O-1 | P0 | **Wheel over a chart zooms the chart and the page stops scrolling.** Six wheel notches with the pointer over the approval chart: `window.scrollY` stayed 72 -> 72 and the time axis changed from 09:30-14:30 to 11:30-14:30. [measured] | `ideas-view.js:318` `createChart(area, {height:260, autoSize:true, ...})` with no `handleScroll` / `handleScale`, so the library default (wheel = zoom) applies. Same in `option-alerts.js:15`, `related-charts.js`, `replay-view.js`. `d-orch-chart-before-wheel.png`, `d-orch-chart-after-wheel.png` | Section 5: wheel always scrolls the page; zoom needs Ctrl/Cmd+wheel or click-to-focus. S, N3 |
| O-2 | P0 | **Approval chart is small, low and far from the decision.** 260 px tall by ~1275 px wide (5:1 strip). It starts ~430 px below the row's Approve button, after backtest, KPIs, risk line, reasons and invalidation; at 1366x768 only ~230 px of it is on screen when the row is opened. [measured] | `dashboard.css:381` `.idea-chart-area{height:260px}`; `approvalBody()` appends the chart last. `d-orch-queue-chart.png` | The chart leaves the row. Selecting a row loads it in the docked chart (section 4.3), 682x400 at 1366x768. G, H |
| O-3 | P0 | **The queue lists lifecycle events, not ideas, and every one has Approve / Reject.** In TEST mode: 88 rows for the F&O segment; one contract appears as WATCHLIST, TARGET 1 HIT, TARGET 2 HIT, TARGET 3 HIT; rows such as STOP HIT, TRAILING STOP HIT and IDEA EXPIRED carry an Approve button. Approving "STOP HIT" has no meaning. [measured in TEST mode; the live queue uses the same `queueSummary()`] | `ideas-view.js:842-905`; `d-orch-index-plan.png`, `d-orch-idea-card.png` | One row per idea (key `idea_id`), newest state as a chip. Only state NEW / ENTRY-READY is approvable; later events go to that idea's timeline and the alerts feed. Matches the user's note 1 ("too many options in F&O approval"). N2, N8, N5 |
| O-4 | P0 | **Index plan card is a watch dressed as an approval.** Shows `TEST`, `[Approve] [Reject]`, "CE not named (rerun replay)", "PE not named (rerun replay)", then "A watch, not an entry". "rerun replay" is a developer instruction shown to the trader. | `ideas-view.js:788-804`; `d-orch-index-plan.png` | Section 7. N2, N4, N5 |
| O-5 | P0 (phone) | **On 390 px the Active trades table shows only the Name column.** LTP, P&L, stop, verdict are off-screen behind a horizontal scroll inside a 212 px box. The one thing the user must see on a phone is not visible. [measured] | `dashboard.css:653-663` (`white-space:nowrap`, no card layout under 640 px); `m-orch-triggered-full.png` | Phone position cards (section 4.6). G |
| O-6 | P1 | **Order is oldest-first in both lists; the user asked for latest / active on top.** Active trades: carried first, then entry time ascending, new rows at the bottom. Queue: "oldest first". T-229 chose this for stability; it conflicts with R-081 and with broker convention. | `ideas-view.js:1220` comment "new rows append"; queue meta text `oldest first` | Section 4.4: newest entry on top, still an immutable key, with a hover freeze so nothing moves under the pointer. S, N2 |
| O-7 | P1 | **Charts for a position are on another tab.** "Charts (Markets tab)" switches tab and scrolls to an accordion; the blotter, verdict and alerts disappear while the chart is looked at. | `fillActiveDetail()` `workspace-select` -> Markets | Docked chart on the same screen. G, N6, N7 |
| O-8 | P1 | **Markets tab charts rendered 2 px tall and no panel appeared for the two open positions.** Canvases measured 558x2 (desktop) and 230x2 (phone); `#option-alert-workspace` held no `<details>`. Likely cause: `autoSize:true` on a container with no CSS height, created while the tab is hidden. Seen after the close in headless Chromium; **must be re-checked in a real browser during a session** before it is called a defect. [measured] | `related-charts.js` `createChart(canvas,{height:210,autoSize:true})`; `d-orch-markets.png`, `m-orch-markets-full.png`, `report2.json` | In the unified chart component the container has an explicit height and the chart is created only when visible. N1 |
| O-9 | P1 | **Three names for one contract on one screen.** Active row style "NIFTY 6th w OCT <strike> CE", queue row style "NIFTY 6 OCT <strike> CE", alerts feed "NIFTY26O06...CE" raw tradingsymbol (truncated with an ellipsis, so the strike is cut off on some rows). | `d-orch-triggered.png`, `d-orch-index-plan.png` | One formatter `contractName()` = Kite display name everywhere; the raw tradingsymbol only on Copy. C, N4 |
| O-10 | P1 | **Verdict text is cut off and quotes a different loss figure from the P&L cell of the same row.** The headline is ellipsised after ~25 characters; the amount in it does not equal the P&L column. Two numbers for one loss with no label is a trust problem. | `d-orch-triggered.png` (figures not reproduced) | Verdict column = chip only; the full sentence goes to the detail strip under the chart, and each rupee figure is labelled (open P&L / loss at stop / per lot). G, N1 |
| O-11 | P1 | **"stale" LTP has no age and no consequence.** After the close both rows say `stale`; Zerodha and Insight pills say STALE; the NIFTY quote shows a dot. Nothing says "as of 15:29" or "market closed". | `patchAge()`; top bar | A single feed-state pill with the as-of time; outside market hours the desk says "Market closed - last prices 15:30". N1 |
| O-12 | P1 | **Alerts feed is a flat list of 30 with no priority.** LIMIT LOSS EXIT (act now) and PERSONAL OPENED (information) look identical; the same type repeats for the same contract within a minute. 5 Oct: 98 personal events, 31 of them LIMIT_STOP_ADVISED (T-229 RC1). | `renderAlerts()`; `d-orch-triggered.png` | Section 6: tiers, dedupe, acknowledge. H, N8 |
| O-13 | P2 | **Two different things are called "Replay"**: the top tab (NIFTY day replay) and the Live / Replay toggle (TEST mode for the whole monitor). A third control, a bare "▶" button, has no label. | `d-orch-index-plan.png` | Mode toggle becomes "Live / Test data"; the tab becomes "Day replay" under Review. N4, N2 |
| O-14 | P2 | **"Evidence" tab is not evidence.** It holds regime, direction, technical snapshot, and a Market breadth card that reads `STUB` / "feed not yet wired" beside a headline "NEUTRAL". A stub must not look like a signal. | `d-orch-evidence.png`; `index.html` Card 4 | Rename "Signal diagnostics"; remove the breadth card until it is real (Athena already has a real breadth figure). N2, N8 |
| O-15 | P2 | **Number formats differ inside one card**: "ENTRY ₹8.9" in the KPI tile, "E 8.90" in the summary line; "₹22,753.25" next to "₹22,659.8" in the index plan. | `money()` vs `price()` in `ideas-view.js`; `d-orch-queue-chart.png` | One formatter set (section 3.3). C, N4 |
| O-16 | P2 | **Lifecycle rows show levels that read as nonsense**: BUY PE with "SL 178.00 · T1 178.00 · R:R 1.00" (the trailed stop now equals T1). | `d-orch-idea-card.png` | Label trailed stops ("SL trailed to ...") and never compute R:R for a post-entry event. N2 |
| O-17 | P2 | **Sound is off by default and its state is a 14 px icon.** A critical exit can be silent without the user knowing. The alarm only handles ALERT_CE/PE in PAPER/ALERT mode, so in SHADOW it never fires at all. | `trade-alarm.js` | Section 6.4: explicit "Sound off" pill in the status strip while positions are open. N1, N5 |
| O-18 | P2 | **Header text explains the system instead of the state**: "Alerts · 30 newest · your positions' stop / target / trail / limit events (not approvals)"; "Telegram forwarding OFF · approval recorded only · an approved F&O idea waits above until you buy it". | `d-orch-triggered.png` | Short labels; explanations move to a `?` popover. D, N8 |
| O-19 | P3 | Three colour palettes are stacked in one stylesheet (`:root` at line 4, again at line 411, plus hard-coded hex in JS for chips, tones and charts). Greens in use: `#00e5a0`, `#c6f277`, `#4ade80`, `#22c55e`. | `dashboard.css`; `ideas-view.js` | Design tokens (section 3.3). C |
| O-20 | P3 | Smallest text 9-9.5 px (table headers, chips). Below 11 px is not readable at arm's length on a 1366x768 laptop. [measured `minFont`] | `report.json` | Minimum 11 px; 12.5-13 px for table cells. G |

### 2.2 Orchestrator page - Markets, Replay, Operations

| # | Sev | Issue | Evidence | Fix |
|---|-----|-------|----------|-----|
| M-1 | P1 | Four charts per contract in a 2x2 grid, each made of three stacked canvases (price 250, volume 60, RSI 90). At 1366 px each price pane is ~620x250; on a phone ~290x250. Sixteen-plus canvases per open panel, all refetched every 60 s. | `option-alerts.js` `frames`, `chartAt()` | One large chart with a timeframe switch; the 2x2 multi-timeframe view only in the full-screen overlay. G, D |
| M-2 | P2 | Body copy of 16-18 px explains the feature ("Each triggered contract, and each of your open personal trades, opens 1m, 5m...") and takes ~300 px before any chart. | `d-orch-markets.png` | Remove; tooltips. N8 |
| M-3 | P2 | "Load SIMULATED CE / PE charts" sits in the live workspace. | `index.html` | Move to System -> Developer. N5 |
| R-1 | P1 | **Opening the page fires `POST /api/orchestrator/replay/kite`** (the Replay tab loads the latest session from Kite on boot, up to 7 attempts), even when the user never opens Replay. | `replay-view.js initial()`; blocked request logged in `report2.json` | Load on first visit to the tab only. Performance and Kite quota. N3 |
| R-2 | P3 | Hint says "scroll to zoom, drag to pan": the hijack is documented as a feature. | `replay-view.js` | Follows section 5. |
| P-1 | P2 | Operations shows raw JSON of 15 events in a `<pre>`, and the page is 1,646 px (3,343 px on phone). | `operations.js`; `report.json` | A table with severity; raw JSON behind "details". N8 |
| P-2 | P2 | Evidence tab overflows horizontally on a phone (document width 743 px in a 390 px viewport). [measured] | `report.json` `m orch-evidence` | Single-column cards under 640 px. |

### 2.3 Athena client (:3000)

| # | Sev | Issue | Evidence | Fix |
|---|-----|-------|----------|-----|
| A-1 | P0 | **Personal trades "Open positions" still lists closed positions.** Header says "20 open" while the Orchestrator and Session pages say 2 open and 18 closed for the same account at the same minute; the first cards on screen carry a `CLOSED` chip. The page is 8,145 px tall on desktop and 11,998 px on a phone; an open position can be several screens down. [measured] | `PersonalTrades.jsx` `items = positions.items` (no status filter; T-229 batch 3 not started); `d-ath-personal-trades.png` | Removed as a live page: open positions live only on the desk blotter; closed go to History. Until then, filter `status=open`. G, N1 |
| A-2 | P0 | **Verdict is computed twice.** Athena derives BOOK / TIGHTEN / HOLD / EXIT in the browser (`lib/personal-trades.js positionAdvice`), the Orchestrator shows the Tracker's server-side verdict. Two engines can disagree on the same position. | `OpenPositionCard.jsx`; `activeCells()` | One source: the Tracker verdict from `/api/orchestrator/monitor`. Delete the client-side computation. C, N4 |
| A-3 | P1 | **Position card is ~400 px tall**: badge, name, contract line, 4 stats, advice, 6 level tiles, ladder, 4 risk tiles, 6 events, two "Sync now" buttons. Two positions fill the screen; twenty do not fit in fifteen screens. | `d-ath-personal-trades.png` | One 28 px blotter row per position; the card content becomes the detail strip of the selected row. D, G |
| A-4 | P1 | Event lines repeat a disclaimer in every row: "Your position (personal trade) - MIA rule levels, decision support only, no orders placed. ..." so the actual message is cut off. Event types are raw constants (`LIMIT_STOP_ADVISED`). | `d-ath-personal-trades.png` | Disclaimer once per page; humanised event names. N8, N2 |
| A-5 | P1 | **Session control "Today's trades" lists closed trades inline** below the open ones; with 18 closed the open rows are a small minority and the "Add a trade" control is pushed out. | `ManualTradeJournal.jsx`, `journal-view.js closedRow`; `d-ath-session.png` | Session page keeps the checklist only; trades are on the desk and in History. H |
| A-6 | P1 | **Orchestrator inside Athena is an iframe**: two navigation systems, two refresh cycles, no shared selection, keyboard focus trapped; 250 px of sidebar plus the iframe's own top bar leave ~1,090 px for the monitor. | `app/orchestrator/page.jsx`; `d-ath-orchestrator.png` | Native route (section 9). C, N4 |
| A-7 | P1 | Dashboard has **no positions at all** except a "MY TRADES" figure in the header that matches neither the Orchestrator's open P&L nor Session control's day figure (three pages, three numbers, three bases: unlabelled / open gross / day net). | `HeaderStats.jsx`; `d-ath-dashboard.png` | One labelled figure in the status strip: "Day P&L (net of costs when known)" with open and closed parts on hover. C, N1 |
| A-8 | P2 | **Breadth shown twice with different values** on the Dashboard at the same moment (header stat and index-strip tile), because the two use different universes, unlabelled. | `d-ath-dashboard.png` | One breadth figure, universe named ("Nifty 50: 31 up / 18 down"). C |
| A-9 | P2 | A hover card ("Needs company quotes.") covers the header stats after load, and at 1366 px the header stats overflow under the status pills. | `d-ath-dashboard.png` | Hover cards open on hover only; header wraps. |
| A-10 | P2 | **Left nav: 13 destinations in 4 groups plus an external AI link**; the market-hours pages (Session, Personal trades, Dashboard, Orchestrator) are four separate entries. On a phone the nav is one horizontal pill row that scrolls sideways; 10 of 13 items are off-screen. | `AppShell.jsx NAV_GROUPS`; `m-ath-dashboard.png` | Five destinations, bottom tab bar on phone (section 4.1). N6, N7 |
| A-11 | P2 | Research rail rows read "OLD / UNTIMED · DO NO..." (truncated): the important caveat is the part that is cut. | `d-ath-dashboard.png` | Stale ideas are hidden by default, not shown with a truncated warning. N1 |
| A-12 | P2 | Time and date formats differ: 24 h `HH:MM` (Orchestrator, Personal trades), locale default without `hour12:false` in `dashboard/format.js` (12 h on en-IN), ISO date "2026-10-05" in Session, "30 Sep 2026" in notifications, "27th Oct" / "27 OCT" / "6th w OCT" for expiries. | `components/dashboard/format.js istTime`; `lib/personal-trades.js fmtTime` | Section 3.3. C |
| A-13 | P2 | Live chart page (`/chart`) and holdings `CandleChart.jsx` explicitly set `handleScale.mouseWheel:true`: the same wheel hijack. | `CandleChart.jsx:41-42` | Section 5 applies to every chart in both codebases. S |
| A-14 | P3 | Settings is one 3,377-line page; Session control's recorder check shows "Last write 7835 s ago" (seconds, not a time). | `app/settings/page.jsx`; `d-ath-session.png` | Out of scope for the desk; split later. Show "last write 15:34". |
| A-15 | P3 | Green lime (`#c6f277`) is used for the active nav item, PASS, positive P&L, bullish, target levels and data-source chips. Colour that means everything means nothing. | all Athena screenshots | Section 3.3: P&L colour is reserved for P&L. |

## 3. Duplication and app-switching inventory

### 3.1 The same thing in several places

| Information | Where it is shown today | Wording / layout differences |
|---|---|---|
| The user's open positions | (1) Orchestrator -> Triggered -> "Active trades" table; (2) Orchestrator -> Markets -> "PERSONAL TRADE" chart accordions; (3) Athena -> "Personal trades" -> "Open positions" cards (includes closed); (4) Athena -> Session control -> "Today's trades / From your Kite account"; (5) Athena -> Dashboard header "MY TRADES" | Active trades / Personal trade / Open positions / From your Kite account / My trades. Table / accordion / 400 px card / table / single number. Refresh 15 s / 60 s / 15 s / 30 s / n.a. |
| Closed trades today | Orchestrator header count ("N closed today -> Athena · Personal trades"); Athena Personal trades (inside Open positions and again in "Closed personal trades"); Session control (inline) | gross in one, net in another, unlabelled in the third |
| Verdict HOLD / TIGHTEN / BOOK / EXIT | Orchestrator (Tracker, server) and Athena card (browser) | Two engines (A-2) |
| Stop / target levels | Active trades columns; Athena level tiles + ladder; Session table sub-line "SL .. T1 .. T2 .. T3"; chart price lines | "SL now / trail", "Stop", "Trail", "Trailing stop", "current stop", "rule stop" |
| MIA ideas | Orchestrator "MIA ideas (paper)" cards; approval queue rows; "Watchlist & pending setups"; Athena Dashboard "Research" rail (Stocks / F&O) | paper idea / triggered / research / setup / opportunity ("Loading triggered opportunities...") |
| Position events | Orchestrator alerts feed; Active row "Alert log"; Athena card event list; (formerly) approval queue | same event, three renderings |
| NIFTY quote and index context | Orchestrator top bar; Orchestrator Evidence tab; Athena Dashboard index strip; Insight (:4173) | different refresh, different stale markers (dot, "STALE", "QUOTES STALE") |
| Breadth | Athena header, Athena index strip (different numbers), Orchestrator Evidence (stub) | A-8, O-14 |
| Service health | Orchestrator top-bar pills; Orchestrator Operations; Athena Session control pills + checklist; Athena System links; Athena Dashboard header | five health displays |
| Mode SHADOW / forwarding OFF | Orchestrator badge + queue note; Session pill + checklist; Dashboard "TEST MODE" pill | - |
| Charts | Orchestrator idea cards (2 per card), approval rows, Markets (4 per contract + related 2x2), Replay; Athena `/chart`, stock modal `CandleChart` | six chart implementations, two library versions (v4 global in the static page, v5 in Next), six option sets |
| Batch / after-close health | Orchestrator Operations; Athena Batch jobs | - |

### 3.2 Where the user must switch application or origin

| From | To | Why today |
|---|---|---|
| Athena :3000 | Orchestrator :8001 (iframe on this PC, `/orchestrator-ui` proxy on Wi-Fi) | approvals, active trades, charts |
| Orchestrator :8001 | Athena :3000 Personal trades | closed trades ("-> Athena · Personal trades"), levels detail ("levels and verdict on Athena -> Personal trades") |
| Orchestrator Triggered tab | Orchestrator Markets tab | any chart of a held position |
| Athena | Insight :4173 (iframe / new tab) | option chain, OI |
| Athena | AIAD :3100 (new tab, this PC only) | AI and knowledge |
| Athena Session control | Settings | Kite login |
| Athena | Kite (external) | the trade itself (by design; MIA never orders) |

During a session the minimum loop today is: Session control (checklist) -> Orchestrator Triggered (approve) ->
Kite (buy) -> Orchestrator Triggered (row appears) -> Markets tab (chart) -> back -> Personal trades (levels).
Six context changes per trade. Target: **Desk -> Kite -> Desk**.

### 3.3 One vocabulary, one format, one palette (applies to every screen)

| Concept | The one term | Retired terms |
|---|---|---|
| The user's open Kite position | **Position** (section title "Positions") | Active trade, Personal trade, Open position, My trades, From your Kite account |
| A rule-generated suggestion | **Idea**; states **New -> Approved -> Entered -> Closed**, or **Lapsed / Rejected / Skipped** | triggered opportunity, setup, research, paper trade, inbox item |
| Levels-only index note | **Watch** | index plan, levels plan |
| Stop | **SL** in tables, "Stop" in sentences; "SL (trailed)" when moved | SL now / trail, current stop, rule stop |
| Targets | **T1 / T2 / T3** | Target 1 hit, TARGET_1_HIT, initial target |
| Verdict | **HOLD / TIGHTEN / BOOK / EXIT** (Tracker only) | advice, action |
| Replayed data | **Test data** | Replay (as a mode), TEST / HISTORICAL REPLAY |

Formats: prices always 2 decimals with Indian grouping, no rupee sign in table cells (`1,234.50`); rupee amounts
`₹1,23,456` (no decimals above ₹1,000) and always signed for P&L (`+₹4,300`, `−₹2,100`, true minus); percentages
one decimal; times `HH:MM` 24 h IST, seconds only in the clock; dates `05 Oct`; contract names exactly as Kite
shows them; R multiples `+1.4R`. One module (`lib/format`) used by every component.

Colour (dark theme; Indian convention green up / red down, as on Kite): **green and red are reserved for P&L and
price change**. Verdict uses its own scale: EXIT solid red chip, BOOK solid green chip, TIGHTEN amber, HOLD grey
outline. Direction (CE / PE, BUY / SELL) is text in neutral colour with a small arrow, not a P&L colour. Levels on
charts: entry blue, SL red, trailed SL amber, targets green dashed. Stale / unknown is amber with an age. TEST data
has a hatched amber frame around the whole region, not a chip per row. Minimum text 11 px; table cells 12.5-13 px;
tabular numerals; numbers right-aligned.

## 4. The one-application proposal

One recommended design. No alternatives are offered.

### 4.1 Information architecture

One origin (`:3000`), one shell, five destinations. The left rail is 48 px of icons (labels on hover / when
pinned open); on a phone it is a bottom tab bar.

```
MarketMind
├─ Desk            the only screen needed 09:00-15:30 (and the home page at all times)
├─ Markets         Heatmap + movers (today's Dashboard) · Option chain (Insight, embedded read-only) · News
├─ Review          Session outcomes (R-082) · Trade history (closed positions, tradebook import, manual journal)
│                  · Day replay · Research lab (backtests) · Ask AI (opens AIAD)
├─ Portfolio       Holdings, insights, summary (unchanged)
└─ System          Session checklist · Health & operations · Batch jobs · Signal diagnostics (old "Evidence")
                   · Settings · System links · Development (this PC only)
```

| Today | Becomes | Note |
|---|---|---|
| Athena Session control | System -> Session checklist; its status pills become the Desk status strip; in pre-open mode the checklist is shown on the Desk itself | notes and Liquide screenshot capture move to a Desk "Note" button (drawer) |
| Athena Personal trades | **removed**; open -> Desk Positions; closed + tradebook import -> Review -> Trade history | A-1, A-3 |
| Athena Session "Today's trades" | **removed**; manual journal entry -> Review -> Trade history | A-5 |
| Athena Dashboard | Markets -> Heatmap; its index strip is reused as the Desk context strip | no positions figure here any more |
| Athena Orchestrator (iframe) | **removed**; Desk is native | A-6 |
| Orchestrator Triggered tab | Desk | |
| Orchestrator Markets tab | **removed**; the docked chart + "Watch" tab replace it; simulated charts -> System -> Development | M-1..3 |
| Orchestrator Replay tab | Review -> Day replay (loads on first visit only) | R-1 |
| Orchestrator Evidence tab | System -> Signal diagnostics; the regime word appears in the Desk context strip | O-14; stub breadth card deleted |
| Orchestrator Operations tab | System -> Health & operations | |
| Athena Market insights (Insight iframe) | Markets -> Option chain (still an iframe of :4173; Insight is never modified) | not needed for monitoring |
| Athena News / Portfolio / Research lab / Batch / Settings / System links | Markets -> News / Portfolio / Review -> Research lab / System | unchanged content |
| Athena Live chart | **removed**; any instrument can be opened in the docked chart from the Watch tab | |
| AIAD :3100 | stays a separate app (AGENTS.md: AI responsibility is AIAD's). Linked from Review ("Ask AI about this session") | nothing in a live session depends on it |

### 4.2 The Desk - desktop, 1366x768

All figures in the wireframes of sections 4, 7 and 8 are **illustrative**, not the user's account data and not
today's results.

Design target: a 1366x768 viewport; it must also work at 1366x650 (a 768 px laptop screen with browser chrome),
where the chart shrinks to 300 px and the lists keep their row counts by scrolling inside their own region.
**The page itself never scrolls.** Four fixed regions; only their contents change.

```
┌──┬──────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│  │ IN SESSION 11:42:07 │ NIFTY 22,555.75 +0.60% │ BANK 54,714 +0.48% │ VIX 14.78 │ N50 31▲ 18▼ │ Trend: bullish     │ A  status + context strip 40 px
│D │ Feed ● live 2s │ SHADOW · forwarding off │ Day P&L +₹x,xxx (open −₹x · closed +₹x) │ 🔔 1 critical │ 🔊 on │ ? │
│e ├──────────────────────────────────────────────────────────┬───────────────────────────────────────────────────┤
│s │ POSITIONS  2 open · 18 closed today ▸        [★ pin] [⇅]  │ NIFTY 6th w OCT 22600 CE         [1m][5m][15m][1h]│
│k │ ┌────────────────────────┬───────┬────────┬──────┬──────┐ │ LTP 120.00  −12.0%   SL 100.00  T1 170.00   [⤢ F] │
│  │ │ Contract          Qty  │  LTP  │  P&L   │ SL ▸T1│Verdict│ │ ┌───────────────────────────────────────────────┐ │
│M │ ├────────────────────────┼───────┼────────┼──────┼──────┤ │ │                                        T2 200 │ │
│a │▌│ NIFTY 6th w OCT 22600 CE│120.00 │−₹x,xxx │ ▓▓░░░░│ EXIT │◀│ │                              ╭─╮       T1 170 │ │ C  docked chart
│r │ │   1 lot · 11:05        │  2s   │ −12.0% │100 170│      │ │ │        ╭╮  ╭─╮   ╭╮        ╭─╯ ╰╮             │ │    682 x 400
│k │ │ NIFTY 6th w OCT 22700 PE│ 95.00 │−₹x,xxx │ ▓░░░░░│ EXIT │ │ │ ──────╯╰──╯ ╰───╯╰────────╯    ╰─── Entry 136 │ │    (price 290
│e │ │   1 lot · 09:17        │  2s   │ −5.0% │80  130│      │ │ │                                        SL 100 │ │     vol 40
│t │ └────────────────────────┴───────┴────────┴──────┴──────┘ │ │ ▂▃▂▅▂▂▃▇▃▂▂▂▃▂▂▅▃▂▂▃▂▂▂▃▅▂▂▃▂            volume │ │     RSI 70)
│s │  B1  positions blotter: up to 6 rows of 44 px, then scroll │ │ ─────────────────────────────────── RSI 14 · 38│ │
│  ├──────────────────────────────────────────────────────────┤ └───────────────────────────────────────────────┘ │
│R │ [To approve 3] [Waiting entry 1] [Watch 2] [Lapsed 12]     │ Scroll = page · Ctrl+scroll = zoom · click to focus│
│e │ ┌──────┬──────────────────────┬─────────────┬─────┬──────┐ ├───────────────────────────────────────────────────┤
│v │ │ 11:40│ TRENT 27 OCT 2550 PE │ E 63.70 SL 53│ 0.96│✓ ✗   │ │ EXIT - loss limit reached. Loss at stop ₹x,xxx    │ D  detail of the
│i │ │ 11:35│ LTF 27 OCT 270 PE    │ E 8.90 SL 7.5│ 1.14│✓ ✗   │ │ (limit ₹x,xxx). Opened 11:05 · personal · no idea │    selected row
│e │ │ 10:29│ NIFTY 6 OCT 22700 CE │ E 209 SL 160 │ 0.73│✓ ✗   │ │ 15:19 Loss limit exit   15:12 Stop advised ×3     │    + its alerts
│w │ └──────┴──────────────────────┴─────────────┴─────┴──────┘ │ 15:01 Stop near          [Acknowledge] [Snooze 5m]│    150 px
│  │  B2  queue tabs: 5 rows of 30 px, then scroll              │ ▸ All alerts (30)                                 │
└──┴──────────────────────────────────────────────────────────┴───────────────────────────────────────────────────┘
 48        left column 600 px                                          right column 682 px          (gutters 12 px)
```

Regions and sizes at 1366x768 (rail 48, gutters 3x12, content 1,282):

| Region | Size | Content |
|---|---|---|
| A status + context strip | full width x 40 px, sticky | session phase and clock; index strip (NIFTY, BANKNIFTY, India VIX, breadth with its universe, regime word); feed state with age; mode; day P&L (labelled); alert bell with the critical count; sound state; help |
| B1 Positions blotter | 600 x ~320 px | section 4.4 |
| B2 Queue tabs | 600 x ~360 px | To approve / Waiting entry / Watch / Lapsed (history of today) |
| C Docked chart | 682 x 400 px (never below 300 px) | the selected row's instrument; section 5 |
| D Detail + alerts | 682 x ~290 px | verdict sentence, labelled rupee figures, link to the idea, reasons, the selected row's last alerts; below it the global alert feed, collapsed |

**Selection** is the organising idea. Exactly one row is selected across B1 and B2 (highlight bar on the left edge,
`aria-selected`). A single click, or Up / Down, selects; the chart (C) and detail (D) follow within 150 ms using
cached candles, then refresh. Selection never changes on its own, with one exception: if nothing is selected, the
first position is selected on load. If the selected position closes, the selection stays on the greyed row until
the row leaves, then moves to the row that takes its place and the chart header says "previous selection closed".
A critical alert never steals selection; it offers "Show" in the alert.

**Positions blotter columns** (44 px two-line rows; exact order):

| # | Column | Width | Line 1 / line 2 | Align |
|---|---|---|---|---|
| 1 | Contract | 220 | Kite display name (bold) / `N lots · HH:MM opened` + chip `idea` when linked + `★` when pinned | left |
| 2 | LTP | 70 | LTP / quote age (`2s`, amber `stale 45s`) | right |
| 3 | P&L | 96 | open P&L rupees, signed, coloured / percent | right |
| 4 | SL ▸ T1 | 110 | a 100 px bar: SL at the left end, T1 at the right, entry tick, LTP marker; red zone = within the "stop near" threshold / `SL 100.00 · T1 170.00` (amber `SL↑` when trailed) | left |
| 5 | Verdict | 70 | chip HOLD / TIGHTEN / BOOK / EXIT / `-` | centre |
| 6 | (row actions on hover / focus) | 34 | copy Kite symbol · pin · open detail | right |

Qty and average price are in line 2 and in region D, not columns: the user already knows what he bought; what he
watches is LTP against stop and target. Header right side: `[★ pin]` toggles pin on the selected row; `[⇅]` opens
the only allowed alternative sort ("needs action first": EXIT, BOOK, TIGHTEN, HOLD; off by default, and when on it
re-sorts only on click of a "re-sort" pill, never by itself).

**Queue tabs** (30 px one-line rows):

| Tab | Rows | Columns | Row actions |
|---|---|---|---|
| To approve | ideas in state New that passed (or are shown with) their gates; **one row per idea** | time · contract · `E / SL / T1` · R:R · gate dots (risk, backtest; hover for reasons) | ✓ Approve, ✗ Reject (36 px targets, on the row, never moved by a refresh); blocked ideas show "Approve anyway..." which opens the written-reason box in region D |
| Waiting entry | approved, not yet bought | approved time · contract · entry condition · `lapses HH:MM` countdown | "I took this", "Skip" |
| Watch | Watch cards (index plan) + contracts the user added | name · levels · distance from spot · state | remove (user-added only); **no Approve / Reject** |
| Lapsed | today's lapsed, rejected, skipped, with the reason | time · contract · reason | none (read-only; full history in Review) |

Tab labels carry counts; a count that rises pulses once for 2 s. The tab never switches by itself.

### 4.3 Session modes

The frame (regions A-D) is identical in all modes, so nothing jumps at 09:15 or 15:30. The mode comes from the
Orchestrator's exchange calendar (`/api/orchestrator/test-mode` `market_session`), never from the browser clock
alone; "unknown" is shown as unknown.

| Mode | When | B1 | B2 | C / D | Strip |
|---|---|---|---|---|---|
| **Pre-open** | until 09:15 on a trading day | Session checklist (Zerodha login, services, SHADOW / forwarding, recorder) with PASS / FAIL, then carried positions | Watch tab selected by default (today's Watch cards) | NIFTY 15m with yesterday's levels | "PRE-OPEN · opens in 23m"; a FAIL in the checklist is a critical alert |
| **In session** | 09:15-15:30 | Positions | To approve | selected row | "IN SESSION" |
| **Post-close** | after 15:30, holidays, weekends | Positions still open (carried), then "Closed today" expanded | **Session outcomes** summary (section 8) replaces "To approve"; the queue is frozen and labelled "closed for today" | selected trade's chart with entry / exit markers | "CLOSED · last prices 15:30"; no stale warnings |

A mode change shows a one-line banner for 10 s ("Market closed - showing today's outcomes"); it never moves the
selection.

### 4.4 Sorting, pinning, grouping and lifecycle rules

Principle: **order comes from an immutable timestamp, newest first; state changes recolour a row in place; a row
moves only when it enters or leaves a list.**

Positions (B1):

1. **Appears** when the Tracker reports an OPEN position (first poll after the Kite fill). Inserted at the top
   with a 2 s highlight. If the pointer is over the blotter, or a row action is open, insertion is deferred and a
   pill "1 new position ▲" appears; it is applied on pointer-leave or on clicking the pill (hover freeze).
2. **Order**: pinned rows first (by pin time, oldest pin on top), then `opened_at` descending; positions carried
   from an earlier session have no `opened_at` today and sit at the bottom under a thin "carried" divider,
   ordered by `first_seen` descending; ties by `position_id`. **Never** by P&L, verdict, last alert or LTP.
3. **Changes in place**: LTP, P&L, bar marker, verdict chip, trailed-stop mark. A changed verdict flashes the chip
   once; an EXIT verdict adds a red left edge to the row until acknowledged. No row moves.
4. **Linking**: when an approved idea is matched to the position, the `idea` chip appears on the same row; the idea
   leaves "Waiting entry" at the same poll. One thing leaves a list, one chip appears; nothing else moves.
5. **Greys** when the Tracker reports CLOSED: the row becomes 55% opacity, verdict cell shows `CLOSED +₹x` (net
   when known, else "gross"), for `monitoring.closed_linger_seconds` (60 s today).
6. **Leaves** after the linger: removed from the blotter and counted in the header "18 closed today ▸". That link
   expands a collapsed "Closed today" list **below** the open rows (time closed descending; contract, entry,
   exit, P&L, hold time, outcome), the same place Kite keeps squared-off positions: at the bottom, greyed, quantity
   0. The full record is in Review -> Trade history.
7. **Invalid contract** (expired / not in today's instrument list): a held position is still shown (the user
   holds it) with a red `contract?` chip and a critical alert; an idea with an invalid contract never reaches
   "To approve": it goes to Lapsed with the reason.
8. **Tracker unreachable**: the last known rows stay, the whole blotter gets an amber frame and "positions unknown
   since HH:MM"; it is never shown as "no positions".

Ideas (B2):

1. **Appears** in "To approve" at its first approvable event, at the top (`first_event_at` descending), with the
   same hover freeze ("2 new ideas ▲").
2. **One row per idea.** Later events (target hit, stop trailed, stop hit on the paper path) update a small state
   chip on the row and its timeline in region D; they never create a row and are never approvable.
3. **Approve** -> the row moves to "Waiting entry" (top). **Reject** -> Lapsed with "rejected by you". A 5 s
   "Undo" is offered in region D only if the server supports reverting within that window; otherwise no undo is
   shown (no fake affordance).
4. **Lapses** automatically at the idea's cut-off, on invalidation, on an invalid contract, or at the session end:
   the row greys for 10 s with the reason, then moves to Lapsed. The counter on the tab changes; no toast.
5. **Entered**: an approved idea whose contract is bought leaves "Waiting entry" and exists only as the `idea`
   chip on its position row.
6. **Cap**: "To approve" shows at most 8 rows; beyond that a footer "+N more (older)". This is a display cap, not
   a selection rule: which ideas deserve to be shown at all is a trading decision for the architect and the
   domain track (the user's standing rule is "top buy / sell only").
7. MIA's paper tracking of ideas the user never approved is **not on the Desk**. It is Review -> Session outcomes.

Alerts (region D feed): newest on top; grouped (section 6.2); never reorder; acknowledged items collapse.

### 4.5 What is removed or merged

- Removed pages: Athena Personal trades, Athena Orchestrator iframe, Athena Live chart, Orchestrator Markets tab,
  the "MIA ideas (paper)" card grid on the monitor, per-row embedded charts, "Load SIMULATED charts" in the live
  workspace, the stub Market breadth card, the client-side verdict (`positionAdvice`).
- Merged: five position views -> Positions blotter; three closed-trade views -> Review -> Trade history; five
  health displays -> the strip's feed pill + System -> Health; six chart implementations -> one `<DeskChart>`.
- Kept as is: Portfolio, News, Heatmap, Research lab, Batch jobs, Settings (re-housed only).

### 4.6 Phone, 390x844

Bottom tab bar: **Desk · Markets · Review · More** (Portfolio and System are under More). The Desk is one column;
the page scrolls vertically; the chart is a fixed-height block that never captures a one-finger drag.

```
┌──────────────────────────────────────┐
│ IN SESSION 11:42  NIFTY 22,555 +0.6% │  strip 1: phase, clock, NIFTY (tap = index sheet)
│ ● live 2s · SHADOW · 🔔1 · 🔊        │  strip 2: feed, mode, alerts, sound      (72 px, sticky)
├──────────────────────────────────────┤
│ ▌EXIT  NIFTY 6th w OCT 22600 CE      │  critical banner (only while unacknowledged)
│  Loss limit reached        [Show][OK]│
├──────────────────────────────────────┤
│ POSITIONS 2            18 closed ▸   │
│ ┌──────────────────────────────────┐ │
│ │ NIFTY 6th w OCT 22600 CE   EXIT  │ │  position card, 92 px, whole card is the tap target
│ │ 120.00  2s        −₹x,xxx −12.0% │ │  LTP + age left, P&L right (largest text, 17 px)
│ │ SL 100 ▓▓░░░░░░░●░░░░░░░░ T1 170  │ │  SL-to-T1 bar with LTP marker
│ └──────────────────────────────────┘ │
│ ┌──────────────────────────────────┐ │
│ │ NIFTY 6th w OCT 22700 PE   EXIT  │ │
│ │ 95.00  2s        −₹x,xxx −5.0% │ │
│ │ SL 80 ▓░░░░░░░●░░░░░░░░░ T1 130 │ │
│ └──────────────────────────────────┘ │
├──────────────────────────────────────┤
│ [To approve 3][Waiting 1][Watch 2]   │  segmented control (scrolls sideways only if needed)
│ 11:40 TRENT 27 OCT 2550 PE           │  idea card, 76 px
│ E 63.70 · SL 53.00 · T1 74 · RR 0.96 │
│ risk ● backtest ●   [Reject][Approve]│  44 px buttons, Approve on the right
│ 11:35 LTF 27 OCT 270 PE          ... │
├──────────────────────────────────────┤
│  Desk    Markets    Review    More   │  bottom bar 56 px
└──────────────────────────────────────┘

Tap a card -> bottom sheet (90% height), swipe down to close:
┌──────────────────────────────────────┐
│ NIFTY 6th w OCT 22600 CE      ✕      │
│ 120.00 −12.0%   [1m][5m][15m][1h]    │
│ ┌──────────────────────────────────┐ │
│ │        chart 358 x 300           │ │  one finger = scroll the sheet; two fingers = pan / pinch
│ │   Entry / SL / T1 / T2 lines     │ │  long-press = crosshair; rotate phone = full screen
│ └──────────────────────────────────┘ │
│ EXIT - loss limit reached ...        │
│ SL 100.00  T1 170.00  T2 200.00       │
│ 15:19 Loss limit exit  15:12 Stop ×3 │
│ [Copy Kite symbol] [Acknowledge]     │
└──────────────────────────────────────┘
```

Phone rules: positions are always above ideas; cards keep the same order rules as the desktop; no horizontal
scrolling anywhere except the segmented control; the critical banner is the only thing that can push content down,
and it does so above the fold, not inside a list.

## 5. Chart interaction spec (`<DeskChart>`, used everywhere a chart appears)

| Aspect | Rule |
|---|---|
| Size | Docked: fills region C, 682x400 at 1366x768 (price pane >= 290 px, volume 40 px overlaid at the bottom of the price pane or its own pane, RSI 70 px, RSI collapsible). Never smaller than 300 px tall. Phone sheet: full width x 300 px. Full screen: section below. No chart is ever embedded in a list row. |
| Timeframes | Buttons 1m · 5m · 15m · 1h (1D in the overflow). Default 5m for an option premium, 15m for an index / stock. The choice is remembered per instrument kind. Underlying toggle: `Premium | Underlying` for an option (the underlying chart shows the trigger and invalidation lines). |
| Wheel (mouse / trackpad) | **Plain wheel never zooms and is never consumed: the page or list under the pointer scrolls.** (`handleScroll.mouseWheel:false`, `handleScale.mouseWheel:false`; on the Desk the page does not scroll, so plain wheel over the chart does nothing.) **Ctrl+wheel (Cmd on macOS) zooms time around the pointer**; **Shift+wheel pans time.** These are TradingView's own modifier conventions, and the Ctrl+scroll rule is the "cooperative" gesture model used by embedded maps. |
| Click-to-focus | A click inside the plot focuses the chart: 2 px accent outline and a chip "Chart focused · Esc to release" in its header. While focused, plain wheel zooms and arrow keys pan. Focus ends on Esc, on a click outside, or when the pointer has been outside the chart for 3 s. Focus is never taken automatically. |
| First-use hint | The first time the wheel is used over an unfocused chart: a 2 s overlay "Ctrl + scroll to zoom". Shown at most 3 times per browser. |
| Drag | Drag pans time (it does not conflict with page scrolling on desktop). Drag on the price axis scales price; double-click on the axis resets auto-scale. |
| Touch | One finger never pans the chart: it scrolls the sheet / page. Two-finger drag pans, pinch zooms time. Long-press (350 ms) shows the crosshair and it follows the finger until release. |
| Crosshair | On hover (desktop). Legend line at the top-left shows O H L C, change %, volume, and the distance from the hovered price to SL and to T1 in points and %. The time label is IST `HH:MM`. |
| Level lines | Entry: solid blue, label `Entry 136.00`. SL: solid red `SL 100.00`; trailed SL: amber `SL↑ 164.85` (the original stop stays as a thin dotted red line). T1 / T2 / T3: green dashed. Underlying trigger / invalidation: blue / amber dotted (underlying view only). Labels sit on the price axis and must not overlap: when two are within 14 px, they merge ("T1 10.50 · T2 11.00") - today's labels overprint each other (`d-orch-queue-chart.png`). A level outside the visible range shows an edge arrow with its value. Lines are read-only (nothing can be dragged; MIA places no orders). |
| Markers | Entry ▲, partial / exit ▼, stop ✕, target ◆ at their candles; hover shows time and price. |
| Indicators | Default on: VWAP (intraday), EMA 20, Supertrend(7,3). Off by default: EMA 7 / 9 / 50 / 100 (five EMAs at once is noise on a 400 px chart). Legend chips toggle each; the choice is remembered. |
| Data honesty | Closed candles only plus a last-price line with its age; a stale quote turns the line amber with the age. TEST data: hatched amber frame and "TEST DATA" watermark. No inferred intrabar candle. |
| Range | "Fit" shows today's session; `R` resets. Changing timeframe keeps the right edge at "now". Refresh appends candles and never resets the user's zoom or pan. |
| Full screen | `F` or the ⤢ button opens an overlay over the whole viewport (the Desk stays mounted underneath; the alert banner still shows on top). Layout toggle: single chart, or 2x2 multi-timeframe (1m / 5m / 15m / 1h) with a synced crosshair. Esc closes and returns focus to the selected row. |
| Pop-out | "Open in new window" gives a chart-only window for a second monitor (the Kite convention). Selection in the main window drives it unless it is locked to its instrument. |
| Keyboard | Up / Down: select previous / next row. Tab: move between regions. `1` `2` `3` `4`: timeframe. `F`: full screen. `U`: premium / underlying. `+` / `-`: zoom (when focused). Left / Right: pan (when focused). `R`: reset. `A`: acknowledge the top critical alert. `C`: copy the Kite symbol of the selection. Esc: release focus / close overlay. Approve and Reject have **no** single-key shortcut (error prevention). |
| Performance | One chart instance on the Desk (four in the 2x2 overlay). Candles cached per (instrument, timeframe); switching selection reuses the instance (`setData`), it does not destroy and recreate it. |

## 6. Notification and alert design

### 6.1 Tiers

| Tier | Events (today's names) | Presentation | Sound | Clears when |
|---|---|---|---|---|
| **1 Critical - act now** | Stop hit or verdict becomes EXIT on a **held** position (`LIMIT_LOSS_EXIT`, `STOP_HIT`); held contract invalid / expiring today; feed stale beyond the configured seconds, or Tracker / Kite session lost, **while positions are open**; pre-open checklist FAIL at 09:10 | Sticky banner under the strip (one line per position, max 3 then "+N"), red left edge on the row, bell badge, browser tab title `(1) EXIT NIFTY...`; optional OS notification through the browser Notification API when the tab is hidden (local only; this is not Telegram) | Two-tone alarm, repeats every 5 s for 30 s, then every 30 s, until acknowledged | Acknowledged by the user, or the condition ends (position closed -> auto-clear, logged) |
| **2 Action - look soon** | Target hit (BOOK), trail moved / TIGHTEN, stop near, new idea to approve, approved idea's entry condition met, waiting idea lapses in 5 min | Toast for 8 s in region D's top edge (never over the blotter or the Approve buttons), chip flash on the row, tab count pulse | One short chime, once | Auto after the toast; stays in the feed |
| **3 Info - never interrupts** | Position opened / closed, repeated "stop advised", paper-idea lifecycle, idea lapsed / rejected, batch and scan results, service recovered | Feed line only | None | - |

**Never interrupts, ever:** anything about an idea the user did not approve; paper outcomes; TEST data; system
housekeeping; marketing-style prompts; AI text. An alert never moves a row, never changes the selection, never
opens a panel, never switches a tab.

### 6.2 Grouping and dedupe

- Key = (position or idea, event type). A repeat inside the window (`alerts.dedupe_seconds`, proposed 300) does not
  create a new line or sound: the existing line shows `×3` and the latest time. On 5 Oct, 31 of 98 personal events
  were repeats of one type (LIMIT_STOP_ADVISED); under this rule they are a handful of lines.
- Per position, the feed in region D shows that position's events as one thread, newest first.
- The global feed groups by position, the group with the newest unacknowledged tier-1 on top; within tier, newest
  first.
- Escalation, not repetition: stop near (tier 2) -> stop hit (tier 1) replaces the earlier line in the thread.

### 6.3 Alert budget

Human-factors guidance for monitored systems (EEMUA 191 / ISA-18.2, widely used alarm-management benchmarks) puts
a manageable long-run rate at about **one alarm per 10 minutes per operator**, with action needed above three per
10 minutes, and a priority mix near **80% low / 15% medium / 5% high**. Clinical alarm studies show what happens
otherwise: 87-99% of alarms non-actionable, and response time rising with the number of non-actionable alarms in
the preceding two hours. The Desk's targets, measured from the day's recorder log and shown in Review:

| Measure | Target | Action limit |
|---|---|---|
| Interrupting alerts (tier 1 + 2) per hour, session average | <= 6 | > 12 |
| Tier 1 share of interrupting alerts | <= 10% | > 25% |
| Tier 1 alerts that led to no user action within 5 min | < 20% | > 50% (the rule is crying wolf: review it) |
| Median acknowledge time, tier 1 | < 30 s | > 120 s |

Thresholds live in config (`monitoring.*` / `alerts.*`), not in the UI code.

### 6.4 Sound, acknowledge, snooze

- Sound state is always visible in the strip: `🔊 on` / `🔇 off`. If sound is off (or the browser has blocked audio)
  **while a position is open**, the pill is amber and reads "Sound off - click to enable". One click enables audio
  (browsers require a user gesture); the choice is remembered.
- Acknowledge: per alert, or "Acknowledge all" for one position. It stops the sound and the banner; the row keeps
  its verdict chip (state is not hidden by acknowledging). Acknowledgements are stored server-side with a
  timestamp (they are review evidence, R-082), not only in localStorage as today.
- Snooze: tier 2 only, per position, 5 or 15 minutes, shown as a chip on the row with the remaining time. Tier 1
  cannot be snoozed. A snoozed position still raises tier 1.
- Re-arm: an acknowledged tier-1 alert sounds again only if the condition gets materially worse (config
  threshold) or after it cleared and recurred.

## 7. Index plan -> "Watch" card

It is information, so it is not in the approval queue and has no Approve / Reject. It lives in the **Watch** tab
(and is the default tab in pre-open mode). TEST items appear only when "Test data" is on, inside the hatched frame.

```
┌───────────────────────────────────────────────────────────────────────┐
│ WATCH  NIFTY levels for today            09:30      spot 22,712.40    │
│                                                                       │
│  ▲ above 22,753.25   +40.85 away (0.18%)                              │
│    then 22,807 → 22,853 → 22,941                                      │
│    Contract if it breaks: NIFTY 6th w OCT 22750 CE   [copy]           │
│                                                                       │
│  ▼ below 22,659.80   −52.60 away (0.23%)                              │
│    then 22,606 → 22,560 → 22,472                                      │
│    Contract if it breaks: named at the break (nearest strike then)    │
│                                                                       │
│  State: WATCHING · an entry idea appears in "To approve" only if a    │
│  break holds. Nothing to approve here.              lapses 15:00      │
└───────────────────────────────────────────────────────────────────────┘
```

Rules:

- **Contract line** is always one of: (a) the named contract with its Kite name and a copy button; (b) "named at
  the break (nearest strike then)" when the rule deliberately chooses the strike at trigger time; (c) "not
  available: instrument list not loaded (no Kite session)". Never "rerun replay", never a blank. Which of (a) or
  (b) is right is the trading-domain track's decision; the card shows whichever the backend states, with its
  reason field.
- **Distance from spot** updates in place; the nearer side is emphasised.
- **States**: WATCHING -> LEVEL BROKEN, WAITING TO HOLD (amber; a tier-2 alert) -> ENTRY IDEA CREATED (link:
  "see To approve"; the card collapses to one line) -> or LAPSED at the cut-off (moves to Lapsed with the
  reason). One card per underlying per session; a re-issued plan replaces the card in place.
- Selecting the card loads the underlying's 15m chart with both levels and the path levels drawn.
- Backend change needed: category INDEX_PLAN stops being `PENDING_APPROVAL` (it becomes information-only, like
  T-229's `ALERT_ONLY`), and the payload carries `contract_reason` per side.

## 8. Session outcomes view (R-082, T-236)

Place: Review -> Session outcomes; in post-close mode its summary is on the Desk (region B2) with "Open full
review". It answers three questions in this order: **what did MIA suggest, what happened to each, and what did I
do about it.**

```
┌─ SESSION OUTCOMES  Mon 05 Oct ◂ ▸ ─────────────────── PAPER results · 1 lot · after costs ── [Export CSV] ┐
│ Ideas 28 │ Entered on paper 19 │ T1 before stop 8 │ Stop first 9 │ Open at close 2 │ Never entered 9      │
│ Net (1 lot each, paper) ₹…   │  You approved 0 · took 4 (auto-matched)  │  Taken vs not taken: +…R / −…R │
├───────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ By family          n   T1 first  Stop first  Net/lot  │ Why the failures (stop first, 9)                   │
│ Opening-range brk  9   ███░░ 3   █████ 5     −₹…      │ Reversed inside 2 candles            4 ████        │
│ VWAP reclaim       6   ████░ 4   ██░░░ 2     +₹…      │ Entered against the 15m trend        2 ██          │
│ Trend continuation 4   █░░░░ 1   ██░░░ 2     −₹…      │ Stop tighter than 1 ATR              2 ██          │
│                                                       │ Late entry (after 14:30)             1 █           │
├───────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ Filter: [All][T1 first][Stop first][Never entered][Open] [Taken by me] family ▾ underlying ▾ regime ▾     │
│ Time  Contract               Family  Regime  Gates   Entry  Path          Outcome      Net/lot  R    Me   │
│ 10:41 SUNPHARMA 27 OCT 1820PE ORB    bear    ● ●     25.80  ▁▂▃▅▆◆▆◆▅✕   T1, T2 ◆◆   +₹…     +1.4 —    │
│ 11:35 LTF 27 OCT 270 PE       ORB    bear    ● ○     8.90   ▃▂▁✕          Stop first  −₹…     −1.0 —    │
│ 09:45 TMPV 27 OCT 285 CE      VWAP   bull    ● ●     10.10  ▂▃▅◆▆         T1 ◆        +₹…     +0.8 took │
│ 13:30 IDFCFIRSTB 27 OCT 82 CE Trend  bull    ● ●     —      (no entry)    Never entered   —     —    —    │
└───────────────────────────────────────────────────────────────────────────────────────────────────────────┘
 Select a row -> the docked chart shows the contract with entry ▲, each target ◆, stop ✕, exit ▼ and the levels;
 the detail panel shows the idea's reasons at the time, gate verdicts, max favourable / adverse move in R,
 the recorded failure reason, and (if taken) the user's own entry and exit against the idea's.
```

Design rules:

- **Paper and personal are never mixed in one number.** The header states the basis ("PAPER · 1 lot · after
  costs"). The user's own result for a taken idea is a separate column group, shown only on the live machine;
  account figures are never exported to the repo (the existing rule).
- **Outcome is one of five fixed values**: T1 before stop, Stop first, Open at close, Never entered, Invalid
  (contract / data). No free text in that column.
- **Failure reason** comes from a fixed list recorded by the backend (rule-computed, e.g. reversed within N
  candles, against higher-timeframe trend, stop inside 1 ATR, late entry, wide spread, gap through stop,
  expired unentered). The user can override the tag and add a note; both are stored. AI may write an
  explanation in AIAD; it never sets the tag or the outcome.
- **Path sparkline**: premium from entry to exit normalised between stop and T2, with markers; it lets the eye
  separate "went straight to stop" from "nearly made T1" without opening the chart.
- **Sorting** here is free (it is a review table, not a live one): default time ascending (the story of the
  day); clickable headers.
- **Comparisons that feed refinement** (R-082): by family, by regime, by gate verdict (did HELD / BLOCK ideas do
  worse than ELIGIBLE ones?), by time of day, taken vs not taken. Each is a small bar table, not a chart
  gallery. A date-range mode shows the same tables over N sessions with sample sizes; under 20 samples a cell is
  marked "too few to judge".
- **Alert quality block**: the section 6.3 measures for the day.
- Acceptance (from BOARD T-236): totals equal the scoreboard for the session; every failure has a recorded
  reason; every figure states paper or personal and gross or net.

## 9. Implementation recommendation

### 9.1 Host: the Next.js app absorbs the static dashboard

Decision: **the unified UI is the Next.js client at :3000 (`mia/athena/app/client`). The Orchestrator's static
page is retired to a diagnostics fallback.** Reasons:

1. It is already the outer shell the user opens: navigation, login for phone access (T-231), LAN exposure and the
   same-origin proxies to Athena, Orchestrator and Tracker (`lib/backend-transport.js`, `/mia-backend/*`) exist.
   The static page is reachable on the LAN only through that proxy anyway.
2. A stable, keyed, selection-driven screen is what a component model is for. The static page is 3,700 lines of
   hand-written DOM patching (`ideas-view.js` alone is 1,559) with three stacked palettes; T-229 batch 2 needed
   signature hashes and manual anchor walking to stop rows jumping. React keys and TanStack Query (already a
   dependency) give this by default.
3. One chart stack. The static page loads lightweight-charts v4 as a global; Next bundles v5. One `<DeskChart>`
   in v5 replaces six implementations and makes the interaction spec enforceable in one place.
4. Shared selection, keyboard handling and the alert layer cannot cross an iframe.
5. The reverse (static page absorbs Athena) would mean rebuilding portfolio, news, settings, research and auth
   without a framework. Not credible.

Boundaries stay intact: the browser calls only same-origin Next routes that proxy to the Orchestrator and Tracker
HTTP APIs; approval is still decided and recorded by the Orchestrator (`POST /api/orchestrator/inbox/{id}/approve`
unchanged); no broker call from JS; no trading logic in the client (the client-side verdict is deleted, which
improves the boundary); Insight stays an iframe, unmodified; AI stays in AIAD.

Two things the architect / PMO must record before work starts:

- **Lane**: Athena UI is Codex's lane; Orchestrator / approval UI is Claude's. The Desk straddles both. Proposed:
  Claude owns `app/desk/**` and `components/desk/**` (approval, positions, alerts, chart); Codex owns the shell,
  Markets, Portfolio, System and reviews the Desk. Recorded as a requirement on the board, not assumed here.
- **Naming**: the product in the shell is "MarketMind" (one name); "Athena" and "Orchestrator" remain service
  names in System only.

### 9.2 Backend additions the design needs (for the architecture track; none designed here)

| Need | Why |
|---|---|
| Queue keyed by idea, with `state` and an event timeline; INDEX_PLAN as information-only with `contract_reason` | O-3, O-4, section 7 |
| `/api/orchestrator/monitor`: `opened_at` on every row, labelled P&L fields (open, at-stop, per lot), alert `tier`, `dedupe_key`, `count` | 4.4, 6 |
| Alert acknowledge / snooze endpoints (bookkeeping only) | 6.4 |
| One SSE stream (or one poll) for the Desk instead of the present 2 s + 5 s + 15 s + 15 s + 30 s + 60 s + 60 s timers | stability, performance track |
| `/api/orchestrator/outcomes?session=` | section 8 (T-236) |
| Candles endpoint by instrument token usable for positions, ideas and watches alike | one chart component |

### 9.3 Ordered migration plan (each step ships on its own; together they are the single PR the user asked for)

| Step | Scope | Acceptance criteria |
|---|---|---|
| **0. Stop the bleeding in the existing page** (T-233, T-234; small) | In `ideas-view.js`, `option-alerts.js`, `related-charts.js`, `replay-view.js`, `CandleChart.jsx`, `app/chart/page.jsx`: wheel never zooms without Ctrl/Cmd; approval chart moved to directly under the row summary at 380 px; index plan row loses Approve / Reject and "rerun replay"; Replay tab stops loading from Kite on boot; Personal trades filters to open | Playwright: with the pointer over any chart, 6 wheel notches change `scrollY` when the page can scroll and leave the visible time range unchanged; with Ctrl held the range changes and `scrollY` does not. No `Approve` button inside a row of category INDEX_PLAN. Page load issues no `POST /replay/kite`. "N open" on Personal trades equals the Tracker's open count |
| **1. Foundations** | `lib/format` (prices, rupees, percent, time, contract name), design tokens (CSS variables: surfaces, text, P&L, verdict, level colours), the glossary of section 3.3 applied to labels, a `<DeskChart>` component implementing section 5 with unit tests for the wheel / focus state machine | A grep for `toFixed(`, `toLocaleString(` and hex colours in `app/desk` and `components/desk` returns nothing outside `lib/format` and the token file. `<DeskChart>` passes the step-0 wheel test plus focus / Esc / pinch tests at 1366x768 and 390x844 |
| **2. Desk shell + Positions blotter (read-only)** | Route `/desk` (becomes `/`), regions A-D, status / context strip, blotter from `/api/orchestrator/monitor`, selection, docked chart and detail for positions, lifecycle rules 4.4 (1-8), hover freeze | At 1366x768 and 1366x650 the document does not scroll and nothing is clipped. Recorded-session replay test: over a full recorded day, no row changes index except on its own open / close; cumulative layout shift of regions A-D is 0. Selecting a row paints its chart within 300 ms with cached data. Tracker-down shows "positions unknown", never "no positions". Chart area >= 682x400 |
| **3. Ideas: To approve / Waiting entry / Watch / Lapsed** | One row per idea, approve / reject / approve-anyway-with-reason / I took this / Skip against the existing Orchestrator endpoints; Watch card (section 7); needs the idea-keyed queue | An idea with 4 lifecycle events is exactly 1 row. No approvable control on a non-New state or on a Watch card. A new idea arriving while the pointer is over the list does not move any row (pill shown instead). Approve -> row is in Waiting entry at the next poll; buying the exact contract -> it is a chip on the position row and gone from Waiting entry |
| **4. Alerts** | Tiers, banner, toasts, sound with visible state, dedupe, acknowledge / snooze, tab title, optional OS notification | Replaying 5 Oct's 98 personal events yields <= 12 interrupting alerts per hour and no duplicate line inside the dedupe window. With sound off and a position open the amber pill is shown. An alert never changes selection, tab or row order (asserted in the replay test). Tier 1 cannot be snoozed |
| **5. Phone** | Section 4.6: cards, bottom sheet chart, bottom tab bar | At 390x844: document width == 390 (no horizontal overflow on any Desk state); each position card shows LTP, P&L, SL / T1 bar and verdict without scrolling sideways; one-finger drag over the chart scrolls the sheet; tap targets >= 44 px |
| **6. Modes** | Pre-open checklist on the Desk; post-close summary; calendar-driven | Mode comes from the exchange calendar; on a holiday the Desk says "Market closed (holiday)"; the frame's region boxes are pixel-identical across the three modes |
| **7. Session outcomes** (T-236) | Section 8 view + Desk post-close summary; needs the outcomes endpoint | BOARD T-236 criteria: totals match the scoreboard; every failed idea has a reason; every figure labelled paper / personal and gross / net; selecting a row draws entry / target / stop / exit markers |
| **8. Navigation consolidation and removals** | Five-destination shell; Review -> Trade history (closed trades, tradebook import, manual journal); remove Personal trades, the Orchestrator iframe page, Live chart, Session "Today's trades", client-side `positionAdvice`; redirects from old routes; Day replay, Signal diagnostics, Health & operations as native pages | Every old URL redirects to its new home. A full session (checklist -> approve -> monitor -> review) is completed without leaving `:3000` except to Kite. Exactly one implementation each of: position list, verdict, contract-name formatter, chart |
| **9. Retire the static page** | `:8001/` serves a minimal diagnostics page (health, version, link to the Desk); `mia/orchestrator/dashboard/ideas-view.js`, `option-alerts.js`, `related-charts.js`, `trade-alarm.js`, `workspace.js` deleted after two clean live sessions on the Desk | Two consecutive live SHADOW sessions with the user's sign-off that nothing "jumped"; no remaining reference to the removed files; LAN proxy `/orchestrator-ui` removed |

Each step is verified against what Windows `localhost` serves (AGENTS.md runtime rule) at 1366x768 and 390x844,
and is `IN REVIEW` until an independent reviewer checks it. Passing tests do not establish that any alert or
verdict rule is financially right; that is the trading-domain track's judgement.

## 10. Research basis

Conventions the proposal follows, with sources. Where a source was not found, that is stated.

| Convention | What the source says | Used in |
|---|---|---|
| Working items on top / separate from done items | Interactive Brokers TWS Mosaic "Activity" monitor has Orders, Trades and Summary tabs, with a filter for Live / Cancelled / Completed orders; thinkorswim "Today's Trade Activity" has separate collapsible sections for Working, Filled and Canceled orders. [IBKR Campus: TWS Activity Monitor](https://www.interactivebrokers.com/campus/trading-lessons/tws-activity-monitor/) · [thinkorswim manual: Today's Trade Activity](https://toslc.thinkorswim.com/center/howToTos/thinkManual/Monitor/Activity-and-Positions/Today-s-Trade-Activity) | 4.2 tabs, 4.4 lifecycle |
| Closed positions stay in the day's list, at quantity 0, apart from open ones | On Kite a squared-off position remains in the positions list with quantity 0. [Kite Connect forum](https://kite.trade/forum/discussion/comment/5342/) · [Zerodha support: Charts and orders](https://support.zerodha.com/category/trading-and-markets/charts-and-orders) | 4.4 rule 6 ("Closed today" below, greyed) |
| Chart pop-out next to positions and orders | Kite lets charts open in a separate tab alongside open positions and open orders. [Zerodha support: Charts and orders](https://support.zerodha.com/category/trading-and-markets/charts-and-orders) | 5 pop-out |
| Positions grouped with risk context | Sensibull's Positions page groups trades by underlying and shows max profit, max loss and breakevens with the position. [Sensibull blog](https://blog.sensibull.com/2022/09/02/trade-better-with-sensibull-positions-page/) | 4.2 SL ▸ T1 bar in the row; "carried" divider |
| Modifier keys for chart zoom | TradingView: Ctrl + mouse wheel zooms, Shift + mouse wheel moves the chart left / right. [TradingView Charting Library shortcuts](https://www.tradingview.com/charting-library-docs/latest/getting_started/Shortcuts) | 5 wheel |
| Wheel handling is configurable in the library MIA uses | Lightweight Charts exposes `handleScroll` and `handleScale` (whole or per input) to turn wheel scrolling and scaling off. [TradingView blog: Lightweight Charts 2.0](https://www.tradingview.com/blog/en/announcing-lightweight-charts-2-0-17910) | 5, step 0 |
| Embedded interactive content must not hijack page scroll | Google Maps "cooperative" gesture handling: scroll and one-finger gestures scroll the page; Ctrl / Cmd + scroll zooms; two fingers pan and zoom. The same complaint and fix for charts: [GitLab issue 36018, "Disable scroll to zoom on analytics charts"](https://gitlab.com/gitlab-org/gitlab/-/issues/36018) · [Earth Engine / Maps `setGestureHandling`](https://developers.google.cn/earth-engine/apidocs/map-setgesturehandling) | 5 wheel, touch |
| Alerts: active vs fired are separate views | TradingView's alerts panel separates active alerts from the log of fired ones. [TradingView blog: Alerts Manager](https://www.tradingview.com/blog/en/brave-new-alerts-manager-21213) | 6 feed vs banner |
| Alarm rate and priority mix | EEMUA 191 / ISA-18.2 benchmarks: about 1 alarm per 10 minutes per operator is manageable, more than 3 per 10 minutes needs action; priority distribution near 80 / 15 / 5. [Chemical Engineering: Alarm management by the numbers](https://www.chemengonline.com/alarm-management-numbers/) | 6.3 |
| Alarm fatigue | Hospital monitor studies: 87.1% (PICU) and 99.0% (ward) of clinical alarms non-actionable; response time rose with the number of non-actionable alarms in the preceding 120 minutes. [Bonafide et al., PubMed 26663904](https://www.pubmed.ncbi.nlm.nih.gov/26663904/) | 6.1-6.3 dedupe, tiering |
| Indicator vs notification | NN/g distinguishes indicators (mark an element), validations and notifications (interrupting messages); use the least intrusive that works. [NN/g: Indicators, validations and notifications](https://nngroup.com/articles/indicators-validations-notifications) | 6.1 tier 2 / 3 as indicators |
| Changes outside the focus of attention are missed; unexpected movement is harmful | [NN/g: Change blindness in UIs](https://www.nngroup.com/videos/change-blindness/) · [web.dev: Optimize Cumulative Layout Shift](https://web.dev/articles/optimize-cls) | 4.4 in-place change + brief highlight; zero layout shift criterion |

Not found: a public primary source for Bloomberg EMSX blotter colour or ordering conventions (Bloomberg's
documentation is not public). No claim about Bloomberg is made; the blotter rules above rest on the IBKR,
thinkorswim and Kite sources.

One point where the user's instruction and the T-229 design differ, resolved here: T-229 appends new rows at the
bottom for stability; the user and broker practice want the latest on top. Section 4.4 keeps T-229's real
guarantee (order from an immutable key, rows patched in place) and changes only the direction, adding the hover
freeze so the insertion never moves a row under the pointer.

## 11. Open questions for the PMO / architect

1. Lane ownership of the Desk inside the Athena client (9.1).
2. Product name in the shell ("MarketMind").
3. Whether "To approve" should be limited by a selection rule (top buy / sell only) on the server; the UI cap of
   8 is display only.
4. Whether the index plan should name contracts in advance or at the break (trading-domain track); the Watch card
   shows either honestly.
5. Whether acknowledgements and snoozes may be stored server-side (new bookkeeping table).
6. O-8 (Markets charts 2 px tall) needs one check in a real browser during a session before it is logged as a
   defect; the Desk makes it moot.
