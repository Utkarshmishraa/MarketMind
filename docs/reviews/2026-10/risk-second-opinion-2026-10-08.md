# Risk second opinion: 1R at 1 % or 2 %, daily budget and trades per day (8 Oct 2026)

**Role:** independent risk manager, second opinion on the market expert panel's Q2
(`market-expert-panel-2026-10-08.md`). **Status:** advisory only (D-006). Nothing here blocks, sizes or places
anything. **Mode:** READ-ONLY. No code or config was changed. Data came from the live Tracker and Orchestrator read
APIs only. No secrets and no raw broker bodies were read.

**Inputs read:** `CLAUDE.md`; `docs/designs/T-400-risk-and-sizing.md` §2, §8, §9;
`docs/reviews/2026-10/T-400-risk-review.md`; `docs/reviews/2026-10/market-expert-panel-2026-10-08.md` Q2;
`docs/reviews/2026-10/12-option-selection-research.md` §3.5; `mia/config/risk_budget.yaml`
(risk_pct 1.0, daily_limit_r 3, max_capital_per_trade_pct 4); `mia/config/guardrails.yaml` (enabled false, 5 a day,
30 min); `mia/orchestrator/risk_budget.py` (the lots-that-fit logic).

**Live reads (8 Oct 2026, about 23:05 IST, from inside WSL with curl):**
- `GET :8002/api/tracker/personal/trades?from=2026-09-01&to=2026-10-08`: 81 closed legs.
- `GET :8002/api/tracker/personal/positions?status=all`: today's 33 closed legs, 1 open leg, and the day block.
- `GET :8001/api/orchestrator/risk-budget`: base ₹1,00,258.60 (KITE_MARGINS, 09:02 IST), 1R ₹1,002.59,
  daily budget ₹3,007.77 (3.0 % of the base), capital cap ₹4,010.34.

---

## 0. Bottom line

1. **Keep 1 % as the advisory 1R.** On this trader's own numbers, 2 % gives no usability gain, because one lot is over
   1R at both settings. It does roughly double the drawdown. Full Kelly on the point estimate is about 1.6 %, so
   quarter-Kelly is about 0.4 %. On the lower 95 % bound of the hit rate, the edge is negative and Kelly is 0.
2. **The "does not fit" verdict is not caused by 1 % against 2 %.** At the recorded MIA-rule stops, one NIFTY lot is
   above 1R in **68 of 68** index trades at 1 % and **67 of 68** at 2 %. It is also above the 4 % capital cap
   (₹4,010) in **68 of 68**, because one lot of premium costs a median of ₹10,808. With these settings, every
   card says DOES_NOT_FIT at any risk % from 0.5 to 3. A binary fit/no-fit signal is therefore useless for this
   trader. The honest display is **"1 lot = x.x R"** on every card and position, with 1R as the warning line.
3. **The real risk is the number of lots, not the risk %.** The median position risked 6.7 % of the base at its
   stop (6.7R at 1 %). The largest single loss was ₹18,765, which is **18.7 % of the base** (18.7R at 1 %, 9.4R
   at 2 %).
4. **Daily: keep 3R (₹3,008, 3 % of the base) as an advisory line, and add one fact: give-back from the day's
   peak.** The daily budget was crossed once (7 Oct, after the 3rd trade). Trading went on for a further −₹2,101,
   and the day ended −8.6R. The larger pattern was intraday give-back from the day's peak: −37R on 8 Oct and
   −29R on 7 Oct (at 1R = 1 %).

---

## 1. The trader's actual results (small sample: read with care)

**Sample:**
- 81 closed legs over 4 sessions (5-8 Oct 2026). All are BUY, 80 are options and 69 are NIFTY.
- Fills-based P&L exists for **54 legs** (6-8 Oct). The 18 legs of 5 Oct and 9 others have no fills, so their
  P&L is null. They are used below only in one row marked ESTIMATE.
- R is in rupees divided by 1R, using **today's base ₹1,00,259 for all four days**. Earlier start-of-day bases
  were not read.
- All stops are `MIA_RULE` stops. The user recorded no stop of their own.

| Metric (fills-known, n = 54, net of charges) | Value |
|---|---|
| Win rate (net) | **37.0 %** (20 W / 34 L). Wilson 95 % CI 25.4-50.4 %. Gross win rate 42.6 % |
| Average win / average loss | ₹4,994 / −₹2,800 (payoff 1.78). Medians ₹2,939 / −₹1,338 |
| … in R at 1R = 1 % (₹1,003) | +4.98R / −2.79R. Expectancy **+0.09R a trade** |
| … in R at 1R = 2 % (₹2,005) | +2.49R / −1.40R. Expectancy +0.04R a trade |
| Expectancy, ₹ a trade | **+₹87, 95 % CI −₹1,444 to +₹1,618** (SD ₹5,741). Indistinguishable from zero |
| Own-stop R (P&L ÷ all-in risk at the recorded stop, n = 50) | mean **+0.016R**, SE 0.065, so 95 % CI about −0.11 to +0.14 |
| Net total, 3 days | +₹4,687 (6 Oct +₹5,391, 7 Oct −₹8,624, 8 Oct +₹7,920) |
| Charges | ₹7,699 = **62 % of gross profit** (₹12,386). ₹143 a trade = 0.14R at 1 % |
| Max consecutive net losses | **9** (in exit order) |
| Largest single loss | **−₹18,765** (NIFTY 22600 CE, 7 lots, 7 Oct, carried) = **18.7 % of the base** |
| Losing trades larger than 1R / 2R / 3R at 1 % | 20 / 14 / 11 of 34 |
| … at 2 % | 14 / 7 / 5 of 34 |
| Trades a day | 18, 13, 17, 33 (mean 20). Lots per trade 1-9 (37 of 81 were 1 lot) |
| All 81 legs, with the 27 no-fill legs ESTIMATED (exit − entry × qty − ₹70 a lot) | win rate 38.3 %, payoff 1.83, +₹190 a trade (CI −₹882 to +₹1,262). Same picture |

**Inside the day (fills-known, in exit order):**

| Day | Trades | Net | Largest give-back from the day's peak | 3R (1 %) crossed? |
|---|---|---|---|---|
| 6 Oct | 11 | +₹5,391 | −₹16,901 (16.9R at 1 %) | no |
| 7 Oct | 10 | −₹8,624 | −₹29,400 (29.3R) | **yes, at trade 3 (−₹6,523)**. A further −₹2,101 after it |
| 8 Oct | 33 | +₹7,920 | −₹37,428 (37.3R) | no (realised net never fell below −3R) |

**By trade number in the day (54 trades; very small cells):**
- Trades 1-5: +₹1,824 (n = 15).
- Trades 6-10: +₹32,771 (n = 15).
- Trades 11 and later: **−₹29,908** (n = 24; mean −₹1,246).
- After a loss the mean next trade was +₹42 (n = 31). After a win it was −₹68 (n = 20). There is no
  revenge-trading signal in the next trade.
- The late-day give-back fits the house-money and break-even patterns the panel cited (B3, B5; S1 citing Ryu 2012).
  Four days cannot establish it.

**What one lot risks (77 option legs with a recorded stop; all-in = (entry − stop) × lot + ₹70 charges + 0.5 % a side slippage, approximating `risk_budget.py`):**

| 1R setting | ₹ | Index legs where 1 lot > 1R (n = 68) | All option legs (n = 77) |
|---|---|---|---|
| 0.5 % | 501 | 68 | 77 |
| **1 %** | 1,003 | **68** | **77** |
| 1.5 % | 1,504 | 68 | 77 |
| **2 %** | 2,005 | **67** | **76** |
| 3 % | 3,008 | 60 | 68 |

- Index legs risk a median of ₹3,650 a lot (range ₹1,541-5,735). The MIA-rule stop sits a median **31.8 % of the
  premium** below entry.
- One NIFTY lot of premium costs a median of ₹10,862 (range ₹4,932-28,002). That is above the 4 % capital cap
  (₹4,010) in 68 of 68 legs, so **lots_that_fit by capital = 0 always** (`risk_budget.py:349-365`: one known zero
  gives DOES_NOT_FIT).
- Premium to zero on one median lot is about 10.8R at 1 % (5.4R at 2 %).
- **The user's real exits are much tighter than the MIA stop.** On losing NIFTY trades the realised net loss per lot
  had a median of **₹684** (mean ₹854, n = 32). Only 7 of 32 exceeded ₹1,003 a lot. The trader is using an
  unrecorded mental stop of roughly 10-13 premium points. Their real per-lot risk would fit 1 % on most trades,
  **if** that is the stop they actually honour. The records show it is not always: −₹18,765 and −₹10,655 were
  carried positions.

---

## 2. Q1: 1 %, 2 % or 1.5 %?

### Kelly (L4, L5, L6)
- From the observed numbers, p = 0.37 and b = 1.78 (net). Full Kelly f\* = (bp − q)/b = (0.659 − 0.630)/1.78 ≈
  **1.6 %**, and **quarter-Kelly ≈ 0.4 %**.
- At the Wilson lower bound p = 0.254, f\* < 0, so Kelly is **0**.
- MacLean, Thorp and Ziemba [L5] advise cutting the bet when the edge is estimated with error. This edge's CI
  straddles zero.
- Kelly therefore gives no case for 2 %. Even the point estimate puts full Kelly below 2 %.

### Losing streaks (Schilling [L7]; independent trials assumed)
- At q = 0.63, the expected longest run is about **13 losses** in 1,250 trades (5 a day for a year), **15** in 2,500
  (10 a day) and **17** in 7,500 (30 a day). Nine have already happened in 54.
- A 15-loss run at fixed-fractional risk costs **14.0 % at 1 %, 20.3 % at 1.5 % and 26.1 % at 2 %**.

### Monte Carlo drawdowns
These are fixed-fractional, one year, 2,500 trades (10 a day), 1,500-3,000 paths. "Max DD" is the peak-to-trough
drawdown of equity.

| Model | 0.5 % | **1 %** | 1.5 % | **2 %** |
|---|---|---|---|---|
| A. Observed p = 0.37, b = 1.78, every loss a full −1R (E = +0.03R): median max DD | 25 % | **45 %** | 61 % | **74 %** |
| A: P(max DD ≥ 30 %) / P(≥ 50 %) | 30 % / 1 % | **93 % / 37 %** | ~100 % / 78 % | **100 % / 96 %** |
| B. No edge after costs, E = −0.10R (p = 0.33, b = 1.73), per SEBI's 87.7-91 % loss rates: median max DD | 75 % | 94 % | 99 % | ~100 % |
| C. Bootstrap of the user's own-stop R (n = 50; their early exits keep most losses well under −1R): median max DD | 8 % | **15 %** | 22 % | **29 %** |
| C: P(max DD ≥ 20 %) / P(≥ 30 %) | 0 % / 0 % | **19 % / 2 %** | 61 % / 16 % | **91 % / 43 %** |

At 5 a day the figures are milder, but they keep the same order. At 30 a day they are much worse: under model A,
1 % has a 78 % chance of a 50 % drawdown. Whatever the model, **2 % carries about twice the drawdown of 1 %, and
1.5 % sits between them.** Model C is the most favourable to the trader, and even there 2 % gives a 43 % chance of
a 30 % drawdown inside a year.

### Verdict
- **1 %.**
- 1.5 % is defensible only once the edge is measured. It solves nothing today: one lot is still above 1R in 68 of
  68 legs.
- 2 % is the published ceiling [L2, L3], not a target. With a CI that straddles zero, the literature says cut [L5].
- This matches the panel's 1 % and the design range of 0.5-1 %.
- I agree with the panel's re-test rule: revisit after **at least 100 fills-based trades** with the lower 95 %
  bound of net expectancy above 0.

---

## 3. Q2: does 1 % make the display unusable?

**Yes, as a binary fit test, but the risk % is not the reason.**
- At the MIA-rule stops one lot is over 1R at 1 %, 1.5 % and 2 % alike (§1 table).
- The 4 % capital cap is never met by one NIFTY lot. Every card and position is therefore DOES_NOT_FIT whatever
  `risk_pct` is.
- A signal that is always red carries no information. A trader learns to ignore it (panel Behav, A2).

**The honest alternative (all advisory, D-006):**
1. **Show the R of each trade instead of a bare verdict.** For example, "1 lot = 3.6R (₹3,650 at the stop, 1R
   ₹1,003)". For a position: "4 lots = 14.6R", plus "premium to zero = 10.8R". Keep DOES_NOT_FIT as a small tag.
   1R stays the warning line, and the number shows how far over it the trade is.
2. **Show the decision order already researched** (`12-option-selection-research.md` §3.5):
   - a lower-delta contract in the same expiry whose stop fits;
   - a farther expiry;
   - a debit spread;
   - skip.
   **Never tighten the stop to fit** (R-083).
3. **Let the user record their real stop** on the Personal trades page (the existing
   `POST /api/tracker/personal/positions/{id}/plan`), so R reflects the stop they actually use (median loss ₹684 a
   lot). The record must be the stop they would really honour. A stop lowered on paper only to make the trade
   "fit" is self-deception, and the carried −1.2R and −0.9R legs show the mental stop is not always kept.
4. **The 4 % capital cap is the user's decision (design open question 3), and today it binds 100 % of the time.**
   No published standard exists for it.
   - Raise it to about 12-15 % (one lot of a typical NIFTY option) so that capital stops being the binding
     constraint.
   - Or keep 4 % and accept that "capital" is always shown as binding.
   - Either way, show the premium-to-zero figure in R beside it.

---

## 4. Q3: daily loss budget and trades a day (advisory, D-006)

**Daily budget: keep 3R = ₹3,008 = 3 % of the base, shown in ₹, R and % (panel; T-400 review should-fix 6).**
- The only practitioner source calls 1 % a common daily limit [L13; practitioner, UNVERIFIED as research]. 3 % is
  already loose by that standard.
- Do not raise it to 2 % × 3R = 6 %. Raising the risk % silently doubles the daily budget.

Costs alone are about ₹143 a trade. At 20 trades a day that is about ₹2,860, roughly **2.9R a day at 1 %**. At this
trade rate, charges use up almost the whole daily budget before any trading loss. That is the strongest practical
argument for fewer trades, and it matches S1: 82.1 % of traders were loss-makers before costs and 87.7 % after.

**Give-back line (new suggestion, CONVENTION, no primary source).**
- The budget is measured from zero, so it never fired on 8 Oct, even though 37R was given back from the peak.
- An advisory fact such as "given back x R from today's peak (y % of the peak)" would show the pattern seen
  every day (17R, 29R and 37R).
- No threshold is proposed until it has been measured.

**Trades a day.**
- No primary source gives a number (panel). The user's own sample hints that results decay after about 10
  trades (trades 11 and later: −₹29,908 over 24 trades). That hint comes from 4 days and must be re-measured.
- Advisory suggestion:
  - turn `guardrails.yaml enabled` on (it is off today);
  - set the trade-count chip at **10**, the user's own early decay point, rather than the earlier 5, which the
    user exceeds every day and which would become noise;
  - keep the 30-minute cooldown note.
- These never block anything (D-006).
- Re-check by trade number once 100 or more fills-based trades exist.

---

## 5. Recommendation and user decisions

**Recommendation:**
1. Keep `risk_pct` at 1.0.
2. Keep `daily_limit_r` at 3, shown with % of the base.
3. Replace the bare fit verdict with "lots × R" on every card and position.
4. Ask the user to decide the 4 % capital cap.
5. Turn on the advisory trade-count chip at 10, with the give-back fact.
6. Revisit `risk_pct` after 100 fills-based trades with a positive lower bound.

**User decisions** (preferences; the user decides what is built):
- **D1 risk per trade:** (a) 1 % (recommended) · (b) 1.5 % · (c) 2 %.
- **D2 the 4 % capital cap, which blocks one lot every time:** (a) raise to about 12-15 % · (b) keep 4 % and show it
  as always binding · (c) remove the cap and show only premium to zero in R.
- **D3 daily guidance:** (a) 3R plus a trade-count chip at 10 plus a give-back fact (recommended) · (b) 3R only,
  guardrails off · (c) 2R plus a chip at 5.

---

## 6. Sources

The URL was checked on the date shown. REPO means the source was checked by the T-400 or panel work on that date and
not reopened here.

| Key | Source | URL | Checked | Status |
|---|---|---|---|---|
| L2 | Tharp newsletter #553 (guest article, D. Witkin): "never risk more than 2 %" | https://vantharpinstitute.com//Tharps-Thoughts/Weekly_553_Nov_22_2011.htm | 8 Oct 2026 | REPO (T-400) |
| L3 | Original Turtle Trading Rules (third-party mirror): 1 % a unit, at most 2 % | https://tradingwithrayner.com/wp-content/uploads/2014/11/OriginalTurtleRules.pdf | 8 Oct 2026 | REPO (T-400) |
| L4 | Kelly (1956), BSTJ 35(4) | https://archive.org/details/bstj35-4-917 | 8 Oct 2026 | REPO (T-400) |
| L5 | MacLean, Thorp and Ziemba (2010), Good and bad properties of the Kelly criterion | https://www.stat.berkeley.edu/~aldous/157/Papers/Good_Bad_Kelly.pdf | 8 Oct 2026 | REPO (T-400) |
| L6 | Rotando and Thorp, f\* = (bp − q)/b | https://escholarship.org/content/qt2sf6m38g/qt2sf6m38g.pdf | 8 Oct 2026 | REPO (T-400) |
| L7 | Schilling (1994), longest run | https://www.csun.edu/%7Ehcmth031/LongRunPredictions.pdf | 8 Oct 2026 | REPO (T-400) |
| L13 | Topstep (20 Mar 2026), daily loss limit. **Practitioner** | https://topstepbrokerage.com/blog/the-value-of-setting-a-daily-loss-limit | 8 Oct 2026 | REPO (panel OPENED) |
| S1 | SEBI study FY25-FY26, individual EDS traders (20 Aug 2026) | https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf | 8 Oct 2026 | REPO (panel OPENED) |
| S2 | SEBI PR 37/2024: 93 % lost over FY22-FY24 | https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html | 8 Oct 2026 | REPO (panel; headline) |
| S4 | SEBI FY25 study, as reported: about 91 % lost; net losses ₹1,05,603 crore | https://www.business-standard.com/markets/news/net-losses-of-traders-in-fo-widens-in-fy25-sebi-study-125070701221_1.html | 8 Oct 2026 | SEARCH (press relay; SEBI PDF not opened here). **UNVERIFIED against SEBI** |
| B3, B5 | Coval and Shumway (2005); Thaler and Johnson (1990) | see the panel's source table | 8 Oct 2026 | REPO (panel; abstracts) |

**Not sourced, marked as such:**
- The give-back line and the trade-count chip at 10 are convention and own-data observations, not published rules.
- The Monte Carlo models are this review's own computation. The inputs are given above. Trials are assumed
  independent.
- The approximation of charges and slippage per lot (₹70 and 0.5 % a side) follows the labelled fallbacks in
  `costs.yaml`. It is UNCALIBRATED.

**Limitations:**
- 4 sessions, with 54 fills-based trades. 5 Oct has no fills.
- One base is used for all days.
- The stops are MIA-rule stops, not the user's own.
- The numbers describe this period only. They are not evidence of skill or of its absence (panel Quant).
