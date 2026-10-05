# Edge research: what practitioners do about low win rate and cost drag (T-316)

> **Status: research note, 6 Oct 2026. Nothing here changes the engine, a gate, a threshold or a config. The test of every candidate is in `16-variant-replay.md` (offline replay, observe-only). Each claim carries the URL that was OPENED this session; where only a search-result summary was seen, or the page refused (HTTP 403), the claim is marked UNVERIFIED. Practitioner folklore is labelled as such.**

## 1. The problem in numbers (from `13-engine-validation.md`)

- Net expectancy is about -0.55 R per trade after modelled costs, in development and held out (36 of 36 cells negative).
- Gross R is about -0.07, cost is about +0.49 R. So there are two separate problems: (a) no gross edge on the underlying at a 1R/1.5R target, (b) costs that consume roughly half of every unit of risk.
- A fixed 1R target needs a 74.5% hit rate to break even at that cost; the engine hits about 27%. Even with zero cost a 1R target needs 50%.
- Cost in R is cost divided by the stop distance, so it is large because the stop (the engine's invalidation) is tight relative to price (inferred: about half a percent of price). Anything that widens R relative to price, or cuts per-trade cost, cuts cost R; nothing changes gross edge except better selection or better exits.

Arithmetic used throughout (own derivation): with a win paying W, a loss costing L (1 R at the stop) and round-trip cost c (all in R), break-even win rate p* = (L + c) / (W + L). For a fixed target T this is (1 + c)/(T + 1), which falls as T grows: at c = 0.49: 1R 74.5%, 1.5R 59.6%, 2R 49.7%, 3R 37.2% (zero cost: 50%, 40%, 33%, 25%). The catch is that a wider target is hit less often; whether the product pays is an empirical question, not an arithmetic one.

## 2. What practitioners and published sources actually do

### 2.1 Opening-range breakout (ORB) and "stocks in play"

- Zarattini, Barbon, Aziz (2024), "A Profitable Day Trading Strategy For The U.S. Equity Market", Swiss Finance Institute Research Paper 24-98. Opened: abstract at https://ideas.repec.org/p/chf/rpseri/rp2498.html and summary at https://concretumgroup.com/a-profitable-day-trading-strategy-for-the-u-s-equity-market/. What it says: 7,000+ US stocks, 2016-2023, 5/15/30/60-minute opening ranges; restricting to "Stocks in Play" (unusually high volume, mostly company news) is what makes the strategy work; a top-20 portfolio reports over 1,600% net, Sharpe 2.81, alpha 36% a year versus 198% for the S&P 500.
- Rules as summarised by CXO Advisory (opened, rules visible, results paywalled): https://www.cxoadvisory.com/individual-investing/intraday-trading-of-overactive-stocks-via-opening-range-breakout/. Open above $5, 14-day average volume at least 1M shares, 14-day ATR above $0.50, relative volume at least 100% and among the 20 highest that day; trade the 5-minute range break; stop at 10% of ATR from entry; no profit target (exit at the stop or the close); commission $0.0035 a share; 1% of capital risked, 4x leverage cap. I could not open the paper's own PDF text (the fetch returned binary), so hit rate and profit factor from the paper itself are UNVERIFIED here. A search summary quotes a 24% hit rate and +0.13 R per trade (UNVERIFIED, search result only).
- Key observations for us: (1) the payoff is asymmetric by construction: tiny stop, no target, ride to the close, so a low hit rate (about a quarter) is normal and expectancy comes from the few big winners; (2) the edge is concentrated in a ranking by relative volume (top 20 of thousands), not in "volume above 1.5"; (3) costs were commission only, no spread or slippage.
- Independent replication on five index futures, Jan 2015 - Jun 2026 (a blog post, so weak evidence, but it is the closest analogue to our cost finding): https://www.mql5.com/en/blogs/post/776235 (opened). It reports gross about +0.05 to +0.13 R per trade reproduced, hit rates 20-23%, and "net of costs no market is distinguishable from zero and four of five are negative"; the edge (about 0.1 R) equals typical trading costs. Evidence level: single blog, not peer reviewed.
- Evidence grade: the stocks-in-play result is published (SSRN/SFI working paper) but is one team's backtest on US data with no spread or slippage and no out-of-sample period beyond the sample; treat as promising hypothesis, not established. Relative-volume selection is also the widely used practitioner screen (Aziz's day-trading books; folklore-level, UNVERIFIED).

### 2.2 Trailing exits instead of fixed targets

- Chandelier Exit (Charles Le Beau, popularised by Alexander Elder): long stop = highest high of the last 22 periods minus 3 x ATR(22); short = lowest low plus 3 x ATR(22); default period 22, multiplier 3. Opened: https://chartschool.stockcharts.com/table-of-contents/technical-indicators-and-overlays/technical-overlays/chandelier-exit. StockCharts also lists the limits: it is an exit only (no entry signal), volatile stocks may need a larger multiplier to avoid whipsaws, calm ones a smaller one. The defaults are daily-chart defaults; applying 22 x 3 to 5-minute bars is an extrapolation (stated in the replay as a limitation).
- Why practitioners use trailing exits with breakouts: low win rate, large winners (Zarattini et al. above hold to the close). The general claim "trend-following expectancy comes from few large winners, positive skew" is textbook/practitioner lore: I could not open a source stating win rates (the AQR "Century of Evidence" paper, Hurst, Ooi, Pedersen, was found but the relevant figures were not seen), so the win-rate-and-skew claim is UNVERIFIED here and is labelled folklore.
- Partial exits (take half at 1R, move the stop to break-even, trail the rest) are a standard retail/prop practice (Aziz-style books; folklore, UNVERIFIED). Note it adds an order and therefore cost; we cost it as two round trips.

### 2.3 Time-of-day

- Volume, volatility and spreads are U-shaped through the session: heavy near the open and close, thin at midday (Wood, McInish, Ord 1985; Admati and Pfleiderer 1988). Search-result summary only, source pages not opened: UNVERIFIED. It is widely used as "avoid midday chop", which is folklore built on that fact; "avoid midday" itself is not shown to raise expectancy by those papers.
- Gao, Han, Li, Zhou (2018), "Market intraday momentum", Journal of Financial Economics 129(2): the first half-hour market return predicts the last half-hour return on the S&P 500 ETF, stronger on volatile and high-volume days. Opened: https://profiles.wustl.edu/en/publications/market-intraday-momentum/. Relevance to us: it supports trading WITH the early index direction and is about the last half hour; it does not validate our 09:30-14:30 stock signals. US data, 1993-2013.
- For Indian markets I found no verified source here; treat time windows as a hypothesis to test on our own data.

### 2.4 Market and volatility regime

- Index-trend alignment (only buy when the index is up, sell when down) and VIX regime filters are common practitioner rules. No peer-reviewed source was opened for either; both are folklore here. In our case no India VIX series exists in the cached history, so VIX cannot be tested honestly and is not.

### 2.5 Costs and vehicle (Indian option buyers)

- SEBI studies on individual F&O traders: 93% of over 1 crore individual traders lost money in FY22-FY24, average loss about Rs 2 lakh including costs, total over Rs 1.8 lakh crore; 1% earned more than Rs 1 lakh; proprietary traders and FPIs made gross profits in FY24, driven by algorithmic trading. Opened: https://www.taxmann.com/post/blog/93-of-1-crore-fo-traders-saw-rs-2l-avg-loss-while-top-3-5-faced-rs-28l-avg-loss-incl-costs-sebi/ (secondary summary of the SEBI release; the SEBI release itself was not opened). FY25: 91% of individual traders lost, net losses up 41% to Rs 1,05,603 crore from Rs 74,812 crore. Opened: https://www.theweek.in/wire-updates/business/2025/07/07/dcm92-biz-sebi-derivatives-study.html (wire summary). The Business Standard page returned 403 (not opened). Takeaway: it is evidence that retail option trading loses after costs on average; it does not say which tactics fix it.
- Option buying carries theta and spread. Coval and Shumway (2001), "Expected Option Returns", Journal of Finance 56(3): reported zero-beta at-the-money straddles lose about 3% a week on average (search-result summary only; the page returned 403): UNVERIFIED. It is evidence that long ATM option positions have a negative expected carry, not that ours do.
- Practitioner guidance (broker education pages, e.g. the Zerodha support glossary, https://support.zerodha.com/category/account-opening/glossary/futures-and-options/articles/what-is-theta, search summary only: UNVERIFIED): ATM options have the highest theta in percent; in-the-money options lose a smaller percentage to time decay; traders favouring short-dated, high-delta contracts accept faster decay. "Deeper ITM / longer dated to cut theta and spread" is therefore a standard practitioner trade-off (less theta per rupee, more rupees per lot, usually tighter percentage spread on liquid underlyings), not a free lunch. Our MODELLED option leg cannot test it faithfully (no real premiums, no real spreads).
- Cost structure: costs.yaml carries the option tariff and equity intraday tariff with their sources; per its own header the equity block was recalled, not re-fetched, and slippage is an uncalibrated estimate. Cash/futures-like vehicles have no theta; per-trade cost in R is set by stop distance relative to price.

## 3. Evidence-backed versus folklore (applied to our setup)

| Idea | Evidence level | Applies to us? |
|---|---|---|
| Break-even win rate falls as the target grows (arithmetic) | Mathematical identity | Yes, but only helps if the win rate does not fall faster |
| Trailing / asymmetric exits for breakout systems | Practice (ORB paper holds to close; Chandelier documented); skew claim UNVERIFIED | Testable on our signals now |
| Stocks in play (relative-volume ranking) | One working paper (US, 2016-2023); one replication blog says gross edge ~0.1 R is eaten by costs | Partly: our engine already requires a 5m volume ratio >= 1.5, but not time-of-day relative volume or a top-N ranking |
| Index-trend alignment | Folklore (no source opened) | Testable |
| First-90-minute window | U-shape is documented (UNVERIFIED here); the window rule is folklore | Testable |
| Cost-to-risk screen (skip trades whose costs exceed a quarter of the risk) | Practitioner rule of thumb, folklore; follows directly from the cost arithmetic | Testable; the most direct lever on the 0.49 R cost |
| VIX regime | Folklore; no data | Not testable (no series) |
| Option theta/spread (deeper ITM, longer dated) | Textbook greeks; ATM straddle loss figure UNVERIFIED | Needs real premium/spread data; not testable on modelled premiums |
| SEBI: 91-93% of retail F&O traders lose | Regulator study (secondary summaries opened) | Context only |

## 4. Ranked candidate changes (each: hypothesis, how to test)

Ranking is by how directly the idea attacks the measured loss and how testable it is with data we hold. All were fixed before the run (`mia/config/signal_variants.yaml`); none is promoted.

1. **Wider, trailing exits (fixed 2R, 3R, Chandelier 22 x 3, swing-fractal trail, half at 1R then trail).** Hypothesis: break-even win rate falls and a few large winners carry the expectancy, so net R rises toward or above zero even at a low hit rate. Test: same signals, same costs, development vs held-out, Holm over all variants. Limit: if gross edge is about -0.07 R at 1R, a wider exit helps only if the entries have any continuation; it cannot create edge from nothing.
2. **Cost-to-risk screen (round-trip cost at flat price <= 0.25 R).** Hypothesis: cost R falls roughly in proportion to R/price, so wide-stop signals lose less to costs. Test: select on that rule under baseline and trailing exits. Limit: selects a different population; may cut n sharply.
3. **Relative volume >= 1.5 / >= 2.0 (stocks in play).** Hypothesis: engine signals on high time-of-day relative volume continue more. Test: select on rvol (engine's own 10-session profile). Limit: the paper ranks the top 20 of thousands; a fixed threshold on a few hundred F&O stocks is a weaker proxy.
4. **First 90 minutes only (09:15-10:45 bar close).** Hypothesis: expectancy is concentrated in the high-volume morning and midday chop dilutes it. Test: window selection under both exits. Limit: untested for India; signals start at 09:30 so the window is 75 minutes of signals.
5. **Index trend aligned (NIFTY 50 vs previous close).** Hypothesis: with-the-market signals continue more than against-the-market ones. Test: selection under both exits.
6. **Stack of 3, 4 and 5 (one pre-registered combination).** Hypothesis: the evidence-backed filters add. Test: one extra cell only, to limit the multiple-testing family.
7. **Vehicle: underlying (no theta) versus modelled option.** Hypothesis: the option leg's theta and spread make it strictly worse than the underlying proxy. Test: report the modelled option net % beside the underlying, descriptive only. A faithful test needs recorded real premiums and spreads (the premium recorder / live archive), not this model.
8. **Not testable now: VIX regime; deeper-ITM / longer-dated contract choice; futures-vehicle costs (no futures tariff block in costs.yaml).** Record as data requirements.

## 5. What this note does not claim

- No source here shows that any of these rules makes our engine profitable. The published ORB evidence is a US working paper and an independent replication finds the edge about equal to costs.
- Nothing changes live behaviour. Verdicts come only from `16-variant-replay.md`, which may call a variant promising only if its held-out net expectancy after costs is positive with the multiple-testing-adjusted interval above zero.
- Several citations are UNVERIFIED (flagged above). The next person should open the SSRN paper itself (hit rate, profit factor, relative-volume definition), the SEBI releases themselves, and the Coval-Shumway and Wood-McInish-Ord papers before relying on those claims.
