# Idea logic: independent expert review (26 Oct 2026, read-only)

Reviewer: fresh independent agent (quant systems + NSE F&O microstructure). Scope: idea generation, levels, contract
choice, backtest gate, alert routing. No code was changed, no POST, no secrets, no Kite login. Evidence comes from the
committed config and code and the live read APIs (`inbox?mode=live&limit=400`, `backtest/families`), read 26 Oct
11:40-11:45 IST. Everything here is decision support only; nothing places orders.

## 0. Bottom line

1. The option-idea families have **no edge in MIA's own 10-year backtest**, and they never had a source of edge. The
   staged rules were reverse-engineered from **three** external alerts (`ideas.yaml` header: "Three samples are a
   hypothesis, not a validated strategy"). Every option family is negative after costs:

   | Family (backtest run c33b93db, 25 Oct) | Trades | T1 hit rate | Expectancy after costs, Rs/lot |
   |---|---|---|---|
   | STAGED_BREAKOUT (CE), 2016-2026 | 141,008 | 57.4 % | **-392** |
   | STAGED_BREAKDOWN (PE), 2016-2026 | 131,786 | 56.5 % | **-355** |
   | INTRADAY_BREAKOUT (CE), 2026 | 6,345 | 43.0 % | **-449** |
   | INTRADAY_BREAKDOWN (PE), 2026 | 7,220 | 42.0 % | **-580** |

   With samples this large, this is not noise: the rules lose money by design (section 1b).
2. The gate **labels** these ideas, it does not stop them. Held ideas keep full entry, stop and targets on the Desk. They
   can be approved with a reason (`risk.yaml backtest_gate.allow_override: true`). Pre-entry notices (APPROACHING,
   WATCHLIST) are not held at all. A point-estimate bug also lets clearly negative ideas through (section 2c). The
   owner then trades what the screen shows: today all 9 stock-option trades were held ideas (-5,680 Rs).
3. The backtest is good enough to say "negative". It is not good enough to say "positive". The REAL_OPTION layer covers
   only about 29 sessions. The MODELLED layer prices options with synthetic strikes and realised-vol IV. Slippage is a
   flat 0.5 % where no quote exists. Thousands of trials have been run. Treat any positive cell as unproven.
4. The changes that cut losses fastest (section 4) are all about **what reaches the owner**, not about tuning the
   signal: stop alerting option ideas from families with negative expectancy, and require tradable liquidity before an
   idea is shown. Section 4 also gives a stop rule for near-expiry options.

## 1. What is fundamentally wrong with the idea logic

### 1a. Signal design: one correlated market bet, fitted to 3 examples
- **Trigger.** A stock closes beyond the previous-day high or low for 15 minutes on the VWAP side (`staged.find_watch`),
  or a fresh 5-minute extreme on 3x slot volume (`find_breakout_at`, whose docstring says "No daily-trend filter").
  The premium must then pull back 6 % and the entry is the last 5-minute premium high + 1 tick (`plan_idea`).
  Every weight is UNCALIBRATED (T-876) and the parameter set was fitted to 3 alerts ("leave-one-out error 5.9 %" on
  `target_atr`, which means 3 points).
- **No market or trend filter in the live path.** `direction_arbiter.rule: "off"` and `intraday_regime.hold_against:
  false`. The S1_TSMOM `direction_filter` / `ineligible_alignment` in `strategies.yaml` only feed the gate's regime cells.
  They never block an idea.
- **Ideas are one market bet copied across 40 names.** Today's IDEA events by hour and side: 09:xx PE 10 / CE 5; 10:xx CE
  21 / PE 3; 11:xx CE 5 / PE 6. The open broke down, then the market reversed. A prior-day-extreme break on 40 stocks at once
  is one bet on market direction (beta). Diversification across names is an illusion, and the system flipped side within
  an hour.
- **Family mix.** About 100 % of the alerts are long-premium option buys on the same breakout trigger. There are no
  cash/futures vehicles (S4 in `strategies.yaml` says "not option buying: theta over a multi-session hold") and no
  non-directional ideas. `strategies.yaml` itself notes that option buyers pay the variance risk premium (Carr & Wu 2009).

### 1b. Entry / stop / target geometry loses money before costs
- Levels (`staged.levels_from_inputs`): stop = Black-Scholes premium at spot -0.44 x daily ATR (with a cap at 12 % below
  entry, applied as `min(stop_raw, entry x 0.88)`). T1/T2/T3 = premium at spot +0.28 / 0.52 / 0.76 x ATR.
  **T1 sits at 0.64 of the stop distance in the underlying.** In premium terms, the backtest examples show risk 13-18 % vs
  T1 9-12 % on STAGED_BREAKDOWN (for example JSWSTEEL risk 13.1 %, T1 9.0 %; MANAPPURAM 12.0 % / 8.1 %).
- Break-even hit rate before costs = risk / (risk + reward) ≈ 14 / (14 + 9.6) ≈ **59 %**. Costs (Rs 100-670 per lot in
  the examples, 5-20 % of the T1 gain) push it to about 62-65 %. The measured T1 rate is **56.5-57.4 %** over 270k trades,
  so negative expectancy is arithmetic, not bad luck. T-1590 found the same thing ("risk 1 to make about 0.7 at T1").
- The entry is chased: it buys the premium high after a 6 % pullback, at the ask, in thin strikes. 7 of 9 of today's
  contracts failed OI/spread seconds after entry (T-2001).

### 1c. Holding horizon vs decay and expiry
- The gate labels with `horizon_sessions: 2`, `exit_policy: t1_or_stop`. The live plan is a different trade: trailing stop
  (`exits.trailing` lock 0.75R), T2/T3, and the owner closes intraday. **The backtest does not test the trade that is
  alerted**, and the two studies disagree. The gate says -355/-392. T-1590 B0 "live rules" MODELLED says +2 Rs/lot and
  REAL -158.
- The average time to T1 is about **500 minutes** (INDIGO universe cell: 501 min). That is longer than a session, so
  the modelled win often comes the next day, after an overnight gap. An intraday trader never collects it but takes the
  stops.
- Near-expiry: the same 0.44-daily-ATR stop on an option 1 session from expiry (NIFTY weekly, Tuesday) becomes a ~40 %
  premium stop, because gamma is high. That is what happened on today's NIFTY trades (22700PE stop 166.7 on 286 entry; T-2003). A
  daily-ATR stop on a 1-DTE option is the wrong scale: there the risk is theta and gamma over minutes, not a daily range.

### 1d. Contract selection
- `choose_staged_contract`: nearest expiry with at least 3 sessions left, **first OTM** strike for stocks (first ITM
  hundred-strike for indices). **No liquidity input**: OI, spread and volume are checked only afterwards by the risk
  gate. The chooser therefore picks strikes the gate then calls THIN. Examples: SONACOMS 780CE OI 86 lots vs min 250,
  spread 2.7 %; IREDA spread 2.48 %; CGPOWER OI 207. The OI minimum was lowered 500 -> 250 on 24 Oct (`risk.yaml`).
- Low-premium contracts are cost traps. Backtest loser IDEA 11PE: premium 0.46, costs 7,258 Rs on a gross -7,862
  (lot 71,475). A tick of 0.05 (the fallback; NSE allows 0.01 below Rs 250 underlyings per FAOP70382) is 10 % of the
  premium.

## 2. Why mostly negative ideas are generated and still acted on

a. **Generation is not conditioned on evidence.** The scanner runs every family on the whole F&O universe. The gate is
   asked afterwards, per idea, when the family's universe expectancy is already known to be negative (STAGED_BREAKOUT
   universe cell n=115,917, -389 Rs). So 41 of 44 ideas were held today: the system knowingly produces mostly
   rejects.
b. **Hold ≠ block.** In `enforce_negative` a held idea is still a full card: entry, stop, targets, status, and an approve
   button (`allow_override: true`). Rows go to the held lane with the same trading levels. In the inbox today 47 IDEA +
   27 ACTIVATED + 11 STOP_TRAILED + 22 target/stop rows were HELD_BACKTEST. To a trader under time pressure, a card with
   levels reads as a signal. `alerts/facts.py` drops HELD rows from alert facts, but the owner reports held IDEA/ACTIVATED
   with sound (T-2000), so another surface still announces them. The rule should be enforced at the source (no levels on
   a held card), not per surface.
c. **Gate defect (new, not on the board as of this review).** In the PEER fallback path (`backtest_gate.py` around lines
   278-302) the **expectancy is replaced by a shrunk value but `ci_low`/`ci_high` stay the raw peer interval**.
   `enforce_negative` holds only on that point figure (`negative_expectancy`). It ignores `ci_high < 0` and
   `stressed_expectancy < 0`. Live case: SONACOMS STAGED_BREAKOUT IDEA 10:14 shows gate `expectancy 17.0` while
   `ci_low -359.78`, `ci_high -85.84`, `stressed -364.97`, and the symbol cell is -634 Rs/lot (n 301). The point estimate
   lies **outside its own interval**. It was routed `UNCHANGED` -> PENDING_APPROVAL, which is an actionable alert.
   Code like `stats["expectancy"] = shrunk(...)` must shrink the interval too, and holding should use the upper bound.
d. **Pre-entry notices bypass the gate.** 25 APPROACHING rows today were PENDING_APPROVAL (5 of them for ideas later
   held). They come from the same negative families, but the gate only evaluates entry events.
e. **Post-entry the system endorses the trade.** Buying a held or THIN idea's contract produced "Entry found ... tracked
   with the idea's plan" (T-2001). The liquidity feed then floods (60 of 92 alerts, T-2002), which buries the one message
   that matters.

## 3. Is the backtest trustworthy?

| Aspect | Finding | Consequence |
|---|---|---|
| Layers | Gate basis = MODELLED (BS, IV = 20-day realised x 1.15, floor 0.10 / cap 1.20, synthetic strikes on a 1 % step, e.g. "IDEA 11.1PE~MODEL"). REAL_OPTION has no point-in-time NFO catalogue before late Aug 2026 (`NO_POINT_IN_TIME_CATALOGUE`, 486 sessions not evaluated; `CONTRACT_NOT_CAPTURED` on many). REAL universe cell for STAGED_BREAKDOWN: **n = 70**. T-1590 REAL: 404 ideas / 29 sessions, 88 in development. | REAL is too small to decide anything. MODELLED is the only large sample. |
| Model error | Same SHREECEM trade: modelled entry 616.73 vs real 417.40 (+48 %); stop 501.6 vs 316.15. Model IV has no skew, no expiry-day crush, no event premium. | Rupee figures per trade are rough. The **sign** on 270k trades (T1 rate below break-even) holds because it comes from the geometry, not from the premium level. |
| Costs | Statutory costs are well sourced (`costs.yaml`, Zerodha/NSE, STT 0.15 % from 1 Apr 2026). Slippage = half spread when quoted, else **0.5 % per side**, min 0.05. Stock-option spreads of 2-3 % (live today) mean real slippage is 1-1.5 % per side; the stop is filled at the stop with `stop_first`, but there is no gap-through-stop slippage beyond bars. | MODELLED costs are **optimistic** for thin stock options, so true expectancy is worse than shown. The x2 cost stress is the better figure to look at. |
| Point-in-time | Universe from a point-in-time bhavcopy catalogue (good). Option contracts are not point-in-time before Aug 2026. Lot sizes / tick in MODELLED use current values (assumption to verify). | Survivorship in the F&O list is reduced; option-level history is not. |
| Exit policy | The gate tests T1-or-stop over 2 sessions. The live plan uses trailing + T2/T3 and intraday closes. The two studies differ in sign (gate -355/-392 vs T-1590 B0 MODELLED +2). | The gate does not certify the alerted trade. One exit policy must be shared by live, gate and studies. |
| Sample / overfitting | Parameters fitted to 3 alerts. The trial ledger shows **19,753 trials** in the last run (`run.trials`). Variants in T-1224/1228/1590 were tested with Holm and none survived. Several "positive" variants (T-1590 R2, H2) have REAL n=88 over 21 sessions. | Any positive cell found among 22,719 cells is expected by chance. Positive results need the untouched holdout + `fdr_q` before they mean anything. Negative family-level results do not suffer from this, since they are not cherry-picked. |
| Tails | Universe worst trade -243,590 Rs per lot (STAGED_BREAKOUT CE). | Check MODELLED for lot-size or price outliers before trusting rupee totals. |

Verdict: **trustworthy enough to stop alerting these families. Not trustworthy enough to approve any cell as positive.**

## 4. Ranked changes that most reduce the owner's losses next session

| # | Change | Effort | Evidence |
|---|---|---|---|
| 1 | **No alert, sound or tradable levels for any option idea whose family x side universe expectancy (or ci_high, or stressed) is below 0.** Held ideas become a quiet "measured, not recommended" log row without entry/stop/targets or an approve button. Set `allow_override: false` for option ideas until a family certifies. This also covers APPROACHING and WATCHLIST notices (gate them at the family level). Measurement continues, so nothing is switched off (owner rule "improve, never switch off"). | S (config + router/desk card shape; T-2000 scope plus pre-entry notices) | 4 option families negative on 13.5k-141k trades; 41/44 held today; 9/9 stock-option trades were held ideas, -5,680 Rs |
| 2 | **Fix the gate's PEER path**: shrink the CI with the expectancy (or hold when `ci_high < 0` or `stressed_expectancy < 0`). Add a test that a verdict's expectancy always lies within its interval. | S | SONACOMS 10:14: expectancy +17 outside its CI [-360, -86], stressed -365, symbol -634; routed to PENDING_APPROVAL |
| 3 | **Liquidity inside contract selection, before an idea exists**: choose among the nearest 3 strikes (ATM, first ITM, first OTM) only those with OI ≥ min, spread ≤ max and premium ≥ a floor where one tick ≤ 1 % of the premium. If none qualifies, there is no idea. Restore `min_option_oi` to 500 until T-496 calibration finishes on more sessions. | M (`staged.choose_staged_contract`, quote input in the scanner) | 7/9 traded contracts THIN within seconds; SONACOMS OI 86, IREDA spread 2.48 %; IDEA 11PE costs ≈ gross loss |
| 4 | **Near-expiry option stop rule (personal and idea)**: with 2 or fewer sessions to expiry, do not use daily-ATR stops. Use a premium stop capped at a configured % (UNCALIBRATED, start ~20-25 %) or an underlying 5-minute-ATR invalidation, whichever is tighter, plus a time stop (for example 30-45 min without progress) and a hard "no new entry after 13:30 on expiry-eve" advisory. Label it advisory (D-006). Show one stop source everywhere (T-2003). | M | NIFTY 22700PE stop 166.7 on entry 286 (42 %); 7 NIFTY trades -2,792; 3 different stops shown for one leg |
| 5 | **One exit policy for live, gate and studies.** Re-run the gate with the live exit (trailing, intraday close at the CM_CAS close) and stop showing T1-or-stop figures for an intraday trade, or change the live plan to what is certified. Until then, show the more pessimistic of the two numbers. | M-L (replay_lab engine label policy, one shared exit module) | Gate -355/-392 vs T-1590 B0 +2 MODELLED / -158 REAL; avg time-to-T1 ~500 min |
| 6 | **Market-direction cap**: at most N (e.g. 3) concurrent same-side option ideas, and none against the NIFTY intraday regime once it has been measured (`direction_arbiter`/`intraday_regime.hold_against`). This only applies once #1 is in place, as a guard on whatever is still shown. | S (config switch exists, off) | 21 CE ideas 10:xx right after 10 PE 09:xx; one beta bet across 40 names |
| 7 | **Geometry research, preregistered**: T1 ≥ 1.0-1.5R (T-1590 R1/R2 were the only variants positive on REAL), or exit at stop or 15:15 (H2). Test on the untouched holdout only after the REAL sample is ≥ 200 trades / 40 sessions (`validation.yaml` minima). Do not ship on development results. | M (study exists) | T-1590 table; T-1224/T-1228 rejected variants; 19,753 trials so far |
| 8 | **Real slippage in the cost model**: replace the 0.5 % fallback with the measured live spread distribution per premium bucket (`quote_display` already records spreads) and add a stop-gap slippage term. Re-state family expectancy. | S-M | Live spreads 2-3 % vs 0.5 % assumed; MODELLED costs optimistic |
| 9 | Alert hygiene that hides real risk: one liquidity alert per leg (T-2002), a critical warning on buying a held/THIN idea (T-2001), late-alert marking (T-2007). | S each | 60/92 feed alerts were LIQUIDITY_WORSENED; ENTRY_DETECTED endorsed held trades |

Order of work for the next session: #1 and #2 first (smallest, largest loss reduction), then #4 (NIFTY expiry-week
trades), then #3. #5-#8 are research and modelling, done off-market.

## 5. Market rules relied on (primary sources)

- Option tick sizes Rs 0.05 / 0.01: NSE circular FAOP70382,
  https://nsearchives.nseindia.com/content/circulars/FAOP70382.pdf, and the NSE contract specifications,
  https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications (as cited in
  `mia/orchestrator/ideas/staged.py`, retrieved 16 Oct 2026 by the repo; not re-fetched in this review).
- Weekly index expiry limited to one benchmark index per exchange: SEBI circular SEBI/HO/MRD/TPD-1/P/CIR/2024/132
  (1 Oct 2024), "Measures to strengthen Equity Index Derivatives framework",
  https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html
  (**not re-fetched in this review, so verify before use**). The Tuesday expiry weekday from Sep 2025 is taken from the repo's
  `backtest.yaml modelled.expiry_weekday` and `market_schedule`, not verified here.
- Costs: `mia/config/costs.yaml` (Zerodha charges page and NSE circulars FATAX73524, FA73061, retrieved 9-25 Oct 2026).
- Recommendations #3, #4 and #6 rest on MIA data and option arithmetic, not on an exchange rule. Their thresholds are
  UNCALIBRATED and must be recorded as such in the settings registry.
