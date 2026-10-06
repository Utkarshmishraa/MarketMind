# Market expert guidance, round 2 (6 Oct 2026)

Basis: code at mia/orchestrator/pipeline.py:268, risk.py:295-308, ideas/liquidity.py:143-163, ideas/risk_gate.py:186-199, config/risk.yaml, costs.yaml, ideas.yaml:44, replay_lab/backtest/gate_store.py:102-106. Sources fetched 6 Oct 2026.

## 1. T-345 volume/OI units (pipeline path)
- Fact: Insight `totalTradedVolume`/`openInterest` are in UNITS (contracts x lot size). risk.py compares them with thresholds documented in lots. 100 units is about 1.5 NIFTY lots, so the check is effectively never binding for NIFTY ATM, where day volume is tens of thousands of lots. Today approvals are stopped by other checks, not this one. Spread is the only quote check that works in the right unit.
- Decision: convert, as the ideas path does. Divide by `facts.lot_size` (the fresh Kite contract facts already used at pipeline.py:253; if the lot is missing, set both to None so they read UNAVAILABLE). Do this at pipeline.py:268. Do not change risk.py.
- Risk of being wrong: low. The converted values stay far above the current limits, so nothing newly blocks. The risk is a wrong lot attribute name, which a unit test catches.
- Timing: WAIT until after the close (no mid-session restart). It is a correctness fix, not urgent.
- Thresholds: use separate NIFTY-index limits and keep the current limits for stock options (their lot volumes are far lower). Proposed NIFTY weekly, ATM +/- 2 strikes: min volume 1,000 lots, min OI 5,000 lots, spread <= 1.0%. Keep the 2% ceiling for stock options. UNVERIFIED: these are practitioner rules of thumb, not published standards. NIFTY ATM weekly normally shows spreads of 0.1-0.5%, so 1% is not a loosening. Tune from the archived chain snapshots (T-164/T-183) after 20 sessions.

## 2. T1 = 1.0R against min_risk_reward 1.5
- risk_gate.py:193 measures reward:risk to `targets[0]`. options.py:182 builds targets at 1.0R, 1.5R and 2.33R. So an option card's R:R to T1 is 1.0 and never passes 1.5. In enforce mode every such card is BLOCK, and test_signal_router.py:219 documents this. Staged cards use their own engine targets.
- Practice: book part of the position at 1R and move the stop to cost. The minimum R:R is judged on the planned final target or the blended expectation. A blend of half at 1R and half at 2.33R is 1.67R. A T1-only 1.5 gate rejects every scale-out plan.
- Decision: a config/code change, not a label alone. A label alone would show "1.0 vs 1.5 BLOCK" and mislead. Measure the gate on T2 (1.5R, equality passes) or on the blended R:R, keep 1.5, and show R:R to T1/T2/T3 on the card. The gate must name its basis.
- Risk of being wrong: low to moderate. T2 at 1.5R sits exactly at the threshold, so rounding must not fail it.
- Timing: WAIT until after the close. Today the cards stay blocked-with-reasons, which is conservative. If the user wants today's cards, "approve anyway" with an override reason covers it.

## 3. costs.yaml
Source: zerodha.com/charges (fetched 6 Oct 2026, no page date) and support.zerodha.com ... /ipft-charges.
- IPFT: 0.01 per crore is CORRECT for the current schedule. Zerodha lists Rs 0.01/crore for equity, futures and options premium. Search snippets say NSE rolled the IPFT back effective 1 Mar 2026 (UNVERIFIED: NSE circular FA73061 not opened). An earlier schedule had Rs 10 per crore for equity/futures and Rs 50 per crore for options. No change needed. The 1 Mar 2026 rollback also reduced the NSE transaction charges.
- Equity intraday NSE charge: 0.00307 percent, not 0.00297 (the delivery block takes the same number, UNVERIFIED for delivery).
- Add a futures block:

```yaml
futures:
  brokerage: {pct_per_order: 0.03, cap_rupees_per_order: 20, orders_per_round_trip: 2}
  stt_sell_pct: 0.05
  nse_txn_pct: 0.00183
  sebi_rupees_per_crore: 10
  stamp_buy_pct: 0.002
  ipft_rupees_per_crore: 0.01
  gst_pct: 18
```
- Cache: `gate_config_version()` hashes ideas.yaml, strategies.yaml, costs.yaml and validation.yaml. ANY costs.yaml edit (even the unused equity or futures blocks) changes the version. The cell cache then reads as foreign and every verdict becomes HOLD until the nightly `backtest_run` rebuilds it. Scoreboards also record the file hash. In `shadow` mode, HOLD is only shown on the card and does not change routing or approvals.
- Decision: edit after the close, bump `as_of`, and run `backtest_run` straight away. Do not edit during the session. Batch all costs changes into one edit.

## 4. Daily ceiling Rs 2,500 against Rs 1,500 per trade
- For a Rs 3 lakh account, 1,500 is 0.5% per trade and 2,500 is 0.83% per day (1.67R). One full-risk trade leaves 1,000. That suits a deliberate "fewer, better trades" policy, and the 2-consecutive-loss pause also binds.
- Pros set the daily limit at 2-3x per-trade risk. At 2% per trade (Rs 6,000) that is Rs 12,000-18,000, a different risk appetite from this user's. At the user's 1,500 per trade, a daily limit of 3,000 (2R) would be the standard step.
- Decision: leave 2,500 now. Offer 3,000 later; it is the user's call. SAFE-NOW (no change).

## 5. First live week: what to watch and the journal
Watch: whether alerts arrive before the move or after it; the approval-to-fill gap and slippage against the card; the spread at entry; what was blocked and what the blocked setup did afterwards; time-of-day clusters; stops that hit and then reversed; the share of cards that reached T1.
Do not retune any threshold from fewer than 20 trades. Change one parameter at a time, and review once a week, not daily.

Journal (8 fields): 1. date/time and symbol/strike/expiry; 2. card id and verdicts (gate and backtest); 3. planned entry, stop, T1/T2 and R:R; 4. actual fill, quantity and spread at entry; 5. exit price, time and reason (T1, T2, stop, time); 6. net rupees after real charges, with R multiple; 7. a note on whether the rule was followed (entered late, overrode the gate, skipped); 8. market context (VIX, trend or range day, event) and one line on what was learned.
