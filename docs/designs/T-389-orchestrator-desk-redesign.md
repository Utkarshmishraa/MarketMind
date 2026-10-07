# T-389: Orchestrator desk redesign, "one row, one case file"

Date: 7 Oct 2026 (evening, after the close). Author: Claude design agent (product/UX, trading terminals).
Status: **PROPOSAL for the user's sign-off.** Nothing here is built. Docs-only change; no code, config or service touched.
Prototype (clickable, DEMO DATA): Design canvas in the session scratchpad, `desk-design/project/` (`Main.dc.html`,
`Phone.dc.html`, `Flow.dc.html`, `States.dc.html`, `canvas.json`). Figures in this file and the prototype are
**illustrative DEMO values**, not the user's account data and not measured results.

Decision support only: nothing in this design places, modifies or cancels an order, pre-fills a broker order ticket,
forwards to Telegram, or lets AI approve, size or execute anything. SHADOW mode, approval-first, observe-only signal
engine, fail-closed alert-quality gates and advisory personal limits (D-006) are unchanged.

---

## 0. The design in ten lines

1. Every thing on the desk is a **row**: one open trade, one idea, one watch/pick/observed signal. Never one row per event.
2. Rows live in **five fixed lanes** in one list: My trades, Approved waiting, To approve, Watching, Done today.
3. An **alert is not a separate list**: it is a tier glyph and chip on the row it belongs to, plus a line in that row's events.
4. Selecting a row opens **one case file** that always has the same seven steps in the same place:
   1 Alert, 2 Idea, 3 Evidence, 4 Risk and size, 5 Decision, 6 My trade, 7 Outcome. A step that does not apply says N/A.
5. The chart, that row's own events and its market context sit **beside** the steps, never on another tab.
6. One **status strip** replaces the two-row header; one **banner slot** holds only CRITICAL, TEST and data-health messages.
7. Tiers are shape + colour (square / triangle / diamond / circle); only CRITICAL interrupts, and nothing ever moves a row
   or the selection by itself.
8. The keyboard walks the list (`j`/`k`, `a` ack, `s` snooze, `c` copy Kite symbol); Approve/Reject stay click-only.
9. The page polls once per source, patches rows in place (fixed 52 px rows, layout shift 0) and loads detail only on selection.
10. Why it ends "left-and-right checking": today one trade's facts sit in 4 to 6 regions and 2 tabs; here they sit in one
    column read top to bottom, and the list tells you which row to open next.

---

## 1. Problem statement, with evidence

The user (7 Oct): the Orchestrator page "is really becoming hectic"; trade-alert information should be "at one place";
"the user doesn't need to rush and do left-and-right checking"; "a proper UI flow must be maintained, with high performance".

What the code and the reviews show:

| # | Problem | Evidence |
|---|---|---|
| P1 | **One trade is spread over many regions.** On the Triggered tab, the open position is in *Active trades* (left column), its alerts in the *Alerts* feed (right column), its idea and gates in the *Approval queue* history or the collapsed *MIA ideas (paper)* grid, its chart in the *chart dock*, its outcome in *Session outcomes* at the bottom of the page. | `ideas-view.js:200-330` builds `deskLeft = [replayOnly, waitSec, activeSec, watchSec]`, `deskRight = [queueSec, alertsSec]`, then `ideasSec` and the dock separately; `index.html:220-230` adds plan, picks, observed, scanner and outcomes as more panels |
| P2 | **Six context changes per trade.** "Session control (checklist) -> Orchestrator Triggered (approve) -> Kite (buy) -> Orchestrator Triggered (row appears) -> Markets tab (chart) -> back -> Personal trades (levels). Six context changes per trade. Target: Desk -> Kite -> Desk." | `docs/reviews/2026-10/04-ui-ux.md` section 3.2 |
| P3 | **The same position is drawn five ways.** "the same position is drawn in five places with five layouts, the chart the user needs is never next to the row it belongs to" | `04-ui-ux.md` section 1 and table 3.1 |
| P4 | **The alert feed is a separate flat stream.** "LIMIT LOSS EXIT (act now) and PERSONAL OPENED (information) look identical" (O-12); tiers were added (T-273) but the feed is still its own region that must be matched to the position row by eye. | `04-ui-ux.md` O-12; `ideas-view.js:2127-2207` |
| P5 | **Counts and colours contradict.** "Alerts · 1" while the body says "2 info events"; the STALE PRICE banner ("stop and target are NOT being watched") is green with a NOTE pill; "HOLD" with "SKIP SIZE · 0 lot(s) fit" under it on an open trade. | `docs/reviews/2026-10-07-orchestrator-desk-trader-review.md` section 1; `alerts-fx.js:323`, `alerts-fx.css:23-24`, `ideas-view.js:497-499` |
| P6 | **Headers explain the system instead of the state.** "Alerts · 30 newest · your positions' stop / target / trail / limit events (not approvals)" | `04-ui-ux.md` O-18 |
| P7 | **Too many panels on one tab.** The density pass (T-338) cut the page from 2,225 px to 1,225 px at 1366x768, but "a second grid column for the queue/alerts" was not done, and the tab still stacks game plan, picks, observed signals, scanner, waiting, active, watch, queue, alerts, paper ideas, dock and outcomes. | `docs/reviews/2026-10/17-ui-audit-orchestrator.md`; `index.html` comments T-310/T-327/T-337/T-333/T-236 |
| P8 | **Header chrome is crowded and duplicated.** Header clips at 1600 px; the client page shows the title "Orchestrator" again above the embedded desk's own "Orchestrator" brand. | trader review section 1; `docs/CURRENT_STATE.md` "duplicated page title"; `app/orchestrator/page.jsx` |
| P9 | **Many independent timers.** Two separate `/monitor` polls (`ideas-view.js:2334` and `alerts-fx.js:458`), plus acks 15 s, decorate 2 s, mode 30 s, history and cap 60 s, engine 30 s, observed 10 s, picks 10 s, scanner 15 s, context 30 s, plan 60 s, operations 15 s, option charts 60 s, dock 30 s, tour placement 400 ms. `alert-acks.js`, `engine-strip.js` and `option-alerts.js` have no hidden-tab check. | `grep setInterval mia/orchestrator/dashboard/*.js` (7 Oct) |
| P10 | **Phone shows a desktop table.** "On 390 px the Active trades table shows only the Name column" (O-5, partly fixed by T-272 phone cards). | `04-ui-ux.md` O-5 |

Root cause: the page is organised by **data source** (one panel per endpoint and per ticket: T-327 picks, T-333 observed,
T-337 plan, T-310 scanner, T-236 outcomes, T-341 effects), not by **the thing the trader is deciding about**. Every new
ticket added a panel. This redesign re-groups the same data by subject.

What is already right and is kept: positions first, rows keyed and patched in place, newest on top with hover freeze
(T-229/T-272), one row per idea (T-269), watches without Approve/Reject, CRITICAL never grouped/capped/snoozed, own-trade
alerts never capped (`ideas-view.js:2125` `capEligible`), wheel never zooms (T-254), server-side ack/snooze (T-283),
alert load meter and quiet window (R-090).

---

## 2. User and jobs to be done

One main trader: intraday NIFTY options first, stock options and cash stocks on paper; takes every trade manually in
Kite; uses a 1366x768 laptop and a 1920x1080 screen; sometimes a phone on the home Wi-Fi (read-only). Pro and newbie
modes both matter (R-099: "TEACH"). Session times come from the schedule (`config/session_schedule.yaml`, T-360):
entries 09:30-14:45, flat by 15:15 (R-100 plan), F&O trades to 15:30, closing-auction rules for stocks.

| Phase (IST) | Job ("when ..., I want to ..., so I can ...") | What the desk must put first |
|---|---|---|
| **Pre-open** (to 09:15) | When I sit down, I want today's plan, levels, ban/event flags and whether the system is healthy, so I can decide whether and what to watch. | Watching lane with **Today's plan** row pre-selected; strip shows data health; carried positions (if any) in My trades |
| **First 15 min** (09:15-09:30, opening quiet window) | When the market opens, I want to see gap moves and my carried trades without a flood of new ideas, so I don't chase. | Ideas collect silently (count only); CRITICAL on held trades still interrupts; banner "opening window: quiet until 09:30" |
| **In session** (09:30-14:45) | When something happens, I want to know which row it is about and see everything about it in one place, so I can approve/reject or manage my trade without hunting. | Tier glyphs on rows; critical banner with Show; case file steps 1-7; Copy Kite symbol |
| **Last 30 min** (14:45-15:15/15:30) | When the day ends, I want every open trade to show its exit-by time and no new ideas offered, so I am flat on plan. | "exit by 15:15 · 23 min" on each open trade; To approve shows "closed for new entries after 14:45"; time-stop warnings are ACTION |
| **After close** | When the session is over, I want what happened to each alert, idea and trade, so I can learn and review. | Done today expanded; Outcome step filled; Session outcomes and Alert history (CSV) in Review |

Jobs that are **not** this page's: placing orders (Kite), portfolio, news, Insight analytics in depth, AI chat (AIAD).

---

## 3. Design principles (used to settle every layout choice)

1. **Organise by subject, not by source.** One trade or idea = one row = one case file.
2. **Same place, every time.** Lanes never disappear (an empty lane keeps its header and says why); the seven steps never
   reorder; a step that does not apply says N/A. The eye learns where step 6 (My trade) is.
3. **Nothing moves by itself.** Order = immutable time, newest first. State changes recolour in place. A row moves only
   when it enters or leaves a lane. Alerts never change the selection, never open a panel, never switch a tab.
4. **Interrupt only for money at risk now.** CRITICAL interrupts; everything else is visible but quiet (R-090, ISA-18.2).
5. **Honest by default.** UNPROVEN, UNAVAILABLE, UNKNOWN, TEST, DEMO are words on screen, never colours alone; unknown is
   never zero; P&L always states its basis.
6. **Explain on demand.** Labels state the state; explanations go to a `?` popover or the Learn coach (O-18, T-340).
7. **Cheap updates.** One poll per source, patch in place, detail on demand.

---

## 4. Information architecture

```
Orchestrator
├─ Desk (default; opens in Live every time)
│  ├─ A  Status strip (sticky): phase + clock · NIFTY / BANKNIFTY / VIX · feed state + age · SHADOW · forwarding OFF ·
│  │     sound · alert load · risk used (advisory) · Live | TEST data · refresh · ? (help, Learn, display, alert settings)
│  ├─ B  Banner slot (0-3 lines): CRITICAL on a held trade · TEST data · feed stale / service down · market closed
│  ├─ C  Desk list (left)
│  │     filter chips: All · Critical · Action · Decide · Info      segment: F&O | Stocks | All      list mode: Desk | Scanner
│  │     lanes (fixed order):
│  │       1 My trades · open             (positions from Kite fills; personal or linked to an idea)
│  │       2 Approved · waiting for entry (approved ideas not yet bought; lapse countdown)
│  │       3 To approve                   (one row per idea; HELD / BLOCKED / UNAVAILABLE shown on the row)
│  │       4 Watching                     (Today's plan · index watch · Today's picks (5 slots) · observed signals ·
│  │                                       watchlist/approaching paper ideas · user-added contracts)
│  │       5 Done today                   (closed trades, rejected, lapsed, skipped; collapsed after 3)
│  └─ D  Case file (right) for the selected row
│        header: Kite name · kind · tags (INTRADAY exit-by, RULE-MATCH UNPROVEN, PERSONAL, exp date, TEST) ·
│                Copy Kite symbol · Open Kite (you place the order)
│        flow:   1 Alert · 2 Idea · 3 Evidence · 4 Risk and size · 5 Decision · 6 My trade · 7 Outcome
│        side:   chart (one instance) · this row's events (newest first) · market context (Insight, with age)
└─ Review (after-the-fact and diagnostics; never needed to act in session)
   ├─ Session outcomes (T-236)          ├─ Alert history + CSV (T-283/R-101)
   ├─ Day replay + TEST data runs        ├─ Signal diagnostics (today's "Evidence" tab: regime, direction, technicals, breadth, setup)
   └─ Operations (health, batch, decision audit trail, release readiness)
```

Selection is the organising idea (as in `04-ui-ux.md` 4.2): exactly one row is selected; on load the first unacknowledged
CRITICAL row, else the first open trade, else (pre-open) Today's plan. If the selected trade closes, the selection stays
on its greyed row and follows it into Done today.

### 4.1 Lanes: membership, order and row anatomy

| Lane | Rows come from | Order (immutable key, newest first) | Row line 1 / line 2 / right side |
|---|---|---|---|
| 1 My trades | `/monitor` `active[]` (Tracker fills) | pinned first, then `opened_at` desc; carried positions under a "carried" divider by `first_seen` | Kite name / `N lot · opened HH:MM · LTP x · age` / P&L (signed, with arrow) + state chip (STOP REACHED, EARLY EXIT, T1 HIT, NO STOP, HOLD) |
| 2 Approved waiting | `/monitor` `waiting[]` | `approved_at` desc | Kite name / `approved HH:MM · lapses HH:MM · LTP x` / LTP + WAITING |
| 3 To approve | `/inbox?view=queue` summary rows (live; TEST only when TEST data is on) | `first_event_at` desc; display cap `alerts.yaml queue.visible_max` (7) then "+N more (older)" | Kite name / `HH:MM · E x · SL y · T1 z` / R:R + DECIDE / HELD / BLOCKED / UNAVAILABLE |
| 4 Watching | `/premarket-plan`, `/inbox` watch rows, `/picks`, `/observed-signals`, `/ideas` (WATCHLIST/APPROACHING) | sub-groups in fixed order: Plan, Index watch, Picks (5 fixed slots), Observed, Approaching; each newest first | name / levels + distance / figure + WATCH / PICK / OBSERVED |
| 5 Done today | `closed_today.items`, inbox history (rejected/lapsed/skipped) | time closed/decided desc | name / reason / P&L or `—` + CLOSED / LAPSED / REJECTED |

Rows are 52 px, two lines, fixed height (no wrapping; full text in the case file). The tier glyph sits at the left of the
row, inside it (no coloured left borders).

---

## 5. Layouts

### 5.1 Laptop 1366x768 (about 1366x650 usable inside the browser and the client header)

The page itself does not scroll; the list and the case-file flow scroll inside their own regions.

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ IN SESSION 11:42:07 │ NIFTY 25,184.30 ▲+0.42% │ BANKNIFTY 56,412.10 ▼-0.18% │ VIX 12.84 │ ● Feed 3 s │ SHADOW·no orders │ A strip
│ Sound: critical ON │ Load GREEN 2/10 min │ Risk used (advisory) ₹693/₹2,500 │ [Live|TEST data] │ ↻ 11:42:05 │ ?    │   (2 rows at 1366)
├──────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ ■ CRITICAL  BANKNIFTY OCT 56500 PE · rule stop reached: LTP 182.40 ≤ stop 184.00 · your decision  [Show] [Ack] │ B banner (only if needed)
├─────────────────────────────────┬────────────────────────────────────────────────────────────────────────────┤
│ [All 12][■ 1][▲ 1][◇ 3][○ 7] F&O│ BANKNIFTY OCT 56500 PE      [INTRADAY · exit by 15:15][UNPROVEN][exp 27 Oct] │ D header
│ MY TRADES · OPEN              3 │ My trade · linked to idea I-0412          [Copy Kite symbol] [Open Kite]     │
│■ BANKNIFTY OCT 56500 PE   -₹693 │┌ flow (scrolls) ─────────────────────────┐┌ chart · premium [1m 5m 15m 1h]┐│
│  1 lot·10:58·182.40·3s STOP RCH ││1 ALERT  STOP_HIT 11:41:52  CRITICAL      ││ T1 246.00 ··················  ││
│▲ NIFTY 13th w OCT 25200 CE +₹871││  Rule stop reached. Your decision.       ││ Entry 205.50 - - - - -        ││
│  1 lot·11:12·131.60  EARLY EXIT ││  [Acknowledge]  (no snooze on critical)  ││   ╲╱╲                          ││
│○ NIFTY 13th w OCT 25100 PE +₹179││2 IDEA   staged breakdown · BUY PE        ││ SL 184.00 ──────╲╱──          ││
│ APPROVED · WAITING            1 ││  invalid if BANKNIFTY > 56,620 (points)  │└───────────────── 425 x 260 ──┘│
│○ NIFTY 13th w OCT 25300 CE 92.40││3 EVIDENCE gate PASS 6/6 · backtest n 41, ││┌ this row's events ───────────┐│
│ TO APPROVE · ONE ROW PER IDEA 3 ││  -0.06 R after costs · NO EDGE SHOWN     │││11:41 ■ rule stop reached     ││
│◇ RELIANCE OCT 1420 CE   RR 1.62 ││4 RISK   ₹645 / lot to stop · 2 lots fit  │││11:33 ▲ stop near             ││
│◇ HDFCBANK OCT 1000 PE     HELD  ││         the ₹1,500 amount (advisory)     │││11:02 ○ opened from fills     ││
│◇ SBIN OCT 880 CE       BLOCKED  ││5 APPROVAL approved by you 10:58          ││└──────────────────────────────┘│
│ WATCHING · PLAN PICKS OBSERVED 3││6 MY TRADE fills 205.50 x 30 → LTP 182.40 ││┌ market context (Insight) ────┐│
│○ NIFTY index plan      25,184   ││  -₹693 (fills, gross) · stop 184.00      │││PCR 1.08 · 2 min · put wall   ││
│○ LT breakout watch    3,625.5   ││  SL ▓▓░░●░░░░░░░░░░░░░░░ T1               ││└──────────────────────────────┘│
│ DONE TODAY                    2 ││7 OUTCOME open · written at close         ││                                │
│ j k Enter a s c Esc             │└──────────────────────────────────────────┘└────────────────────────────────┘│
└─────────────────────────────────┴────────────────────────────────────────────────────────────────────────────┘
  C list 340 px                       D case file ~990 px: flow ~550 px | side ~425 px; F = chart full screen 1100x560
```

Trade-off at 1366: the docked chart is **425x260**, smaller than the 640x380 dock accepted in T-272, so that the seven
steps sit beside it without scrolling the page. `F` (or the expand button) opens the chart at 1100x560 over the case file
with the list still visible. This is open question 2.

### 5.2 Desktop 1920x1080

Three columns: the side column is wide enough for the T-272 chart size.

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ IN SESSION 11:42:07 │ NIFTY ▲ │ BANKNIFTY ▼ │ VIX │ ● Feed 3 s │ SHADOW · forwarding OFF · no orders │ Sound │ Load │ Risk used (adv.) │ Live|TEST │ ↻ │ ? │ A (1 row)
├──────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ ■ CRITICAL  ... [Show] [Acknowledge]                                                                                                 │ B
├──────────────────────────┬─────────────────────────────────────────────┬─────────────────────────────────────────────────────────────┤
│ C list 380 px            │ D flow 600 px                               │ D side 860 px                                               │
│ filters                  │ header + tags + Copy / Open Kite            │ chart 860 x 420 (≥ 640 x 380, T-272)                        │
│ 1 MY TRADES (≤ 8 rows)   │ 1 Alert                                     │                                                             │
│ 2 APPROVED WAITING       │ 2 Idea                                      ├──────────────────────────────┬──────────────────────────────┤
│ 3 TO APPROVE (≤ 7 rows)  │ 3 Evidence                                  │ this row's events             │ market context (Insight)     │
│ 4 WATCHING               │ 4 Risk and size                             │ (newest first, grouped ×N)    │ PCR, walls, buildup, age     │
│ 5 DONE TODAY             │ 5 Decision   6 My trade   7 Outcome         │                               │ coach (Learn mode)           │
└──────────────────────────┴─────────────────────────────────────────────┴──────────────────────────────┴──────────────────────────────┘
```

All seven steps are visible without scrolling at 1080 px height for a typical row (steps 2-4 collapse to two lines when
they are DONE and not selected for expansion).

### 5.3 Phone 390x844 (LAN, read-only)

```
┌──────────────────────────────────────┐
│ IN SESSION 11:42   NIFTY 25,184 ▲0.4%│ strip (sticky, 2 lines)
│ Feed 3 s · SHADOW · Read-only · DEMO │
├──────────────────────────────────────┤
│ ■ CRITICAL · STOP REACHED      [Show]│ banner (only while unacknowledged on the PC)
│ BANKNIFTY OCT 56500 PE · LTP 182.40  │
├──────────────────────────────────────┤
│ [My trades 3] [Ideas 2] [Watch 2]    │ 44 px segmented control
│ ┌──────────────────────────────────┐ │
│ │■ BANKNIFTY OCT 56500 PE  STOP RCH│ │ card = whole tap target
│ │ LTP 182.40 · 3 s          -₹693  │ │ P&L largest text, with sign
│ │ SL 184.00 · T1 246.00 · I-0412   │ │
│ └──────────────────────────────────┘ │
│ ┌──────────────────────────────────┐ │
│ │▲ NIFTY 13th w OCT 25200 CE EARLY │ │
│ │ LTP 131.60 · 3 s          +₹871  │ │
│ └──────────────────────────────────┘ │
├──────────────────────────────────────┤
│ tap → full-screen case file: Back,   │
│ the same steps (N/A steps hidden on  │
│ the phone), then "Read-only over     │
│ Wi-Fi: acknowledge / approve on the  │
│ desk PC (HTTP 403 for remote writes)"│
└──────────────────────────────────────┘
```

Phone rules: no horizontal scroll; My trades always the default tab; no write controls rendered (not merely disabled);
the chart is a fixed 358x220 block that never captures a one-finger drag.

---

## 6. The one-place flow (case file steps)

The flow is the same for every row kind. For each kind, what each step shows:

| Step | Idea (to approve / waiting) | My trade linked to an idea | My trade, personal | Watch / pick / observed |
|---|---|---|---|---|
| **1 Alert** | "New idea to approve" (DECIDE); later events of the idea | the newest unacknowledged alert of the trade: type, time, count ×N, price, tier; Acknowledge; Snooze 5/15 (ACTION only) | same as linked | info line; no ack needed |
| **2 Idea** | setup, side (BUY CE/PE), Kite name, entry condition in stop-limit words, underlying invalidation in points, horizon INTRADAY + exit-by, why (reasons, max 5), notification text (disclosure) | the linked idea, frozen as approved | N/A: "Personal trade; no MIA idea linked" (+ "matches MIA idea (not approved)" hint when the server sends one) | the watch levels / pick levels / signal family; "information only" |
| **3 Evidence** | risk-gate checks with value vs limit (PASS / FAIL / UNAVAILABLE), backtest gate (n, after-cost result, interval, modelled or real), liquidity, event flag, Insight context | the same, "as at approval" | N/A: "No gate ran: you took this trade yourself" | N/A or "selection rule UNPROVEN" |
| **4 Risk and size** | 1-lot risk to the rule stop, capital for 1 lot, lots that fit the per-trade amount (advisory), break-even hit rate for the R:R | risk at the **current** stop for the lots held; entry sizing is **not** shown on an open trade (fixes "HOLD + SKIP SIZE") | risk at the user's stop, or UNKNOWN "no stop set" | N/A |
| **5 Decision** | Approve / Reject (click only); HELD: "Approve anyway (write a reason)"; BLOCKED: "Cannot be approved: <reason>. No override."; TEST: never approvable | "Approved by you HH:MM (recorded only)" | N/A: nothing to approve | **No Approve / Reject**: "information only / observe-only" |
| **6 My trade** | waiting: "Not entered" + I took this / Skip; Copy Kite symbol | fills (price × qty, time), LTP with age, P&L with basis (fills, gross / net after charges), current stop (rule or trailed, marked), targets, SL-to-T1 bar, early-exit warning, exit-by countdown | same | N/A |
| **7 Outcome** | after close: paper outcome (T1 before stop / stop first / expired) from Session outcomes | OPEN until closed; then exit reason, R, net ₹ after charges, MAE/MFE | same | RUNNING → 1R / 1.5R / STOP / TIME_EXIT; folded into evening outcomes |

Data per step (all existing endpoints; no new backend is required for v1):

| Step | Source | Loaded |
|---|---|---|
| list rows | `/monitor?mode=live` (active, waiting, alerts, closed_today, alerts_policy, alert_stats, version), `/inbox?mode=live&view=queue`, `/picks`, `/observed-signals`, `/premarket-plan` | polled (section 11) |
| 1 Alert | `/monitor` `alerts[]` (tier stamped server-side, `alert_budget.tier_of`), `/alerts/acks` | with the list |
| 2-5 | inbox summary row (levels, risk_gate, backtest_gate, sizing, liquidity, contract_state) + `GET /ideas/{id}` for reasons, events, notification text | summary with the list; idea detail **on selection**, cached by `(idea_id, version)` |
| 3 context | `/market-context` (`context-panel.js`) | on selection, 30 s while selected |
| 6 | `/monitor` `active[]` (Tracker fills basis, `early_exit`, `link`) | with the list |
| 7 | `/session-outcomes?date=` | on selection of a Done row and after the close |
| chart | `/ideas/{id}/chart`, `/watch/chart?instrument_token=` | on selection; one instance, `setData` |

---

## 7. State model

### 7.1 Idea (`idea_id`; inbox status + lifecycle events)

| State (code) | Lane | Row chip | Tier of the change | Case file | Actions |
|---|---|---|---|---|---|
| WATCHLIST, APPROACHING | Watching (Approaching group) | WATCH / "0.4% to trigger" | Info | steps 1-2, distance to trigger | none |
| IDEA, inbox PENDING, gates PASS | To approve | DECIDE | Needs decision (highlight, no sound) | 1-5 filled; 5 current | Approve, Reject |
| PENDING, gate HELD (backtest/advisory) | To approve | HELD | Needs decision | 3 amber with the failed check | Approve anyway (written reason), Reject |
| PENDING, gate UNAVAILABLE (a check could not run) | To approve | UNAVAILABLE | Needs decision | 3 says which check did not run; verdict is not PASS | Approve anyway (written reason), Reject |
| PENDING, BLOCKED (fo_ban, LIQUIDITY_THIN, LIQUIDITY_NO_QUOTE, INVALID_LEVELS) | To approve | BLOCKED | Info | 3 red with value vs limit | none ("No override") |
| TEST row (replay) | To approve, only while TEST data is on | TEST (hatched) | never interrupts | banner "TEST DATA" | none, never approvable |
| APPROVED → link WAITING_ENTRY | Approved waiting | WAITING + lapse time | Info | 5 done; 6 "Not entered" | I took this, Skip |
| ENTERED (link to a position) | leaves Waiting; appears as the `idea I-xxxx` tag on the My trades row | — | Info | steps 2-5 frozen "as at approval" | — |
| ACTIVATED → TARGET_n_HIT / STOP_TRAILED / STOP_TO_COST (held) | My trades | T1 HIT / TRAILED | Action | 6 updates; event line | Ack, Snooze |
| STOP_HIT / TRAILING_STOP_HIT / LIMIT_LOSS_EXIT (held) | My trades | STOP REACHED | Critical | 1 current, red | Acknowledge |
| TIME_EXIT / EXPIRY_EXIT (held) | My trades | TIME EXIT | Action today (proposed Critical, Q3) | 6 shows exit-by | Ack |
| CLOSED | My trades greyed 60 s (`closed_linger_seconds`) → Done today | CLOSED + P&L | Info | 7 filled | — |
| REJECTED / SKIPPED / LAPSED / EXPIRED / INVALID contract | Done today | REJECTED / SKIPPED / LAPSED (+reason) | Info | 5 says by whom / why | — |
| Paper path of an idea never approved | not on the desk lanes after it lapses | — | never interrupts | Review → Session outcomes | — |

### 7.2 My trade (`position_id`, from Kite fills via the Tracker)

| State | Row chip | Tier | Notes |
|---|---|---|---|
| OPEN, stop set | HOLD (or the Tracker verdict) | — | LTP + age, P&L (fills basis), SL-to-T1 bar |
| OPEN, no stop set | NO STOP | Info (amber text) | risk step UNKNOWN; "Set my stop" link to Personal trades |
| STOP_NEAR | STOP NEAR | Action | escalates in place to STOP REACHED; never a second row |
| EARLY_EXIT_WARNING (T-331) | EARLY EXIT | Action | "Review the position; not a stop." + cause + R so far |
| TARGET_n_HIT | T1 HIT | Action | "Plan rule: T1 reached at HH:MM (price then x). Your decision." |
| STOP REACHED | STOP REACHED | Critical | banner + sound; "your decision; MarketMind places no orders" |
| QUOTE STALE (open) | age in amber | Action; Critical past the limit while open (trader review #3; Q3) | never green; suppressed outside the F&O session |
| CONTRACT INVALID (held) | CONTRACT? | Critical | still shown: the user holds it |
| CLOSING → CLOSED | CLOSED +₹x (basis) | Info | grey 60 s then Done today |
| Tracker unreachable | — | strip amber | last rows kept, amber frame, "positions unknown since HH:MM" |

### 7.3 Alert (belongs to exactly one row)

NEW → GROUPED ×N (same row + type within `grouping.window_seconds` = 300) → ACKED (hollow glyph; the row keeps its
state) / SNOOZED (Action only, 5 or 15 min, chip shows the end time) → CLEARED (condition ended, logged). An acked
CRITICAL re-arms only if it gets materially worse or recurs. New-idea alerts beyond the user's daily cap fold into a
"+N more today (cap reached)" line at the bottom of To approve; alerts about the user's own trades are never capped.
Every transition is recorded in the alert history (SHOWN / COLLAPSED / CAPPED / ACKED / SNOOZED).

### 7.4 Watch, pick, observed signal

WATCHING → TRIGGERED → RUNNING → 1R / 1.5R / STOP / TIME_EXIT → CLOSED (evening outcomes). Never approvable, never a
sound, never a Telegram message (T-269, T-327, T-333).

The prototype's `States.dc.html` draws these four lifecycles.

---

## 8. Alert tiers and interruption rules

Tier membership stays in `config/alerts.yaml` (server-stamped `tier`); the client fallback (`ideas-view.js:1984`) stays
"fail towards visibility".

| Tier | Glyph | Events (today's config) | Presentation | Sound | Grouping / cap / snooze |
|---|---|---|---|---|---|
| **Critical** | filled square, red | on a **held** trade: STOP_HIT, TRAILING_STOP_HIT, LIMIT_LOSS_EXIT, DAILY_LIMIT_REACHED. Proposed (Q3): TIME_EXIT / EXPIRY_EXIT on held, feed stale beyond the limit while a trade is open, held contract invalid | banner line (max 3, then "+N"), row glyph + chip, tab title `(n)`, row pulse ≤ 3 flashes/s for ≤ 5 s then static (WCAG 2.3.1) | two-tone, at most one per `sound.min_gap_seconds` (60); only if sound is on; a visible "Sound off" pill in the strip while a trade is open | never grouped, never capped, never snoozed |
| **Action** | triangle, amber | on a held trade: TARGET_n_HIT, TRAIL_MOVED / STOP_TRAILED / STOP_TO_COST, STOP_NEAR, EARLY_EXIT_WARNING | row chip, quiet dot in the tab title, event line | none (unchanged; `04-ui-ux.md` 6.1 proposed a chime: not adopted) | grouped ×N in 300 s; snooze 5/15 min; never capped for own trades |
| **Needs decision** | diamond, blue | a new idea in To approve; an approved idea's lapse in 5 min | row highlight once (2 s), lane count | none | display cap 7 rows + "+N more"; user daily cap folds older ones |
| **Info** | hollow circle, grey | everything else: opened/closed notices, engine/scanner/batch notices, idea lifecycle notes, picks, observed signals, lapses | row only; Info filter | none | collapsed by filter |

Interruption rules:
- **Opening quiet window** 09:15-09:30 (`risk.yaml opening_session_no_trade_minutes`): Needs-decision and Info arrive
  silently; Critical on held trades is unaffected.
- **Flood mode** (`alerts.yaml load.flood_threshold`, > 10 per 10 min): Action rows show grouped by type; Critical is
  unaffected; the strip load pill turns amber/red.
- **Never**: an alert moves a row, changes the selection, opens or closes a panel, switches a tab or mode. TEST data,
  AI text, picks, observed signals and paper outcomes never interrupt.
- **Show** in the banner is the only way an alert changes the selection, and it needs a click.
- Interrupt budget (from `04-ui-ux.md` 6.3): ≤ 6 interrupting alerts per hour, action limit 12; reported in the evening
  alert-load section.

---

## 9. Keyboard flow

Focus starts in the list. Keys work when focus is in the list or the case file and not in a text field.

| Key | Action |
|---|---|
| `j` / `↓`, `k` / `↑` | next / previous row across lanes (skips collapsed lanes) |
| `Enter` | move focus into the case file (step 1); `Tab` walks the step actions |
| `Esc` | from the case file: back to the list; in the list: clear the filter; closes the chart overlay |
| `a` | acknowledge the selected row's Critical or Action alert |
| `Shift+A` | acknowledge all Action alerts (never Critical; those are one by one) |
| `s` | snooze the selected Action alert 15 min (`s` twice within 2 s: 5 min); does nothing on Critical |
| `c` | copy the Kite trading symbol of the selection |
| `g` then `1`..`5` | jump to lane 1-5 |
| `f` | cycle the tier filter; `1`..`4` with the chart focused: timeframe |
| `F` | chart full screen |
| `?` | shortcut sheet |

**No key approves or rejects** (error prevention, `04-ui-ux.md` section 5). Approve and Reject are buttons in step 5,
and Approve anyway needs a typed reason (the server checks it too).

---

## 10. Empty, stale, unavailable, TEST and phase states

| State | Strip | Banner slot | List / case file wording |
|---|---|---|---|
| Pre-open, nothing yet | PRE-OPEN · opens in 23 min | — | My trades: "No open trades." To approve: "Ideas start after 09:30." Today's plan selected |
| In session, quiet | IN SESSION | — | lanes keep their headers; "Nothing needs you." |
| Opening window | IN SESSION · opening window | info line until 09:30 | new ideas counted, not highlighted |
| Feed stale, trades open | Feed STALE · last quote HH:MM:SS (52 s) | **amber** "Prices 52 s old: stops and targets are not watched" | LTP age amber; CRITICAL past the limit (Q3) |
| Gate check unavailable | — | — | step 3 "UNAVAILABLE: ban list not loaded"; verdict never PASS; chip UNAVAILABLE |
| Tracker unreachable | Positions UNKNOWN since HH:MM | amber | last rows kept with an amber frame; never "no positions" |
| Monitor unavailable | Orchestrator not answering · retry in 15 s | red | "Approval queue unavailable. No approval status is inferred." |
| Kite session expired | Zerodha: expired since HH:MM | amber on the live machine; none on the dev machine | prices "—" with reason; P&L never shown as 0 |
| TEST data on | TEST data pill pressed | hatched "TEST DATA · replay of DD Mon" | TEST rows hatched in To approve; never approvable; live lanes unchanged |
| Simulated / demo | DEMO / SIMULATED pill | hatched | every number labelled; never in live totals |
| Last 30 min | IN SESSION · flat by 15:15 (plan) · 23 min | — | each open trade "exit by 15:15 · 23 min"; To approve "closed for new entries after 14:45" |
| Market closed / holiday | CLOSED · last prices 15:30 | one line for 10 s on the change | To approve frozen; Done today expanded; step 7 filled |
| Phone / LAN | Read-only (LAN) | — | no write controls; one line saying where to act |

All times above are read from the session schedule and `risk.yaml`, never literals in the UI (T-360).

---

## 11. Honest wording (T-363, trader review section 2)

| Never on the desk | Use instead |
|---|---|
| "Enter the trade now", "TRADE ACTIVATED", "OPTION BUY CONFIRMED" | "Entry condition met: premium above 96.00. Your decision." / "Idea triggered (rule match)" |
| "STRONG BUY", "AI TOP PICK", "certainty %", "Confidence", "validated", "Potential returns" | "RULE-MATCH (UNPROVEN)" + backtest n, after-cost R and its interval, modelled or real |
| "If you buy: X above ₹Y (limit)", "use LIMIT orders" | "Only if the premium trades above Y (stop-limit: trigger Y, limit Y + buffer)" |
| "Invalidation: NIFTY below ₹22,700" | "NIFTY below 22,700 (points)"; ₹ only for premiums and rupee amounts |
| "HOLD" with "SKIP SIZE · 0 lots fit" on an open trade | entry sizing hidden on open trades; "Risk at current stop ₹x" |
| "acting on every warning lost R in MIA's study" as the headline | "Review the position; this is not a stop." (study link in the coach) |
| "Book partial profit at the current price ₹X" | "Plan rule: T1 reached at 11:05 (price then 140.10). Your decision." |
| green STALE banner with NOTE | amber "Prices N s old: stops and targets are not watched" |
| "Flash Trade (0-10 days)", CONVERTED "continues as Short Term" on the live desk | "INTRADAY · exit by 15:15 (plan)"; positional cards labelled "POSITIONAL, not intraday" and off by default |
| "Approve" alone | "Approve (recorded only; nothing is ordered)" in the tooltip and step 5 note |
| P&L without basis; unknown as 0 | "-₹693 (fills, gross)", "net after charges ₹x"; "UNKNOWN: <reason>" |
| "Buy" / "Sell" buttons | "Copy Kite symbol" and "Open Kite (you place the order)"; no order ticket is pre-filled (05 trading-domain section 12) |

A grep test (T-363) keeps the banned strings out of `mia/orchestrator/dashboard/*.js` and `mia/orchestrator/dashboard/coach-content.json`.

---

## 12. Performance budget

Keeps T-260..T-262: decisions are server-side every 30 s, history by SSE, hidden tabs stop polling, list payloads are
summaries.

| Item | Budget | How |
|---|---|---|
| Polling | **one** poll per source, each pausing while `document.hidden` or the Desk is not the active view | a small `desk-bus.js` owns timers; `alerts-fx.js` subscribes to the bus instead of its own `/monitor` poll; `alert-acks.js`, `engine-strip.js`, `option-alerts.js` get the hidden check |
| Cadence | `/monitor` at `monitoring.poll_seconds` (≥ 5 s, today 15 s); `/inbox` queue with it; picks / observed 10 s; plan 60 s; context 30 s only for the selected row; acks 15 s; clock 1 s (text only) | existing config; nothing faster than today |
| Unchanged poll | **zero DOM writes** except age labels | `/monitor` `version` hash (exists) |
| Payload | `/monitor` ≤ 60 KB gzipped with 10 trades + 50 alerts; list rows are summaries (no events arrays except the newest); idle page < 2 MB/min (T-262 acceptance) | detail only from `/ideas/{id}` on selection |
| Poll diff and patch | ≤ 4 ms scripting for 100 rows on the 1366 laptop | keyed `Map` of rows; text set only when changed (`setText`) |
| Layout stability | CLS = 0 during polls | fixed 52 px rows; chips and metrics in reserved slots; lane headers persistent; inserts held while the pointer is over the list ("N new ▲" pill) |
| Selection | case file shows cached data ≤ 100 ms; fresh detail ≤ 600 ms p95 on LAN | cache by `(id, version)`; prefetch `j`/`k` neighbours on idle |
| Chart | one chart instance on the desk (four only in the 2x2 overlay); `setData` on selection, never destroy/create; closed candles + last price line | existing `MIA_CHART.create` (T-254) |
| Long lists | virtualise any lane above 60 rows (Done today, Watching on busy days); DOM ≤ 3,000 nodes | windowed rendering with fixed row height |
| Effects | ≤ 3 flashes/s, ≤ 5 s, then static; `prefers-reduced-motion` = outline only | `alerts-fx.js` rules kept |
| Timers to remove | tour placement every 400 ms (`dashboard.js:749`), decorate every 2 s (`alert-acks.js:200`) | run on events (resize, render) instead |

---

## 13. Migration plan

Host: **the existing Orchestrator static dashboard** (`mia/orchestrator/dashboard/`, served at `:8001/dashboard`, embedded
by the client at `/orchestrator`). The Next.js Desk (T-288) was DROPPED on 6 Oct; this design does not depend on it and
reuses the existing same-origin APIs, the release gate's headless smoke and the e2e scripts. Moving the desk into Next.js
later is a separate decision (Q1).

1. **Ship behind a switch.** `?desk=v2` and a "New desk layout" item in the `?` menu (localStorage preference). The
   current layout stays the default for one release, then v2 becomes default with "Old layout" kept for one more
   release, then the old layout code is deleted. Releases only in the 15:45-20:00 window (`docs/PROCESS.md`).
2. **Model before markup.** A pure `desk-model.js` turns the existing payloads into rows and lanes (unit-tested in node).
   The existing renderers' pieces (`gateBlock`, `backtestBlock`, `sizingText`, `itemLevels`, `kiteName`, `stamp`) move
   out of `ideas-view.js` into `desk-format.js` so both layouts share them during the switch period.
3. **Panels become row sources.** `picks-panel.js`, `observed-panel.js`, `plan-panel.js` keep their fetch and patch logic
   but render into the Watching lane instead of their own `<details>`.
4. **Tabs fold into Review.** `workspace.js` keeps two views: Desk and Review (Session outcomes, Alert history, Day replay,
   TEST data runs, Signal diagnostics, Operations).
5. **Client page.** `app/orchestrator/page.jsx` drops its duplicate title (keeps the "open standalone" icon). Note: that
   file has an uncommitted partial edit from another agent (`CURRENT_STATE.md`); coordinate before touching it.
6. **Acceptance on the live machine** for five sessions before the old layout is deleted (R-086).

### 13.1 Mapping: today's element → new location (nothing silently dropped)

| Today (file) | New location | Change |
|---|---|---|
| Top bar brand "Orchestrator" (`index.html`) | standalone mode only | hidden when embedded (fixes duplicate title) |
| Tabs Triggered / Markets / Replay / Evidence / Operations (`workspace.js`) | Desk / Review | Triggered → Desk; Markets → chart overlay + "Add contract" in Watching; Replay, Evidence, Operations → Review |
| NIFTY, BANKNIFTY quotes, session slot, IST clock (`index.html`, `dashboard.js`) | strip | VIX added from the existing market-context strip |
| Refresh button, "refreshed ago", countdown | strip | countdown stays hidden; one refresh |
| Risk meter Loss / Trades (`dashboard.js` MIA_POLISH) | strip "Risk used (advisory)" pill + popover | wording keeps "advisory, nothing is blocked" |
| Provider badges Zerodha / Insight | strip feed pill (one), details in popover | amber/red by state, never green for stale |
| Mode badge SHADOW | strip | "SHADOW · forwarding OFF · no orders" |
| Learn menu, Learn mode, Trading discipline, first-run tour (`dashboard.js`, `coach.js`) | `?` menu; coach attaches to case-file steps 2-4 | tour rewritten for the new regions |
| Sound / mute / volume (`alerts-fx.js`, `ideas-view.js`) | strip sound pill | "Sound off" amber while a trade is open |
| Density Comfort / Compact (T-345) | `?` menu → Display | kept |
| Alerts/day cap (`alert-acks.js`) | `?` menu → Alert settings; cap line at the bottom of To approve | own trades never capped (kept) |
| Demo banner (SIMULATED) | banner slot, hatched | — |
| Evidence tab: regime, direction, technical snapshot, breadth, trade setup | Review → Signal diagnostics | unchanged content |
| Service health bar | Review → Operations; strip feed pill | — |
| Decision audit trail | Review → Operations | — |
| Release readiness (`release-ui.js`) | Review → Operations | — |
| "Trade monitor" heading | removed | lanes carry their own names |
| Segment F&O / Stocks with counts | list header segment control | counts move to lane headers |
| Live / Replay toggle | strip "Live / TEST data" | renamed (O-13); opens in Live every time |
| "Run test replay" button | Review → TEST data runs | — |
| "Untracked" and "Short stock ideas" checkboxes | list filter menu | same defaults |
| ideas banner, replay-only note | banner slot | — |
| Desk status strip, engine strip (`engine-strip.js`) | strip popover "Engine: observe-only · N signals today" | — |
| Approved — waiting for entry (`waitSec`) | lane 2 | I took this / Skip → step 6 |
| Active trades table (Name, Side, Qty·avg, LTP, P&L, Current stop, T1, Verdict, Last alert) | lane 1 rows + case step 6 | Name/LTP/age/P&L/verdict on the row; side, qty·avg, stop, targets, bar in step 6; last alert = row glyph + step 1 |
| Active row detail (`fillActiveDetail`), link chooser (`openChooser`) | case steps 2 and 6 | — |
| Closed today | lane 5 Done today | — |
| Watch (index plan) | lane 4 Watching | still no Approve/Reject |
| Approval queue rows, chips, fold ×N, "show all" | lane 3 | one row per idea kept; fold count on the row |
| Queue Blocked / Held sub-lists | lane 3 rows with BLOCKED / HELD chips | no longer hidden in sub-accordions |
| Queue TEST backlog | Review → TEST data runs | — |
| "Decided & lapsed today (history)" | lane 5 Done today | — |
| Approval card: side, Kite name, event chip, expiry, lot, contract state, UNPROVEN chip | case header tags | — |
| Approval card: block reason, quote line, sizing, gate block, backtest block, backtest gate, Insight evidence | steps 3 and 4 | — |
| Approval card: KPIs (entry, stop, targets, R:R), 1-lot risk | steps 2 and 4 | — |
| Approval card: reasons, invalidation | step 2 | — |
| Approval card: lifecycle timeline | side "this row's events" | — |
| Approval card: notification text | step 2 disclosure | — |
| Override box (written reason) | step 5 | — |
| Coach strip (T-340) | steps 2-4 hover / Learn mode | — |
| Early-exit text (T-331) | step 1 + step 6 | reworded (section 11) |
| Alerts feed rows | row glyph + chip on the owning row; side "this row's events" | no separate feed |
| Alerts: info summary line | Info filter | — |
| Alerts: flood note, meter | strip load pill; flood grouping in lanes | — |
| Alerts: Acknowledge all | `Shift+A` and the list menu (Action only) | Critical one by one |
| Alerts: observed-signals info line | Watching lane count | — |
| Alert effects: row pulse, banner, tones (`alerts-fx.js`) | banner slot + row pulse | stale banner amber; suppressed outside session |
| Trade alarm SSE (`trade-alarm.js`, `/events`, `/history/latest`) | feeds the alert store via the bus | — |
| Alert acks / snooze / session mode / history marks (`alert-acks.js`) | step 1 actions; strip phase | — |
| Alert history + CSV | Review → Alert history | — |
| MIA ideas (paper): Triggered, History, Watchlist & pending | Watching → Approaching; Review → Session outcomes | paper history leaves the live desk |
| Chart dock (`ideas-view.js` dock) | case side chart | same component, one instance |
| Today's game plan (`plan-panel.js`) | Watching lane, pinned "Today's plan" row; case shows backdrop, risk budget, flags, checklist | auto-selected pre-open |
| Today's picks (`picks-panel.js`), 5 slots | Watching → Picks group (5 fixed slots) | dock level lines kept |
| Observed signals (`observed-panel.js`) | Watching → Observed group | observe-only labels kept |
| Scanner + per-stock indicators (`scanner-panel.js`) | list mode "Scanner"; selection uses the same case file and chart | — |
| Markets tab: watch controls, contract picker | Watching → "Add contract" | manual watches only |
| Markets tab: "Load sample CE + PE charts" (SIMULATED) | Review → TEST data runs only | removed from the live desk |
| Markets tab: option-alert workspace, related 2x2 charts (`option-alerts.js`, `related-charts.js`) | chart full-screen overlay, 2x2 mode | — |
| Replay tab (`replay-view.js`) | Review → Day replay | — |
| Session outcomes (`outcomes-panel.js`) | step 7 per row; Review → Session outcomes | — |
| Market context (`context-panel.js`) | case side "Market context" | — |
| Stale-price banner | banner slot, amber | fix of trader review issue 3 |
| Client page header + purpose text (`page.jsx`) | one-line purpose kept; duplicate title removed | — |

---

## 14. Open questions for the user (5)

1. **Host.** Build the new desk inside the existing Orchestrator dashboard (recommended: lowest risk, same tests), or
   restart the Next.js desk (T-288, dropped 6 Oct)?
2. **Chart size on the laptop.** At 1366x768 the docked chart becomes about 425x260 so the seven steps fit beside it
   (`F` opens 1100x560). Accept, or keep the 640x380 dock from T-272 and put the steps under the chart (more scrolling)?
3. **What else is CRITICAL** on a trade you hold: time exit / expiry exit, feed stale while a trade is open, held
   contract invalid? (Trader review issues 3 and 5. Today they are Info or an unclassed banner.)
4. **New ideas to approve:** keep them silent (highlight only, today's rule), or one short chime outside the opening
   window?
5. **Stocks (paper) and observed signals:** keep them in the Watching lane on the live desk, or move them to Review so
   the live desk is NIFTY options and your own trades only?

---

## 15. Implementation tickets (small; owner, files, acceptance, test)

Each ticket needs an R-id before it is claimed (R-085). Suggested R: a new user requirement "one place per alert"
(7 Oct), with R-081, R-090, R-099 as parents. Tickets marked *Codex* are sized for the small model.

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-389.1 | Desk bus: one timer per source, pause when hidden; `alerts-fx.js` subscribes instead of polling `/monitor`; hidden check in `alert-acks.js`, `engine-strip.js`, `option-alerts.js` | new `dashboard/desk-bus.js`; `alerts-fx.js`, `alert-acks.js`, `engine-strip.js`, `option-alerts.js`, `index.html` | one `/monitor` request per poll period with two consumers; zero requests while hidden | `node --test mia/tests/test_t389_bus.js`; headless request count |
| T-389.2 | Pure row model: rows and lanes from `/monitor`, `/inbox`, picks, observed, plan; order and membership rules of section 4.1 and 7 | new `dashboard/desk-model.js`; fixtures under `mia/tests/fixtures/desk/` | fixture of 5 Oct: one row per idea; order by immutable key; a state change never reorders | `node --test mia/tests/test_t389_model.js` |
| T-389.3 | Shared formatters extracted from `ideas-view.js` (no behaviour change) | new `dashboard/desk-format.js`; `ideas-view.js` | old layout renders identically | existing e2e + `mia/orchestrator/tests/test_t254_desk.py` |
| T-389.4 | Status strip (one row at 1920, two at 1366), banner slot, `?` menu | `index.html`, `dashboard.css`, `dashboard.js`, new `desk-strip.js` | no clipping at 1366/1600/1920; stale banner amber; no stale banner when CLOSED | headless screenshots; `node --test` for banner tone |
| T-389.5 | Desk list: lanes, 52 px rows, filters, hover freeze, "N new" pill, virtualisation > 60 | new `desk-list.js`, `dashboard.css` | CLS 0 across 20 polls; rows stable; filter keeps lane headers | e2e `tests/e2e/desk-list.cjs` |
| T-389.6 | Case file: header, steps 1-7, N/A rules, actions wired to existing endpoints | new `desk-case.js`; uses `desk-format.js`, `alert-acks.js` | each row kind shows the table in section 6; no Approve on watch/pick/observed/TEST/BLOCKED | `node --test` per kind + e2e |
| T-389.7 | Chart card + full-screen overlay using `MIA_CHART`; one instance | `desk-case.js`, `ideas-view.js` dock code | one chart instance; `setData` on selection; ≥ 640x380 at 1920 | e2e instance count |
| T-389.8 | Alerts on rows + critical banner + Show; ack/snooze in step 1 | `desk-list.js`, `desk-case.js`, `alerts-fx.js` | Critical never grouped/snoozed/capped; selection changes only on Show | replay of 5 Oct: ≤ 12 interrupts/hour |
| T-389.9 | Watching lane sources: plan, picks, observed, approaching ideas render as rows | `plan-panel.js`, `picks-panel.js`, `observed-panel.js` | picks keep 5 fixed slots; no row moves across polls | existing panel e2e updated |
| T-389.10 | Keyboard (section 9) *Codex* | new `desk-keys.js` | keys as specified; no approve key; ignored inside inputs | `node --test mia/tests/test_t389_keys.js` |
| T-389.11 | Phase modes: pre-open selection, quiet window, last-30 countdown, closed state | `desk-model.js`, `desk-strip.js` | times read from `/session/mode` and the schedule; no 15:30 / 15:15 literal in new files | `node --test` with a fake clock; grep test |
| T-389.12 | Review view: Session outcomes, Alert history, Day replay, TEST runs, Signal diagnostics, Operations | `workspace.js`, `index.html` | every element in 13.1 marked Review is reachable | e2e tab walk |
| T-389.13 | Phone layout (read-only cards + full-screen case) | `dashboard.css`, `desk-list.js`, `desk-case.js` | 390x844: no horizontal scroll; no write control rendered over LAN | e2e at 390x844 via the LAN gateway |
| T-389.14 | Honest wording pass for the new desk (section 11) *Codex* | `desk-case.js`, `mia/orchestrator/dashboard/coach-content.json`, `mia/orchestrator/ideas/messages.py` strings listed in the trader review | grep test finds none of the banned strings | `pytest mia/orchestrator/tests/test_t363_message_wording.py`; `node --test mia/tests/test_t363_wording.js` (extend both) |
| T-389.15 | Client page duplicate title *Codex* (after the other agent's `page.jsx` edit is resolved) | `mia/athena/app/client/app/orchestrator/page.jsx` | one title on the Orchestrator page | client vitest |
| T-389.16 | Switch `?desk=v2`, release-gate smoke at 1366x768, 1920x1080, 390x844, performance budget checks | `index.html`, `scripts/release-gate.sh` smoke list, `tests/e2e/` | budgets of section 12 measured in the gate; old layout still default | release gate |
| T-389.17 | Retire the old layout after five accepted sessions | `ideas-view.js` layout code, dead CSS | old layout code removed; tests green | release gate |

Order: .1 → .2 → .3 → .4/.5 → .6/.7 → .8/.9 → .10/.11 → .12/.13 → .14/.15 → .16, then the user's acceptance, then .17.

---

## 16. Prototype

Design canvas (DEMO DATA, not production code), scratchpad `desk-design/project/`:
- `Main.dc.html`: the desk at desktop width; fluid (stacks at phone width). Select a row to see its case file; tier
  filter chips; Acknowledge and Snooze change the row and the banner; Approve/Reject on ideas move the row between lanes;
  HELD and BLOCKED ideas show the override / no-override paths; TEST data toggle shows the hatched banner and makes
  approvals unavailable; `j`/`k`/`a`/`s`/`c`/`Esc` on the focused list.
- `Phone.dc.html`: 390x844 read-only view with tabs, cards and a full-screen case file.
- `Flow.dc.html`: the seven steps with what each shows, its data and who acts.
- `States.dc.html`: the four lifecycles and twelve empty / stale / UNAVAILABLE / TEST / phase states.
