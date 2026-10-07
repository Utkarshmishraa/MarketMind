# T-391: Personal trades redesign, "one trade, one file, one lesson"

Date: 8 Oct 2026. Author: Claude design agent. Status: **PROPOSAL** for the user's sign-off on the UX design page.
Docs only. Canvas: `docs/designs/canvases/personal-trades/` (`canvas.json`, `Main`, `Phone`, `States`, `Teaching`
`.dc.html`). All figures are **DEMO data**. The arithmetic is checked in section 6.3.

This page uses the same rules as T-389 (Orchestrator desk): the same seven-step trade file, the same money layer
(T-389 section 7), the same teaching layer (T-389 section 13), and charts on demand only. It reads Kite only through
the Trade Tracker, and it never places, modifies or cancels an order.

---

## 0. Summary

1. **One trade, one file.** A trade list on the left (Open now · Closed today · Earlier, by date range). Selecting a
   trade opens the **same seven-step file** as the Orchestrator case file: the alert that led to it, idea, evidence,
   risk and size, approval, my trade (fills), outcome and what to learn.
2. **The alert that led to the trade is one click away**: step 1 shows the alert time vs your fill time and the
   premium move vs the chase limit, and links to the Orchestrator case file.
3. **Every closed trade teaches**: a review from your own fills and the product's rules (stop at entry, entry window,
   chase limit, exit at the stop, exit before the plan time), trade R gross and net, MAE/MFE, one "to learn" line.
4. **Performance in R and rupees with n and intervals**: equity and drawdown, R distribution, the measured "what to
   fix" and the calendar. 1R and the capital cap come from config. No retired limit appears anywhere.
5. **Journal and import** become a third view, so the trade view is about trades only. Price charts open on request.

---

## 1. Problem, with evidence

| # | Problem | Evidence |
|---|---|---|
| P1 | The page is five stacked panels (KPI strip, open blotter, collapsed closed table, manual journal, performance); to understand one trade the trader opens a blotter row, then scrolls to the closed table, then to "what to fix" | `components/personal/PersonalTrades.jsx` render order |
| P2 | The open blotter has 12 columns at 34 px; the levels, sizing and events sit in a detail strip under the row, which pushes every other row down when opened | `OpenPositionsTable.jsx`, `OpenPositionCard.jsx` |
| P3 | No link from a trade to the alert or idea that led to it; "MIA levels at entry" is a text column | `ClosedTradesTable.jsx` |
| P4 | Sizing uses "Per-trade budget" (risk.yaml) while personal limits are retired (D-006); "Trades today · limit 5 (info)" | `KpiStrip.jsx`, `OpenPositionCard.jsx` riskRow; `risk.yaml` header |
| P5 | The closed trade shows Outcome and R, but not what rule held or broke, nor alert timing against the fill | `ClosedTradesTable.jsx`; T-376 asks for alert timing for taken trades |
| P6 | The same position is drawn on five screens (`04-ui-ux.md` 3.1); the Orchestrator desk and this page must share one trade file, not repeat a different card | `04-ui-ux.md` |
| P7 | The manual journal sits between the trades and the analytics, although it is used rarely | T-385 mount (7 Oct) |

What works and stays: fills-basis P&L with its basis (T-253, T-270), charges per executed order with a breakdown,
"No stop set" + Set my stop (6 Oct), n and "needs n ≥ 20" on every rate, the behaviour checks with rule, n and
impact (T-353), "an empty day is no trades recorded, not zero", Console tradebook import.

---

## 2. User and jobs (by phase)

| Phase | Job | Shown first |
|---|---|---|
| Pre-open | "Is anything carried? What did yesterday teach?" | carried positions under a divider; yesterday's broken-rule count |
| In session | "What is my open P&L and risk, and is every trade's stop set?" | Open now: P&L (fills, gross) with Kite age, trade R, stop source, NO STOP chip, early-exit warning |
| Just after an exit | "Did I keep my rules on that one?" | the closed trade's step 7 opens automatically only if it is the selected row (never steals the selection) |
| After close | "How did today go, in R and rupees, after charges?" | strip net after charges; Closed today with reviews; Performance |
| Weekly | "Which behaviour costs me most?" | Performance → What to fix (measured, with n) |

Trading-day facts are the same as T-389 section 2: F&O to 15:40, plan exit 15:15, CAS stocks to 15:15, Zerodha MIS
F&O 15:26 (cited), Tuesday expiry with the holiday shift, STT 0.15% on the sell (`costs.yaml`).

---

## 3. Information architecture

```
Personal trades
├─ Strip: Net today (after charges) · Gross today · Charges · Open P&L (gross) · Open risk to stops (₹, R) ·
│         Trades today (count only) · Kite fills synced (age) · Sync now · Learn · Tour · DEMO/LIVE
├─ View: Trades | Performance | Journal and import
├─ Trades view
│  ├─ List: filter All · Open · Closed · Rule broken · No stop · date range (Earlier)
│  │   lanes: Open now · Closed today · Earlier (range)
│  └─ Trade file (same component as the Orchestrator case file)
│      header: Kite name · symbol · Copy · "Open the alert's case file" · Open chart (F) · chip · Why
│      steps 1-7 | side: events of this trade · charges breakdown
├─ Performance view: period · KPIs with n and interval · equity + drawdown · R distribution · What to fix · calendar · breakdowns
└─ Journal and import view: manual trades (outside this Kite account, MANUAL) · Console tradebook import
```

One component, two homes: the trade file is the Orchestrator case file component in "personal" mode. Deep links:
`/orchestrator?row=pos:<position_id>` and `/personal-trades?trade=<position_id>` open the same file.

---

## 4. Layouts

### 4.1 1366x768

```
┌────────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│ Net today -₹331.96 │ Gross -₹211.25 │ Charges ₹120.71 │ Open +₹357.00 (3) │ Trades 5 │ Fills 4 s │ Sync │ Learn│
├────────────────────────────────────────────────────────────────────────────────────────────────────────────┤
│ [Trades] [Performance] [Journal and import]                                                                │
├──────────────────────────────┬─────────────────────────────────────────────────────────────────────────────┤
│ [All 7][Open 3][Closed 4]    │ NIFTY 13th w OCT 25150 CE   NIFTY26O1325150CE [Chart F][Copy][Open alert case]│
│ [Rule broken 1][No stop 2]   │ Closed today · linked to I-0401   RULE BROKEN   [Why am I seeing this?]       │
│ OPEN NOW                   3 │┌ steps ─────────────────────────────────────────────┐┌ events ─────────────┐│
│■ BANKNIFTY OCT 56500 PE -₹693││1 ALERT THAT LED TO IT  09:41 · fill 09:44 (+3 min)  ││09:52 closed 71.80   ││
│▲ NIFTY 25200 CE        +₹871 ││   premium +11.8% vs entry · chase limit 10% BROKEN  ││09:49 stop reached   ││
│▲ NIFTY 25100 PE NO STOP +₹179││2 IDEA   ORB · trigger 82.80                         ││09:44 fill 92.60     │├
│ CLOSED TODAY               2 ││4 RISK   stop 76.60 · ₹1,040/lot = 0.17 R            │├ charges ────────────┤│
│◇ NIFTY 25150 CE RULE BRK -1.3R││6 MY TRADE 92.60 → 71.80 · -₹1,352 · net -₹1,410.87  ││₹40 + STT ₹7.00 ...  ││
│○ NIFTY 25050 PE KEPT    +2.0R││7 OUTCOME  STOP FIRST · -1.36 trade R net            ││total ₹58.87         ││
│ EARLIER · RANGE            2 ││  rules: chase broken · exit 4.80 past the stop       │└─────────────────────┘│
│                              ││  To learn: two rules broken ...                      │                        │
└──────────────────────────────┴─────────────────────────────────────────────────────────────────────────────┘
```

### 4.2 1920x1080

List 380 px, steps ~900 px in a two-column key/value grid, side 520 px (events, charges, Learn coach). Performance:
KPI row, then equity + R distribution side by side, then What to fix + calendar.

### 4.3 Phone 390x844 (read-only)

Strip with Net today, Open P&L and Trades. Tabs Open / Closed / Results. Cards show the number first (P&L and trade
R), the unit and the age. A card opens a full-screen file with "Alert that led to it", Risk, My trade and the review.
Set my stop, notes and import are done on the PC. Copy is allowed. No charts.

---

## 5. The trade file (seven steps "where they apply")

| Step | Linked to an MIA idea | Personal (no idea) |
|---|---|---|
| 1 The alert that led to it | alert time and your fill time (delay in minutes); premium at alert vs fill (%) against `max_premium_chase_percent`; link "Open the alert's case file (Orchestrator)" | N/A: "No MIA alert led to this trade." Shows "matches MIA idea (not approved)" when the Tracker sends a hint |
| 2 Idea | setup, entry condition (trigger and limit), stop/T1/T2 in points, ₹/lot and R, invalidation in points | N/A |
| 3 Evidence | as at approval: checks with values, backtest n and after-cost trade R, "NO EDGE" | N/A |
| 4 Risk and size | stop and its source (MIA rule / yours / "idea stop (not yours)"); risk at stop in ₹ and account R; lots by risk / by capital cap (`risk_budget.yaml`); lots held | the same; NO STOP → UNKNOWN + **Set my stop** (records for R and the outcome only; no order) |
| 5 Approval | approved by you HH:MM (recorded only) | N/A |
| 6 My trade | the Kite fills table (time, side, qty, price), average (FIFO), LTP with Kite age, P&L (fills, gross) with points and trade R, current stop, T1/T2 in ₹, time left (plan exit, F&O close), early-exit warning, **facts** (stop moved, adds to a loser, trade N of today, minutes since the last loss) | the same |
| 7 Outcome and what to learn | gross, charges (breakdown), net, trade R gross and net, hold time, outcome class (T1_BEFORE_STOP / STOP_FIRST / NEITHER / NO_STOP_RECORDED, with the reason), MAE/MFE, what price did after the exit, **rule checks**, one "to learn" line | the same, without the alert check |

Rule checks in step 7 are only checks the product can measure from fills and config: stop recorded at entry; entry
inside 09:30-14:45; fill vs the chase limit (when an alert led to it); exit at or before the stop (trade R ≥ −1.1, the
Tracker's STOP_DISCIPLINE rule); exit before the plan time 15:15; size within the lots that fit. "To learn" names only
the broken rule and its cost in R. If nothing broke, it says "Nothing broken." Label: "From your own rules and fills, not advice."

---

## 6. Money layer

### 6.1 Same as the desk

Account R vs trade R (T-389 7.1); sizing as min(by risk, by capital cap) from `risk_budget.yaml` (1R Rs 6,000, cap
Rs 12,000); every level in points, ₹ per lot and R; P&L always with its basis; open risk to stops in the strip. The
retired Rs 1,500 / Rs 2,500 amounts and "limit 5" never appear. "Trades today" is a count only. The daily 3R figure
appears only in Performance, labelled "information only".

### 6.2 Performance figures

Each KPI shows n and its interval (Wilson for rates, bootstrap for expectancy; headline needs n ≥ 20), plus coverage:
"23 closed · 9 sessions · 2 without net · 4 without a stop (R unknown)". The KPIs are net P&L, win rate, expectancy
(₹ and trade R), average trade R, max drawdown (₹ and account R) and charges as a share of gross profit.

The **R distribution** has five buckets (< −1, −1..0, 0..1, 1..2, > 2 trade R). It uses trades with a stop only, and
"beyond −1R = exits past the stop" is the teaching line. It is new, built from existing trade rows.

**What to fix** comes from `analytics.py behaviour()`: REVENGE, AVERAGING_DOWN, DISPOSITION, OVERTRADING,
OPENING_MINUTES, LATE_DAY, OVERSIZING and STOP_DISCIPLINE, each with its rule, n, impact and trades. LOW_SAMPLE
checks say "not enough data (have x of y)".

The equity curve and the calendar are data visualisations and they **are** the answer to "how am I doing over time",
so they show in the Performance view. Price charts of a trade open on request only (Q2).

### 6.3 Arithmetic of the DEMO figures

| Item | Check |
|---|---|
| C1 NIFTY 25050 PE | gross (98.30 − 80.75) × 65 = 1,140.75; charges: brokerage 40, STT 0.15% × 6,389.50 = 9.58, NSE 0.03553% × 11,638.25 = 4.14, SEBI 0.01, stamp 0.003% × 5,248.75 = 0.16, GST 18% × 44.15 = 7.95, total 61.84; net 1,078.91; trade R 17.55 ÷ 8.75 = 2.01 gross, 1,078.91 ÷ 568.75 = 1.90 net |
| C2 NIFTY 25150 CE | gross (71.80 − 92.60) × 65 = −1,352; charges 40 + 7.00 + 3.80 + 0.01 + 0.18 + 7.88 = 58.87; net −1,410.87; −1.30 trade R gross, −1.36 net; chase (92.60 − 82.80) ÷ 82.80 = +11.8%; past the stop 76.60 − 71.80 = 4.80 |
| Strip | net −331.96; gross −211.25; charges 120.71; open +357 |
| T3 after "Set my stop 70.00" | (74.10 − 70.00) × 65 = 266.50 = 0.04 R; by risk 22, by cap ⌊12,000 ÷ 4,816.50⌋ = 2 |

---

## 7. States

Lifecycle: OPEN → STOP NEAR → EARLY EXIT → T1 HIT → STOP REACHED → CLOSING (60 s) → CLOSED → reviewed.
Outcome classes: T1_BEFORE_STOP, STOP_FIRST, NEITHER, NO_STOP_RECORDED (with the Tracker's reason, for example
"opened and closed between two Tracker reads"). Discipline facts: CHASED, ADDED WHILE LOSING, STOP MOVED AWAY, EXIT
PAST STOP, SOON AFTER A LOSS, TRADE N TODAY. These are facts, never blocks. Stop source: MIA RULE, YOURS, NONE.
Data states: no open trades (with the "Kite not logged in?" hint), Kite not logged in, Tracker unreachable (last rows
with an amber frame), price stale (> `quote_stale_seconds`: P&L greyed "as of", stop alerts paused), net unknown
(with the reason), a late F&O fill at 15:35 (valid; F&O to 15:40, RV-005), carried overnight (D-001 default
intraday; shown, not judged), small sample (n < 20), empty range, manual record, DEMO, phone read-only.
See `States.dc.html`.

---

## 8. Teaching the user

The same five patterns as T-389 section 13, with page content:
- **Why** on every chip: NO STOP ("risk and R cannot be measured"), RULE BROKEN (names the rules), STOP REACHED,
  EARLY EXIT, KEPT RULES.
- **Glossary:** trade R and account R, fills basis (gross / net), charges, stop and trail, 1R and the capital cap,
  early-exit warning, MAE / MFE, chase limit, n and interval, What to fix.
- **Tour (5 steps):** strip, list, trade file, review, performance.
- **Learn mode:** one line per step, for example "Every figure comes from your Kite fills (FIFO). Gross until the
  close; net after charges."
- **After the close:** step 7 is the "what happened, what to learn" card, and Performance aggregates the same rule
  checks over the period.

Sources: `analytics.py` (rules and minimum samples), `costs.yaml`, `risk.yaml`, `risk_budget.yaml`, D-001, D-006, T-353.

---

## 9. Honest wording

| Today / never | Instead |
|---|---|
| "Per-trade budget", "limit 5 (info)" | "lots by risk / by capital cap", "Trades today 5" (count only) |
| Verdict chip HOLD / BOOK / EXIT without a reason | the Tracker verdict with its rule and "why?"; "MIA rule levels, decision support, not advice" kept |
| a P&L without basis | "(fills, gross)", "net after charges" |
| a rate with a small n | "needs n ≥ 20 (have 9)" |
| generic tips | only the broken rule and its cost in R |

---

## 10. Performance budget

| Item | Budget |
|---|---|
| Polling | positions every 15 s while visible (today); trades and analytics on demand and on the header refresh; paused while hidden |
| Payload | positions ≤ 30 KB; the closed list paged at 100 rows; analytics once per period change |
| Patch | rows keyed by position id, patched in place; CLS 0 |
| Detail | the trade file from the list row plus `events` on selection; fills already in the payload |
| Charts | zero price-chart requests until `F`; the equity curve is drawn from the analytics payload (SVG, no library) |
| Long lists | virtualise Earlier above 60 rows |

---

## 11. Migration and mapping (nothing dropped)

| Today | New place |
|---|---|
| PageHeader title, meta, purpose | strip (meta becomes "Kite fills synced · age"); purpose in the tour and `?` |
| KPI strip: Net today, Gross today, Charges, Open P&L, Day (gross), Trades today + limit, Win rate, Expectancy, Avg R, Max drawdown | strip (today figures; "limit" removed); Performance (rates) |
| Notice "rule levels are decision support…" | trade file footer + glossary |
| Sync now, sync message | strip |
| Open positions panel, PERSONAL badge, error, empty state | lane "Open now"; empty and error states (section 7) |
| Blotter columns: name + Copy, side·qty, avg, LTP, P&L ₹, P&L %, SL/trail, T1, T2, verdict, size, alert time | row (name, qty, LTP, age, P&L, chip) + steps 4 and 6 |
| Detail strip: status, contract parts, opened, exchange/product, avg/LTP/P&L/% | header tags + step 6 |
| Verdict advice line | step 6 with "why?" |
| MIA rule levels box (method, config version, distances, underlying invalidation) | step 2 / step 4; method and config version in the "why" of step 4 |
| SetStopForm | step 4 (NO STOP) |
| Ladder (stop to target bar) | step 6 bar |
| Risk row (risk at rule stop, per-trade budget, lots that fit, size, R:R T1) | step 4 (lots by risk / by cap; R:R to T2 shown) |
| Events list | side "Events of this trade" |
| Closed trades panel: range, source note, table (entry/exit time and price, qty, gross, charges, net, R, hold, outcome, levels at entry), totals footer | lanes Closed today / Earlier + steps 6 and 7; totals in the lane header and Performance |
| TradebookImport, Kite API note | Journal and import view |
| ManualTradeJournal (form, header counts, DaySummary) | Journal and import view |
| Performance: period, coverage, equity + drawdown + table, What to fix + all checks, calendar, limitations | Performance view (plus R distribution) |

---

## 12. Trader's checklist

- **Act on an open trade in under 10 seconds?** Yes. The row shows P&L, Kite age and the chip; the file shows the stop
  in points, ₹ and R, the time left and the facts.
- **Points, ₹, lots, R and age together?** Yes, in steps 4 and 6 and on the row.
- **Certainty or advice?** No. Reviews state rules and costs. KPIs carry n and intervals.
- **09:16:** carried trades on top. A new fill appears within one poll and is linked to its alert if one exists.
- **15:20 on expiry Tuesday:** the expiring trade shows "EXPIRES TODAY · plan exit 15:15 passed · F&O close 15:40".
  A fill after 15:30 is valid.
- **Kite stale:** P&L greyed "as of", stop alerts paused, the strip amber.

---

## 13. Open questions (5)

1. Should the trade file open step 7 (the review) automatically when a selected trade closes, or wait for a click?
2. Price chart of a trade: on demand only (proposed). Equity curve and calendar: shown by default in Performance as
   "the answer". Agree?
3. Should the R distribution and the rule checks also include MANUAL journal trades, or Kite trades only (proposed:
   Kite only, MANUAL counted separately)?
4. Is the STOP_DISCIPLINE cut-off of −1.1 trade R right for options, where slippage past a stop is common?
   (A domain assumption for the trader reviewer.)
5. Should the 3R daily figure (`risk_budget.yaml daily_limit_r`) appear at all, given D-006, or only when the user turns guardrails on?

---

## 14. Tickets

| Ticket | Scope | Files | Acceptance | Test |
|---|---|---|---|---|
| T-391.1 | Shared trade-file component (with T-389.6) in personal mode | `components/case-file/*` (new), `lib/personal-trades.js` | the same steps as the desk; deep link `?trade=` | vitest |
| T-391.2 | Trades view: list with lanes and filters | `components/personal/TradeList.jsx` (new), `PersonalTrades.jsx` | CLS 0 over polls; filters keep lane headers | vitest + e2e |
| T-391.3 | Step 1 "alert that led to it" + link to the Orchestrator case | Tracker link fields (read), new client field mapping | the delay and premium move vs the chase limit shown for linked trades | pytest (Tracker) + vitest |
| T-391.4 | Sizing from `risk_budget.yaml`; remove per-trade budget and "limit" texts | `OpenPositionCard.jsx`, `KpiStrip.jsx`, `lib/personal-trades.js` | grep finds no retired amounts | vitest + grep |
| T-391.5 | Step 7 review: rule checks and "to learn" | Tracker `personal_trades.py` (fields), new `ReviewCard.jsx` | each check from fills/config; nothing invented | pytest + vitest |
| T-391.6 | Discipline facts on trades (stop moved, adds, trade N, since last loss) | Tracker events (read), `TradeFile` | facts without colour or sound | vitest |
| T-391.7 | Performance: R distribution, KPIs with n and interval, retired limits removed | `Performance.jsx`, `analytics.py` (R buckets) | needs n ≥ 20 rule kept | pytest + vitest |
| T-391.8 | Journal and import view *Codex* | `PersonalTrades.jsx`, `ManualTradeJournal.jsx`, `TradebookImport.jsx` | nothing lost from the form | vitest |
| T-391.9 | Price chart on demand *Codex* | `TradeFile` | zero chart requests before `F` | vitest |
| T-391.10 | Teaching content for this page | `teach-content.yaml` | sources exist; T-363 grep | node |
| T-391.11 | Phone layout | CSS | 390x844: no horizontal scroll; no write controls over LAN | e2e |

---

## 15. Canvas

`docs/designs/canvases/personal-trades/`:
- `Main.dc.html`: interactive. Select trades, filters, Set my stop, chart drawer, why and glossary, Learn mode, tour,
  the Performance and Journal views.
- `Phone.dc.html`: read-only cards and review.
- `States.dc.html`: lifecycle, outcome classes, discipline facts and the data states.
- `Teaching.dc.html`: the teaching patterns, glossary and tour.
