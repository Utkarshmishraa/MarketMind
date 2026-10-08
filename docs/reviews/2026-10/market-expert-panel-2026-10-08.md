# Market expert panel, 8 Oct 2026: overnight carry, risk per trade, the CONVERTED rule, F&O alert volume

Status: REVIEW (advice only). Nothing in code or config was changed by this review.
Written by Claude playing four roles separately, then reconciling them:
- **(1) Derivatives practitioner ("Deriv")**: NSE index and stock options, Kite, Zerodha products.
- **(2) Risk manager ("RM")**: position size, daily loss, drawdown.
- **(3) Behavioural-finance specialist ("Behav")**: trading psychology, alert design.
- **(4) Quantitative researcher ("Quant")**: evidence, backtests, multiple testing.

Rules applied (CLAUDE.md, docs/PROCESS.md, D-004):
- Every market rule or claim below has a source in section 1 with its URL and the date it was checked.
- The user's statements (today's trade figures, the PETRONET example, the 8 Oct decisions) are information. They are not evidence.
- Claims without a primary or reputable source are marked UNVERIFIED.
- D-006 holds throughout: personal limits are ADVISORY and are never gates.

Repository facts read for this review:
- `CLAUDE.md`
- `docs/audit/2026-10/DECISION-LEDGER.md`: D-001 and the 6 Oct derivatives note
- `docs/designs/T-400-risk-and-sizing.md` and `docs/reviews/2026-10/T-400-risk-review.md`
- `mia/config/ideas.yaml`: `notifications.fno_count_limits: false`, `staged`, `options`, `equity.flash`, `equity.short_term`, `convert_on_flash_stop: true`
- `mia/config/risk.yaml`, `mia/config/risk_budget.yaml` (`risk_pct: 2.0`, `daily_limit_r: 3`)
- `mia/config/guardrails.yaml`: `enabled: false`, `trades_per_day: 5`, `cooldown_after_loss_minutes: 30`
- `mia/config/session_schedule.yaml`, `mia/config/validation.yaml`
- `mia/orchestrator/ideas/lifecycle.py`: `step_equity`, `close_session_equity`
- `mia/orchestrator/ideas/equity.py`: `short_term_levels`
- `mia/orchestrator/ideas/messages.py`: CONVERTED wording
- `docs/audit/2026-10/RULES-VERIFICATION.md`

---

## 1. Sources

How each source was checked:
- **OPENED**: the panel read the primary text today.
- **SEARCH**: the abstract or summary was confirmed through a search today, but the full text was not opened.
- **REPO**: the source was verified earlier in this repository on the date shown, and the panel did not reopen it today.

| Key | Source | URL | Checked | How | Used for |
|---|---|---|---|---|---|
| E1 | NSE/FAOP/74467 (29 May 2026): CAS, changes to equity-derivatives trading modalities | https://nsearchives.nseindia.com/content/circulars/FAOP74467.zip | 6 Oct 2026 | REPO (W4 P1, OPENED) | F&O continuous trading 09:15-15:40 from 3 Aug 2026 |
| E2 | NSE/CMTR/74466 (29 May 2026) with FAQ: CAS trading modalities | https://nsearchives.nseindia.com/content/circulars/CMTR74466.zip | 6 Oct 2026 | REPO (W4 P2, OPENED) | stocks with derivatives: continuous to 15:15, closing auction 15:15-15:35 |
| E3 | NSE/CMTR/73362 (18 Mar 2026): CAS SOP, section 6.5 | https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf | 6 Oct 2026 | REPO (W4 P3, OPENED) | published index is frozen 15:15-15:35 (uses CTS LTPs) |
| E4 | Broker relays of the 30 May 2026 NSE circular (Tribune, 5paisa, Anand Rathi) | https://www.tribuneindia.com/news/business/nse-revises-fo-trading-hours-from-aug-3-market-close-extended-to-340-pm/ | 8 Oct 2026 | SEARCH (secondary) | cross-check: F&O close 15:40 from 3 Aug 2026, trade modification to 16:15 |
| Z1 | Zerodha, intraday auto square-off timings | https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings | 8 Oct 2026 | OPENED | F&O MIS 15:26, CAS stocks 15:12, non-CAS stocks 15:25. The page says it may change with volatility. Rs 50 + 18% GST per auto-squared order. The client is responsible for squaring off |
| S1 | SEBI study, FY25-FY26 profitability of individual EDS traders (20 Aug 2026) | https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf | 8 Oct 2026 | OPENED (pdftotext) | see the facts below this table |
| S2 | SEBI PR 37/2024 (23 Sep 2024), FY22-FY24 | https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html | 8 Oct 2026 | OPENED (headline only) | 93% lost over FY22-FY24; aggregate losses above Rs 1.8 lakh crore |
| S3 | SEBI study, intraday traders in the equity cash segment (24 Jul 2024), as reported by Business Standard | https://www.business-standard.com/markets/news/over-70-intra-day-traders-incur-losses-during-fy23-reveals-sebi-study-124072401110_1.html | 8 Oct 2026 | SEARCH (press relay; SEBI PDF not opened) | over 70% of intraday cash traders lost in FY23; 80% lost among those with more than 500 trades a year; trading costs were another 57% of losses for loss-makers. UNVERIFIED against the SEBI PDF |
| L2 | Tharp newsletter #553 (guest article, D. Witkin): "never risk more than 2%" | https://vantharpinstitute.com//Tharps-Thoughts/Weekly_553_Nov_22_2011.htm | 8 Oct 2026 | REPO (T-400 review) | 2% is a ceiling, not a target |
| L3 | Original Turtle Trading Rules (third-party mirror) | https://tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf | 8 Oct 2026 | REPO (T-400 review) | 1 unit = 1% of equity per N; at most 2% risk per trade; stops at 2N, set at entry |
| L5 | MacLean, Thorp and Ziemba, "Good and bad properties of the Kelly criterion" (2010) | https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf | 8 Oct 2026 | REPO (T-400) | cut the bet when the edge is estimated with error |
| L7 | Schilling, "The longest run of heads", Math Horizons (1994) | https://www.csun.edu/%7Ehcmth031/LongRunPredictions.pdf | 8 Oct 2026 | REPO (T-400) | expected longest run ≈ log base 1/q of n·p |
| L13 | Topstep, "The value of setting a daily loss limit" (20 Mar 2026). Practitioner, not research | https://topstepbrokerage.com/blog/the-value-of-setting-a-daily-loss-limit | 8 Oct 2026 | OPENED | calls 1% of the account a common daily limit; stop for the day to avoid emotional, impulsive decisions |
| L14 | Kaminski and Lo (2014), "When do stop-loss rules stop losses?", J. Financial Markets 18 | https://dspace.mit.edu/handle/1721.1/114876 | 5 Oct 2026 | REPO (abstract) | stops add value only when returns show momentum; under a random walk they lower the expected return |
| B1 | Barber and Odean (2000), "Trading is hazardous to your wealth", J. Finance 55(2) | https://ideas.repec.org/a/bla/jfinan/v55y2000i2p773-806.html | 8 Oct 2026 | SEARCH (abstract) | the households that trade most earned 11.4% a year against 17.9% for the market; overconfidence |
| B2 | Barber, Lee, Liu and Odean, "The cross-section of speculator skill: evidence from day trading", J. Financial Markets 18 (2014) | https://ideas.repec.org/a/eee/finmar/v18y2014icp1-24.html | 8 Oct 2026 | SEARCH (abstract) | fewer than 1% of day traders earn predictable abnormal returns net of fees |
| B3 | Coval and Shumway (2005), "Do behavioral biases affect prices?", J. Finance 60(1) | https://ideas.repec.org/a/bla/jfinan/v60y2005i1p1-34.html | 8 Oct 2026 | SEARCH (abstract and CFA digest) | CBOT traders with morning losses trade more and larger in the afternoon (loss aversion, break-even seeking) |
| B4 | Odean (1998), "Are investors reluctant to realize their losses?", J. Finance 53(5) | https://doi.org/10.1111/0022-1082.00072 | 8 Oct 2026 | SEARCH (abstract) | disposition effect: losers are held too long, and this is not justified by later returns |
| B5 | Thaler and Johnson (1990), "Gambling with the house money and trying to break even", Management Science 36(6) | https://ideas.repec.org/a/inm/ormnsc/v36y1990i6p643-660.html | 8 Oct 2026 | SEARCH (abstract) | break-even effect after losses; house-money effect after gains |
| B6 | Locke and Mann (2005), "Professional trader discipline and trade disposition", J. Financial Economics 76(2) | https://ideas.repec.org/a/eee/jfinec/v76y2005i2p401-444.html | 8 Oct 2026 | SEARCH (abstract) | professionals also hold losers longer; relative discipline predicts later success |
| A1 | The Joint Commission, Sentinel Event Alert 50, medical device alarm safety (8 Apr 2013) | https://www.jointcommission.org/resources/sentinel-event/sentinel-event-alert-newsletters/sentinel-event-alert-issue-50-medical-device-alarm-safety-in-hospitals/ | 8 Oct 2026 | SEARCH (quoted by several outlets; the TJC page was not opened) | an estimated 85-99% of alarm signals need no intervention, which leads to desensitisation and alarms being turned off |
| A2 | Ancker et al. (2017), "Effects of workload, work complexity, and repeated alerts on alert fatigue in a clinical decision support system", BMC Med Inform Decis Mak 17:36 | https://pmc.ncbi.nlm.nih.gov/articles/PMC5387195/ | 8 Oct 2026 | SEARCH (abstract) | acceptance fell about 30% for each extra reminder per encounter, and about 10% for each 5-point rise in repeated reminders |
| Q1 | Harvey, Liu and Zhu (2016), "…and the cross-section of expected returns", Rev. Financial Studies 29(1) | https://www.nber.org/papers/w20592 | 8 Oct 2026 | SEARCH (abstract) | after heavy data mining, a new finding needs t > 3.0 |
| Q2 | Bailey and López de Prado (2014), "The deflated Sharpe ratio", J. Portfolio Management 40(5) | https://papers.ssrn.com/abstract=2460551 | 8 Oct 2026 | SEARCH (abstract) | correct for selection bias across the many variants tried |
| J1 | Jones and Shemesh (2018), "Option mispricing around nontrading periods", J. Finance 73(2) | https://ideas.repec.org/a/bla/jfinan/v73y2018i2p861-900.html | 8 Oct 2026 | OPENED (abstract); full text REPO (X-derivatives-crossexam, 6 Oct) | option returns are significantly lower over non-trading periods, mainly weekends (US options) |

Facts used from S1 (OPENED today):
- 87.7% of individuals lost money in FY26, against 90.9% in FY25.
- The loss rate was 87.7% in options and 66.0% in futures.
- The average loss per person was Rs 1.17 lakh. Among loss-makers only, the average loss was Rs 1.47 lakh.
- 82.1% were loss-makers before costs and 87.7% after costs.
- Individuals paid about Rs 25,000 crore in transaction costs in each of FY25 and FY26.
- The study cites international evidence: Chague et al. (Brazil), where 97% of those who day-traded for more than 300 days lost money, and Ryu (2012, KOSPI 200), where more frequent and intensive trading went with poorer outcomes.

What the panel could not find:
- No exchange or regulator publishes a per-trade risk percentage, a daily stop, a trades-per-day number or a rule about widening a stop. All of these are practitioner convention.
- The common saying "never move a stop away from the market" was not found in a primary or peer-reviewed source. Where this report relies on it, it is marked **UNVERIFIED (practitioner consensus)**, and the recommendation rests on the logic and literature in Q3 instead.

**Figures supplied by the user** (information only):
- Base Rs 1,00,259 (Kite start-of-day cash), so 1R = Rs 2,005.
- Today: 32 option entries, 14 wins and 19 losses, gross +Rs 12,737, charges Rs 4,817, net +Rs 7,920.
- One open NRML trade risks 1.63R and was entered after 14:45.
- 144 engine option entry setups today.
- PETRONET example: flash stop Rs 288.80, breached at -3.15%; new stop Rs 278.25; new target Rs 302.75.

**Data note:** 14 + 19 = 33, not 32. Either one entry had two exits (a partial exit) or the counts come from different bases (entries against closed round-trips). The Personal trades page should say which basis each count uses.

---

## Q1. D-001: overnight carry for option ideas and paper ideas

### Deriv
- **Timings (corrects the question).** Since 3 Aug 2026 the F&O segment trades continuously until **15:40**, not 15:30 [E1, E4].
- In the same window:
  - Stock underlyings stop continuous trading at **15:15** and go into the closing auction until 15:35 [E2].
  - The published index is **frozen from 15:15 to 15:35** [E3].
  - Zerodha auto-squares F&O MIS at **15:26**, charging Rs 50 + GST per order [Z1].
- So between 15:15 and 15:40 an option trades against an underlying whose displayed price is stale (index) or in auction (stock).
- Spot-based levels, deltas and stops are unreliable after 15:15. MIS positions are taken out at 15:26 anyway.
- **15:15 is the correct plan exit.** 15:30 and 15:40 are not.
- The repository already encodes this:
  - `early_exit.yaml last_exit_ist: "15:15"`;
  - `session_schedule.yaml` INDEX `frozen: ["15:15","15:35"]`;
  - the index option expiry instant stays at 15:30 (XD-007).
- **Carry.** Overnight, a bought option loses theta, and it can gap through its stop because SL orders do not work while the market is shut.
- Weekend decay for buyers is real but smaller than Black-Scholes calendar time suggests. The repository cross-exam measured 0.24-0.58 of the modelled decay [J1; REPO]. Weeknights cost about 5-15% of an OTM weekly premium (REPO X-deriv).
- Index options are cash-settled. Stock options are physically settled at expiry, so a carried stock option near expiry adds delivery risk. `exit_days_before_expiry: 2` covers this.

### RM
- A stop cannot cap an overnight loss. The worst case of a carried long option is the premium paid, and that is often several R.
- Example: a premium stop at 17.5% (`min_risk_pct`) means a full loss of premium = 1/0.175 ≈ **5.7R**.
- With 1R fixed from start-of-day cash, an overnight hold leaves the position outside the daily budget (the next day's base is new).
- Intraday-only keeps "R" an honest unit.

### Behav
- Carrying a loser "because conviction is high" is the classic disposition and break-even pattern [B4, B5].
- "Conviction" has no calibrated measure in the system (D-009).
- If the system allowed carry, the rule would be applied mostly to losing positions, because winners hit their targets earlier.

### Quant
- No option family has a measured edge even intraday: the backtest gate is in shadow mode, and every family is UNPROVEN.
- A carry rule adds a second untested dimension.
- **Finding in the repository:** `validation.yaml labelling.horizon_sessions: 2` still lets an outcome run into the next session. That contradicts the D-001 expert recommendation to label at the 15:15 exit on the entry day.
- So recorded outcomes may include overnight paths. Any measured hit rate then mixes intraday and carry results.

### Reconciled recommendation
1. **Confirm D-001: intraday only** for option ideas, paper option ideas and their outcomes.
   - Outcome and paper exit = the **15:15 IST plan exit** on the entry day.
   - The labelling horizon = the entry session only, so `horizon_sessions: 2` must change to the entry session. This is a code/config ticket for the lead.
   - No new option entry after 14:45 (already `risk.yaml`).
2. **Keep the carry rule SHADOW-only**, as already recorded:
   - no weekends or holidays;
   - at least 5 trading days to expiry;
   - delta at least 0.6;
   - IV percentile at most 80;
   - no events;
   - already +1R.
   - It becomes eligible only after a point-in-time replay of at least 200 trades with t ≥ 3 [Q1].
3. **Scope.** D-001 covers OPTION ideas.
   - Equity Flash and Short Term ideas are POSITIONAL by design (labels in `lifecycle.py HORIZONS`).
   - The ledger should say so explicitly, so that nobody reads D-001 as "the system has no positional ideas".
   - See Q3 for how this interacts with CONVERTED.
4. **Card wording.** Use: "INTRADAY plan: exit by 15:15 (index frozen and stocks in closing auction from 15:15; Zerodha MIS square-off 15:26). Not meant to be held overnight."

**Risks.**
- Exiting at 15:15 gives up any move from 15:15 to 15:40. That is accepted, because prices in that window cannot be checked against a live underlying.
- If Zerodha changes the square-off time, Z1 must be re-read. The page says it can vary.

**Measure to revisit.**
- For every idea still open at 15:15, store the counterfactual carry outcome: next-day open, and next-day 15:15 value, net of costs.
- Split it by weeknight against pre-weekend or pre-holiday.
- Count how often the next open is beyond the stop (gap-through-stop rate).
- Revisit D-001 only when the shadow carry rule has at least 200 trades and t ≥ 3 after costs.

---

## Q2. Risk per trade, daily loss budget and trades per day

### Arithmetic (base Rs 1,00,259, user figures)

| Setting | 1R | Daily budget at 3R | 6 losses in a row (fixed 1R, before costs) | 15 losses in a row |
|---|---|---|---|---|
| 2% (user) | Rs 2,005 | Rs 6,015 = 6.0% of base | 12.0% | 30.0% |
| 1% | Rs 1,003 | Rs 3,008 = 3.0% | 6.0% | 15.0% |
| 0.5% | Rs 501 | Rs 1,504 = 1.5% | 3.0% | 7.5% |

**Why 15 losses.** At today's loss rate (q = 19/33 ≈ 0.58) and about 30 trades a day for 250 days (n ≈ 7,500), the expected longest losing run is about 15. Formula: log base 1/q of n(1 − q) ≈ ln(3,180) / ln(1.74) ≈ 14.6 [L7; independent trials assumed].

**Within one day of 33 trades**, the expected longest run is about 5.

**Costs today.**
- Rs 4,817 is 37.8% of gross, or about Rs 150 per entry.
- That is 2.4R a day at 2%, and 4.8% of the base in one day.
- At this trade rate, costs would equal the whole base in about 21 sessions. Only a persistent gross edge pays for that.
- This matches S1: costs turn 82.1% gross loss-makers into 87.7% net loss-makers.

### RM
- **2% is a ceiling, not a recommendation**:
  - L2 is a guest article that says "never more than 2%".
  - The Turtle rules use 1% per unit and at most 2% per trade [L3].
  - With an unproven edge the bet should be cut, not raised [L5].
- With no measured personal edge yet (D-009: no calibrated evidence), **0.5-1% per trade** is the range the cited practice supports. That matches `risk_budget.yaml recommended.risk_pct [0.5, 1.0]`.
- **Daily budget.** The only practitioner source calls 1% of the account a common daily limit [L13].
- At 1% per trade, the usual practitioner "2-3R a day" is 2-3% of the base. At 2% per trade, 3R is 6%. Because the budget is `daily_limit_r × 1R`, raising the risk % silently doubles the daily budget.
- The budget should be shown **as a percentage of the base as well as in R**, as T-400 review should-fix 6 already asks.
- **The open NRML at 1.63R entered after 14:45 breaks three things at once**:
  - it risks more than 1R;
  - it was entered after the system's last-entry time of 14:45;
  - NRML can be carried, so it falls under the overnight exposure from Q1.
- This is the user's own trade and their decision. The system should show all three facts plainly, never block anything, and add "stop not active overnight; gap risk" if the position is still open at 15:15.

### Behav
- 32 entries in a day is very high activity. The evidence on frequency is one-directional:
  - the most active households underperform [B1];
  - fewer than 1% of day traders show persistent skill [B2];
  - SEBI reports 80% loss-makers among intraday cash traders with more than 500 trades a year [S3, press relay];
  - SEBI's own FY26 study cites "more frequent and intensive trading was associated with poorer outcomes" [S1 citing Ryu 2012].
- **The pattern to watch is not the count itself.** It is what happens after a loss:
  - traders with morning losses trade more and larger in the afternoon [B3];
  - after losses, chances to break even become especially attractive [B5].
- A 1.63R entry late in the session is exactly that pattern. Whether it applies today cannot be known from one day. It should be measured (below).
- A **net positive day is not evidence of skill**. Behavioural research also finds risk-seeking after gains ("house money", B5).
- **Prominence of advisory breaches:**
  - make them visible and persistent, but not modal and not noisy;
  - repeated pop-ups get ignored [A2];
  - one clear, factual line at the moment of decision works better than many warnings.

### Quant
- One session, 33 outcomes and a gross win rate of 42% cannot estimate an edge. Its standard error is about ±8.6 percentage points. Expectancy needs the R-multiple distribution, not the P&L of one day.
- Kelly is undefined until expectancy is estimated with a confidence interval. Until then, the fractional Kelly shown should be 0 (`risk_budget.yaml` already does this when the edge is not positive).
- No trades-per-day number has a primary source. The honest method is to **measure the user's own decay**: net expectancy per trade by the trade's sequence number in the day, and after a loss against after a win.

### Reconciled recommendation (advisory only, D-006)
1. **Risk per trade: recommend 1%** (₹1,003 today), within 0.5-1%, until at least 100 of the user's tracked trades show positive net expectancy with the lower 95% bound above 0.
   - The user's 2% stays their setting.
   - The display reads: "your setting 2% = ₹2,005 (recommended 0.5-1%: L2, L3, L5)".
2. **Daily loss budget: recommend 3% of the base or less** (3R at 1%, or 1.5R at 2%), and show it in both R and percent.
   - **Count realised net loss plus open risk to the stops** (T-400 M1/M7 already require this).
   - L13's 1% is the conservative end. Show it beside the user's setting.
3. **Trades per day: no fixed number from the system.** Instead:
   - an advisory chip from trade 6 onwards ("trade 12 today");
   - the user's own measured expectancy for trades after #5, once n ≥ 30 in that bucket;
   - a cooldown note within 30 minutes after a loss.
   - This needs `guardrails.yaml enabled: true`, which is the user's decision (D-006 default OFF).
4. **How to show breaches** (never a gate, never a modal, never a sound on repeat):
   - A **persistent header strip** on Desk and Personal trades: "Day: −1.4R of 3R (−2.8% of base) · 32 trades · costs ₹4,817 (2.4R)". Amber at 2/3 of the budget, red when it is used up.
   - **One notification a day** when the daily budget is used up. It is a CRITICAL notice with no repeat.
   - **Per-trade chips** at entry: "risk 1.63R (above your 1R)", "entered 14:52, after the plan's 14:45 last entry", "NRML: may carry overnight".
   - **A 15:15 notice** for any personal position still open: "Plan exit time; index frozen from 15:15; MIS square-off 15:26."
   - **Costs as R** in every daily summary (today 2.4R). In this account, costs are the largest steady drag.

**Risks.**
- Advisory warnings can be ignored. That is accepted by design (D-006).
- Too many warnings make all of them ignored [A1, A2], so there is one strip, one daily critical notice and chips, and no repeated sounds.

**Measure to revisit.**
- Net expectancy in R with a 95% CI:
  - by trade sequence number in the day (1-5, 6-15, 16+);
  - within 30 minutes after a loss against otherwise;
  - before and after 14:45;
  - MIS against NRML;
  - for trades opened when the daily budget was over 2/3 used.
- Costs as a share of gross.
- Days the daily budget was used up.
- Maximum drawdown in R against the expected-run arithmetic above.

---

## Q3. The CONVERTED rule (Flash stop breached → Short Term idea)

### What the code does (read today)
- `lifecycle.step_equity`: when a FLASH idea's stop trades and `convert_on_flash_stop` is true, `short_term_levels(side, stop, prev_ctx)` is called.
- If the daily trend is intact, the idea is **not closed**. It records the flash leg as a loss and keeps the **same idea ACTIVE**, with:
  - `leg_entry = old stop`;
  - stop = the 20-session swing low (BUY);
  - target = the next resistance + 0.35 ATR, or 3 ATR.
- The trend test is: price > EMA50, EMA20 > EMA50 > EMA200, and price > LL20.
- `close_session_equity` does the same at the 10-session time limit (FLASH_TIME_LIMIT).
- `messages.py` titles it "🚨 Important update … We are converting this idea … Updated stop loss".

### The PETRONET example in numbers (user figures; flash entry inferred from -3.15%)

| | Value |
|---|---|
| Flash entry | ≈ ₹298.19 |
| Flash stop | ₹288.80 (risk ₹9.39, 3.15%) |
| New stop | ₹278.25 |
| New target | ₹302.75 |
| Risk measured from the original entry | ₹19.94 (6.7%) = **2.1× the original risk** |
| Reward measured from the original entry | ₹4.56 (+1.5%) |
| Reward:risk from the conversion price (₹288.80) | 13.95 / 10.55 = **1.32** |

### Deriv
- In practice, a stop is where the trade's premise is proven wrong. When it trades, the position is closed.
- A new position in a different timeframe is a **separate trade decision**. It needs its own entry, its own size for its own stop distance and its own check.
- That "never move a stop away" is a rule is **UNVERIFIED (practitioner consensus)**. The Turtle rules set the stop at entry (2N) [L3].

### RM
- For anyone who stays in the position, the conversion **widens the stop to 2.1× the original risk** and the size is not recomputed.
- If the user sized for 1R at the flash stop, the converted position now risks about 2.1R, outside the budget, and has a target barely above the original entry.
- Wording such as "Updated stop loss" invites the user to treat it as the same trade.
- The flash design itself already has `stop_atr 1.5` against `target_atr 0.75`, a reward:risk of 0.5. ideas.yaml says this needs a >67% hit rate.

### Behav
- This is the disposition effect turned into a rule [B4]: not realising a loss, and giving the loser a longer horizon and a wider stop.
- It also feeds break-even seeking [B5]. Moving the target to ₹302.75 makes "getting back to even" the visible goal.
- Professionals hold losers too, but the disciplined ones do better [B6].
- The "🚨 Important update / We are converting" wording frames a stop-out as a continuation. To the user it reads like "don't sell".

### Quant
- Conversion selects ideas **after** a loss and continues them only if a trend filter passes. That trend filter was never validated on its own.
- Counting the converted path as the "same idea" mixes two strategies in one outcome record. The flash leg is recorded, but the review shows a single idea, and hit-rate tables can count it once.
- The evidence base is 3 external alerts (`ideas.yaml` header). Kaminski and Lo [L14] show stops pay only where there is momentum. Whether Short Term continuation after a Flash stop has momentum is an empirical question that has not been tested.

### Reconciled recommendation: CHANGE (do not keep as is; full removal not required)
1. **A breached flash stop always closes the flash idea.**
   - Emit STOP_HIT with the realised loss, and an exit message: "Flash plan stop hit at ₹288.80 (−3.15%). Plan says exit."
2. **Optionally, open a separate new Short Term idea**:
   - it gets its own idea id and its own entry at the next tradable price (not at the old stop price);
   - its own reward:risk is measured from that entry;
   - it passes the same alert-quality gates as any new idea;
   - its own 1R sizing is shown.
   - It is created **only if the Short Term engine would generate it independently**. "Trend intact" alone is not enough.
   - Apply the same at FLASH_TIME_LIMIT: TIME_EXIT first, then an optional new idea.
3. **Wording of the new idea**:
   - Title: "New, separate Short Term idea (1-3 months, POSITIONAL)."
   - "The Flash idea is closed with a loss of −3.15%. This is a new trade decision: entry ₹X, stop ₹278.25 (risk Y%), target ₹302.75 (reward:risk Z). If you still hold the Flash position, its plan stop has already been hit."
   - Remove "Updated stop loss" and "We are converting".
   - Show **the risk measured from the original entry** whenever the user is linked to the earlier position: "from your entry ₹298.19 this is 6.7% risk, 2.1× the original plan."
4. **Outcome records.** Count the Flash idea and the Short Term idea as **two outcomes**. The `converted` flag in `review.py` becomes a `follows_idea_id` link.
5. Until the change ships, the user may switch `convert_on_flash_stop` to false (a user decision; a config change done by the lead after the close).

**Risks.** Some genuine continuation moves will show up as a loss followed by a new entry, which costs one extra round trip. That is accepted, because it is honest.

**Measure to revisit.**
- In replay, compare:
  - (a) short-term ideas created right after a flash stop;
  - (b) independently generated short-term ideas;
  - (c) the flash stop exit alone.
- Measure hit rate, net expectancy in R measured from each idea's own entry, and MAE.
- Keep the follow-on rule only if (a) is not worse than (b), with n ≥ 100 and the lower CI bound > 0.

---

## Q4. F&O alert count limits removed (user decision 8 Oct)

The user's decision stands:
- there are no count limits;
- an alert is raised only when all gates pass;
- gate-failed setups are kept for review.

The panel assesses the risk and proposes safeguards that keep within that decision.

### Deriv
- 144 option entry setups in one session is about one every 2.6 minutes over 375 minutes.
- Many will be correlated: the same index direction expressed across strikes and underlyings. Several alerts on one market move are one bet, not several.
- Stock options also differ widely in spread and depth. The gates check spread, volume and OI per contract.

### RM
- Without caps, exposure is limited only by the user.
- Today's 32 entries cost 2.4R in charges. More alerts mean more possible entries, so costs grow linearly while edge is unproven.
- Correlated alerts can stack several R on one market move. T-400's exposure check (`exposure.correlation_sessions: 60`) should show this on the card.

### Behav
- **Alarm fatigue.**
  - In hospitals, an estimated 85-99% of alarms need no action. The result is desensitisation and alarms being silenced [A1].
  - Acceptance drops about 30% for each extra alert in one encounter, and falls with repeated alerts [A2].
- **Overtrading.** More prompts mean more trades [B1, B2, S1, S3]. Loss-chasing makes this worse after losses [B3, B5].
- The likely failure mode is twofold:
  - the user stops trusting sounds, and a real quality signal is missed;
  - or the user takes many alerts, and costs plus correlated losses build up.

### Quant
- The rules are UNPROVEN and uncalibrated. At 144 setups a day, most will be noise even if a few are good [Q1, Q2].
- Gates check **alert quality** (fresh data, liquidity, valid levels, ban list). They do not check **edge**.
- "All gates pass" therefore does not mean "likely profitable". The backtest gate is in shadow mode and every family is UNPROVEN.
- How many of the 144 passed all gates today is not known to the panel. The system should report it daily.

### Reconciled recommendation: safeguards that respect "no caps"

**Lead decides** (technical correctness; none of these drops or caps an alert):
1. **List every gate-passing alert**, with a transparent rank (score, liquidity, shadow backtest verdict, correlation to open positions) and the label "UNPROVEN rule family".
2. **Group correlated alerts.** Show the same underlying and side, or the same index direction, within N minutes as one group with a count ("NIFTY bullish: 5 contracts"). It is one sound, and every contract is listed inside the group. This addresses repeated alerts [A2].
3. **Put the costs on the alert.** Show the round-trip cost and the break-even premium move on each alert (today's average was about ₹150 per entry).
4. **Daily summary at 15:45**:
   - setups, gate-passed and gate-failed counts with reasons;
   - alerts the user acted on;
   - outcomes at the 15:15 plan exit, net of costs, per rank decile;
   - the user's trades that were not linked to any alert.
5. **Keep gate-failed setups** in a review list. They are never sounded.

**User decides** (preferences; the panel recommends):
- **U1. Sound only for the top tier.** Recommendation: sound for rank top 3 per session, or a score threshold. Every alert is still listed silently. This is a notification preference, not a count limit on alerts.
- **U2. Quiet hours.** Recommendation: silence sounds after 14:45, the last-entry time, and in the first 15 minutes (`opening_session_no_trade_minutes`).
- **U3. Turn on the advisory guardrails** (trades-per-day chip and cooldown; Q2) so the alert stream and the user's trade count appear side by side.
- **U4. Restore `fno_count_limits`.** This remains available for rollback. The panel does **not** ask to restore it. Ranking plus grouping is the less restrictive option.

**Risks.**
- Ranking is itself unvalidated. If the top decile does not outperform, sound-only-for-top is noise with fewer interruptions. Silence is never safe for an exit or a stop event: those must always sound.
- Grouping could hide a different contract the user preferred. It does not, because every contract is listed inside the group.

**Measure to revisit.**
- Alerts per day.
- The share acted on.
- Net expectancy in R and the 15:15-exit outcome per rank decile, with a CI.
- Time from alert to user action.
- The user's daily trade count against the alert count.
- Days on which sounds were muted (if measurable).
- If, after at least 200 labelled alerts, the top decile is not better than the rest, the rank is not informative. In that case, revisit U1 and consider the score threshold instead.

---

## 2. Items for the user's decision

| # | Decision | Panel recommendation |
|---|---|---|
| U-Q1 | Approve D-001 as intraday only for option ideas, paper ideas and outcomes, with a 15:15 plan exit (carry rule shadow-only) | APPROVE |
| U-Q2a | Risk per trade | 1% (₹1,003 today) until your tracked trades show an edge; 2% stays your setting if you keep it |
| U-Q2b | Daily loss budget | ≤ 3% of the base, shown in R and percent |
| U-Q2c | Turn on the advisory personal guardrails (trade-count chip, cooldown note; never blocks) | ON |
| U-Q3 | CONVERTED: close at the flash stop, then an optional separate new Short Term idea; switch `convert_on_flash_stop` off until that ships | APPROVE the change; switch off meanwhile |
| U-Q4a | Sound only for the top tier (top 3 per session, or a score threshold), all alerts still listed | top 3 |
| U-Q4b | Silence entry sounds after 14:45 and in 09:15-09:30 (exits and stops always sound) | YES |

## 3. Lead tickets suggested (not created by this review)
1. `validation.yaml labelling.horizon_sessions` → entry session with a 15:15 time exit (D-001), plus a test that an option outcome never crosses the session.
2. CONVERTED → STOP_HIT / TIME_EXIT plus an optional new linked idea (`follows_idea_id`), new message wording, and two outcome records.
3. Header strip, daily-budget notice, per-trade chips and the 15:15 open-position notice for personal trades (T-400 follow-on).
4. Alert grouping, rank display, costs on the alert, and the 15:45 daily summary with per-decile outcomes.
5. Counterfactual carry recording for ideas open at 15:15.
6. Personal trades: state the count basis (entries against round-trips; today's 32 against 33).
