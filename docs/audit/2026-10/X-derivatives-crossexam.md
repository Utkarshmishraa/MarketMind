# X: Derivatives cross-examination (final adversarial convergence round, 6 Oct 2026)

Reviewer: derivatives reviewer (subagent of lead Claude), independent of W1-B / W1-D / W4. READ-ONLY. Code at c2a4309 via `git show`. Data read through the root pattern (`scripts/.tmp_X.sh`, deleted after use). Tools and outputs: `docs/audit/2026-10/tools/X-deriv/`.
Scope: C2 (option vehicle), C5, expert decisions D-001 (no carry), D-002 (index VWAP), D-003 (timings), Agent B's B-001/B-002/B-003, Agent D's D-001.

No new FOUNDATIONAL finding. One correction changes a recommended BUILD action (XD-002: do NOT adopt a pure trading-time theta model) and one reverses a rules-matrix item (XD-007: expiry instant for index options is the auction close, about 15:30, not 15:40).

## 0 Scope and method
1. Primary sources opened myself (not relayed from W4): Jones and Shemesh (2018) full text (J. Finance 73(2), PDF from http://faculty.marshall.usc.edu/Christopher-Jones/pdf/jones_shemesh_2018_jf.pdf, text extracted with pypdf). NSE/FAOP/74467 zip (circular plus CAS FAQ annexure; https://nsearchives.nseindia.com/content/circulars/FAOP74467.zip). NSE participant-wise OI CSV for 5 Oct 2026 (https://nsearchives.nseindia.com/content/nsccl/fao_participant_oi_05102026.csv). Zerodha Varsity, Open Interest chapter (https://zerodha.com/varsity/chapter/open-interest/).
2. Sources at SEARCH level only: Zerodha bulletin on SL-M orders being blocked for index options from 27 Sep 2021 (https://zerodha.com/marketintel/bulletin/305785/stop-loss-market-sl-m-orders-blocked-for-index-options). The NSE contract specification for the index option final settlement price ("closing price of the underlying index"): the NSE page is JavaScript-rendered and timed out, so this is UNVERIFIED in full text. Ni, Pearson and Poteshman (2005) JFE 78(1) 49-87, abstract only (https://ideas.repec.org/a/eee/jfinec/v78y2005i1p49-87.html).
3. Independent oracles that I wrote and ran:
   - `bs_carry_check.py`: my own Black-Scholes re-derivation of B-001, plus a weeknight comparison.
   - `otm_iv_decay.py`: REAL 1-minute premiums for 24 NIFTY weekly contracts (expiries 6 Oct and 13 Oct, 3 Sep to 5 Oct 2026). It uses a forward implied from put-call parity, so it needs no index spot. It inverts Black-76 IV, takes OTM legs only and only bars with volume > 0. It reports the flat-forward premium change over three kinds of interval (intraday 09:30 to 15:10, weeknight 15:10 to 09:30, non-trading) against calendar-time and trading-time predictions.
   - `tv_decay.py`: a model-free ATM time-value check (C + P - |F - K|). The usable sample is tiny because the strike band is 22450-22700 while the forward was about 23,300 for most of September.
   - `breakeven_move.py`: an independent breakeven-move calculation for B-003.
4. Limits that apply to every result below:
   - One month, two expiries and LTP closes (not mid prices).
   - Mostly OTM puts, with the forward far from the strike band.
   - Skew contamination when the forward moves (worst on 25 to 28 Sep, when the forward fell 338 points).
   - n = 6 to 54 per cell.

## 1 REFERENCE EXPECTATIONS (written before re-reading the audited claims)
- **Overnight cost to a buyer.** The cost of holding a long option over a non-trading interval is whatever drop in time value the market charges for that interval, net of the gap variance it delivers. A calendar-time BS model at constant IV charges every calendar hour equally. A trading-time model charges almost nothing for nights and weekends. Real markets sit between the two. French and Roll (1986) found that weekend variance is only slightly larger than one weekday's variance. Jones and Shemesh (2018) find that IVs nevertheless embed sizable weekend variance, so long options lose over nontrading periods. Which regime Indian weeklies follow is an empirical question, not something to assume.
- **What OI can tell you.** OI is net open contracts, and each contract has one long and one short. The standard Indian four-way table (Varsity) describes which side is adding or closing positions. It does not identify who is long or short. NSE does publish end-of-day long and short OI by participant category (Client/DII/FII/Pro), pooled over all index options.
- **Option stops.** A professional option buyer sizes the trade on the premium at risk, exits on underlying invalidation or on time, and treats a premium stop as a backstop. Exchange stop orders on options can only be stop-limit, because SL-M is blocked for index options. A gap can therefore skip the order entirely.
- **Index option settlement.** Index options are cash-settled on the closing value of the index on expiry day. After CAS, all NIFTY 50 constituents are CAS stocks, so the closing value comes from auction prices. The underlying's risk ends at the auction close, even though the options keep trading until 15:40.

## 2 Inspected / UNVERIFIED
Inspected:
- `staged.py` stop/targets (`stop = min(BS(spot - 0.44 ATR, entry T, entry IV), entry x 0.88)`)
- `insight_data/options.py:buildup`
- the `insight_data/signals.py` READING map
- `config/ideas.yaml` (stop_atr 0.44, min_risk_pct 12)
- B and D tools
- J-003/J-018/J-020

UNVERIFIED:
- NSE contract-specification text for final settlement (SEARCH only)
- any NIFTY futures minute history: only one 2.8 KB tick file exists (`market_minds/ticks/symbol=NIFTY_50__FUT/date=2026-10-06`), so the D-002 basis numbers below are analytical
- event-IV literature for India

## 3 Findings and verdicts

### Item 1: Expert D-001 "NO CARRY, INTRADAY ONLY". Verdict: AGREE (with the decision) WITH CORRECTION (to its evidence)
XD-001 | X | carry evidence | MEDIUM | The decision is right, but two of its supporting facts are misstated.

**(a) What Jones and Shemesh actually show (full text opened).**
- The sample is US equity options from OptionMetrics, January 1996 to August 2014, plus S&P 500 index options. The index evidence is strong for puts and weak for calls (p.3).
- The magnitude is about -0.5 to -0.86 percent per nontrading period on delta-hedged positions, relative to trading days. The unhedged put-call portfolio shows -0.76 vs -0.08 percent (p.10).
- The effect hurts long holders, i.e. buyers. It is "negative in each year of our 19-year sample" and it appears across maturities.
- It is not a study of Indian weeklies, and its per-weekend magnitude is two orders smaller than B-001's -27 to -32 percent. It supports the sign of the cost, not B-001's magnitude.
- Its mechanism (IV prices weekend variance that does not materialise) matches what I measured on NIFTY weeklies (see b).

**(b) B-001's -27 to -32 percent is a calendar-BS upper bound, not the real weekend loss.**
- I re-derived the figure exactly with my own BS (`bs_carry_check.out.txt`: -27.4 / -29.6 / -32.1 percent, unchanged at a 15:40 expiry instant).
- On real premiums (`otm_iv_decay.out.txt`), weekend/holiday flat-forward decay = 0.24 to 0.58 x calendar-BS:
  - Fri 25 Sep to Mon 28 Sep, 6 Oct expiry, OTM puts: -8 to +2 percent vs calendar -36 to -47 percent. Calendar IV jumped from 12-13.5 to 14.2-15.3.
  - Thu 1 Oct to Mon 5 Oct (Friday holiday), 13 Oct expiry: -9 to -18 percent vs calendar -18 to -28 percent.
  - Same interval, 6 Oct expiry (2 sessions left): -20 to -62 percent vs calendar -51 to -90 percent.
- Scaled to B-001's contract, the real weekend loss would be about -7 to -19 percent, and much larger in the last two sessions before expiry.

**(c) A single non-weekend night is NOT cheap.** This is the point the W4 note misses.
- On weeknights, real flat-forward decay is 1.1 to 1.4 x calendar-BS at almost unchanged calendar IV.
- That means -5 to -15 percent of an OTM weekly premium per night with the 6 Oct expiry, and -1 to -7 percent with the 13 Oct expiry (n = 48).
- My BS figure for an ITM-100 contract with 6 days to expiry is about -5 percent per weeknight.
- The market charges a full calendar night of theta for a gap whose direction MIA has no demonstrated edge on.

**(d) The comparison with the "12 percent stop floor" is misleading.** The 12 percent is a MINIMUM distance (`min(...)`). The real stop is BS(spot - 0.44 ATR), about 99 NIFTY points x delta 0.6, which is about 30 percent of a Rs 190 premium. Real weekend decay therefore consumes roughly a quarter to a half of the stop distance, and a weeknight 1/6 to 1/2 for OTM weeklies.

**Professional overnight uses, and whether MIA can use them:**
- **Event gaps.** A long option before a scheduled event buys IV that is expected to collapse after the event. That is a volatility trade, and MIA has no IV-forecast component (B-009: its IV percentile is contaminated by days-to-expiry).
- **Deep-ITM delta-one substitute.** This is defensible: time value is a small share of premium, so a night costs about 1-2 percent of premium. It is effectively a margin-free futures substitute. It already fits the expert's research spec (C2 next-weekly contract, C3 |delta| >= 0.6).
- **Calendar spreads.** These need a short front-month leg (margin, writing). That is a new product family, out of MIA's buy-only scope.
- None of these is an MIA family today, so "no carry" stands.

- EVIDENCE: the three tools listed in section 0, plus the JS PDF pages 3-10.
- ACTION: keep D-001. Relabel B-001's number as "MODELLED calendar-BS upper bound". Replace the evidence sentence with the real-data ranges above. Add the weeknight figure to the card rationale.
- CONFIDENCE: high on direction; medium on magnitude (one month, two expiries).
- STATUS: VERIFIED (direction); NEEDS-SECOND-PASS (magnitudes on 20 or more sessions with mid quotes).

### Item 2: B-002 (intraday decay 2-13x calendar BS) and B-003 (sub-10-point moves lose 60-90 percent net)
XD-002 | X | theta model | HIGH (because it would steer a BUILD the wrong way) | B-002: verdict DISAGREE with the generalisation and with the recommended trading-time model.

**What my measurement shows.**
- Over full sessions (09:30 to 15:10, n = 66), real flat-forward decay is 0.9 to 1.9 x calendar-BS. A trading-time model with the same total variance predicts 3 to 6 times too much intraday decay. For example, with the 6 Oct expiry the real figure was -4.2 percent (mean; median -9.8), calendar-BS -4.8 percent and trading-time -21.6 percent.
- Overnight, the same trading-time model predicts 4 to 12 times too little decay.
- NIFTY weeklies in this sample are priced roughly on calendar time on weekdays, with a discount on weekends.

**Why B's result likely differs.**
1. B's "flat spot" filter (|dS| <= 3 points over 60-120 minutes) selects quiet windows. In quiet windows realised variance is low and IV drifts down, so the filter biases decay upward.
2. B used index spot, which is frozen from 15:15 (RV-003), in windows ending as late as 15:25.
3. B's sample is ITM 0-100 at one expiry, n = 5-33 per cell, with overlapping windows.

Intraday seasonality (a morning IV premium that bleeds by midday) can produce 2-13x over specific 60-120 minute windows. It does not justify a trading-time clock.

- ACTION: replace B-002's recommendation with an empirical decay curve per days-to-expiry and per interval type (intraday / weeknight / weekend), estimated from archived chains. Do NOT switch production to a 375-minute trading clock. That clock would understate overnight cost and overstate intraday cost.
- CONFIDENCE: medium.
- STATUS: OPEN (sample).

XD-003 | X | breakeven | OBSERVATION | B-003: verdict AGREE WITH CORRECTION.

**Breakeven move (independent calculation, `breakeven_move.out.txt`).** For ITM 50-point weeklies, 1 lot:
- 3.4 to 7.1 NIFTY points with B's 0.5 percent per side modelled spread
- 2.1 to 5.8 points with a 1-tick spread

The breakeven is dominated by fixed costs: Rs 40 brokerage, about Rs 0.62 per unit, plus the spread. Theta over 15-120 minutes is only Rs 0.2-2.7 per unit. A 60-90 percent net-loss share in the 0-10 point bucket is therefore expected arithmetic, not evidence of fast theta.

**Two corrections to B-003.**
1. LTP-to-LTP "gross" already contains random bid-ask bounce, so adding a 0.5 percent per side spread partly double-counts it. The magnitudes are an upper bound.
2. The finding is a cost and minimum-move statement. The card should show a breakeven move of about 4-7 points, which is much smaller than T1 (0.28 ATR, about 60 points). The finding does not bite on T1 exits, only on time/NEITHER exits.

### Item 3: Stop "at x percent of premium" for option buyers. Verdict: AGREE WITH CORRECTION (the design is a hybrid, not a pure premium stop)
XD-004 | X | stop design | MEDIUM | The system does not use a fixed premium-percent stop.

**How the stop is actually built** (`staged.py`, `ideas.yaml` stop_atr 0.44 / min_risk_pct 12):
- The stop is the underlying invalidation (spot -/+ 0.44 ATR) priced into premium at entry IV and entry time. The 12 percent only enforces a minimum width.
- It is monitored on premium bars, so the exit fires on premium.

**Defects:**
1. Because the stop is priced at entry time, decay alone moves the premium toward the stop. The premium stop then fires before the underlying invalidation, by a small amount intraday (theta about Rs 1-3 vs a Rs 50-60 stop distance) and by a large amount over any night (item 1c).
2. An IV drop of 1-2 points has the same effect.
3. Live execution of a premium stop on Kite can only be a stop-limit order, because SL-M is blocked for index options since 27 Sep 2021 (Zerodha bulletin, SEARCH). On a gap the order can stay unfilled. That is worse than the "fill at stop" assumption B-012 already flags as optimistic.

**Reference practice.** Risk is sized on premium at risk. The thesis exit is a closed bar beyond the underlying invalidation, plus a time stop, plus a wider catastrophic premium backstop.

- ACTION (decision item): exit when a 5-minute bar closes beyond the underlying invalidation. Keep a premium backstop set at the premium the model expects at that invalidation after expected decay to the planned exit. Model stop fills at min(stop, open), and as "not filled" on a gap through the limit.
- CONFIDENCE: medium (practice sources are textbook/broker, not peer-reviewed).
- STATUS: OPEN.

### Item 4: Agent D's D-001 buildup circularity and "writer pressure is unobservable"
XD-005 | X | OI semantics | (no new severity) | Circularity: verdict AGREE WITH CORRECTION.

**The implementation is the standard table.**
- `options.buildup`: price up + OI up = LONG_BUILDUP; price down + OI up = SHORT_BUILDUP; price up + OI down = SHORT_COVERING; price down + OI down = LONG_UNWINDING. This is identical to Varsity's table (opened).
- READING maps CE LONG_BUILDUP/SHORT_COVERING to +1 and PE SHORT_BUILDUP/LONG_UNWINDING to +1. This is the common Indian convention.

**The circularity is therefore a property of the standard table, not an artifact of D's test or a coding error.** Under that table, the direction is always the sign of the PREMIUM change. OI only chooses between "fresh positions" (buildup) and "closing positions" (covering/unwinding).

**What the system throws away.** That strength distinction is the only information OI adds. Varsity frames covering moves as positions being closed, not fresh conviction. The system maps both to the same ±1 and keeps OI only as an |dOI| x LTP weight.

**Correction to D's construction.** D's truth table substitutes the sign of the spot move for the sign of the premium (CE follows spot, PE opposes it). The production classifier uses the premium change versus the previous close. These diverge whenever theta or IV dominates. On a flat or quiet day, CE and PE premiums both fall, so CE reads bearish and PE reads bullish, and the result is noise (D's own section B and D-002). The precise statement is "direction = sign of the premium change; this equals the spot direction only when delta dominates theta and vega". The circularity conclusion and the double counting with price-trend votes stand.

XD-006 | X | observability | LOW | "Writer pressure unobservable": verdict AGREE WITH CORRECTION.
- From Kite per-strike OI, intraday, the claim is correct: OI is net, and buyer and seller are indistinguishable.
- NSE does publish end-of-day participant-wise OI with long and short legs for index calls and puts by Client/DII/FII/Pro. I opened the 5 Oct 2026 file. For example, FII index call long 616,526 vs short 982,257; Client index put long 3,280,301 vs short 3,915,398.
- So end-of-day category-level option writing IS observable. It is pooled over all index options, though: no strike, no expiry and no underlying split. It cannot support "call writers defend strike X".
- Recommend rewording to "not observable per strike or intraday; NSE publishes end-of-day category totals only".

C5 (folklore): AGREE WITH CORRECTION.
- "High call OI = resistance" as a standalone forecast stays unsupported.
- Expiry-day pinning is documented. Ni, Pearson and Poteshman (2005, JFE, abstract) find US optionable stocks cluster at strikes on expiration dates, with returns altered by at least 16.5 basis points. This is a narrow expiry-day effect from hedge rebalancing and manipulation. It does not validate max pain as a multi-day directional target.
- The confluence/certainty conclusion stands.

### Item 5: Index futures VWAP proxy (expert D-002). Verdict: AGREE WITH CORRECTION
XD-008 | X | index VWAP | MEDIUM

**1. Look-ahead in the rollover rule.** "Switch from the day on which next-month volume exceeds near-month volume" cannot be evaluated at 09:15 on that day. It must use the PREVIOUS session's volumes, or a fixed calendar rule such as N trading days before the last-Tuesday expiry. As written, a replay would use same-day totals.

**2. Basis.** Futures VWAP vs futures LTP is basis-neutral within a session, except for intraday basis drift. Carry decay is about S x (r - q)/365, roughly 3-4 NIFTY points per day at 22,500, plus a few points of futures mispricing noise. The existing hybrid (index price weighted by futures 1-minute volume, `signal_engine/service.py:620-631`) differs from basis-adjusted futures VWAP only by the covariance of basis and volume, a few points.

The expert calls the hybrid "not the VWAP of anything". That is formally true but practically an unbiased spot-level proxy. Both are acceptable if labelled.

The hybrid becomes wrong after 15:15: the index is frozen while futures volume continues, so the frozen price gets weighted. Excluding bars from 15:15 on is required, which agrees with the expert.

**3. Lot size.** Kite futures volume is in units (quantity), so lot-size revisions do not distort VWAP. Never mix two contracts in one session's VWAP.

**4. Expiry day of the futures.** Near-month volume collapses and the price converges to the CAS-based index close. Do not use expiry-day near-month VWAP for decisions after the switch rule.

The dataset holds only one futures day, so the basis effect is CANNOT VERIFY empirically. It is analytical only.

### Item 6: Timings (expert D-003): F&O to 15:40, settlement and the 15:15 exit. Verdict: AGREE WITH CORRECTION
XD-007 | X | expiry instant | LOW | RULES-VERIFICATION RV-007/R-14 ("expiry instant 15:30 is OUTDATED, use 15:40") is wrong for index options.

**Settlement mechanics.**
- Final settlement uses the index closing value (NSE contract spec, SEARCH).
- After CAS, every NIFTY 50 constituent closes at its auction price. The auction book closes randomly in the last 2 minutes before 15:30, and matching runs 15:30-15:35 (W4 table, P2).
- Options trade until 15:40 (FAOP/74467 FAQ, opened: "extended until 3:40 PM ... both index and stock derivatives").
- The underlying uncertainty therefore resolves at about 15:28-15:30. Between 15:35 and 15:40 the settlement value is known and the option should trade at intrinsic.
- The variance clock should end at about 15:30 for index options on expiry day. Today's 15:30 is approximately right, and 15:40 would add about 10 minutes of fictitious variance.

**"Average of the last 30 minutes" is outdated.**
- Before CAS, the index close was built from constituents' closing prices, each a VWAP of the last 30 minutes. The settlement was effectively a basket VWAP.
- Under CAS it is an auction point price, within ±3 percent of the 15:00-15:15 VWAP reference. So expiry-day settlement is no longer averaged, and pin/auction risk is higher for anyone holding into the close.
- The F&O DAILY close (futures settlement) remains the VWAP of 15:10-15:40 (FAOP/74467 FAQ 56, opened).

**Consequences for the 15:15 exit rule, which is consistent and correct:**
- It precedes the spot freeze (15:15), the CAS auction and the broker's MIS square-off (15:26).
- It avoids exercise STT (0.15 percent of intrinsic on held ITM options).
- It avoids auction settlement risk on expiry day.
- Liquidity is not the constraint, because options trade to 15:40.
- The labeller and tracker must still accept option fills from 15:15 to 15:40 (RV-005).

### C2 (option vehicle): AGREE WITH CORRECTION
"No strategy has demonstrated positive after-cost expectancy" stands. But "the loss is mostly gross" is partly a product of the 2-session horizon priced with calendar BS at constant IV:
- J-020 (66 sessions) shows that with the live same-session exit, gross R is about 0 (-0.044 to +0.041) and net R is -0.07 to -0.14. In that setting the loss is costs plus no edge.
- J-018's 10-year result used the 2-session horizon. Its gross losses include modelled overnight/weekend decay. My data says calendar-BS overstates weekend decay by 2-4x but roughly matches weeknight decay.
- J-018 also uses MODELLED stock premiums (IV proxy = realised vol x 1.15), so its gross figure is model-dependent.

Required: re-run J-018 with horizon 1 (the live policy) before stating "mostly gross" for the 10-year window.

## 4 Cross-examination questions
- Would 20 or more sessions of archived mid quotes, across several expiries and with ATM strikes in band, overturn the weekend ratio of 0.24-0.58 and the weeknight ratio of 1.1-1.4? If weekend decay matched calendar BS, B-001's magnitude would stand.
- Would a horizon-1 rerun of J-018 show gross R of about 0 over 10 years? If gross stays clearly negative, C2's "mostly gross" stands.
- Does a written NSE spec or circular define the post-CAS index option final settlement price differently from the CAS index close? If so, XD-007 changes.

## 5 Component trust table
| component | purpose | implementation | reference principle | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Carry policy (D-001) | intraday vs overnight | validation.yaml:47, early_exit.yaml:44 | JS 2018; real decay ratios | XD-001 oracles | none | none | overnight theta 5-15 % per weeknight on OTM weeklies; weekend 0.24-0.58 x cal-BS | HIGH | T3 (direction) | keep NO CARRY; fix evidence wording |
| Theta model | premium levels, guide | staged.py:291-305, option_guide.py:29 | empirical per interval | XD-002 | none | partial | trading clock would mis-state overnight cost | MEDIUM | T2 | empirical decay curve; not 375-min clock |
| Premium stop | exit | staged.py stop, lifecycle.py | underlying invalidation + backstop | XD-004 | none | yes | decay/IV-triggered stops; stop-limit gap non-fill | MEDIUM | T2 | underlying-close exit + backstop |
| OI build-up | positioning | options.buildup, signals READING | Varsity table | XD-005 | D tools | no | premium-sign restatement | HIGH (D-001) | T3 | demote; keep strength label only |
| Writer pressure | positioning | options.analytics | NSE participant OI | XD-006 | none | no | over-claim | LOW | T3 | reword; optional EOD participant data |
| Index VWAP proxy | filter | service.py:620-631 | futures VWAP | XD-008 | none | no | rollover look-ahead; frozen spot after 15:15 | MEDIUM | T2 | previous-day rollover rule |
| Expiry instant | pricing | 7 sites (R-14) | CAS close ~15:30 | XD-007 | none | n/a | +10 min variance if moved to 15:40 | LOW | T3 | keep 15:30 for index options |
