# T-389: Orchestrator desk redesign, "one row, one case file"

Date: 7-8 Oct 2026. Author: Claude design agent (product/UX, trading terminals).
Status: **PROPOSAL, revised after the independent trader review** (`docs/reviews/2026-10/ux-T-389-trader-review.md`,
verdict SHIP WITH CHANGES; every must-fix is applied below). Docs only: no code, config or service was touched.
Canvas: `docs/designs/canvases/orchestrator-desk/` (`canvas.json`, `Main`, `Phone`, `Flow`, `States`, `Teaching`
`.dc.html`). Every figure in this file and the canvas is **illustrative DEMO data**. The arithmetic is checked in section 7.4.

Decision support only. Nothing in this design places, modifies or cancels an order, pre-fills a broker order ticket,
forwards to Telegram, or lets AI approve, size or execute. SHADOW mode, approval-first, the observe-only engine,
fail-closed alert-quality gates and advisory personal figures (D-006) are unchanged.

---

## 0. The design in ten lines

1. Every thing on the desk is a **row**: one open trade, one idea, one watch, pick or observed signal. Never one row per event.
2. Rows sit in **five fixed lanes** in one list: My trades, Approved waiting, To approve, Watching, Done today.
3. An **alert is not a separate list**. It is a tier mark and chip on its own row, plus a line in that row's events.
4. Selecting a row opens **one case file** with the same seven steps every time: 1 Alert, 2 Idea, 3 Evidence,
   4 Risk and size, 5 Decision, 6 My trade, 7 Outcome. A step that does not apply says N/A and keeps its place.
5. **Charts are reference only** (user decision, 7 Oct). No chart is shown or loaded by default. `F` or "Open chart"
   opens it in a drawer; `Esc` closes it. The space goes to the seven steps, the row's events and the market context.
6. **The money layer is always complete**: every level in points, rupees per lot and R; live premium against entry
   with its age and a CHASE chip; bid/ask and liquidity in lots; open risk to stops in the strip.
7. One **status strip** and one **banner slot**. The banner holds only CRITICAL on a held trade, TEST data and data health.
8. Tiers differ by shape and colour (square / triangle / diamond / circle). Only CRITICAL interrupts. Nothing moves a
   row or the selection by itself.
9. **Teaching in place**: "why?" on every alert, step and verdict, glossary terms, a replayable tour, Learn mode, and a
   "what happened, what to learn" review on every closed trade. All of it from the product's own rules.
10. Why this ends "left-and-right checking": today one trade's facts sit in 4 to 6 regions and 2 tabs. Here they sit in
    one column read from top to bottom, and the list tells you which row to open next.

---

## 1. Problem statement, with evidence

The user (7 Oct): the Orchestrator page "is really becoming hectic". Trade-alert information should be "at one
place", and "the user doesn't need to rush and do left-and-right checking". A proper UI flow and high performance
are required.

| # | Problem | Evidence |
|---|---|---|
| P1 | One trade is spread over many regions: Active trades on the left, its alerts on the right, its idea in the queue history or the paper grid, the chart in the dock, the outcome at the bottom | `ideas-view.js:200-330` builds `deskLeft` / `deskRight` / `ideasSec` and the dock separately; `index.html` adds plan, picks, observed, scanner and outcomes as more panels |
| P2 | Six context changes per trade: "Target: Desk -> Kite -> Desk." | `docs/reviews/2026-10/04-ui-ux.md` 3.2 |
| P3 | "the same position is drawn in five places with five layouts" | `04-ui-ux.md` section 1, table 3.1 |
| P4 | The alert feed is a separate stream that must be matched to the position by eye (O-12) | `04-ui-ux.md`; `ideas-view.js:2127-2207` |
| P5 | Counts and colours contradict: "Alerts · 1" vs "2 info events"; a green STALE banner; "HOLD" with "SKIP SIZE" on an open trade | `2026-10-07-orchestrator-desk-trader-review.md` section 1 |
| P6 | Headers explain the system instead of the state (O-18) | `04-ui-ux.md` |
| P7 | Too many panels on one tab, even after T-338 (2,225 px down to 1,225 px at 1366x768) | `17-ui-audit-orchestrator.md` |
| P8 | Crowded header that clips at 1600 px; duplicate "Orchestrator" title | trader review section 1; `CURRENT_STATE.md` |
| P9 | About 20 independent timers, two of them polling `/monitor` (`ideas-view.js:2334`, `alerts-fx.js:458`); `alert-acks.js`, `engine-strip.js` and `option-alerts.js` have no hidden-tab check | `grep setInterval core/orchestrator/dashboard/*.js` |
| P10 | The money layer is incomplete: R:R without rupees, no open risk, liquidity as PASS words, sizing against retired amounts | `ux-T-389-trader-review.md` section 2 |

Root cause: the page is organised by data source (one panel per endpoint and per ticket), not by the thing the trader
is deciding about. This redesign regroups the same data by subject.

Kept from today: positions first, keyed rows patched in place, newest first with hover freeze (T-229, T-272), one row
per idea (T-269), watches without Approve/Reject, CRITICAL never grouped, capped or snoozed, own-trade alerts never
capped (`capEligible`), the wheel never zooms (T-254), server-side ack/snooze (T-283), the load meter and quiet window (R-090).

---

## 2. The trader and the trading day

One main trader: intraday NIFTY options first, stock options on paper. Every order is placed by hand in Kite.
Screens: a 1366x768 laptop and a 1920x1080 monitor, sometimes a phone on the home Wi-Fi (read-only).

Session facts used by this design. All are read from config, never typed into the UI:

| Fact | Value | Source |
|---|---|---|
| Pre-open | 09:00-09:15 | `session_schedule.yaml` era NSE-CAS-2026-08 |
| Opening quiet window | 09:15-09:30, no new entries | `risk.yaml session_rules.opening_session_no_trade_minutes: 15` |
| Last new entry | 14:45 | `risk.yaml entry.last_new_entry_time_ist` |
| Plan exit for intraday options | 15:15 | `early_exit.yaml` (R-100 "flat by 15:15") |
| Cash (CAS stocks) continuous / closing auction | to 15:15 / 15:15-15:35 | `session_schedule.yaml` CM_CAS |
| Index spot | frozen 15:15-15:35 (built from auction stocks) | RULES-VERIFICATION RV-003 |
| F&O continuous | to **15:40** since 3 Aug 2026 | `session_schedule.yaml` FO; NSE/FAOP/74467 |
| Broker auto square-off (Zerodha MIS, F&O) | 15:26; Zerodha "may adjust" | Zerodha support page "intraday auto square-off timings", read 6 Oct 2026 (W4-EXPERT P9, D-004) |
| Expiry | Tuesday; a holiday Tuesday moves to the previous trading day (20 Oct 2026 → Mon 19 Oct) | NSE contract specifications; NSE/FAOP/68747; RV-006 |
| No fresh entry on the expiring series | `min_days_to_expiry: 1` | `risk.yaml option_quality` |
| Lots | NIFTY 65, BANKNIFTY 30 (live lot from Kite) | RULES R-01, R-02 |
| Charges | Rs 20 per executed order, STT 0.15% of premium on the sell, NSE 0.03553%, SEBI, stamp, GST 18% | `costs.yaml` (as of 6 Oct 2026) |

| Phase (IST) | Job to be done | What the desk puts first |
|---|---|---|
| 09:00-09:15 pre-open | Today's plan, gap, VIX, ban list and its date, event flags, expiries (holiday shifts), Kite login state | Watching lane, "Today's plan" row pre-selected |
| 09:15-09:30 opening | See gaps and carried trades without chasing the first move | Ideas collect silently with their age; CRITICAL on held trades still interrupts |
| 09:30-14:45 in session | Know which row an event is about, decide or manage in seconds | Tier marks; the critical banner with Show; the seven steps; Copy with the symbol printed |
| 14:45-15:40 last hour | No new entries; every open trade shows its time left | "plan exit 15:15 · 23 min · F&O close 15:40"; time and expiry exits are CRITICAL |
| Expiry Tuesday | The expiring series behaves differently | EXPIRES TODAY with a countdown; spot frozen from 15:15 |
| After the close | What happened and what to learn | Done today expanded; Outcome step; Session outcomes |

---

## 3. Design principles

1. Organise by subject, not by source.
2. Same place every time: fixed lanes, fixed steps, N/A rather than gone.
3. Nothing moves by itself: order by immutable time, state recolours in place.
4. Interrupt only for money at risk now (ISA-18.2 load rules, R-090).
5. Honest by default: UNPROVEN, UNAVAILABLE, UNKNOWN, TEST and DEMO are words. Unknown is never zero, and P&L states its basis.
6. The number that matters first, then its unit, then its age. Tabular numerals, no decorative motion, colour never alone.
7. Make the disciplined action the easy one, without nagging or blocking: state facts, never police (D-006).
8. Cheap updates: one poll per source, patch in place, detail and charts on demand.

---

## 4. Information architecture

```
Orchestrator
├─ Desk (default; opens in Live every time)
│  ├─ A  Status strip: phase + clock · NIFTY / BANKNIFTY / VIX (spot greyed "frozen" 15:15-15:35) ·
│  │     Kite age · Insight age · SHADOW · forwarding OFF · Day P&L (realised net · open gross) ·
│  │     Open risk to stops (₹ and R) · sound · alert load · Live | TEST data · Learn · Tour · ?
│  ├─ B  Banner slot (0-3 lines): CRITICAL on a held trade · TEST data · stale Kite feed · service down
│  ├─ C  Desk list: tier filter (All · Critical · Action · Decide · Info) · segment F&O | Stocks
│  │     lanes: 1 My trades · 2 Approved, waiting · 3 To approve · 4 Watching · 5 Done today
│  └─ D  Case file of the selected row
│        header: Kite name · Kite symbol as text · Copy · Open Kite · Open chart (F) · tags (INTRADAY,
│                expiry with days left, lot and premium per lot, UNPROVEN, PERSONAL, TEST) · "Why am I seeing this?"
│        steps 1-7 (wide column) | side: this row's events · market context (Insight, with its age)
│        drawer (on demand): the chart of the selected row
└─ Review: Session outcomes · Alert history + CSV · Day replay + TEST runs · Signal diagnostics · Operations
```

Lanes and rows:

| Lane | Rows from | Order (newest first) | Row line 1 / line 2 / right |
|---|---|---|---|
| My trades | `/monitor active[]` | pinned, then `opened_at`; carried under a divider | Kite name with expiry / `N lot (qty) · opened · LTP · age` / P&L + chip |
| Approved, waiting | `/monitor waiting[]` | `approved_at` | name / `approved · lapses · now x (±%) · age` / LTP + WAITING |
| To approve | `/inbox view=queue` | `first_event_at`; display cap `alerts.yaml queue.visible_max` | name / `HH:MM · E x · SL -₹/lot (R) · now x (±%) · age` / R:R to T2 + DECIDE, CHASE, BLOCK, UNAVAILABLE |
| Watching | plan, index watch, picks (5 fixed slots), observed signals, approaching ideas | fixed sub-groups, each newest first | name / levels + distance / figure + chip |
| Done today | closed trades, rejected, lapsed, skipped | time closed | name / reason / net or `—` + chip |

Rows are 52 px with two lines and a fixed height. Monthly contracts carry the expiry date in the name.

---

## 5. Layouts

### 5.1 Laptop 1366x768 (about 1366x650 usable)

The page does not scroll. The list and the case-file steps scroll inside their own regions.

```
┌──────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ IN SESSION 11:42:07 · entries 09:30-14:45 · plan exit 15:15 · F&O 15:40 │ NIFTY 25,184.30 ▲+0.42% │ BNF ▼ │ VIX  │ A strip
│ Kite 3 s · Insight 4 s │ SHADOW │ Day P&L -₹331.96 net · +₹357 open │ Open risk ₹1,794 = 0.30 R │ Learn │ ? │   (2 rows)
├──────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ ■ CRITICAL BANKNIFTY OCT 56500 PE · rule stop reached: LTP 182.40, 1.60 below 184.00 · your decision [Show][Ack]│ B
├─────────────────────────────────┬────────────────────────────────────────────────────────────────────────────┤
│ [All 13][■1][▲1][◇3][○8]   F&O  │ BANKNIFTY OCT 56500 PE  BANKNIFTY26OCT56500PE [Copy] [Open Kite] [Chart F] │ D header
│ MY TRADES · OPEN              3 │ [INTRADAY plan exit 15:15][exp Tue 27 Oct · 13 tr. days][UNPROVEN] [why?]   │
│■ BANKNIFTY OCT 56500 PE   -₹693 │┌ steps (scroll) ──────────────────────────────────────┐┌ events ──────────┐│
│  1 lot (30)·10:58·182.40·3s STOP││1 ALERT STOP_HIT 11:41 · 1.60 past = ₹48 · exit qty 30 ││11:41 ■ stop      ││
│▲ NIFTY 13th w OCT 25200 CE +₹871││  trade R -1.07 · [Acknowledge] (no snooze)       why? ││11:33 ▲ stop near ││
│○ NIFTY 13th w OCT 25100 PE +₹179││2 IDEA  SL 184.00 -21.50 pts -₹645/lot 0.11 R         ││11:02 ○ opened    ││
│ APPROVED · WAITING            1 ││        T1 246.00 +₹1,215 · T2 270.00 +₹1,935          │├ context ─────────┤│
│ TO APPROVE                    3 ││3 EVIDENCE bid/ask 200.40/200.90 · ₹15/lot · 52,400 lots││PCR ATM±2 1.24   ││
│◇ RELIANCE OCT 1420 CE  T2 2.10  ││  checks PASS · edge NONE SHOWN                        ││Insight 4 s      ││
│  E 31.20·SL -₹1,450 (0.24R)·now ││4 RISK 1R ₹6,000 · by risk 9 · by cap 1 · fits 1       │└──────────────────┘│
│◇ HDFCBANK OCT 1000 PE CHASE+12.8││5 APPROVAL approved 10:58 (recorded)                   │                    │
│ WATCHING                      3 ││6 MY TRADE -₹693 gross · trade R -1.07 · 3 h 33 m left │                    │
│ DONE TODAY                    3 ││7 OUTCOME open                                         │                    │
│ j k Enter a s c t F Esc         │└───────────────────────────────────────────────────────┘                    │
└─────────────────────────────────┴────────────────────────────────────────────────────────────────────────────┘
  list 340 px                        steps ~650 px | side ~320 px    chart: drawer over the case file, on demand
```

### 5.2 Desktop 1920x1080

List 380 px | steps ~900 px (two-column key/value grid, so most rows show all seven steps without scrolling) |
side 560 px (events, context, the Learn coach). The chart drawer opens at 760 px wide from the right and leaves the
list visible.

### 5.3 Phone 390x844 (LAN, read-only)

Sticky strip with NIFTY and BANKNIFTY, Kite age, "Read-only (LAN) · this phone does not sound" and DEMO. The critical
banner only while unacknowledged on the PC. Tabs My trades / Ideas / Watch with 44 px targets. Cards are tap targets;
a card opens a full-screen case file with the same steps (N/A steps hidden), **Copy with the symbol** (the clipboard
is not a write), and one line: "Acknowledge, Snooze, Approve and Reject are done on the desk PC; charts open there."
No chart and no write control is rendered on the phone.

---

## 6. The one-place flow (case-file steps)

| Step | Idea (to approve / waiting) | My trade linked to an idea | My trade, personal | Watch / pick / observed |
|---|---|---|---|---|
| 1 Alert | "new idea to approve" (DECIDE), age | newest unacknowledged alert: type, time, ×N, price, tier; on a stop: slip past the stop in points and ₹, trade R if exited now, quantity to exit, "exit is your limit order in Kite (no SL-M on options, 05 section 3)"; Acknowledge; Snooze 5 / 15 (ACTION only) | same | info line |
| 2 Idea | setup; entry condition as trigger and limit; stop, T1, T2 each in points, ₹ per lot and R; live premium vs trigger with its age; underlying invalidation in points; expiry and time left | the linked idea as approved | N/A ("matches MIA idea (not approved)" hint when sent) | levels; information only |
| 3 Evidence | quality checks with value vs limit: ban list and its date, session, expiry (trading days), bid/ask, spread in ₹ per lot and %, volume and OI in lots (gate floors in contracts, labelled), premium vs entry vs the chase limit, R:R to T2 (shown, not blocking); backtest n, after-cost trade R and interval; badge "CHECKS PASS · NO EDGE" | as at approval | N/A | N/A or "selection rule UNPROVEN" |
| 4 Risk and size | 1R from config; 1 lot to stop in ₹ and R; lots by risk / by capital cap / fits; round-trip charges; break-even hit rate after costs; **what you already hold** (opposite or correlated) | risk at the current stop for the lots held; no entry sizing on an open trade | risk at your stop, or UNKNOWN | N/A |
| 5 Decision | Approve / Reject (click only); BLOCK on an overridable check: "Approve with a written reason (10+ characters)"; BLOCKED (ban, expiry, session, void levels, illiquid, no quote): "Cannot be approved. No override."; TEST: never | "approved by you HH:MM (recorded only)" | N/A | none: information only |
| 6 My trade | waiting: "not entered", I took this / Skip | fills, LTP with Kite age, P&L with basis, points and trade R; current stop (rule, yours, or "idea stop (not yours)" for an unlinked fill on an approved contract); T1/T2 in ₹; time left; early-exit warning; **facts** (section 12) | same | N/A |
| 7 Outcome | paper outcome after the close | exit reason, trade R gross and net, net ₹ after charges, MAE/MFE, what price did after the exit, rules kept or broken, alert-to-fill time | same | RUNNING → 1R / 1.5R / STOP / TIME_EXIT |

Data per step: `/monitor` (active, waiting, alerts, closed_today, version), `/inbox?view=queue` summary rows (levels,
risk_gate, backtest_gate, sizing, liquidity with `volume_lots` / `oi_lots`, contract_state), `GET /ideas/{id}` on
selection (cached by `(idea_id, version)`), `/market-context` for the selected row, `/session-outcomes` for Done rows,
and the chart endpoints **only when the drawer opens**.

---

## 7. The money layer

### 7.1 Two kinds of R, always labelled

- **Account R** = rupees ÷ 1R. Per **T-400** (risk and sizing; reviewed BUILD WITH CHANGES, M1-M8), 1R = your setting
  `risk_budget.yaml risk_pct` (today 2%, recommended 0.5-1%) × **Kite start-of-day cash** (`/user/margins/equity`
  `available.opening_balance`, first read at or after 09:00, frozen for the day, through Athena's loopback-only
  GET /broker/kite/margins; minus collateral until its relation is verified, review M8; capped by
  `trading_capital_cap_rupees`, the lower wins), not a typed number. The demo assumes
  start-of-day cash Rs 3,00,000, so 1R = **Rs 6,000**, and live cash Rs 2,85,000. Used for sizing, open risk and the
  day figures. Shown as "0.26 R".
- **Trade R** = result ÷ this trade's own planned risk (entry minus stop), the Tracker's `r_multiple`. Used for
  outcomes and "R so far". Shown as "trade R -1.07". It needs a stop at entry; otherwise "R unknown", never guessed.

### 7.2 Sizing (information only, D-006)

Following T-400 sections 5 and 7:
- `loss_per_lot_all_in = |E − S| × L + charges(E → S) + slippage` (half the live spread per side).
- `one_r_available = min(1R, daily_remaining)`.
- `lots that fit = min(by risk = ⌊one_r_available ÷ all-in loss⌋, by cash = ⌊live cash ÷ (premium + buy charges)⌋,
  by capital cap = ⌊cap ÷ premium per lot⌋)`. The cap is `max_capital_per_trade_pct: 4` × base = Rs 12,000 in the demo.
- Step 4 names the binding limit. It also shows the **worst case** (premium to zero, in ₹ and R) and the
  **break-even after costs** at the `rr_basis` target.
- **Daily budget** = `daily_limit_r` (3) × 1R. Used = realised net loss + open risk to stops. An open leg without a
  stop makes "used" UNAVAILABLE and names the leg.
- The strip shows: realised net · open (gross) · **daily budget used** = realised net loss + loss if every stop fills, **measured from entry, charges included** (T-400 review M1). If any open position has no stop, the total is UNAVAILABLE and shown as a floor naming the position ("at least ₹2,026.96 · NIFTY 25100 PE has no stop"), never a number with "+ UNKNOWN" (M3 fail-closed).

The retired Rs 1,500 / Rs 2,500 amounts never appear (T-400 section 10; `guardrails.yaml` `enabled: false`).

### 7.3 Levels, chase and liquidity

- Every level is written as `price · ±points · ±₹/lot · R`. For example: `SL 25.40 · -5.80 pts · -₹1,450/lot · 0.24 R`
  and `T2 43.40 · +12.20 pts · +₹3,050/lot · 0.51 R · 2.10 x risk`.
- Idea rows show `now 30.10 (-3.5%) · 3 s`. A **CHASE +x%** chip appears when the ask is above entry by more than
  `risk.yaml entry.max_premium_chase_percent` (10, UNVALIDATED). This is the existing `premium_chase` gate check,
  which is overridable with a written reason.
- Liquidity: bid / ask, spread in ₹ per lot and %, against `max_bid_ask_spread_percent: 2.0`; volume and OI in lots.
  The gate floors `min_option_volume: 100` / `min_option_oi: 500` are in contracts and are labelled as such (T-345).
- R:R is measured to T2 (`rr_basis: t2`, `min_risk_reward: 1.5`) and is in `non_blocking_checks`: it is shown, never PASS/FAIL.
- Break-even hit rate is shown **after costs**: `(risk + costs) ÷ (risk + reward)`.

### 7.4 Arithmetic of the DEMO figures (checked)

| Row | Check |
|---|---|
| P1 BANKNIFTY 56500 PE, 1 lot 30 | (182.40 − 205.50) × 30 = −693; stop risk 21.50 × 30 = 645, all-in 645 + 50 + slippage 0.25 × 30 × 2 = 710 = 0.12 R; trade R −23.10 ÷ 21.50 = −1.07; slip 1.60 × 30 = 48; T1 40.50 × 30 = 1,215; T2 64.50 × 30 = 1,935, R:R T2 3.00; at entry by risk ⌊6,000 ÷ 710⌋ = 8, by cash ⌊2,85,000 ÷ 6,192⌋ = 46, by cap ⌊12,000 ÷ 6,165⌋ = 1 |
| P2 NIFTY 25200 CE, 65 | 13.40 × 65 = 871; trade R 13.40 ÷ 14.20 = 0.94; risk 923 = 0.15 R; by cap ⌊12,000 ÷ 7,683⌋ = 1 |
| A1 RELIANCE 1420 CE, lot 250 (illustrative) | 5.80 × 250 = 1,450; all-in 1,450 + 60 + 0.05 × 250 × 2 = 1,535 = 0.26 R; T1 9.40 → 2,350, 1.62; T2 12.20 → 3,050, 2.10; spread 0.10 × 250 = 25 (0.33%); by risk ⌊6,000 ÷ 1,535⌋ = 3, by cash ⌊2,85,000 ÷ 7,827⌋ = 36, by cap ⌊12,000 ÷ 7,800⌋ = 1; worst case 7,800 + 27 = 7,827 = 1.30 R; break-even at T2 1,535 ÷ (2,965 + 1,535) = 34.1% after costs, 1 ÷ 3.10 = 32.3% before |
| A2 HDFCBANK 1000 PE, lot 550 (illustrative) | ask 16.70 vs 14.80 = +12.8% > 10 → CHASE; at the ask 4.80 × 550 = 2,640 = 0.44 R |
| W1 NIFTY 25300 CE | risk 16 × 65 = 1,040, all-in 1,102 = 0.18 R; T1 22 → 1,430 (1.38); T2 28 → 1,820 (1.75); now 92.40 vs 96.00 = −3.8%; by risk 5, by cash 45, by cap 1 |
| D1 NIFTY 25050 PE | gross 17.55 × 65 = 1,140.75; charges 40 + STT 9.58 + NSE 4.14 + SEBI 0.01 + stamp 0.16 + GST 7.95 = 61.84; net 1,078.91; trade R 2.01 gross, 1,078.91 ÷ 568.75 = 1.90 net |
| D3 NIFTY 25150 CE | gross −20.80 × 65 = −1,352; charges 58.87; net −1,410.87 = −1.36 trade R; slip 4.80 × 65 = 312 |
| Strip | realised net 1,078.91 − 1,410.87 = −331.96; open gross −693 + 871 + 179 = +357; daily budget used (from entry, M1): realised loss 331.96 + P1 all-in 710 + P2 at its current stop (118.20 − 104.00) × 65 = 923 + charges 55 + slippage 7 = 985 → floor 2,026.96; P3 has no stop → UNAVAILABLE; budget 3 × 6,000 = 18,000 |

---

## 8. State model

### 8.1 Idea

| State | Lane | Chip | Tier | Actions |
|---|---|---|---|---|
| WATCHLIST, APPROACHING | Watching | WATCH / distance | Info | none |
| IDEA PENDING, checks PASS | To approve | DECIDE | Needs decision | Approve, Reject |
| PENDING, ask past the chase limit | To approve | CHASE +x% | Needs decision | Approve with a written reason, Reject |
| PENDING, a check UNAVAILABLE (for example the ban list not loaded) | To approve | UNAVAILABLE | Needs decision | Approve with a written reason, Reject |
| PENDING, BLOCKED (fo_ban, expiry, market_session, quote_vs_levels, LIQUIDITY_THIN/NO_QUOTE, INVALID_LEVELS) | To approve | BLOCKED | Info | none: "No override" |
| Backtest verdict HOLD, gate in shadow mode (committed) | stays where it is | `backtest: HOLD (shadow)` tag | none | unchanged |
| Backtest HOLD with the gate in enforce mode (future) | Watching → "Held by backtest gate" | HELD | Info | none: `allow_override: false` |
| TEST row | To approve, TEST only | TEST, hatched | never interrupts | none |
| APPROVED → WAITING_ENTRY | Approved, waiting | WAITING + lapse time | Info | I took this, Skip |
| ENTERED | becomes the idea tag on the My trades row | — | Info | — |
| TARGET_n_HIT, STOP_TRAILED, STOP_TO_COST (held) | My trades | T1 HIT / TRAILED | Action | Ack, Snooze |
| STOP_HIT, TRAILING_STOP_HIT (held) | My trades | STOP REACHED | Critical | Acknowledge |
| TIME_EXIT, EXPIRY_EXIT (held) | My trades | TIME EXIT / EXPIRES TODAY | **Critical** (settled by the review) | Acknowledge |
| CLOSED | grey 60 s, then Done today | CLOSED + net | Info | — |
| REJECTED, SKIPPED, LAPSED, EXPIRED, INVALID | Done today | with the reason | Info | — |

### 8.2 My trade

OPEN → STOP NEAR (Action) → EARLY EXIT (Action, "review, not a stop") → T1 HIT (Action) → STOP REACHED (Critical) →
CLOSING (grey 60 s) → CLOSED. Attributes: NO STOP (risk UNKNOWN), QUOTE STALE (section 9.1), CONTRACT INVALID
(Critical, still shown), LINKED (idea tag), "idea stop (not yours)" for an unlinked fill on an approved contract.

### 8.3 Alert (belongs to one row)

NEW → GROUPED ×N (300 s) → ACKED (hollow mark; the state stays) / SNOOZED (Action only) → CLEARED. An acked CRITICAL
re-arms only if it gets materially worse or recurs. New-idea alerts beyond the daily cap fold into a line at the
bottom of To approve. Own-trade alerts are never capped.

### 8.4 Watch, pick, observed

WATCHING → TRIGGERED → RUNNING → 1R / 1.5R / STOP / TIME_EXIT → CLOSED. Never approvable and never a sound.

---

## 9. Alert tiers and interruption rules

| Tier | Mark | Events | Presentation | Sound |
|---|---|---|---|---|
| Critical | filled square | on a held trade: STOP_HIT, TRAILING_STOP_HIT, TIME_EXIT, EXPIRY_EXIT, PLAN_EXIT_REACHED (15:15, T-400 H7), contract invalid; DAILY_BUDGET_USED (realised net loss ≥ daily budget, once a day, information only, T-400 H4); Kite stale past the critical limit while a trade is open. DAILY_LIMIT_REACHED and LIMIT_LOSS_EXIT (the retired guardrail amounts) are removed | banner (max 3 + "+N"), row chip, tab title `(n)`, at most 3 flashes/s for 5 s, then static | two-tone; at most one per `sound.min_gap_seconds` (60) |
| Action | triangle | held: TARGET_n_HIT, TRAIL_MOVED/STOP_TRAILED/STOP_TO_COST, STOP_NEAR (≤ 1 ATR of the setup timeframe, T-400 H1), EARLY_EXIT_WARNING, PLAN_EXIT_NEAR (20 min before 15:15, H6); DAILY_BUDGET_LOW (remaining < 1R, once a day, H3) | row chip, quiet dot | none |
| Needs decision | diamond | new idea to approve; a waiting idea lapsing in 5 min | highlight once, lane count | none (Q2) |
| Info | hollow circle | everything else | row only | none |

Rules: the opening quiet window (09:15-09:30) silences Needs-decision and Info. Flood mode (> 10 per 10 min) groups
Action alerts by type. An alert never moves a row, changes the selection, opens a panel or switches a tab; "Show" in
the banner is the only exception, and it needs a click. TEST data, AI text, picks, observed signals and paper outcomes
never interrupt. The interrupt budget is ≤ 6 per hour, with the action limit at 12 (`04-ui-ux.md` 6.3).

### 9.1 Stale data, defined from config

- **Kite stale** when the quote age exceeds `ideas.yaml monitoring.quote_stale_seconds` (120 s today). The strip
  pill turns amber. LTP and P&L are greyed "as of 11:41:10". Step 6 says "stop and target alerts paused". The banner
  slot shows the amber line.
- **CRITICAL** while a trade is open once the age exceeds `alerts.yaml stale.critical_after_seconds`. This is a new
  key whose default is the same 120 s, so no new number is invented. One sound. The value is open question 3.
- **Insight age** is separate (`STALE_AFTER_SECONDS` 120 on the page, `market_context.yaml stale_after_seconds` 180).
  A stale Insight greys the context card only and never raises an alert.
- Outside the F&O session, nothing is flagged stale.

### 9.2 Expiry day and the last hour

On an expiring contract the row line 2 reads `EXPIRES TODAY · plan exit 15:15 · 5 min`. The tooltip adds "Zerodha
MIS square-off 15:26 (Zerodha support, read 6 Oct 2026) · F&O close 15:40". No fresh entry on the expiring series
(`min_days_to_expiry: 1`). From 15:15, NIFTY and BANKNIFTY spot in the strip are greyed "frozen: closing auction",
and every "underlying invalid if" line and every spot-based value reads UNAVAILABLE until 15:35. Option premiums stay live.

---

## 10. Keyboard

| Key | Action |
|---|---|
| `j` / `↓`, `k` / `↑` | next / previous row |
| `Enter` | focus the case file; `Tab` walks the step actions |
| `Esc` | close the chart drawer, else leave the case file, else clear the filter |
| `a` | acknowledge the selected Critical or Action alert |
| `Shift+A` | acknowledge all Action alerts (Critical one by one) |
| `s` | snooze the selected Action alert 15 min (5 min is a button only) |
| `c` | copy the Kite symbol |
| `F` | open the chart drawer of the selected row |
| `t` | cycle the tier filter (moved off `f`: a missed Shift must never hide rows) |
| `g` then `1`..`5` | jump to a lane |
| `?` | shortcut sheet and glossary |

No key approves or rejects.

---

## 11. Empty, stale, unavailable, TEST and phase states

| State | Strip | Banner | Wording |
|---|---|---|---|
| Pre-open | PRE-OPEN 09:08 · opens 09:15 · Kite logged in 08:52 · ban list 07 Oct | — | "Ideas start after 09:30"; Today's plan selected, with gap, VIX, ban-list date and count, events, expiries and holiday shifts |
| In session, quiet | Kite 2 s · Insight 3 s | — | "Nothing needs you." |
| Opening window | opening window | info line to 09:30 | ideas counted with their age |
| Kite stale with trades open | Kite STALE 2 min 10 s · Insight 4 s | amber | P&L "as of 11:41:10"; stop alerts paused |
| Check unavailable | — | — | "UNAVAILABLE: ban list not loaded"; never PASS; written-reason approve |
| Tracker unreachable | Positions UNKNOWN since HH:MM | amber | last rows with an amber frame; never "no positions" |
| Monitor unavailable | Orchestrator not answering | red | "No approval status is inferred." The client iframe shows "Orchestrator unreachable" instead of a blank frame |
| Kite session expired | Zerodha: expired since HH:MM | amber on the live machine | prices "—" with the reason |
| TEST data | TEST pressed | hatched | TEST rows hatched and never approvable |
| Last hour | plan exit 15:15 · F&O close 15:40 | — | "No new entries after 14:45" |
| Expiry Tuesday 15:20 | EXPIRY DAY · spot frozen | amber | section 9.2 |
| Market closed | CLOSED · F&O closed 15:40 | 10 s line | To approve frozen; Outcome filled |
| Phone | Read-only (LAN) · does not sound | — | no write controls; Copy works |

---

## 12. Discipline facts (plain, silent, never blocking)

The desk makes the disciplined action easy by stating facts where the decision is made. A fact line has no colour of
its own, makes no sound and raises no alert (D-006). The Tracker data already exists (fills, user stops, analytics behaviour checks):

| Failure mode | Fact shown | Where |
|---|---|---|
| FOMO / chasing | `now 16.70 (+12.8%) · CHASE` (the existing gate check) | idea row and step 3 |
| Moving the stop away | "your stop moved 108.00 → 104.00 at 11:30 (away from price)" | step 6, events, review |
| Averaging down | "added 1 lot at 180.10 at trade R −0.9" | step 6, events, review |
| Revenge / over-trading | "trade 4 of today · last loss closed 09:52 (1 h 50 m ago)" | step 6 |
| Correlated or opposite exposure | "you hold BANKNIFTY OCT 56500 PE (opposite direction, correlated index)" | step 4 of a new idea |
| Ignoring stale data | greyed "as of", paused stop alerts | everywhere a price shows |
| Alert fatigue | tiers, grouping, cap; the load pill | strip, list |

Step 7 counts these facts for the review: "2 rules broken: chase limit, stop".

---

## 13. Teaching the user

One consistent system for the desk, Personal trades and Market insight. It builds on the T-340 coach
(`coach-content.json`, Learn mode, tour).

| Pattern | What | Rules |
|---|---|---|
| "Why am I seeing this?" | one plain sentence on every alert, state chip, verdict and step, built from the rule that produced it with its config key, plus "Learn more" | opens on click, hover or focus; Esc closes; non-modal; never covers an action button |
| Glossary | dotted underline on a term, plus "Terms in this case" chips in Learn mode. Each card gives a plain meaning (≤ 2 sentences), "In MarketMind" (how the product uses it, with live config values), an example with the trader's own numbers, and the source | terms: trade R and account R, stop and trail, 1R and the capital cap, approval vs acknowledge, SHADOW, UNAVAILABLE and fail-closed, early-exit warning, rule match (unproven), alert tiers, stop-limit entry, chase limit, OI build-up, PCR window, IV, ATM ±2 |
| Tour | 4-5 non-modal steps per page, Skip on every step, replay from `?` | offered once per page version outside market hours; never starts by itself 09:15-15:40 |
| Learn mode | ON adds one explanation line per step and the glossary chips; OFF is compact | at 09:15 with Learn ON, a one-line offer to switch; never automatic, never modal; learn lines have reserved space, so toggling moves no row or button |
| After the close | "Outcome and what to learn" on every closed trade: rules kept or broken (stop at entry, entry window, chase limit, exit at the stop, exit before 15:15), alert time vs your fill, trade R gross and net, MAE/MFE, what price did after the exit, and one "to learn" line naming the broken rule | "From your own rules and fills, not advice"; no generic tips |

Content: one versioned file shared by both apps (proposed `core/config/teach-content.yaml`, superseding
`coach-content.json`). Each entry carries `source` (DECISIONS id, config key, review section). Numbers are templated
from live config. A test checks that every source exists, and the T-363 grep covers teaching text.

---

## 14. Honest wording

| Never on the desk | Instead |
|---|---|
| "Enter the trade now", "TRADE ACTIVATED", "OPTION BUY CONFIRMED" | "Entry condition met: trigger 96.00. Your decision." |
| STRONG BUY, AI TOP PICK, certainty %, Confidence, validated, Potential returns | RULE-MATCH (UNPROVEN) + backtest n, after-cost trade R and its interval |
| "If you buy: X above ₹Y (limit)", "use LIMIT orders" | "Entry condition: trigger 31.20, limit 31.50 (stop-limit)" |
| "Invalidation: NIFTY below ₹22,700" | "NIFTY below 22,700 (points)" |
| "GATE PASS" | "CHECKS PASS · NO EDGE" (quality is not a good trade) |
| R:R without rupees | every level in points, ₹ per lot and R |
| "Risk used ₹693 / ₹2,500" | "Day P&L -₹331.96 net · +₹357 open" and "Open risk ₹1,794 = 0.30 R" |
| "acting on every warning lost R" as the early-exit headline | "Review the position; this is not a stop." |
| "Approve anyway" on a backtest HOLD | backtest verdict shown honestly (shadow); written reason only for an overridable BLOCK or UNAVAILABLE |
| green STALE banner | amber "as of HH:MM:SS · stop alerts paused" |
| "Buy" / "Sell" buttons | "Copy Kite symbol" (symbol printed) and "Open Kite (you place the order)"; no ticket is pre-filled |

---

## 15. Performance budget

| Item | Budget | How |
|---|---|---|
| Polling | one poll per source; paused while hidden or off the Desk | `desk-bus.js`; `alerts-fx.js` subscribes; hidden checks added to `alert-acks.js`, `engine-strip.js`, `option-alerts.js` |
| Cadence | `/monitor` at `monitoring.poll_seconds` (≥ 5 s); picks and observed 10 s; plan 60 s; context 30 s for the selected row only | config |
| Unchanged poll | zero DOM writes except ages | `/monitor` version hash |
| Payload | `/monitor` ≤ 60 KB gzipped; list rows are summaries; idle page < 2 MB/min | T-262 |
| Patch | ≤ 4 ms scripting per poll for 100 rows on the laptop | keyed Map, `setText` |
| Layout | CLS 0 during polls and Learn toggles | fixed 52 px rows, reserved chip slots and learn lines, hover freeze |
| Selection | cached case file ≤ 100 ms; fresh detail ≤ 600 ms p95 on the LAN | cache `(id, version)`; prefetch `j`/`k` neighbours |
| Charts | **zero chart instances and zero candle requests until `F`**; one instance in the drawer, `setData` on selection change, destroyed on close after 60 s idle | `MIA_CHART.create` (T-254) |
| Long lists | virtualise lanes over 60 rows; DOM ≤ 3,000 nodes | fixed row height |
| Effects | ≤ 3 flashes/s for ≤ 5 s; `prefers-reduced-motion` | `alerts-fx.js` rules |
| Removed timers | tour placement every 400 ms; decorate every 2 s | event-driven |

---

## 16. Migration plan and mapping

Host: the existing Orchestrator static dashboard (`core/orchestrator/dashboard/`), behind `?desk=v2` and a "New desk
layout" item in `?`. One release as opt-in, one as default with "Old layout", then deletion after five sessions the
user has accepted (R-086). Releases only in 15:45-20:00.

| Today | New place | Change |
|---|---|---|
| Brand "Orchestrator" in the top bar | standalone only | duplicate title removed |
| Tabs Triggered / Markets / Replay / Evidence / Operations | Desk / Review | Markets → chart drawer + "Add contract" in Watching; others → Review |
| NIFTY, BANKNIFTY, session, clock, refresh | strip | VIX added; spot frozen state |
| Risk meter Loss / Trades | strip Day P&L + Open risk | retired limits removed |
| Provider badges Zerodha / Insight | strip: Kite age · Insight age | separate ages |
| SHADOW badge | strip, a glossary button | — |
| Learn menu, Learn mode, tour, discipline sheet | strip Learn / Tour / `?` | section 13 |
| Sound, density, Alerts/day cap | strip / `?` | — |
| Demo banner | banner slot, hatched | — |
| Evidence tab cards, health bar, audit trail, release readiness | Review | — |
| Trade monitor heading, segment, Live/Replay, Run test replay, Untracked, Short stock ideas | lanes; list header; strip Live/TEST; Review; filter menu | renamed Live / TEST data |
| Approved — waiting | lane 2 | I took this / Skip → step 6 |
| Active trades table (Name, Side, Qty·avg, LTP, P&L, Current stop, T1, Verdict, Last alert) | lane 1 row + step 6 | — |
| Closed today | lane 5 | — |
| Watch (index plan) | lane 4 | pre-open facts added |
| Approval queue rows, chips, fold ×N, Blocked, Held, TEST backlog, history, show more | lane 3 (chips), Review, lane 5 | no sub-accordions |
| Approval card blocks (side, name, chips, block reason, quote, sizing, gate, backtest, Insight, KPIs, 1-lot risk, reasons, invalidation, timeline, notification text, override, coach) | header tags; steps 2-5; events; step 2 disclosure | money layer completed |
| Early-exit text | steps 1 and 6 | reworded |
| Alerts feed rows, info summary, flood note, meter, Ack all, observed line | row marks and events; Info filter; strip; `Shift+A`; Watching count | no separate feed |
| alerts-fx effects, trade-alarm SSE, alert-acks | banner + row pulse; the bus; step 1 | stale banner amber |
| Alert history + CSV | Review | — |
| MIA ideas (paper) | Watching (Approaching); Review | — |
| **Chart dock** | **chart drawer, on demand (`F`)** | user decision 7 Oct |
| Game plan, picks, observed signals | Watching sub-groups | — |
| Scanner + indicators | list mode "Scanner" | — |
| Markets: watch controls / sample charts / option-alert workspace + related charts | Watching "Add contract" / Review TEST only / drawer 2x2 mode | — |
| Replay tab, outcomes panel, market context | Review; step 7; side card | — |
| Stale-price banner | banner slot, amber | — |
| Client page title and purpose | one line; "Orchestrator unreachable" fallback | — |

---

## 17. Trader's checklist (self-check before hand-over)

- **Decide in under 10 seconds without looking elsewhere?** Yes. The row carries the premium now, its age, the chase
  state, SL in ₹/lot and R, and the R:R to T2. The case file adds liquidity in lots, sizing from config and what you already hold.
- **Are points, ₹, lots, R and data age always shown together?** Yes, in steps 2, 4 and 6. The strip shows Kite and
  Insight ages separately.
- **Does anything imply certainty or advice?** No. "CHECKS PASS · NO EDGE", "RULE-MATCH (UNPROVEN)", "your decision",
  "recorded only", and facts without judgement. The T-363 grep covers this.
- **09:16:** the quiet window; ideas collected with their age. CRITICAL on carried trades still interrupts.
- **15:20 on expiry Tuesday:** EXPIRES TODAY with the countdown. TIME/EXPIRY exits on held trades are CRITICAL. Spot
  frozen, spot-based lines UNAVAILABLE, premiums live. No fresh entry on the expiring series. Times shown: MIS 15:26
  (cited), F&O close 15:40.
- **Kite stale:** amber after 120 s (config); P&L "as of"; stop alerts paused; CRITICAL with one sound while a trade
  is open (Q3); never shown as live.

---

## 18. Open questions for the user (5)

Settled by the user or the review: charts are reference only, with no docked chart (old Q2: answered by the user on
7 Oct); time and expiry exits on held trades are CRITICAL (old Q3, settled by the trader review).

1. **Host:** confirm building inside the existing Orchestrator dashboard (T-288 Next.js desk stays dropped).
2. **New ideas:** keep them silent (highlight only), or one short chime outside the opening window?
3. **Stale CRITICAL limit:** keep `stale.critical_after_seconds` equal to `quote_stale_seconds` (120 s), or a shorter
   value such as 60 s? The trader reviewer suggested amber at 15 s and CRITICAL at 60 s.
4. **Stocks (paper) and observed signals:** keep them in Watching on the live desk, or move them to Review?
5. **Domain assumptions to confirm:** the prototype's stock lot sizes (RELIANCE 250, HDFCBANK 550, SBIN 750) are
   illustrative. Live lots always come from Kite. The Zerodha MIS 15:26 time is from Zerodha's support page as read
   on 6 Oct 2026. Should the desk re-read it each release, or drop it?

---

## 19. Implementation tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-389.1 | Desk bus: one timer per source, hidden pause; `alerts-fx.js` subscribes | new `desk-bus.js`; `alerts-fx.js`, `alert-acks.js`, `engine-strip.js`, `option-alerts.js`, `index.html` | one `/monitor` request per period; zero while hidden | `node --test core/tests/test_t389_bus.js` |
| T-389.2 | Pure row model: lanes, order, membership | new `desk-model.js`; fixtures | 5 Oct fixture: one row per idea; a state change never reorders | `node --test core/tests/test_t389_model.js` |
| T-389.3 | Shared formatters out of `ideas-view.js`, including `levelText(price, entry, lot, oneR)` → points · ₹/lot · R | new `desk-format.js` | old layout unchanged; formatter unit tests | `core/orchestrator/tests/test_t254_desk.py` + node |
| T-389.4 | Strip: Day P&L, open risk, Kite / Insight ages, frozen spot, phase times from the schedule | `desk-strip.js`, `index.html`, CSS | no clipping at 1366/1600/1920; no 15:30 literal | headless + grep test |
| T-389.5 | Desk list: lanes, rows with live premium, age, CHASE chip, filters (`t`) | `desk-list.js` | CLS 0 over 20 polls; CHASE at the config limit | e2e `desk-list.cjs` |
| T-389.6 | Case file steps 1-7 with the money layer (section 7) | `desk-case.js` | each kind matches section 6; sizing reads the T-400 sizing payload (Kite start-of-day cash, all-in loss, risk/cash/cap, daily budget); no retired amounts | node per kind + grep |
| T-389.7 | Chart drawer on demand (`F`, button, `Esc`) | `desk-case.js`, dock code | zero chart requests before `F`; one instance | e2e request count |
| T-389.8 | Alerts on rows, critical banner + Show, ack/snooze; TIME/EXPIRY exits critical; LIMIT_LOSS_EXIT only with guardrails on | `desk-list.js`, `desk-case.js`, `alerts-fx.js`, `alerts.yaml` | 5 Oct replay ≤ 12 interrupts/hour | replay test |
| T-389.9 | Stale rules: `stale.critical_after_seconds` key, greyed "as of", paused stop alerts | `alerts.yaml`, `alert_budget.py`, `desk-case.js` | thresholds from config; nothing stale outside the session | pytest + node |
| T-389.10 | Discipline facts (section 12) from Tracker events | `desk-case.js`; Tracker read only | facts render with no colour or sound | node |
| T-389.11 | Watching sources: plan (with pre-open facts), picks, observed, approaching | `plan-panel.js`, `picks-panel.js`, `observed-panel.js` | picks keep 5 slots; nothing moves | panel e2e |
| T-389.12 | Keyboard *Codex* | `desk-keys.js` | section 10; no approve key | `node --test test_t389_keys.js` |
| T-389.13 | Phase and expiry modes (section 9.2) | `desk-model.js`, `desk-strip.js` | fake clock at 09:16, 15:20 Tuesday, 19 Oct holiday shift | node |
| T-389.14 | Teaching layer: shared content file, why / glossary / tour / Learn / review | `teach-content.yaml`, `coach.js` | every entry has an existing source; no layout shift on toggle | node + T-363 grep |
| T-389.15 | Review view; phone layout (Copy allowed, no write, no chart) | `workspace.js`, CSS | 390x844: no horizontal scroll | e2e via LAN gateway |
| T-389.16 | Client page title and "Orchestrator unreachable" fallback *Codex* | `app/orchestrator/page.jsx` (after the other agent's edit) | one title; fallback text | vitest |
| T-389.17 | Switch `?desk=v2`, release-gate smoke at 1366, 1920 and 390, budget checks; then retire the old layout | `index.html`, `release-gate.sh`, `tests/e2e/` | budgets measured | release gate |

---

## 20. Canvas and review log

Canvas `docs/designs/canvases/orchestrator-desk/`, DEMO DATA throughout:
- `Main.dc.html`: the desk, interactive. Select rows, filter tiers, Ack and Snooze, Approve and Reject (the A2 chase
  case asks for a written reason), TEST toggle, chart drawer (`F`), why and glossary, Learn mode, tour.
- `Phone.dc.html`: read-only cards, full-screen case file, Copy.
- `Flow.dc.html`: the seven steps with their data and who acts.
- `States.dc.html`: lifecycles and fourteen states, including expiry Tuesday and frozen spot.
- `Teaching.dc.html`: the five teaching patterns, the glossary, the tour, Learn ON vs OFF, the content rules.

Review log: 8 Oct, trader review SHIP WITH CHANGES. Must-fix 1-10 and domain errors applied (sections 2, 7, 8, 9, 10,
12, 14, 18). Should-fix applied: slip, R and quantity on a stop; early-exit wording; entry trigger and limit;
"CHECKS PASS · NO EDGE"; phone no-sound line and BANKNIFTY; no double-`s` gesture; idea stop for unlinked fills; the
unreachable fallback.
