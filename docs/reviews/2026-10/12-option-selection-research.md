# 12 — Option selection research: which CE / PE for a breakout or breakdown, within the user's loss limits

Track: trading-domain researcher. Date: 5 Oct 2026 (night). Branch `product-review-2026-10`. Read-only research; this
file is the only output. No code, config, commit, restart, login or order call.

**Scope statement (said once).** This is research on how the *system* should support the decision, using
industry-adopted methods. It is not personal investment advice, and nothing here forces a choice: the user decides.
The user's question was "which CE or PE to buy for maximum gain when a breakout / breakdown is expected, staying within
limits". **No strategy guarantees maximum gain.** Where the evidence says most retail option buying loses, this file
says so and gives the professional alternatives.

Limits used throughout (config values, not mine): ₹1,500 maximum loss per trade (`mia/config/risk.yaml:15`), ₹2,500 per
day (`:12`), one NIFTY lot = 65 (verified three ways, section 2.8). Decision R-083 (user): market-standard stops; the
budget decides *size*; never tighten a stop to fit the budget.

## 0. How to read this

- `[W..]` = web source read this session (URL in section 7, with what it supports). `[S../R../B..]` = source IDs from
  `05-trading-domain.md` section 15, reused without re-reading. `[L]` = live data read from the Insight service on
  5 Oct 2026 16:54 IST (`GET http://127.0.0.1:8004/api/market/option-chain/NIFTY[?expiry=]`, `source: KITE_CLOSED`, i.e.
  the closing snapshot, not a live quote).
- **Source vs reasoning.** "Source:" lines are what a document says. "My reasoning" / *(derived)* is arithmetic or
  inference by me from the numbers shown. **UNVERIFIED** = I could not confirm it from a primary document.
- Evidence grades: **A** peer-reviewed, replicated; **B** peer-reviewed / large working paper, other market;
  **C** practitioner or broker education; **D** none found.
- Arithmetic marked *(derived)* uses Black-Scholes (r = 6.5 %, the repo's own value, `config/ideas.yaml:45`) with each
  strike's own quoted IV from [L], a **daily ATR of 230 index points** (1 % of ≈ 22,750, the same illustration
  `05-trading-domain.md` section 3 uses; 5 Oct's NIFTY range was 1.0 × ATR per `06-trade-analysis.md` section 3.1),
  entry at the ask, stop = underlying 0.44 ATR adverse (101 points), T1 = 0.28 ATR favourable (64 points), one
  trading hour elapsed, IV unchanged. **All worked numbers are illustrative, not predictions.** Script and inputs are
  reproducible from the payload in [L].
- Disagreements with `05-trading-domain.md` are flagged **DISAGREE**; extensions **EXTEND**.

### The ten most consequential findings (full detail in the sections cited)

1. **Who profits (primary source).** SEBI's FY25–FY26 study [W1]: 87.7 % of individual F&O traders lost money in FY26
   (90.9 % FY25, 91.1 % FY24); options = 92 % of individual losses; 87.7 % of *options* traders lose versus 66.0 % of
   *futures* traders. Proprietary traders made ≈ ₹44,000 crore gross, FPIs ≈ ₹14,000 crore, and **99 %** of those
   profits came from algorithmic entities; the top 10 prop entities made ≈ 75 % of the prop category's profit. Section 1.2.
2. **Experience did not help.** FY26: new traders 87.81 % loss-makers, regular traders 87.69 % [W1 p. ~44]; regular
   traders lose more per head (₹1.36 lakh vs ₹0.59 lakh). Section 1.2.
3. **Professionals do not buy lottery tickets for a living.** The documented edges are spread capture, the variance
   risk premium (implied volatility exceeds realised, including in NIFTY options), and hedged relative-value. Buying
   options un-hedged starts with negative carry (Coval & Shumway ≈ −3 % a week for ATM straddles; Bakshi & Kapadia).
   Section 1.1.
4. **Geometry beats instrument choice.** With the system's levels (target 0.28 ATR, stop 0.44 ATR) a driftless
   underlying hits the target first 61 % of the time and has *zero* expectancy before costs *(derived)*; every long
   option I priced turns that into reward:risk 0.54–0.80 after convexity, theta and spread. Wrapping the signal in an
   option cannot fix a signal without edge. Section 2.3.
5. **At ₹1,500 the budget does not fit one NIFTY lot at a market-standard stop** *(derived)*: for a 101-point stop,
   one lot of any CE with delta ≥ 0.4 risks ₹2,500–4,500 (next-weekly, 8 days) and ₹2,300–4,500 (expiry-eve). Only a
   delta ≈ 0.2 call on the expiry-eve series fits (₹1,123), and that is the lottery ticket the evidence warns about
   (14 % of its premium lost per flat hour). This matches 5 Oct: median MIA risk per lot ₹3,162, 1 of 67 inside the
   limit (`06-trade-analysis.md` section 1). Section 3.
6. **A vertical debit spread does not repair intraday reward:risk.** Priced at the same stop and target, spreads give
   R:R 0.60–0.72 (same as the long option); they cut the rupee loss at the technical stop (₹590–890 for an 8-day
   spread) but also the rupee gain at T1 (₹110–185 on a width-50 spread) and cost 4 orders; the "defined max loss" is the
   debit (₹3,000–7,000), above the budget. Spreads suit multi-day holds, not 0.28-ATR scalps. Section 2.5.
7. **The linear vehicle fits the budget; the option does not.** Cash/ETF sized as lots = floor(budget / stop
   distance) fits ₹1,500 exactly (e.g. 129 shares at a ₹11.6 stop, notional ≈ ₹1.55 lakh) with no theta or IV. This is
   the professional alternative to forcing an option to fit. Needs capital/margin: user decision. Section 3.5.
8. **MIA agrees with the research on levels-from-the-market and on skipping over-budget ideas, and disagrees on contract
   selection:** index CE = first 100-strike *at or below* spot (ITM, delta ≈ 0.6), stock = first OTM (delta ≈ 0.3);
   expiry = nearest with ≥ 2 calendar days (index) / ≥ 6–7 (stock); no IV, event, delta, theta or live-liquidity input at
   all (`staged.py:126-145`, `options.py:142-157`, `risk.yaml:72-74`). Section 4.
9. **The Insight option chain has IV but no greeks**, one expiry per call (`?expiry=` selects it), 41 strikes, bid/ask,
   OI, volume, PCR, max pain. Delta/gamma/theta must be computed locally (the repo already has `bs_delta`,
   `implied_vol`). Volume and OI are in **units, not lots** (OI divisible by 65 on every strike I checked), while
   `risk.yaml:27-28` says "contracts" — a unit mismatch to resolve before any liquidity check is trusted. Section 5.2.
10. **Two honest unknowns remain:** whether any delta band beats another on MIA's own data (no REAL_OPTION premium paths
    on disk for 5 Oct), and the current status of SEBI's weekly-expiry review (UNVERIFIED). Section 6.

---

## 1. How big traders make money in options, and who wins and loses in India

### 1.1 Edge sources of the participants who profit

Reasoning first: an option price is a *forecast of future variance, paid for by the buyer, sold by someone who hedges*.
A participant profits when it is (a) paid for providing liquidity, (b) paid an insurance premium it can diversify, or
(c) better than the price at forecasting something specific. Directional "breakout" buying is none of these unless the
signal beats the premium. What each professional group actually does:

| Group | Edge | What they do NOT do | Typical limits / sizing | Source |
|---|---|---|---|---|
| Market makers | Quote both sides, earn the bid-ask spread; hedge delta (stock/futures), manage gamma by trade frequency and size, vega with other options; skew quotes to manage inventory | Hold large unhedged directional option positions | Gross/net position limits, delta/vega/gamma limits, stress-loss limits, concentration limits, **time-at-risk limits** (a position fine for seconds is not fine over an event or overnight) | [W9] (practitioner summary, grade C); [W10] net buying pressure moves implied vol because market makers' hedging capacity is limited (Bollen & Whaley 2004, grade B) |
| Volatility / prop desks | **Variance risk premium**: implied variance exceeds realised on average, so *selling* (usually delta-hedged or defined-risk) earns a premium that is large in calm regimes and hurts in shocks. Also term-structure and event premia (earnings, FOMC) | Naked, un-sized selling or un-hedged buying | Stress/tail-loss budgets; Sinclair's *Positional Option Trading* devotes chapters to trade sizing (Kelly-type, estimation uncertainty, stop losses) and "meta-risks" [W11] (book review, grade C; page refs UNVERIFIED) | Carr & Wu 2009 [R4]; Bakshi & Kapadia 2003 [W5]; India: [W7] |
| Institutions (FPIs, mutual funds, corporates) | Hedging and relative value; FPIs/prop earn mostly via algorithmic execution | Manual intraday premium buying | Mandate/risk-budget based; not published | SEBI data [W1] |
| Index-option sellers/holders of short-dated premium (incl. prop) | Same premium, concentrated in 0DTE/1DTE where retail demand is | — | SEBI's measures target this segment: extra 2 % ELM on short options on expiry day, no calendar-spread margin benefit on expiry day [W3][W4] | [W1][W4] |

Evidence that buying options without an edge loses (premium and spread paid to the other side):
- **Coval & Shumway (2001, J. Finance 56(3))**: zero-beta at-the-money straddles lose about **3 % per week** on average
  [W6] (abstract; grade A). Read: a buyer of volatility pays a premium over its average realisation.
- **Bakshi & Kapadia (2003, RFS 16(2))**: delta-hedged long options earn less than zero on average; underperformance is
  *smaller away from the money* and *larger when volatility is high* [W5] (abstract; grade A). Read: the negative
  volatility risk premium is what sellers harvest; high-IV regimes make buying worse, not better.
- **Carr & Wu (2009)**: variance risk premiums are negative (buyers of variance pay) [R4]; **India**: option-implied
  volatility persistently exceeds realised variance in NIFTY options; sellers' frameworks were profitable in normal
  regimes and lost heavily in volatility shocks [W7] (grade B; abstract-level read).
- **Retail option behaviour**: retail buyers pay average bid-ask spreads of ≈ 12.6 % on the weekly options they prefer and
  lose money on average (Bryzgalova, Pavlova & Sikorskaya, J. Finance 2023) [W8] (grade B; this *corrects* the
  "details UNVERIFIED" note in `05` [R7]); retail 0DTE option traders lost > $70 million over ≈ 2 years, > $50 million of
  it as transaction costs (Beckmeyer, Branger & Gayda 2023) [W12] (grade B, secondary summary); retail overpay for
  expected volatility around earnings, losing 5–14 % (de Silva, Smith & So, Review of Finance 2025) [R5].
- **Fairness note.** A positive volatility premium for sellers does not mean retail should sell naked options: SEBI's
  own data shows seller tail risk, and selling naked options is outside MIA's rules (no short options, `levels.py:54-55`
  per `05`). It explains who is on the other side of retail buying.

### 1.2 What SEBI's data says about who wins and loses (primary source read this session)

Source: [W1] SEBI, *Profits and Losses of Individuals in the Equity Derivatives Segment FY25–FY26*, published
20 Aug 2026 (91 pp.; I extracted the text of the PDF locally and read the executive summary, pp. 5–8, and the
loss-maker sections, pp. 44–51). Earlier studies: [S1] (FY22–FY24, 93 % lost, ≈ ₹2 lakh average), [S2] (FY25).

| Fact | Figure | Source |
|---|---|---|
| Individual loss-makers | 87.7 % FY26; 90.9 % FY25; 91.1 % FY24 | [W1] p. 5, 47 |
| Aggregate individual net loss | ₹91,685 crore FY26; ₹1.12 lakh crore FY25 (revised); ≈ ₹3.85 lakh crore FY22–FY26 | [W1] p. 5, 47 |
| Average loss per person | ₹1.17 lakh FY26 (loss-makers ₹1.47 lakh; profit-makers ₹1.22 lakh: loss 21 % larger than profit) | [W1] p. 5 |
| Concentration | ≈ 23 % of traders account for ≈ 90 % of losses | [W1] p. 6 |
| Products | Options = 92 % of individual losses; loss-makers: options 87.7 %, futures 66.0 %; index options 91 % → 87 %, stock options 77 % → 76 %; stock futures 64 %, index futures 62 % | [W1] p. 6, 51 |
| Who profits (gross, before costs, FY26) | Proprietary ≈ ₹44,000 cr; FPIs ≈ ₹14,000 cr; corporates ≈ ₹8,000 cr; mutual funds ≈ ₹3,000 cr; partnership/LLP ≈ ₹3,000 cr; individuals −₹72,000 cr (from −₹98,000 cr in FY25) | [W1] p. 6 |
| Algorithms | **99 %** of FPI and prop profits came from "algo entities"; top 10 prop entities ≈ 75 % of prop gross profit (and 85 % of prop options turnover); 86 % of FPIs and 47 % of prop traders used algos | [W1] p. 6, 40 |
| Earlier year, same category (FY24, [S1]/[W2]) | prop ≈ ₹33,000 cr and FPI ≈ ₹28,000 cr gross; 97 % / 96 % algo | [W2] (summary) |
| Experience | New traders 87.81 % loss-makers, regular 87.69 % (FY26); FY25 ≈ 91 % for both: "prior trading experience did not appear to materially affect the likelihood of incurring losses"; regular trader average loss ₹1,35,716 vs new ₹58,620; regular turnover ≈ 45.7 × portfolio value | [W1] p. ~44–45 |
| Costs | Individuals paid ≈ ₹25,000 cr transaction costs in each of FY25 and FY26; STT paid +35 % (₹4,920 cr → ₹6,645 cr); ≈ ₹1 lakh crore FY22–FY26; brokerage ≈ 44 %, STT 27 % | [W1] p. 7 |
| Expiry concentration | Index-option turnover on expiry day 70 % (FY25) → 59 % (FY26); within 1 day 80 % → 75 %; within a week 98 % → 97 %; > 7 days to expiry only 3 % | [W1] p. 7 |
| Instrument choice | 99.3 % of individuals traded options, 93 % *only* options; 6.6 % traded futures | [W1] p. 6 |
| Capital / income / age | Loss incidence falls with portfolio size but average loss does not; < ₹5 lakh income: 88 % lose (81 % above ₹1 crore); under-30: 89 % lose (81 % over 60) | [W1] p. 6–7 |

Claims I saw only in a secondary forum summary ([W13]: "90 % of option buyers lost vs 44 % of sellers", "0.5 % profitable
in all five years", "96.5 % loss-makers after four years") are **UNVERIFIED**: I did not find them in my text search of
[W1]. Do not quote them.

What the SEBI data does **not** say: it does not identify intraday *signal-based* buyers who control size by a risk budget.
It is a population statistic dominated by high-turnover, near-expiry, small-portfolio traders; it is the base rate the
system's users start from, not a verdict on any one method. It also does not say that "prop profit" is available to a
person: the profit is concentrated in 10 firms using algorithms and infrastructure.

### 1.3 SEBI 2024–2025 measures that shape the product (what changed, effective dates)

| Measure | Detail | Effective | Source |
|---|---|---|---|
| One weekly expiry per exchange | NSE keeps NIFTY weekly; BANKNIFTY, FINNIFTY, MIDCPNIFTY, NIFTY NEXT 50 weeklies discontinued | 20 Nov 2024 | [W3][W4] |
| Contract size | Index contract value ₹15–20 lakh at review (NIFTY lot 25 → 75 → 65) | from 21 Nov 2024; NIFTY 65 from 6 Jan 2026 (weekly) / 27 Jan 2026 (monthly) | [W3][W14] |
| Upfront premium | Buyers must pay the full premium upfront (Zerodha already did) | 10 Feb 2025 | [W3] |
| Calendar-spread margin | No margin benefit for spreads on the day of expiry of that contract | 10 Feb 2025 | [W3] |
| Extreme loss margin | +2 % ELM on short options on expiry day | 20 Nov 2024 | [W3] |
| Intraday position-limit monitoring | At least four intraday snapshots for index derivatives | 1 Apr 2025 | [W3][W15] |
| Expiry weekday | NSE contracts expire on **Tuesday** (monthly = last Tuesday) from 1 Sep 2025 | 1 Sep 2025 | [W16] ; consistent with [L]: expiry list 2026-10-06 (Tue), 10-13 (Tue), 10-27 (Tue), 11-03 (Tue); 10-19 and 11-23 are Mondays (a holiday shift, **UNVERIFIED** which holiday) |
| Weekly-expiry review | SEBI has said it is considering ending or lengthening weekly expiries; outcome **UNVERIFIED** (see `05` [S21]); the live chain still lists weekly NIFTY expiries on 5 Oct 2026 | — | [S21] |

---

## 2. For an expected breakout or breakdown: what to buy, and when to buy nothing

### 2.1 The frame (reasoning)

A long call/put is a bet that *the underlying moves enough, soon enough, with volatility not falling*. Four costs must
be beaten: theta (time), the volatility premium (implied above realised), the spread, and statutory costs. The signal's
edge is measured on the underlying (T1-before-stop and expectancy in ATR units); the option is a *vehicle* with its
own drag (`05` section 1, KEEP). The choice therefore has two questions, in this order: (1) is there a signal edge on
the underlying; (2) which vehicle expresses it at the lowest cost per unit of risk, *within the budget*.

### 2.2 Delta bands and what each moneyness buys *(derived from [L], closing 5 Oct, 8-day series)*

Option greeks computed by me from the chain's IV; the chain itself carries none (section 5.2).

| 13 Oct CE (8 days) | Ask | Spread % | IV | Delta | Gamma /100 pts | Theta / day | Loss at stop move, 1 lot | T1 gain/loss R:R |
|---|---|---|---|---|---|---|---|---|
| 22450 (ITM 2) | 261.85 | 0.8 | 14.0 | 0.62 | 0.082 | −13.6 | ₹3,898 | 0.67 |
| 22500 (ITM 1) | 229.95 | 0.7 | 13.8 | 0.58 | 0.085 | −13.6 | ₹3,618 | 0.68 |
| 22550 (ATM) | 201.15 | 0.5 | 13.7 | 0.54 | 0.087 | −13.5 | ₹3,338 | 0.68 |
| 22600 (OTM 1) | 173.95 | 0.5 | 13.6 | 0.49 | 0.088 | −13.2 | ₹3,034 | 0.69 |
| 22650 (OTM 2) | 150.95 | 0.6 | 13.5 | 0.45 | 0.088 | −12.9 | ₹2,803 | 0.66 |
| 22700 (OTM 3) | 127.50 | 0.7 | 13.3 | 0.40 | 0.087 | −12.4 | ₹2,503 | 0.67 |

| 6 Oct CE (1 day = expiry-eve of the weekly) | Ask | Spread % | IV | Delta | Gamma /100 pts | Theta / day | Loss at stop move | Flat-hour bleed | T1 R:R |
|---|---|---|---|---|---|---|---|---|---|
| 22500 | 107.55 | 0.7 | 16.2 | 0.62 | 0.198 | −38.8 (36 % of mid) | ₹3,693 | 3.8 % | 0.72 |
| 22550 (ATM) | 79.35 | 0.9 | 16.3 | 0.52 | 0.206 | −40.5 (51 %) | ₹2,967 | 5.3 % | 0.75 |
| 22600 | 55.65 | 1.0 | 16.2 | 0.42 | 0.204 | −39.1 (71 %) | ₹2,275 | 7.5 % | 0.77 |
| 22650 | 36.70 | 1.2 | 15.9 | 0.32 | 0.190 | −34.7 (95 %) | ₹1,643 | 10.9 % | 0.78 |
| 22700 | 23.55 | 1.1 | 15.9 | 0.23 | 0.161 | −29.4 (126 %) | ₹1,123 | 14.1 % | 0.80 |

Reading the tables (reasoning on top of the numbers):
1. **Delta is the knob that sets rupee risk at a given stop.** Rupee loss at the stop ≈ delta × stop distance × lot,
   less a small gamma credit. ATM (0.5) risks ≈ ₹3,000–3,300 per lot; to fit ₹1,500 at a 101-point stop, delta must be
   ≲ 0.22 (65 × 101 × 0.22 ≈ ₹1,444 before costs).
2. **Gamma/theta by days to expiry.** ATM gamma is 2.4× higher on the 1-day series than on the 8-day series (0.206 vs
   0.087 per 100 points) and ATM theta per day is ≈ 3× the 8-day value (₹40 vs ₹13.5, i.e. 51 % of the premium vs 6.7 %).
   A flat hour costs 5 % of an ATM expiry-eve premium and 14 % of a 0.23-delta one, against 0.8 % for an 8-day ATM. This
   matches the practitioner rule that decay accelerates in the last 2–3 days and is heaviest on expiry day for ATM
   strikes [W17] (grade C), and the SEBI observation that very short-dated options are highly sensitive to small
   index moves [W1 p. 36–37].
3. **Cheaper OTM options do not fix reward:risk.** Across all strikes and both expiries R:R at T1 stays 0.64–0.80,
   because the geometry (0.28 up vs 0.44 down) dominates. Convexity improves OTM R:R slightly (0.80 at delta 0.23) but the
   flat-hour bleed (14 %) and the cost share (4.7 % of R) rise with it.
4. **IV is not flat across strikes or expiries.** The 6 Oct series trades at 16–19 % IV, the 8-day series at 13.3–15.5 %;
   PE IV exceeds CE IV by ≈ 1 vol point (skew) [L]. Buying the expiring series means paying the highest IV per unit of
   time and then facing the fastest decay.

**Delta band guidance — verification.** The common retail guidance is 0.5–0.7 (ATM to slightly ITM) for directional
intraday option buying [W18] (broker blogs; grade C) and "ITM options give a higher probability of profit, OTM need a
bigger move to break even" [W18]; Zerodha Varsity gives only the definitions (ATM ≈ 0.5, ITM → 1, OTM → 0) [W19].
I found **no peer-reviewed or exchange source** for a specific "0.4–0.6" or "0.5–0.7" band; treat both as **UNVERIFIED
practitioner convention (C)**. **DISAGREE/EXTEND with `05` section 8:** `05` records 0.5–0.7 as practitioner guidance
and rates it NEEDS DATA, which I endorse; I add that for NIFTY and ₹1,500, the budget, not the delta band, is the
binding constraint (section 3).

### 2.3 Expected value, win rate and payoff (the part retail forgets)

- **Baseline on the underlying** *(derived; same as `05` fact 3)*: with target 0.28 ATR and stop 0.44 ATR, a driftless
  price reaches the target first with probability 0.44 / (0.44 + 0.28) = **61 %**, and the expectancy is
  0.61 × 0.28 − 0.39 × 0.44 ≈ **0.00 ATR** before costs. MIA's measured T1-before-stop is 52–54 % of resolved
  (backtest `docs/BACKTEST.md:119-124`; 5 Oct 54 % of resolved, 31 % of all legs, `06` section 1): below the
  no-skill baseline, so the signal as currently priced has no demonstrated edge.
- **Break-even win rate for a long option at R:R r**: p* = 1 / (1 + r) ignoring costs. At r = 0.7 that is 59 %; adding
  costs of ≈ 0.02–0.05 R per round trip raises it to ≈ 61–64 %. So even a perfect-knowledge reader of the underlying
  at 61 % is at break-even; real edge must come from the *signal*, not the strike.
- **Win rate vs payoff trade-off by moneyness** *(reasoning from the tables)*: ITM/ATM has the highest delta, so the
  premium follows the underlying (win rate on the *premium* ≈ win rate on the underlying) but each win is smaller per
  rupee risked only because the stop is wide; OTM has a lower win rate on the *premium* for the same underlying move
  (it must overcome a larger theta share) and a larger percentage payoff when the move is big and fast. For small
  moves (0.28 ATR) the percentage payoff gain is too small to pay for the extra theta (section 2.2 point 3).
- **Where long options have positive expected value** (practitioner + literature, grade B/C): when the expected move
  is *large relative to the implied move* and *fast*, implied volatility is not already elevated (IV rank low), there
  is enough time that theta is small relative to the expected move, and the strike is liquid [W20][W21][B6].
  A breakout from a compressed range, in a low-IV regime, with expiry ≥ 5 trading days, fits. A breakout after the
  move has started (MIA's alert arrives a median 15 minutes after the trigger bar, `06` section 1), on expiry day, in
  a high-IV regime, does not.

### 2.4 Choosing among the instruments

| Instrument | Exposure | Max loss | Pros | Cons | Fits the budget? |
|---|---|---|---|---|---|
| Long ATM / slightly ITM call or put (delta 0.5–0.7) | Highest delta, highest gamma+theta near expiry | Premium (not the budget); stop-limited in practice | Best premium response to the move; tight quotes on NIFTY; MIA's current index pick | Rupee risk at a market-standard stop is 2–3 × the budget at NIFTY lot 65 | Rarely (section 3) |
| Long OTM (delta 0.2–0.4) | Convex; premium is mostly time value | Premium | Small rupee risk per lot; high % payoff on large moves | Theta share 14 %/h on expiry-eve; spread 1–5 % of a small premium; fixed ₹40 brokerage is 4–6 % of a ₹1,000 premium; needs the move to be large and fast | Yes at delta ≲ 0.22, with the caveats |
| Vertical debit spread (bull call / bear put) | Net delta ≈ 0.05–0.3; less theta/vega | Net debit (hard-capped) | Cheaper, lower IV sensitivity, defined risk, breakeven closer than a naked OTM | Capped profit; 4 orders; **tiny intraday response** (net delta 0.09 for the 8-day 22550/22650); T1 gain ≈ ₹110–185 against ≈ ₹100 costs | Only if debit ≤ budget (width 50, ≈ ₹1,500) *and* held days, not minutes |
| Cash / ETF / stock (linear) | Delta 1, no theta, no IV | Stop distance × quantity | Sized exactly to the budget; costs 0.03 % of notional intraday; no expiry | Capital, margin, cannot "short" via options risk limits; NIFTY ETF vs index tracking: **UNVERIFIED** here | **Yes, by construction** |
| Futures | Delta 1 | Stop distance × lot | Linear, liquid | One NIFTY lot ≈ ₹65 per point → a 101-point stop = ₹6,565 | No |
| No trade | — | 0 | Avoids negative-carry trades | — | n/a |

Source for the spread facts: Varsity says a bull call spread is for a *moderate*, not aggressive, view; net debit is the
maximum loss; breakeven = lower strike + debit; profit capped at width − debit [W22]. Practitioner sources agree that
debit spreads carry positive vega but less than a single option, lower the breakeven and cap the upside [W23] (grade
C). *My additions (derived from [L]):* priced at MIA's stop and target, the spread keeps R:R at 0.54–0.72.

### 2.5 Vertical debit spreads versus long options (numbers)

Priced from [L] (buy at ask, sell at bid, ATR 230, one trading hour):

| Spread (CE) | Debit / lot | Max profit / lot | Loss at stop move | T1 gain | R:R (T1 / stop) | Net delta |
|---|---|---|---|---|---|---|
| 6 Oct 22550 / 22650 | ₹2,801 | ₹3,699 | ₹1,353 | ₹ ≈ 900 | 0.66 | 0.22 |
| 6 Oct 22600 / 22700 | ₹2,103 | ₹4,397 | ₹1,168 | ₹ ≈ 830 | 0.71 | 0.20 |
| 13 Oct 22550 / 22700 | ₹4,842 | ₹4,908 | ₹890 | ₹ ≈ 540 | 0.61 | 0.13 |
| 13 Oct 22550 / 22650 | ₹3,321 | ₹3,179 | ₹594 | ₹ ≈ 360 | 0.60 | 0.09 |
| 13 Oct 22600 / 22650 (width 50) | ₹1,553 | ₹1,697 | ₹290 | ₹185 | 0.64 | ≈ 0.04 |

Takeaways: (1) at the technical stop a *wider* 8-day spread loses ₹590–890, inside the budget, but the same spread
can lose its full debit (₹3,300–4,800) if the stop is gapped through or the thesis fails slowly; (2) the only spread whose
**maximum** loss is inside ₹1,500 is the narrow one, and its T1 gain (₹185) is smaller than its round-trip cost
(≈ ₹100: four orders at ₹20 + STT/charges, `config/costs.yaml`); (3) spreads are a **multi-day** structure (profit is
realised toward expiry, when the short leg decays), not an intraday one. The 6 Oct spreads respond more (net delta
0.2–0.3) but carry the expiry-eve risk (gamma, pin risk, no calendar-spread margin relief on that day [W3]).

**User decision implied (not mine to take):** "₹1,500 maximum loss per trade" can mean (a) loss at the technical stop
(how R-083 and `risk_gate.py:202-211` use it), or (b) hard worst-case loss. For a long option or a spread, (a) and (b) differ
by 2–5×. (a) is the market-standard definition; (b) is satisfied only by a narrow spread or the linear vehicle.

### 2.6 When NOT to buy options (trade the cash/ETF or stand aside)

Decision rules (reasoning; each is a hypothesis to validate, section 5):
1. The risk of one lot at the market-standard stop exceeds the budget *and* only delta ≲ 0.2 contracts fit → the system
   should say "does not fit at one lot" and offer the linear vehicle sized to the budget (this is exactly the over-budget
   response R-083 already mandates).
2. The idea's contract is on expiry day or the day before and the horizon is more than ~1 hour (theta bleed 5–14 %
   per flat hour [L]).
3. A scheduled event is inside the holding window (RBI MPC, Budget, the stock's results): IV is inflated before and
   collapses after, so a right-direction move can still lose [W24] (grade C; one source gives NIFTY Budget-day ATM IV
   falling from ≈ 22–28 % to ≈ 12–16 % within hours — figure from a practitioner page, **UNVERIFIED**).
4. IV rank/percentile is high (≥ 70) → favours selling premium or spreads, not buying [W20] (grade C); below ~30 favours
   buying [W20]. India VIX percentile is already computed for selection (`config/selection.yaml:56-57,78`, 252-day).
5. No live quote, spread above the R-based limit, or the volume/OI thresholds fail (section 2.7).
6. The signal is not validated on the underlying (T1-before-stop above 61 % after costs). Otherwise stand aside.

### 2.7 Expiry selection and expiry-day dynamics

| Choice | Theta/gamma | Pros | Cons | Verdict (reasoning; grade C) |
|---|---|---|---|---|
| Current weekly, ≥ 5 trading days left | Moderate | Tight quotes, high OI | Higher IV on the nearest series at times [L] | Reasonable default |
| Current weekly, expiry-eve or expiry-day | ATM theta ≈ 50 %/day, gamma 2.4× | Cheap premium; SEBI shows ≈ 59–75 % of retail turnover is here [W1] | Highest decay and slippage; SEBI's 2024 paper: expiry-day trading "largely speculative" [S4] | Avoid for long options unless the hold is minutes and the user accepts it |
| Next weekly (6–13 calendar days) | ATM theta ≈ 6–7 %/day, flat-hour bleed ≈ 0.8 % | Lowest decay per rupee of rupee-risk-adjusted payoff in my tables; liquid (OI ≈ 3,000–37,000 lots/strike on 13 Oct [L]) | Larger premium per lot (₹13,000 for ATM) → rupee risk larger | Default for index when options are used |
| Third weekly / monthly (14+ days) | Theta ≈ 2–4 %/day | Lowest gamma; best for multi-day holds | Spreads 1.4–6 % on some strikes at 14 days [L]; low volume on some | Only with measured liquidity |

The system's index rule (`index_min_days_to_expiry: 2` calendar days, `ideas.yaml:76`) on a Monday correctly skips the
Tuesday weekly (1 day) and picks the 13 Oct series (8 days), but on a Friday it admits the Tuesday series (4 calendar
days = 2 trading days). `05` section 8 already recommends testing 2/3/5; I add: count **trading** days, not calendar days.

### 2.8 Liquidity filters, lot size and costs

- **Lot size 65 verified.** NSE circular NSE/FAOP/70616 (3 Oct 2025): NIFTY 75 → 65; weekly contracts from the 6 Jan 2026
  expiry, monthly from 27 Jan 2026 [W14] (search summary of the circular; grade A in substance); NIFTY ladder 25 → 75 per
  FAOP64625 (18 Oct 2024) [W25]; the live chain on 5 Oct 2026 reports `"lot_size": 65` [L]. **Expiry weekday = Tuesday** since
  1 Sep 2025 [W16], consistent with [L].
- **Liquidity on NIFTY is excellent near the money, poor in the tails.** [L] 6 Oct series: ATM bid-ask 0.3–1.0 points
  (0.4–1.2 % of premium); OTM ≥ 22750 CE spreads 2.8–5.2 % of a ₹8–15 premium; far ITM with null IV and a ₹100+
  bid-ask (22550 CE ITM wing: bid 888 / ask 1,023, IV 118 %) must be filtered. Volume/OI units are *units*, not lots
  (section 5.2).
- **Spread limit (reasoning, from `05` section 8):** (ask − bid) × lot ≤ 10 % of the idea's rupee risk *and* ≤ 2 % of
  premium. At R = ₹1,500 and lot 65 that is a spread ≤ ₹2.3 per unit; ATM NIFTY passes, the 3-strike-OTM expiry-eve call
  (0.45 spread = ₹29/lot) passes in rupee terms but fails 2 % on 5-point premiums.
- **Costs (current rates, as in `costs.yaml`, matched in `05` section 9):** brokerage ₹20 per executed order; STT 0.15 %
  of premium on the **sell** side from 1 Apr 2026 (was 0.10 %); futures STT 0.05 % [W26][S8]; NSE transaction charge
  0.03553 % of premium; stamp 0.003 % buy; GST 18 % on brokerage + charges. My computed round trip on one 65-lot at
  premium ₹100–200: ₹65–95, i.e. 2–3 % of a ₹3,000 R; on a ₹14 premium (₹910) it is ₹53, i.e. 5.8 % of the position
  and 4.7 % of R. **A fixed ₹40 of brokerage punishes small premiums**, so cheap OTM lottery tickets are
  disproportionately expensive. SEBI: individuals paid ≈ ₹31,628 per head in costs in FY26 [W1/W13]. A spread's
  four orders cost ≈ ₹100 + STT — larger than the T1 gain of a width-50 spread.

---

## 3. Staying within limits: sizing so that a stop-out loses at most the budget

### 3.1 The rule (market standard, R-083)

1. The **stop** comes from the market, not from the budget: the technical invalidation level (opening-range edge,
   previous-day level, VWAP — what the engine already computes) or the system's 0.44 ATR rule. **Never move it in to fit.**
2. Convert the underlying stop distance D into **premium loss per unit** with delta *and* gamma, or simply reprice
   the contract at the stop price (this is what the system already does: `staged.py:291-305` computes the premium at the
   stop with Black-Scholes at the entry IV; `options.py:167-185` maps the invalidation to a premium):
   `loss_unit = ask_entry − P(spot − D, t_exit, IV)`  (exact) ≈ `|Δ|·D − ½·Γ·D²` (first order).
3. Add an execution allowance: half-spread on exit + a stop-limit slippage buffer + round-trip statutory costs
   (≈ ₹55–95 per NIFTY lot) *(derived)*; and a gap/jump multiplier if the contract is thin.
4. **lots = floor( min(per-trade budget, daily budget remaining) / (loss_unit × lot_size + costs) )**.
   Daily budget remaining = ₹2,500 − realised loss today − open risk of other positions. After one full ₹1,500 stop the
   second trade may risk ₹1,000 (`risk_gate.py:214-232` already enforces the arithmetic; it assumes `lots: 1`,
   `risk.yaml:53`).
5. If lots = 0: do not force it. Options in order: (a) a **lower-delta contract in the same expiry** only if its own
   spread, volume and theta pass (it risks less per lot); (b) a **farther expiry with lower gamma** (smaller premium
   move per underlying move: compare the 6 Oct and 13 Oct tables — at equal delta the 8-day series has half the gamma
   and a fifth of the hourly bleed, but a bigger premium); (c) a **defined-risk debit spread**, with the section 2.5
   caveats; (d) the **linear vehicle** sized to the budget; (e) **skip**. Do **not** tighten the stop. The tracked
   "limit exit at −₹1,500" remains a loss backstop for positions already held (as `05` section 3 recommends), never a
   reason to call an oversized position valid.

### 3.2 Worked example A — NIFTY, lot 65, 5 Oct-like numbers (illustrative)

Inputs [L] + assumptions: spot 22,555.75; long call breakout; stop = 0.44 × 230 = 101 points below; T1 = +64 points;
budget ₹1,500 per trade, ₹2,500 per day (no loss yet).

| Candidate | Ask | Δ | Loss per lot at the stop (reprice) | + round-trip costs | Lots that fit ₹1,500 | Comment |
|---|---|---|---|---|---|---|
| 13 Oct 22550 CE (ATM, 8 d) | 201.15 | 0.54 | ₹3,338 | ₹72 | **0** | 2.2× budget |
| 13 Oct 22700 CE (OTM 3, 8 d) | 127.50 | 0.40 | ₹2,503 | ₹62 | **0** | 1.7× budget |
| 6 Oct 22500 CE (ITM 1, 1 d) — what MIA's index rule picks on a Tuesday-eve | 107.55 | 0.62 | ₹3,693 | ₹57 | **0** | 2.5× budget |
| 6 Oct 22700 CE (OTM 3, 1 d) | 23.55 | 0.23 | ₹1,123 | ₹49 | **1** (₹1,172) | R:R 0.80; 14 % flat-hour bleed; spread 1.1 % |
| 13 Oct 22550/22700 spread | 74.50 debit | net 0.13 | ₹890 at the stop; ₹4,842 max | ≈ ₹100 | **1** at the stop; fails max-loss definition (b) | T1 gain ₹540 |
| 13 Oct 22600/22650 spread | 23.9 debit | ≈ 0.04 | ₹290 at the stop; ₹1,553 max | ≈ ₹100 | 1 (max ≈ budget) | T1 gain ₹185 < cost |
| NIFTY ETF / cash, MIS (linear; illustrative price ₹225, 1 point ≈ ₹0.01) | — | 1.0 | 1,485 units × ₹1.01 ≈ ₹1,500 | ≈ ₹150–200 | 1,485 units (≈ ₹3.3 lakh notional) | Needs margin; ETF premium/tracking **UNVERIFIED** |

The honest conclusion for a user with a hard ₹1,500: for NIFTY at lot 65, **an option with a market-standard stop rarely
fits**; what fits is either a delta-0.2 expiry-eve call (high decay), a spread held for days, or a linear vehicle. This
is the arithmetic behind 5 Oct's median ₹3,162 risk per lot (`06` section 1) — a result of strike/stop geometry, not
a bug.

### 3.3 Worked example B — one liquid stock option (illustrative; not a real quote)

Assume spot ₹1,200, lot 500 (contract ≈ ₹6 lakh, inside the ₹5–10 lakh stock-derivative band `05` [S23], band
UNVERIFIED), daily ATR 2.2 % = ₹26.4, stop 0.44 ATR = ₹11.6, IV 28 %, entry at the ask ≈ 0.75 % above mid, T1 0.28 ATR.
Budget per unit = 1,500 / 500 = ₹3.00.

| Strike | DTE | Mid | Δ | Loss per unit at stop | Loss per lot | Lots fit | T1 R:R | RT cost / lot |
|---|---|---|---|---|---|---|---|---|
| 1150 (ITM) | 20 | 65.0 | 0.77 | ₹9.28 | ₹4,640 | 0 | 0.56 | ₹130 |
| 1200 (ATM) | 20 | 33.5 | 0.53 | ₹6.26 | ₹3,130 | 0 | 0.59 | ₹91 |
| 1250 (first OTM, MIA's rule) | 20 | 14.2 | 0.30 | ₹3.36 | ₹1,682 | **0** (12 % over) | 0.62 | ₹66 |
| 1300 | 20 | 4.9 | 0.13 | ₹1.42 | ₹708 | 1 | 0.64 | ₹54 |
| 1250 (first OTM) | 8 | 4.64 | 0.18 | ₹1.86 | ₹930 | 1 | 0.68 | ₹54 |
| Cash | — | — | 1.0 | ₹11.6 / share | 129 shares for ₹1,500 | 129 sh | 0.64 | ≈ 0.03 % of notional (₹1.55 lakh) |

Observations: (1) MIA's first-OTM stock pick is 12 % over budget on this setup and fits only close to expiry (8 days) —
where `ideas.yaml:75` (6 days) allows it but theta rises; (2) cheaper, farther strikes fit the budget by being almost
worthless, so a "fits" result must always be read with the delta and theta share beside it; (3) the stock cash vehicle
(MIS, intraday) fits exactly.

### 3.4 Circuit breakers, consecutive losses and how professionals express limits

| Practice | Convention | Source / grade |
|---|---|---|
| Per-trade risk as % of capital, size from the stop | 1 % (Tharp), ≤ 2 % (Elder); position = risk ÷ stop distance | [R17][R18][B1][B2] via `05` section 2; grade C |
| Monthly stop | Elder's 6 % rule: never lose more than 6 % of capital in a month; stop trading / secure profits if reached | [W27] (secondary page); grade C |
| Daily limit | 2–3 R or a fixed % per day is desk convention; no primary source found — **UNVERIFIED**; the user's ₹2,500 = 1.67 × the per-trade limit | `05` section 2 |
| Consecutive losses | Pause after 2 (config `risk.yaml:8`, UNVALIDATED); cooldown 30 minutes (`risk.yaml:16`) | system; **UNVERIFIED** as industry norm |
| Broker-side brake | Zerodha Kill Switch (12 h lockout) and Nudge, motivated by overtrading being the top cause of retail losses | [S19] |
| Professional desks | Gross/net/delta/vega/gamma/stress-loss and time-at-risk limits | [W9]; grade C |
| Behaviour | Higher activity correlates with higher loss: SEBI regular traders' turnover ≈ 45.7 × portfolio value, higher average loss; 5 Oct user session: 55 orders, 20 legs, 15 in next-day-expiry options (`06` section 1) | [W1]; `06` |

Reasoning: the missing pieces in the system are (a) a weekly and monthly brake (`05` section 2 rule 2), (b) a **capital**
figure so the limits can also be shown as % (none in `risk.yaml`), and (c) counting **open risk** against the daily
budget, not just realised loss (`_daily_loss_remaining` uses realised loss only, `risk_gate.py:214-232`), because a
second position opened while the first is still open can breach ₹2,500 before either closes.

### 3.5 What to do when one lot exceeds the budget: the decision order

```
risk_per_lot(contract, stop) ≤ min(₹1,500, daily remaining)?  → lots = floor(...), show it.
else, in order, show each that passes its own liquidity/theta checks:
  1. lower-delta contract, same expiry   (fits; check theta share/hour, spread %, cost % of R)
  2. farther expiry, same delta          (lower gamma; premium larger; check spread/OI)
  3. debit spread, if horizon >= 1 day   (state both "loss at stop" and "max loss = debit")
  4. linear vehicle sized to the budget  (shares/ETF; needs capital and margin: user setting)
  5. skip: "does not fit at one lot at the market-standard stop"
never: tighten the stop.
```

---

## 4. Comparison with what MIA does today

File:line references are from this checkout today.

| Topic | MIA today (file:line) | Research / my finding | Verdict |
|---|---|---|---|
| Index strike | `choose_staged_contract(..., index=True)`: nearest **100-point strike on the in-the-money side** (CE: at-or-below spot; PE: at-or-above) (`staged.py:135-138`, `ideas.yaml:73`); at 22,555 a CE would be 22500 (delta ≈ 0.62), a PE 22600 (delta ≈ −0.58) | ITM/ATM is the practitioner convention for short-hold directional trades (C); but it maximises rupee risk per lot (₹3,300–3,700 at the stop) | **Agree** with the convention; **gap**: no check that one lot fits |
| Stock strike | First OTM (`staged.py:139-145`, `strike_rule: first_otm`, `ideas.yaml:73`); `atr_target` alternative exists | Delta ≈ 0.3 (derived in 3.3); cheaper but needs a bigger move and carries a larger theta share | **Inconsistent** with the index rule (ITM vs OTM); needs data |
| Index expiry | Nearest with ≥ 2 **calendar** days (`ideas.yaml:76`, `staged.py:128`), exit not defined for index in `exit_days_before_expiry: 2` (`ideas.yaml:46`) | Count trading days; expiry-eve/expiry-day gamma and theta (2.2, 2.7) | **Gap/risk**: Friday picks the Tuesday series with 2 trading days |
| Stock expiry | ≥ 6 (staged, `ideas.yaml:75`) / ≥ 7 (intraday, `:42`) calendar days; exit 2 days before expiry (`:46`) | Physical-settlement margin ramp starts at E−4 (`05` section 8) | Agree with the floor; E−4 not applied (`05` already flags) |
| Contradictory floors | `risk.yaml:29` `min_days_to_expiry: 1` vs `ideas.yaml:76` 2 | One source of truth | `05` already flags |
| Stop | Staged: premium at underlying 0.44 ATR adverse, floor 12 % below entry (`ideas.yaml:78-79`, `staged.py:301-302`); intraday: premium at the underlying invalidation, floor 17.5 % (`options.py:176-178`, `ideas.yaml:43`) | A stop at an underlying level plus a premium backstop is the right structure (`05` section 3); it uses entry IV, so a gamma-aware reprice | **Agree**; unrevealed: the stop ignores vega (IV change) and time elapsed |
| Stop for the user's positions | R-083 removed the limit-stop tightening (BOARD T-271 IN REVIEW) | Never tighten the stop | **Agree** (verify at review) |
| Targets | 0.28 / 0.52 / 0.76 ATR (index plan 0.26 / 0.48 / 0.9) from the Liquide derivation (`ideas.yaml:77,83`, `LIQUIDE_PLAN.md`); intraday family targets 1.0 / 1.5 / 2.33 R of premium (`ideas.yaml:44`) | Reward:risk to T1 median 0.71, 0 of 67 reach the 1.5 minimum (`06` section 1); baseline probability 61 % | **Risk**: geometry has zero underlying expectancy |
| Risk gate checks | per-trade ₹ at 1 lot (`risk_gate.py:202-211`), daily remaining (`:214-232`), R:R, spread/volume/OI/premium chase **advisory** and UNAVAILABLE without a live quote (`risk.yaml:72-74`) | A mandatory live quote is needed (`05` section 8) | **Gap** |
| Sizing | `lots: 1` assumed for every check (`risk.yaml:53`); no "lots that fit" in the gate itself (BOARD T-271 text mentions "lots that fit or skip" for outputs; confirm it is delivered) | lots = floor(budget / loss per lot) | **Gap/EXTEND** |
| IV / event filter | None: no IV, IV percentile, India VIX or event input in `risk_gate.py` checks or `strategies.yaml` option families; VIX percentile exists only in the selection pipeline (`selection.yaml:56-57,78`) and the backtest regime (`backtest.yaml:60-61`) | IV rank and event days drive buy/sell structure (2.6) | **Gap** |
| Greeks | `bs_delta` and `implied_vol` exist (`options.py:19-48`) but delta is only recorded on the intraday family (`OptionLevels.delta`, `options.py:158-165`); not shown for the staged family, not used for selection or sizing | delta is the sizing knob (3.1) | **Gap** |
| Daily/weekly limits | Daily ₹2,500 realised only; no weekly/monthly | 6 % monthly (Elder) etc. | `05` already flags; **plus** open-risk gap |
| Costs | Statutory block matches published rates (`05` section 9); slippage fallback 0.5 %/side | Fixed ₹40 brokerage dominates small premiums; 4-leg spreads cost ≈ ₹100 | Add a cost-share-of-R field |
| Premium chase | `max_premium_chase_percent: 10` (`risk.yaml:21`) | Alert recorded median 15 minutes after the trigger (`06`) | Agree; needs the live quote |
| Vehicle | `strategies.yaml` routes every intraday family to `option_buying` (`:133-162`, `:179-184`); the cash vehicle exists for equity ideas (`:81,170,178`) | Linear vehicle fits the budget; options rarely do | **Gap** |

**Risks found against the research (ranked):** (1) risk per lot ≈ 2 × the budget on most contracts (5 Oct, confirmed by my
independent arithmetic); (2) no live-quote liquidity check at approval; (3) expiry-eve / short-DTE index picks on
some weekdays; (4) no IV/event awareness; (5) ITM index vs OTM stock inconsistency; (6) volume/OI unit ambiguity
(section 5.2); (7) no open-risk accounting against the daily budget.

---

## 5. Recommendations (prioritised) and the "Option selection guide" spec

### 5.1 Prioritised list

Each item: change; reason (source); how to validate on the system's own data **before adopting**; user decision?
All are information-first, none changes a trading value tonight (BUILD-RULES rule 4: new keys default to current behaviour).

| # | Change | Reason | Validate before adopting | User decision? |
|---|---|---|---|---|
| 1 | **Option selection guide (information only)** shown with every option idea and, on request, with a signal: candidates ATM and ±1 strike for the chosen expiry with delta, premium, spread %, OI/volume, risk per lot at the technical stop, lots that fit, theta cost to the planned exit time, debit-spread alternative when one lot exceeds the budget (spec 5.3) | Makes the budget conflict visible instead of silently choosing; 5 Oct median ₹3,162 per lot; R-083 | Recompute for all 67 5 Oct legs from archived chain snapshots (T-183) and compare the guide's "fits / does not fit" with the realised outcomes; check every number against an independent Black-Scholes reprice | No (information); wording needs the user (decision/advice boundary, `05` section 12) |
| 2 | **lots-that-fit calculation** in the gate and cards: lots = floor(min(per-trade, daily remaining − open risk) / (loss per lot + costs)); show 0 as "does not fit at 1 lot"; open risk counted against the daily budget | 3.1 steps 3-4; `risk_gate.py:174-183,214-232` | Replay: share of ideas with lots ≥ 1 per family; expected rupee loss at the stop ≤ budget for 100 % of fitted ideas | **Yes**: confirm "loss at the technical stop" vs "worst-case" definition of ₹1,500 (2.5) |
| 3 | **Mandatory live quote** (bid, ask, OI, volume) for an option idea to be approvable; spread limit tied to R and premium; resolve **units** (lots vs units) in `min_option_volume/oi` | `05` section 8; unit mismatch found in [L] | Measure median/90th-percentile spread % by moneyness, time of day and DTE from the archived chain; recompute net expectancy with measured half-spreads | No |
| 4 | **Trading-day expiry floor and an expiry-day/eve rule for index long options** (test 3 and 5 trading days; default stays 2 until measured); keep expiry-day lists separate | 2.2-2.7 (gamma 2.4×, theta ≈ 3×, flat-hour bleed 5–14 % vs 0.8 %) | REAL_OPTION layer: same entries on min-DTE 2/3/5 trading days; compare net expectancy and loss-at-stop, with costs | Yes if the default changes |
| 5 | **Moneyness test**: ITM1 / ATM / OTM1 on identical entries in the REAL_OPTION layer; include the stock first-OTM vs ATM | Index ITM vs stock OTM inconsistency; delta band UNVERIFIED | Backtest `strike_rule` variants (same entry/stop/target); report expectancy per R and per ₹1,000 of premium, with measured spreads | No (replay only) |
| 6 | **IV and event annotations** on each idea: ATM IV, IV percentile (India VIX 252-day for NIFTY; own IV history for stocks), "event in window" from `market_events` (RBI MPC, the stock's results, Budget). Annotation first, not a block | 2.6 rules 3-4; [W24][W20] | Label each past idea with IV rank and event flag; compare T1-before-stop and net result of the top vs bottom IV tercile and event vs non-event; enough sessions (T-186 ≥ 20) | Yes before any block |
| 7 | **Vehicle selector**: when lots = 0 offer the linear vehicle sized to the budget (cash/ETF/stock MIS), clearly labelled; needs a user-entered capital/margin setting | 3.1, 3.5; fits ₹1,500 by construction | Replay the *underlying* signal with cash costs (`05` section 1 rule 1): if the signal does not beat 61 % after costs, hold the family regardless of vehicle | **Yes**: capital figure and permission to show a cash alternative (decision-support boundary) |
| 8 | **Spreads only for multi-day horizons**; show loss-at-stop and max-loss (debit) separately; include four-leg costs | 2.5 | Extend the cost model to multi-leg; replay a bull-call / bear-put structure only on setups with ≥ 2-day holds | No |
| 9 | **Greeks panel in the idea card**: delta, gamma, theta, vega computed from the chain IV (the guide's backend) with an outlier filter | The chain has no greeks (5.2) | Cross-check against an independent BS implementation and against Kite's own greeks if ever exposed (**UNVERIFIED** that Kite exposes them) | No |
| 10 | **Weekly/monthly loss brakes and a capital field** (from `05` section 2) plus **open-risk accounting** | 3.4 | Tracker history: P&L by trade number within the day; P&L after a loss within 30 minutes | Yes (amounts) |

### 5.2 What the Insight option chain carries (read from the payload, [L])

`GET http://127.0.0.1:8004/api/market/option-chain/NIFTY` (and `?expiry=YYYY-MM-DD`; the default is the nearest expiry,
one expiry per call; I confirmed the `expiry` parameter works for 13 and 19 Oct):

- **Top level:** `symbol, spot_price (22555.75), atm_strike (22550), strike_step (50), lot_size (65), expiry,
  expiry_list [6 Oct, 13 Oct, 19 Oct, 27 Oct, 3 Nov, 23 Nov], pcr, pcr_atm_5, max_pain, total_ce_oi, total_pe_oi,
  source ("KITE_CLOSED" after hours), provider ("KITE"), timestamp, oi_change_status ("LOADING ..."), source_selection`.
- **Per strike (41 strikes ≈ ATM ± 1000 points), `CE` and `PE` each:** `strikePrice, expiryDate, lastPrice, change,
  pChange, openInterest, changeinOpenInterest, totalTradedVolume, impliedVolatility (percent), bidprice, askPrice,
  open, buildup, tradingsymbol, timestamp`.
- **Greeks present? No.** There is no delta, gamma, theta or vega. **IV is present** but is `null` on some in-the-money strikes and
  implausible on others (e.g. 118.88 for a deep-ITM expiry-eve CE with ₹888/₹1,023 bid/ask). Delta/gamma/theta/vega must be
  computed locally from the mid, spot, strike, time and r (the repo's `options.py` has `bs_price`, `bs_delta`,
  `implied_vol`); for strikes within ±N ATR with a sane two-sided quote and `IV` between ≈ 5 % and 80 %.
- **Units.** `openInterest` and `totalTradedVolume` are in **units (quantity)**: every OI figure I checked divides exactly
  by 65 (e.g. 22550 CE OI 6,583,590 = 101,286 × 65; `total_ce_oi` 165,043,710 = 2,539,134 × 65). `risk.yaml:27-28` states
  the thresholds in "contracts". If the gate compares lots to units the threshold is wrong by 65×.
- **Not in the payload:** bid/ask sizes (depth), previous-session OI (loading), historical IV (needed for IV
  percentile; use India VIX or stored snapshots for NIFTY), per-expiry term structure in one call (needs one call per
  expiry), exchange greeks.
- **Freshness:** `source: KITE_CLOSED` and `timestamp 16:54 IST` means the guide must label closed-market data and
  disable "live" language outside the session.

### 5.3 Spec: the information-only "Option selection guide" (nothing is built tonight)

Purpose: for an idea or a signal on an underlying and side (CE for a break up, PE for a break down), show how the
candidate contracts compare against the user's budget, so the user decides. **It never recommends, ranks as "best", sends
an alert, creates an approvable item or touches an order.** Every card carries "Information only — not advice. Closed-market /
replay data is not a live quote."

**Inputs**
- Underlying spot, the engine's technical stop (underlying level) and T1/T2/T3 (underlying levels) — already on the idea
  (`underlying_invalidation`, `levels.py:176-197`).
- Chain from Insight for the chosen expiry (`?expiry=`) — spot, strikes, lot size, quotes, IV, OI, volume. Chosen expiry =
  the idea's contract expiry; optionally also the next weekly for a lower-gamma comparison.
- Planned exit time (default: the idea's `idea_expiry`/the time-stop if enabled, else 60 minutes after entry).
- Budget keys: `max_risk_per_trade_rupees`, `max_daily_loss_rupees`, realised loss, open risk (Tracker).
- Costs from `config/costs.yaml`.

**Candidates:** the ATM strike and one strike either side in the chain's own step (50 for NIFTY), same side (CE/PE) —
so 3 rows; plus, if the idea's own contract is not among them, the idea's contract as a fourth row marked "MIA idea".

**Per row**
| Field | How computed |
|---|---|
| strike, expiry, DTE (calendar and trading), lot | chain |
| bid / ask / mid, spread % of mid, spread ₹ per lot | chain; spread ₹ = (ask − bid) × lot |
| delta, gamma, theta/day, vega | BS from chain IV; outlier-filtered; "n/a" when IV missing |
| IV | chain `impliedVolatility`; plus ATM IV vs India VIX percentile (NIFTY) |
| OI, day volume in **lots** | chain ÷ lot (units → lots) |
| liquidity flags | spread ≤ limit; OI/volume ≥ thresholds (config, measured later) |
| **risk per lot at the technical stop** | `ask − BS(stop underlying, t_exit, IV)` × lot + costs (+ slippage buffer) |
| **lots that fit** | `floor(min(budget, daily remaining − open risk) / risk per lot)`; "0 — does not fit" when < 1 |
| **theta cost to the planned exit** | `ask − BS(spot, t_exit, IV)` × lot at a flat underlying, in ₹ and % of premium |
| cost share of R | round-trip costs ÷ risk per lot |
| reward:risk to T1 | `BS(T1) − ask` ÷ risk, premium terms |
| flags | EXPIRY_DAY / EXPIRY_EVE; EVENT_IN_WINDOW; IV_RANK_HIGH; DELTA_TOO_LOW (< 0.2) / DELTA_HIGH |

**When lots = 0 for every candidate**, add an "Alternatives" block, in this order, each with the same fields where
applicable: (1) lower-delta contract same expiry; (2) same-delta contract in the next expiry; (3) **vertical debit
spread** (buy the chosen strike, sell the strike 50–100 points further; show debit, max loss, max profit, breakeven,
loss at the stop, T1 gain, four-leg costs, net delta; mark "multi-day structure; small intraday response" when net
delta < 0.15); (4) linear-vehicle size = `floor(budget / stop distance)` with notional and a note that margin applies;
(5) "Skip: does not fit at one lot at the market-standard stop". The stop is never altered.

**Output (API sketch)**
```json
{"as_of":"...","source":"KITE_CLOSED|LIVE|REPLAY","info_only":true,"underlying":"NIFTY","side":"CE",
 "spot":22555.75,"stop_underlying":22454.5,"t1_underlying":22620.1,"planned_exit":"11:00",
 "budget":{"per_trade":1500,"daily_remaining":2500,"open_risk":0},
 "rows":[{"strike":22550,"expiry":"2026-10-13","dte_trading":5,"ask":201.15,"bid":200.05,"spread_pct":0.55,
          "iv":13.69,"delta":0.54,"gamma_100":0.087,"theta_day":-13.5,"oi_lots":6940,"volume_lots":76305,
          "risk_per_lot_at_stop":3338,"lots_fit":0,"theta_to_exit_rupees":98,"cost_pct_of_r":2.2,
          "rr_t1":0.68,"flags":["DELTA_OK"]}],
 "alternatives":[{"type":"DEBIT_SPREAD","legs":["+22550","-22700"],"debit":74.5,"max_loss_lot":4842,
                  "loss_at_stop_lot":890,"t1_gain_lot":540,"net_delta":0.13,"costs_lot":100,
                  "note":"multi-day structure; small intraday response"},
                 {"type":"LINEAR","units":129,"notional":154800,"note":"margin applies; user setting"}],
 "notes":["Information only; stop is the market stop, never tightened (R-083)."]}
```
**Ownership/boundaries (reasoning):** the computation belongs in the Orchestrator (it already owns idea levels and the
risk gate); it reads the chain over Insight's HTTP API only (read-only, `CLAUDE.md`); it must not import Athena
packages; the UI (Athena Client/dashboard JS) only displays it. Nothing here approves, ranks as "buy this", or crosses
the "no order execution" rule.

**Acceptance tests (before build):** (a) reprice parity: guide numbers equal an independent Black-Scholes for ≥ 30
contracts; (b) 100 % of "lots_fit ≥ 1" rows have loss-at-stop + costs ≤ budget; (c) null/outlier IV rows show "n/a", never
a number; (d) closed-market data labelled; (e) the units fix (OI/volume in lots).

---

## 6. Validation plan, data needed and open questions

1. **What is validated, and what is not.** The arithmetic is derived from the closing 5 Oct snapshot, one ATR guess
   (230) and unchanged IV; real stops are hit at different times with changed IV and wider spreads in a fast market.
   Nothing here establishes edge. *Every* recommendation in 5.1 has a replay/shadow step first (T-187 governance).
2. **Data missing:** minute bars of option premiums for 5 Oct do not exist on disk (`06` section 2); archived chain
   snapshots (T-183) are the right source for measured spreads; IV history for IV rank on single stocks is not stored
   (**UNVERIFIED**; `selection.yaml` has India VIX only).
3. **Open questions for the user:** (a) the meaning of "₹1,500 maximum loss" (loss at the technical stop vs worst case);
   (b) capital and margin figures to show % and the linear vehicle; (c) wording boundary for the guide (it must stay
   "compare, do not choose"); (d) whether to apply the trading-day expiry floor to index ideas (5.1 #4).
4. **Open regulatory item:** the outcome of SEBI's weekly-expiry review (UNVERIFIED); if weeklies end, the "next
   weekly" row in 2.7 changes.
5. **Not covered:** BANKNIFTY (no weekly since Nov 2024; monthly only), FINNIFTY/MIDCPNIFTY lots; stock-option IV
   skew; margin requirements for the linear vehicle; tax treatment.

---

## 7. Sources (all read 5 Oct 2026; what each supports)

Grades as in section 0. "search summary" = a search engine's summary of the page, not the full text.

**Primary / regulator / exchange**
- [W1] SEBI, *Profits and Losses of Individuals in the Equity Derivatives Segment FY25–FY26*, 20 Aug 2026 — PDF
  https://www.sebi.gov.in/sebi_data/attachdocs/aug-2026/1787233506209.pdf — text extracted locally; supports every figure in
  section 1.2 (loss-maker %, category profits, 99 % algo, expiry concentration, costs, experience, demographics).
  Corroborating secondary reports: https://www.businesstoday.in/markets/story/rs91685-cr-lost-88-of-individual-traders-lost-money-in-fy26-options-drove-92-of-losses-550474-2026-08-21 ;
  https://www.finnovate.in/learn/blog/sebi-fno-trader-losses-fy26-individual-derivatives
- [W2] SEBI FY22–FY24 study (93 %, prop ₹33,000 cr / FPI ₹28,000 cr, algos 96–97 %): search summaries
  https://www.outlookmoney.com/invest/93-of-individual-traders-suffered-losses-in-fo-in-last-3-years-sebi-study ;
  https://in.benzinga.com/24/09/40994647/sebi-study-unveils-93-of-individual-f-o-traders-suffered-losses-between-fy22-and-fy24 (primary release: `05` [S1]).
- [W3] Zerodha Z-Connect on SEBI's index-derivative measures (dates for weekly expiry, contract size, upfront premium,
  calendar-spread margin, expiry-day ELM, intraday position monitoring) —
  https://zerodha.com/z-connect/business-updates/sebis-new-rules-for-index-derivatives-heres-whats-changing (page fetched).
- [W4] Summary of SEBI's 2024 measures (one weekly expiry; ₹15 lakh contract; upfront premium; calendar spread; four
  intraday snapshots from 1 Apr 2025) — https://www.marketcalls.in/market-regulations/key-announcements-and-measures-from-sebi-to-curb-extreme-speculation-in-fo-derivative-trading.html (search summary);
  SEBI consultation paper 30 Jul 2024 context: https://moneylife.in/article/sebi-suggests-changes-in-index-derivative-framework-to-reduce-speculation-recommends-fewer-weekly-expiries-increase-in-contract-size-by-34-times/74788.html (index options 2 % of individual trades FY18 → 41 % FY24; search summary).
- [W14] NSE circular NSE/FAOP/70616, 3 Oct 2025 (NIFTY lot 75 → 65; weekly from 6 Jan 2026, monthly 27 Jan 2026) —
  https://hdfcsky.com/news/nse-revises-market-lot-sizes-for-major-index-derivatives-effective-january-2026 ;
  https://fyers.in/notice-board/revision-in-index-derivatives-contracts-lot-size/ (search summaries; NSE page not opened).
- [W25] NSE circular FAOP64625 (18 Oct 2024) NIFTY 25 → 75; contract value ₹15–20 lakh —
  https://www.kotakneo.com/bulletins/understanding-the-nse-circular-on-contract-size-revision-for-index-derivatives/ (page fetched).
- [W15] SEBI intraday position-limit monitoring: see [W3][W4].
- [W16] NSE Tuesday expiry from 1 Sep 2025 (SEBI nod) —
  https://www.businesstoday.in/markets/stocks/story/nse-receives-sebi-nod-for-tuesday-expiry-bse-thursday-480736-2025-06-17 (search summary).
- [W26] Budget 2026 STT (options 0.10 → 0.15 % premium; exercise 0.125 → 0.15 %; futures 0.02 → 0.05 %, from 1 Apr 2026) —
  https://www.outlookmoney.com/invest/stt-hike-from-april-1-2026-budget-what-it-means-for-futures-and-options-traders (search summary).

**Research**
- [W5] Bakshi & Kapadia (2003), "Delta-Hedged Gains and the Negative Market Volatility Risk Premium", RFS 16(2) —
  https://ideas.repec.org/a/oup/rfinst/v16y2003i2p527-566.html (abstract; supports: delta-hedged long options underperform zero; less
  away from the money; more in high-vol times).
- [W6] Coval & Shumway (2001), "Expected Option Returns", J. Finance 56(3) —
  https://deepblue.lib.umich.edu/items/455dbe73-b56b-44f3-841f-c7751deffc7a (abstract; supports ATM straddles ≈ −3 % per week).
- [W7] India VRP: https://ideas.repec.org/a/eee/reveco/v70y2020icp321-334.html ; https://researcher.manipal.edu/en/publications/dynamics-of-variance-risk-premium-evidence-from-india/ (abstracts via search
  summary; implied volatility persistently exceeds realised in NIFTY options).
- [W8] Bryzgalova, Pavlova & Sikorskaya (2023), "Retail Trading in Options and the Rise of the Big Three Wholesalers", J. Finance —
  https://lbsresearch.london.edu/id/eprint/2827 (search summary: retail loses on average; spreads ≈ 12.6 % on the weekly options retail prefers).
- [W10] Bollen & Whaley (2004), net buying pressure and the implied-volatility function — summary page
  https://dspace.kaist.ac.kr/bitstream/10203/5421/1/2005-115.pdf (search summary; limits-to-arbitrage reading).
- [W12] Beckmeyer, Branger & Gayda (2023), retail 0DTE — https://cxoadvisory.com/individual-investing/retail-0dte-option-trader-performance
  and https://www.bnnbloomberg.ca/day-traders-lose-358-000-per-day-gambling-on-zero-day-options-1.1910634 (secondary summaries).
- [W11] Sinclair, *Positional Option Trading* review — https://robotwealth.com/positional-option-trading-by-euan-sinclair-a-review/
  (page fetched; chapters on edges, structure selection, trade sizing, meta-risks; book pages UNVERIFIED).
- [R4][R5][R7 corrected by W8][S19][S21][S23] — see `05` section 15.

**Education / practitioner (grade C)**
- [W9] Market-maker mechanics and risk limits: https://www.quantt.co.uk/resources/options-market-making-guide ;
  https://gravitee.io/corpus/gen-2335/market-maker/market-maker-inventory-management-and-hedging-strategies.html (search summaries; weak secondary).
- [W13] SEBI-study discussion thread (unverified claims quoted in 1.2): https://tradingqna.com/t/win-rate-capital-experience-what-sebi-found-about-f-o-traders/197266 (forum; page fetched).
- [W17] Theta by days to expiry, NIFTY (illustrative table; I used my own BS instead): https://onetradejournal.com/glossary/theta-decay (page fetched).
- [W18] Strike choice for intraday directional trades (0.5–0.7 delta convention): https://blog.neostox.com/futures-options/how-to-choose-the-right-option-strike-for-intraday-trading ;
  https://algotest.in/blog/itm-atm-otm.md (search summaries; grade C).
- [W19] Zerodha Varsity, delta chapter (ATM ≈ 0.5, ITM → 1, OTM → 0) — https://zerodha.com/varsity/chapter/the-option-greeks-delta/ (page fetched; no strike-selection rule on that page).
- [W20] IV rank guidance (IV rank > ~50–70 favours selling; < ~30 favours buying/debit spreads) — https://tapeboard.com/glossary/what-is-iv-rank ;
  https://civolatility.substack.com/p/iv-rank-explained-a-complete-guide (search summaries; practitioner conventions).
- [W21] Gamma/theta trade-off near expiry — https://ryanoconnellfinance.com/option-gamma/ (search summary).
- [W22] Zerodha Varsity, bull call spread (moderate view; net debit = max loss; breakeven; capped profit) —
  https://zerodha.com/varsity/chapter/bull-call-spread/ (page fetched).
- [W23] Debit-spread properties (lower breakeven; positive but smaller vega; capped upside) —
  https://international.schwab.com/story/option-strategy-spotlight-long-call-vs-bull-call-spread (search summary).
- [W24] IV crush around RBI/Budget — https://onetradejournal.com/glossary/iv-crush ; https://www.sahi.com/blogs/7-volatility-and-options-pricing (search summaries; numerical ranges UNVERIFIED).
- [W27] Elder's 6 % rule — https://www.incrediblecharts.com/trading/6_percent_rule.php (page fetched; secondary).

**Repo evidence:** `mia/orchestrator/ideas/options.py`, `levels.py`, `staged.py`, `risk_gate.py`; `mia/config/ideas.yaml`,
`risk.yaml`, `strategies.yaml`, `costs.yaml`, `selection.yaml`, `backtest.yaml`; `docs/LIQUIDE_PLAN.md`;
`docs/reviews/2026-10/05-trading-domain.md`, `06-trade-analysis.md`, `08-signal-engine-replay.md` (line 193: underlying MFE
median 0.52 R, MAE −0.71 R; no option P&L); `docs/designs/T-310-scanner.md` (breakout/breakdown tags and pre-filter on the
underlying; display only).

## 8. Limits of this research

- Several sources are search-engine summaries of pages (marked); the only primary document I read in full text is [W1].
  Open NSE circular PDFs and the SEBI FY22–FY24 release before quoting a figure outside the repo.
- Practitioner convention (delta bands, IV-rank thresholds, daily-loss conventions) has **no peer-reviewed support** in this
  file; it is grade C and each use is flagged.
- My option numbers use Black-Scholes with each strike's quoted IV, constant IV, a guessed ATR and a one-hour hold; they ignore
  skew shifts, IV changes on the move, partial fills and gaps. They show orders of magnitude and ranks, not forecasts.
- No trader was interviewed; "how big traders make money" is from published research, regulator data and practitioner
  references, not from any firm's books. Prop-firm profit data are gross, before costs, and concentrated.
- This is decision-support research, not advice; the user's decisions (budget definition, capital, vehicle, wording) are
  listed in 6.3.
