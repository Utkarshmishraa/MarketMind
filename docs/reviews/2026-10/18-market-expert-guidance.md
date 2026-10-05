# 18 - Market expert guidance (open decisions, coach content, fact check)

> Advisor note, 6 Oct 2026, read-only on code. Nothing here is applied. Recommendations follow R-083 (market standard only, nothing tightened without reason) and the user's observe-only stance (engine is about -0.55 R per trade after costs, 13-engine-validation.md). Not licensed investment advice; decision support for the owner.
> Verified this session (opened or search-confirmed): Zerodha charges page https://zerodha.com/charges (opened); lot sizes https://fyers.in/notice-board/revision-in-index-derivatives-contracts-lot-size/ and https://hdfcsky.com/news/nse-revises-market-lot-sizes-for-major-index-derivatives-effective-january-2026 (search summary); expiry https://www.business-standard.com/markets/news/nse-bids-adieu-to-thursday-expiry-as-dates-swap-come-into-effect-explained-125082800635_1.html (search summary); ban/MWPL https://support.zerodha.com/category/trading-and-markets/trading-faqs/f-otrading/articles/why-do-futures-and-option-scrips-enter-ban-period-what-does-it-mean and https://onetradejournal.com/learn/fno-ban-list-explained (search summary); timings https://www.angelone.in/knowledge-center/share-market/stock-market-open-and-close-time (search summary). Anything else is marked UNVERIFIED.

## A. Decision table

SAFE = config/doc/display only, may apply now. WAIT = needs data first.

| Item | Recommendation | Reasoning (plain words) | Evidence | Risk of being wrong | Apply |
|---|---|---|---|---|---|
| D-01 Kite renewal | Renew monthly while validation runs | Evidence stops at about 20 sessions without data; Rs 500-ish a month is small against a wasted validation | Board D-01 | Low (cost only) | SAFE (user action) |
| D-02 change freeze | Accept: no deploy 08:30-15:45, one evening release, rollback first | Standard for any trading system; changes mid-session are how desks blow up | Industry practice | Low | SAFE |
| D-03/D-04 empty queue, gate design | Accept all: UNPROVEN ideas in a separate shadow list, no override on HELD, index plan info only | With negative expectancy an empty queue is the correct output. Overrides defeat the gate | 13-engine-validation | Low | SAFE (stays shadow); enforce WAITS for D-16 |
| D-05 T-229 values | Confirm for one trial session only | Defaults are reasonable, unmeasured | Board | Low | SAFE |
| D-06 time exit | Option B (session-end flat for intraday options), cut-off set from replay | Option buyers should not hold intraday trades into the close overnight gap without intent; theta plus gap risk. Exact cut-off (e.g. 15:15) is data | Practice; 14-early-exit-study (no rule from it) | Medium on exact time | Principle SAFE; cut-off WAIT |
| D-07 ban list | NSE archive file, else manual; keep fail-closed | Ban = OI over 95 percent of MWPL, exits at 80 percent; fresh positions barred, exits allowed | Zerodha support, onetradejournal (above) | Low | SAFE |
| D-08 review independence | Accept different model family on safety paths | Same-model blind spots | General practice | Low | SAFE |
| D-09 logs | Archive plus monthly mirror | Cheap | Board | Low | SAFE |
| D-10 stock (cash) ideas | Paper record only until F&O proven | Do not widen scope while the core is negative | R-083 | Low | SAFE |
| D-14 holdout recency | Yes, per-symbol stats may include the 25 percent holdout, but only AFTER the verdict is frozen, never to tune | Using holdout to tune is the standard way backtests lie | Backtest practice (Bailey, Lopez de Prado deflated Sharpe; UNVERIFIED not opened) | Medium | WAIT |
| D-16 / T-297 certification | Stricter minimums: 200 trades, 40 sessions, t >= 3, trial ledger, rename PROVEN | 30 trades cannot separate a 0.1 R edge from noise; t >= 3 is Harvey-Liu-Zhu's multiple-testing hurdle | Harvey, Liu, Zhu 2016 (UNVERIFIED, not opened) | Low; costs time | Config SAFE, because it only makes the gate harder while it is shadow |
| D-17 S6 vs 14:45 | Keep listed but disabled | Momentum entries late conflict with last-entry rule | Board | Low | SAFE |
| D-18 / T-217 levels | Replay candidate designs first, change only through T-187. Do not touch the 1.5 minimum to fit levels | Levels with reward:risk 0.5-1.14 cannot pay at about 27 percent hit rate; break-even win rate for 1R is 74.5 percent after cost. Lowering the minimum would lie; widening targets is the honest test | 16-edge-research arithmetic | Medium | WAIT (20 labelled sessions) |
| D-19 vehicle | Measure on underlying first; option buying stays shadow | Option theta and spread are an extra tax | 16-edge-research; SEBI study (91 percent of individual F&O traders lost, FY25, secondary source) | Low | SAFE (no change) |
| D-20 limits | Add capital, weekly and monthly loss brakes as information first | Brakes should exist before a bad streak, but values come from the user's capital | Practice | Low | SAFE display |
| D-21 event gate | Fail closed on results day for that stock, RBI policy day, Budget day, and own expiry day; values chosen by calendar file | Event gaps break stops; this removes trades, not adds | Practice | Low | SAFE (empty calendar must block-or-warn, not pass silently) |
| D-22 / T-319 expiry and moneyness | Minimum 3 trading days to expiry for index long options (test 2/3/5), ATM to first ITM for index; stock options first OTM only if liquid, else ITM | Under 2 days gamma and theta dominate and spreads widen; ITM keeps delta higher and decay per rupee smaller | Textbook greeks; Zerodha theta page https://support.zerodha.com/category/account-opening/glossary/futures-and-options/articles/what-is-theta (UNVERIFIED summary only) | Medium | Default 3 SAFE; choice WAIT |
| D-23 / T-295 costs | Accept (see section C: equity NSE charge 0.00307 percent confirmed; futures block needed) | Config is stale vs source | https://zerodha.com/charges (opened) | Low | SAFE |
| D-24 alert tiers | Accept six interrupts an hour, 300 s dedupe | ISA-18.2 / EEMUA 191 alarm management levels; critical never suppressed | alerts.yaml cites the same standard; standard not opened (UNVERIFIED) | Low | SAFE (presentation only) |
| FT-53 ideas on 15:30 bar | Yes drop: no new idea on the last bar. An entry at the close cannot be acted on and has no follow-through measure | Last entry is 14:45 in risk.yaml anyway; this aligns the idea builder with it, and removes an unexecutable trade rather than tuning a rule | risk.yaml last_new_entry_time_ist | Low | SAFE for equity ideas only if logged as a rule change in T-187; tracker says it changes population, so apply with a note, replay shows the delta |
| Time exits (above) | see D-06 | | | | |
| Second independent live source | Required before any live alert is trusted; one source is a single point of truth | Disagreement check is already 0.1 percent | Practice | Low | WAIT (needs the data engineering) |
| picks `enforce_min_rr` | Keep false (annotate) while observe-only; turn true only with the same date as gate enforce | Enforcing now hides setups without evidence the minimum is right | picks.yaml | Low | SAFE as is |
| Backtest gate enforce D1-D4 | Stay shadow. Enforce only when a family has positive stressed expectancy | Today every cell is negative, so enforce means a permanently empty queue, which is the correct signal but should be a user-chosen state | 13-engine-validation | Low | WAIT |
| Risk gate vs 2 percent rule | Risk per trade is min(2 percent of equity, Rs 1,500); the tighter binds. 4 percent capital deployed is a cap on position value, display-only | See note 1 below | User settings | Medium | SAFE display |
| Daily loss Rs 2,500 | Keep as an emergency ceiling; add a soft stop at 2 consecutive losses (already 2) | Pros use daily stops near 1 to 3R of typical risk. 2,500 is about 1.7 times the per-trade ceiling, within the norm | Practice | Low | SAFE |
| Max trades 5 | Reasonable as a ceiling; recommend actual target 1 to 3 | Fewer, better. Five is a cap, not a goal | R-083 | Low | SAFE |
| Cooldown | 30 minutes after a stop, keep; after 2 stops end the day | Revenge-trading control | Behavioural finance practice | Low | SAFE |
| Stock option vs index only | Index only (NIFTY first) until stock options are validated | Stock option spreads and OI are thinner; ban risk; lot sizes vary and are UNVERIFIED here | Practice | Medium | SAFE (config) |
| Trailing / partials | Test chandelier 22x3 and half at 1R in replay only; do not ship | Splitting adds an order, which adds Rs 20 plus charges | 16-edge-research section 2.2 | Medium | WAIT |
| Opening window | Keep 15 minutes no-trade; expiry-day caution until 11:00 is fine | First minutes have widest spreads and false breaks | Practice (U-shape papers UNVERIFIED) | Low | SAFE |

Note 1. Rs 1,500 per lot on NIFTY (65 units) is a premium loss of about 23 points. The tight option stop and R-083 pull in opposite directions: never shrink the stop to fit the rupee budget; if one lot's real stop risk exceeds Rs 1,500, the trade is skipped (zero lots), not resized or tightened. That is what pros do.

### Requests that are unreasonable or unsafe
- Auto-execution or "approve all": NO. Out of scope by safety rules; for a retail owner, SEBI algo rules for retail (UNVERIFIED, check) add compliance burden.
- Tightening stops to meet a rupee budget: NO (R-083 already says so, and it only converts a wide stop into a certain stop-out).
- Raising max trades above 5 or the daily limit after losses: NO; limits must never be loosened mid-session.
- Enforcing the gate to "force" trades, or lowering `min_risk_reward` to make cards pass: NO; that fits the rule to the data.
- Expecting a profitable alert stream now: NO. Evidence says negative expectancy; 91 to 93 percent of individual F&O traders lose (SEBI via https://www.taxmann.com/post/blog/93-of-1-crore-fo-traders-saw-rs-2l-avg-loss-while-top-3-5-faced-rs-28l-avg-loss-incl-costs-sebi/, secondary).

## B. Coach content

### Ten things a pro checks before an intraday breakout, in order
1. Index trend and open: is NIFTY trending with the trade, or fighting it?
2. Event calendar: results, RBI, Budget, expiry day, ban list.
3. Is the stock in play: relative volume against the same time yesterdays (2x or more).
4. Liquidity: bid-ask spread under about 1 to 2 percent of premium, enough volume and open interest.
5. Level quality: a clean prior high/low or opening-range edge, tested more than once.
6. Candle confirmation: a closed 5-minute bar beyond the level, not a wick.
7. Trend agreement: price on the right side of VWAP and the key EMA; not stretched far from them.
8. Room: distance to the next obstacle at least 1.5 times the risk (reward:risk).
9. Cost check: round trip cost is under about a quarter of the risk; else skip.
10. Size and exit plan written first: risk Rs, stop, target or trail, time exit, daily limit left.

### Ten newbie mistakes and the remedy
1. Revenge trading: after a stop, wait 30 minutes; after two stops, stop for the day.
2. Averaging down: never add to a loser; add only to a winner, within plan.
3. Widening stops: the stop is set before entry and only moves in favour of the trade.
4. Trading the first minutes: let the first 15 minutes pass; spreads are wide and moves false.
5. Ignoring costs: brokerage, STT and spread can take half of a small stop; check cost in R.
6. Oversizing: one lot until validated; risk about 2 percent of equity at most.
7. Ignoring liquidity: skip wide-spread, low-OI contracts, and ban-list stocks.
8. Holding losers: an invalidated trade is a trade to exit, not to hope on; options also decay.
9. Profit-taking too early or late: pre-decide the target or trail; partial exits cost an extra order.
10. Trading against the index: if NIFTY disagrees, the odds fall; skip or cut size.

## C. Fact check of config values

| Item | Config | Source says | Verdict |
|---|---|---|---|
| NIFTY lot | 65 | 65 (was 75) from 6 Jan 2026 weekly | OK |
| BANKNIFTY | 30 | 30 (was 35) | OK |
| FINNIFTY | 60 | 60 | OK |
| MIDCPNIFTY | 120 | 120 | OK |
| Stock lots | Runtime from Kite | not checked here | UNVERIFIED; correct approach |
| Expiry | Not inferred from weekday | NIFTY weekly on Tuesday (from 1 Sep 2025); other NSE indices monthly, last Tuesday; holiday moves expiry earlier | OK; confirm that no weekly BANKNIFTY chain is expected anywhere in config |
| Ban rule | 95 percent MWPL entry | enters at 95 percent, exits below 80 percent; applies to stocks, not indices | OK (`ban_exempt_underlyings` correct; SENSEX/BANKEX also exempt) |
| Hours | 09:15 open, 15:30 end | pre-open 09:00-09:15 (order entry to 09:08); closing session 15:40-16:00; F&O pre-open started 8 Dec 2025 | OK; note pre-open for F&O exists, config need not use it |
| Options STT | 0.15 percent sell side | 0.15 percent sell side on premium | OK |
| Options NSE txn | 0.03553 percent | 0.03553 | OK |
| Options stamp | 0.003 percent buy | 0.003 | OK |
| Brokerage | Rs 20 per order | Rs 20 flat | OK |
| Equity intraday NSE txn | 0.00297 percent | 0.00307 percent | WRONG (stale), fix in D-23 |
| Equity intraday STT | 0.025 percent sell | 0.025 percent sell | OK |
| Equity intraday brokerage | 0.03 percent or Rs 20, lower | same | OK |
| Equity intraday stamp | 0.003 percent buy | same | OK |
| Futures block | missing | STT 0.05 percent sell, NSE txn 0.00183 percent, stamp 0.002 percent buy | Add (T-295) |
| Delivery rates | STT 0.1 both, stamp 0.015 | not re-fetched (page section not returned) | UNVERIFIED |
| Circuit/price bands | not in config | stock F&O: dynamic bands; index options have operating ranges | UNVERIFIED, not needed unless stops model gaps |
| SEBI fee | Rs 10 per crore | same | OK |

## D. Questions for the user (answer yes to accept my default)
1. Capital for this strategy: default Rs 3 lakh, so 2 percent is Rs 6,000 and the Rs 1,500 ceiling binds. Yes?
2. Instruments: NIFTY options only until validated; stocks as paper record. Yes?
3. Tolerance: stop for the day after 2 losing trades or the Rs 2,500 limit, whichever first. Yes?
4. Time window: no new entries before 09:30 and after 14:45; flat by 15:15. Yes?
5. Weekly and monthly loss brakes: display at 5 percent and 10 percent of capital; hard rule later. Yes?
6. Event days (results, RBI, Budget): the gate blocks those days. Yes?
7. Renew Kite after 4 Nov: yes?
