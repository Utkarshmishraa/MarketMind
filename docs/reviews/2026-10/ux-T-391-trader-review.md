# T-391 Personal trades redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead (read-only). Figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The structure is right:
- one trade opens one seven-step file, shared with the desk;
- every closed trade gets a review built from its fills and the product's rules;
- the journal moves out of the way;
- price charts open on request.

What is wrong is fixable without a new layout:
- the money layer repeats the T-389 net-vs-gross R error and uses a bare "R" for two different things;
- partial exits and the 15:15 square-off are not designed;
- MIA rule levels for unlinked trades are dropped;
- the calendar shows trades on a holiday and on a Saturday.

| Moment | Under 10 s? | Blocker |
|---|---|---|
| 09:20, one open trade without a stop | Mostly | open risk ₹1,794 reads as complete; nothing says no stop alert can fire |
| Fill worse than the alert | No | only "+11.8%", not the 2.6x risk per lot |
| Stop hit | Nearly | no slip past the stop, time since, or qty to exit; "−1R" should be −1.07 |
| Partial exit, 15:15 square-off | No | not designed; product MIS/NRML dropped |
| Night reconciliation | No | import exists, reconciliation does not |
| Weekly review | Mostly | no rule-adherence table; charts shown by default |

## 2. Must-fix

1. **R labels and net R.** Why: you size in account R and review in trade R, so mixing them or calling gross "net" teaches the wrong number. Change:
   - Use "trade R" and "R (acct)" throughout (T-389 7.1). The phone's "1R ₹645" becomes "risk ₹645 = 0.11 R (acct)".
   - C1 "+2.0 R net" is 1,078.91 ÷ 568.75 = **+1.90**. C2 "−1.3 R net" is **−1.36**.
   - "Charges ₹61.84 (0.07R)" is 0.01 R (acct) or 0.11 trade R.
   - The Teaching example "−1.1 R net (−₹712)" is impossible: gross alone is −₹819 = −1.27 trade R.
   - Open P&L is +₹356.75, not +₹357.00.
2. **Freeze the trade-R denominator at the stop recorded at entry.** Why: if R is measured against the current stop, moving the stop away flatters R. `_closed_view` takes the MIA stop from `levels_at_entry` but uses the latest `user_plan.stop` (`personal_trades.py:947-952`). Change: keep the stop history and use the first stop. Show a moved stop as a fact only. Fix the T2 demo: its events say the stop was set at 104 at 11:21, while its facts say "moved 108→104 at 11:30".
3. **Keep MIA rule levels on unlinked trades.** Why: the Tracker requests levels for every position (`_ensure_levels`, `:624`). Today's page shows stop, trail, T1, T2, underlying invalidation and "MIA levels at entry". The redesign marks step 2 N/A for personal trades, which are most of the user's trades. Change: step 2 shows "MIA rule levels for this position (not an idea)" in points, ₹/lot and R. Step 4 says which stop R uses when both exist (the code prefers MIA_RULE).
4. **Partial exit.** Why: a leg runs flat to flat (`fills_basis.py:9`), so the realised part of a partial exit sits inside an open leg. Today's "Day (gross)" includes it. The redesign drops that KPI, and its "Gross today" counts closed trades only. Change:
   - Strip: "Realised today (incl. partial exits) · Open".
   - Trade file: "held 1 of 2 lots · realised ₹x net · open ₹y gross".
   - Charge ₹20 + GST per exit order (05 §9).
   - Add a partial-exit demo and state.
5. **15:15 and the square-off.** Why: an intraday option still open after 15:15 is a classic avoidable loss. Change:
   - Product tag on the row (today's detail header has it).
   - From the 14:55 reminder (`early_exit.yaml time_stop`): "plan exit 15:15 · Zerodha MIS square-off 15:26 (R-38, P9) · F&O close 15:40".
   - A Critical TIME EXIT at 15:15.
   - A fact "exit by broker square-off" when that is how the trade closed.
   - Any RMS square-off charge is missing from `costs.yaml`. Verify it on zerodha.com/charges [S9]; until then, net reads "charges model may be incomplete".
   - On expiry day show EXPIRES TODAY. Stock options carry the physical-settlement note (R-16; 05 §8).
6. **Stop reached.** Why: you need the damage beyond the plan and the quantity still to exit. Change T1 to "past the stop 1.60 pts · ₹48 · −1.07 trade R · since 11:41 · qty to exit 30 · exit is a limit order (no SL-M on options, 05 §3)". Add "exit 3 min after stop reached" to C2.
7. **A chased fill shows its cost.** Why: the lesson is that chasing raised the risk per lot 2.6x. Change: the label "Premium at alert" becomes "Idea entry / your fill 82.80 / 92.60" (the chase check compares against the card entry, `risk.yaml`). Add "slippage +9.80 pts = ₹637/lot = 0.11 R (acct) · risk at stop 6.20 → 16.00 pts (₹403 → ₹1,040)".
8. **Calendar.** Why: a P&L on a non-trading day discredits every other number. 1 Oct 2026 is a Thursday, but the grid places it on a Wednesday. 2 Oct is an NSE holiday (`market_calendar.json`) and 3 Oct is a Saturday, yet both show P&L, and E2 "closed 03 Oct" falls on that Saturday. Change: build the calendar from `market_calendar.json`, mark holidays, and use trading days in the demo.
9. **Performance charts on demand.** Why: the user decided that charts open on demand except on the Live chart page. Change: by default show an equity table (date, net, cumulative, drawdown in ₹ and R (acct)) and R-bucket counts, with "Open chart" for each. The calendar is a table and stays. This answers Q2.
10. **Night reconciliation.** Why: the Console tradebook and contract note are the record of truth; charges are modelled. Change: a "Reconcile day" block that:
    - matches Kite fills against the tradebook by trade id, qty and price (matched / unmatched);
    - compares modelled charges with the contract-note total;
    - shows any difference and never corrects it (T-376).

## 3. Should-fix

- Open risk: "₹1,794 · 0.30 R (acct) + UNKNOWN (1 no stop) · from LTP". T3 adds "no stop alert can fire".
- After Set my stop, the "HOLD" chip reads like advice. Keep the Tracker state and its "why".
- "TRADE N TODAY: count vs your plan" implies a limit. Show the count only (D-006).
- CHASED and ADDED WHILE LOSING assume a long buy. Make them side-aware.
- Compute lots by risk including costs and slippage (`risk_budget.yaml allowance`).
- Glossary and why cards push the steps down; make them overlays. Default Learn to OFF during the session.
- Weekly: show rule adherence x/n per rule (promised in §8, missing from the canvas), max drawdown in R (acct), and whether Average R is gross or net.
- P&L % and the trail are mapped to step 6 but missing. The phone lacks Copy and the NO STOP count.
- Open questions:
  - Q1: no auto-open; use a "Review ready" chip.
  - Q3: Kite only, agreed.
  - Q4: keep −1.1, labelled "convention, unvalidated", and always print the slip. A 1-2 point slip on a 16-point NIFTY ATM stop is 0.06-0.13 R.
  - Q5: drop the 3R figure (R-100: no stop-the-day rule).

## 4. Missing information

- **Open row:** days to expiry, delta (₹/lot per 10 index points), Kite login state, the "carried" divider (in §2, absent from Main).
- **Review (05 §11):** spread and IV at entry; alert → approval → fill times; exit reason vocabulary; what price did after the exit (promised in §5).
- **Performance (05 §14):** profit factor, longest losing streak, expectancy by time bucket and by trade number of the day.

## 5. Domain errors

- 2 Oct 2026 is a holiday and 3 Oct a Saturday (`market_calendar.json`).
- "NIFTY lost VWAP" (T2, phone) conflicts with D-002 (index VWAP unavailable). `early_exit.yaml index_alignment` still says "index VWAP". Name the source (futures VWAP) or show UNAVAILABLE.
- Net R and "0.07R" (must-fix 1); "Premium at alert" is the idea entry (`risk.yaml entry`).
- The glossary entry "Stop and trail: only the rule stop" ignores the user's own stop.
- The 3R figure: R-100 sets no stop-the-day rule, and the `risk_budget.yaml` comment "3 x 1R at 1 percent" is stale because 1R is 2%.
- "Console up to 365 days" is UNVERIFIED; cite Zerodha with a date (D-004).
- Correct: charges arithmetic (R-40..R-47), F&O to 15:40 and the 15:35 fill (RV-005), lots 65/30, Tuesday expiries on 13 and 27 Oct, entry window 09:30-14:45, chase +11.8%, T3 sizing 22/2.

## 6. Keep

- One file per trade; N/A steps hold their place; deep links shared with the desk.
- Fills-basis P&L with its basis; the charges breakdown; "No order is placed".
- NO_STOP_RECORDED with its reason; R never imputed.
- n and intervals; What to fix with rule, n and impact; "an empty day is no trades recorded".
- The review line "from your own rules and fills, not advice"; MANUAL kept separate; read-only phone; zero chart requests before `F`.
