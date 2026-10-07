# T-389 Orchestrator desk redesign: trader review

Date: 8 Oct 2026. Reviewer: Claude subagent acting as an F&O intraday desk lead (read-only). Prototype figures are DEMO data.

## 1. Verdict: SHIP WITH CHANGES

The structure is right: one row per trade or idea, five fixed lanes, one seven-step case file, and nothing moving by itself. That removes the left-and-right checking. The money layer is not yet right. Sizing uses the retired ₹1,500 / ₹2,500 limits. Reward in ₹, open risk in R, live premium on idea rows and real liquidity numbers are missing. The session clock predates the closing auction. The backtest-HELD override contradicts `risk.yaml`. The chart is docked, against the user's decision. None of this needs a new layout, but each item changes a decision made under time pressure.

| Moment | Decide in < 10 s? | Blocker |
|---|---|---|
| 09:10 pre-open | No | plan row (X1) shows levels only; no ban-list date, event or expiry flag, Kite login state; "opens in 23 min" sample text |
| 09:16 first alerts | Mostly | quiet window right; ideas collected for 09:30 show no age or chase |
| 11:30 NIFTY CE while long BANKNIFTY PE | No | no reward ₹, no R vs 1R, no open-risk total, no "you hold an opposite position" fact, liquidity as PASS words |
| Stop hit on held | Yes, nearly | missing slippage past the stop, R realised, qty to exit |
| 15:10 expiry Tuesday | No | "exp 13 Oct" only in the header; no 15:26 / 15:40; index spot freezes at 15:15 |
| Kite stale 90 s | No | the CRITICAL limit is undefined (Q3 open); P&L is still shown as live |
| After close | Yes | D1 outcome step is good; arithmetic errors (section 5) |

## 2. Must-fix

1. **Chart: overlay only.** Why: the user decided that charts are reference only. A docked chart also takes the space that the numbers need. Change: remove the docked chart from §0 item 5, §4 "D side", §5.1 (425x260), §5.2 (860x420), Q2, T-389.7 acceptance, `Main.dc.html` `.card.chart` and the Phone 358x220 block. The chart opens only with `F`, a "Chart" button or a "Chart" tap on the phone. The side column keeps the events and the context. Remove the `f`/`F` key clash in §9: a missed Shift cycles the tier filter and hides rows mid-session. Move the filter to `t`.
2. **Every level in points and in ₹ per lot.** Why: R:R alone does not tell you what you lose or make per lot. Change: step 2 and the To-approve row line 2 read `E 31.20 · SL 25.40 (−5.80 = −₹1,450/lot, 0.24 R) · T1 40.60 (+9.40 = +₹2,350) · T2 …`, with R relative to the confirmed 1R.
3. **Sizing from the live rules.** Why: ₹1,500 per trade and ₹2,500 per day are D-006 guardrails, and `guardrails.yaml` has `enabled: false`. R-100 / `risk_budget.yaml` set 1R at 2% of ₹3 lakh (₹6,000), a 4% capital cap (₹12,000) and a daily limit of 3R. P1's "2 lots fit" breaks the capital cap (2 × ₹6,165 = ₹12,330). Change: step 4 shows "lots by risk N · by capital M → fits min(N, M)" with the source named, and guardrail lines only when that file is enabled. The strip pill "Risk used ₹693/₹2,500" mixes open MTM with a retired limit. Replace it with "Day P&L realised ₹x · open ₹y (fills, gross)" and "Open risk to stops ₹z = n R".
4. **Live premium, age and chase on idea rows.** Why: FOMO happens at the row, before the case file is opened. Earlier review #7 is not honoured. Change: row line 2 adds `now 30.10 (−3.5%) · 4 s`. A CHASE chip appears when the ask is more than `max_premium_chase_percent` (10%) above entry. Ideas collected in the quiet window show their age at 09:30.
5. **Liquidity as numbers.** Why: "Spread PASS 0.6%" does not tell you the exit cost on one lot. Change: show bid/ask, the spread in ₹ and in ₹/lot as % of R, and day volume and OI in lots. The payload already carries `volume_lots` / `oi_lots`.
6. **Session clock and expiry day.** Why: you need to know the time left to act. Change: on expiry day, row line 2 reads `EXPIRES TODAY · plan exit 15:15 · 5 min`. The tooltip adds "Zerodha MIS square-off 15:26 (R-38) · F&O close 15:40". From 15:15 the strip shows NIFTY/BANKNIFTY spot greyed "frozen: closing auction" (R-39, RV-003), and the "underlying invalid if" lines read UNAVAILABLE. Settle Q3 as "TIME_EXIT/EXPIRY_EXIT on a held trade = CRITICAL".
7. **Stale feed defined.** Why: at 90 s, stops are blind, and a P&L that looks live is false comfort. Change: settle the Q3 limit now (for example amber from 15 s, CRITICAL with one sound at 60 s while a trade is open). During staleness, LTP/P&L are greyed "as of 11:41:10", step 6 says "stop/target alerts paused", and the strip shows Kite and Insight ages separately.
8. **Backtest HELD path.** Why: the design offers an override that the server refuses. Change: §7.1 and the prototype A2 say "HELD → Approve anyway (written reason)". In `risk.yaml`, `backtest_gate.mode: shadow` shows the verdict on a PENDING card (nothing is held), and in enforce mode `allow_override: false` makes HELD_BACKTEST not approvable. The written-reason override belongs to `idea_gate` BLOCK/UNAVAILABLE (`min_override_chars: 10`).
9. **Discipline as facts, no nagging.** The spec has nothing on this. Why: moving stops, averaging down and revenge trades are where retail accounts bleed, and D-006 says the trader must not be policed. Change: the timeline and step 6 record facts, as plain lines with no colour and no sound:
   - "stop moved 184.00 → 175.00 at 11:43 (after STOP REACHED)";
   - "added 1 lot at 180.10 at −0.9 R";
   - "trade 6 today · last loss closed 4 min ago".

   Step 4 of a new idea adds "you hold BANKNIFTY OCT 56500 PE (opposite direction, correlated index)". Step 7 counts these facts for the review.
10. **Kite symbol visible.** Why: you check the symbol against Kite search before you buy. Change: print `BANKNIFTY26OCT56500PE` in the case header next to Copy, show the expiry date in the row name for monthlies, and offer Copy on the phone too (the clipboard is not a write).

## 3. Should-fix

- Stop hit (P1 step 1): add the slip past the stop (1.60 = ₹48), R realised (−1.07 R), qty to exit (30) and "no SL-M on options; exit is a limit order" (05 §3). If price recovers, keep "STOP REACHED 11:41 · LTP now above".
- The prototype P2 note and the `early` glossary still say "acting on every warning lost R", against §11.
- A1 and the phone still use the label "If you buy", and A1's stop-limit has no limit price. Use "Entry condition: trigger 31.20, limit 31.50".
- "GATE PASS" becomes "Quality checks PASS · edge NONE SHOWN", so green does not read as "good trade".
- Phone: say that it does not sound; add BANKNIFTY to the strip when it is held.
- Drop the "`s` twice = 5 min" gesture.
- Earlier review #5 is partly open: an unlinked fill on an approved idea's contract should inherit the idea's stop as "idea stop (not yours)" so that it is watched. Earlier review #10: there is no "Orchestrator unreachable" fallback for the client iframe.
- `canvas.json` lists `Teaching.dc.html`, which does not exist. §16 points to a scratchpad path instead of `docs/designs/canvases/`.

## 4. Missing information

- **Pre-open:** ban list date and count, event and expiry-day flags, Kite login state, holiday-shifted expiries.
- **Contract:** days to expiry on the row, delta (premium per index point), IV, product MIS/NRML (R-63).
- **Portfolio:** open risk total in R, net day P&L after charges.
- **After the close:** what price did after each exit, alert-to-action time, rule-adherence counts (05 §11 journal fields).

## 5. Domain errors

- §2 "F&O trades to 15:30" and States "CLOSED · last prices 15:30" are wrong: F&O trades continuously to 15:40 since 3 Aug 2026 (`session_schedule.yaml` NSE-CAS-2026-08; RULES R-20, R-25).
- The ₹1,500 / ₹2,500 per-trade and per-day amounts are retired (D-006; `risk.yaml` header; `guardrails.yaml` `enabled: false`).
- §7.1 HELD override: see must-fix 8.
- Gate row "Reward : risk 1.62 to T1 (min 1.5)": `rr_basis: t2`, and `risk_reward` is in `non_blocking_checks`. W1's T1 R:R is 22/16 = 1.375, but it is shown as PASS 1.62. The gate list is shared, so "Expiry PASS · 6 days" also appears on 27 Oct contracts, which have about 20 days left.
- Arithmetic: D1 "+2.0 R net" is 1,082/569 = +1.90 R; P2 "+0.97 R" is 13.40/14.20 = +0.94 R.
- "Break-even hit rate ... before costs": show it after costs (05 §4).
- LIMIT_LOSS_EXIT as CRITICAL comes from the ₹1,500 limit stop that 05 §3 calls the wrong repair. Fire it only when guardrails are enabled, and label it advisory.
- Liquidity units: `min_option_volume` / `min_option_oi` are in contracts, while the display uses lots. Label the units.
- Correct, and to keep: lots 65 and 30 (R-01, R-02), BANKNIFTY monthly only, `NIFTY26O13…` weekly and `BANKNIFTY26OCT…` monthly symbols, 27 Oct as the last Tuesday. Next: 20 Oct 2026 is a Tuesday holiday, so that weekly expires Mon 19 Oct (RV-006, NSE/FAOP/68747), and the row must show the moved date.

## 6. Good, keep

- One row, one case file; fixed lanes; N/A steps hold their place; only Show moves the selection.
- CRITICAL never grouped, capped or snoozed; own-trade alerts never capped (earlier review #1).
- Stop-limit wording, underlying in points, INTRADAY exit-by tags, positional off, no SKIP SIZE on open trades, amber stale banner (earlier #2, #3, #4, #6, #9).
- No approve key; TEST hatched and never approvable; "Positions UNKNOWN", never "none"; P&L states its basis.
- D1 outcome step ("from your own rules and fills, not advice"); phone renders no write controls; one poll per source.
