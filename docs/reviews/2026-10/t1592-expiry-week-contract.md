# T-1592: which month a stock-option card names in expiry week (24 Oct 2026)

Read-only study from recorded data, then one rule change. No Kite call, no order, no production database opened live
(all reads `?mode=ro` from the 23 Oct after-close backup `local-data/volume-backup/2026-10-23`). Scratch scripts stayed
in the session scratchpad.

## In plain words

- **What went wrong.** The October stock options expire on Tue 27 Oct. Two house rules skipped October that week:
  the staged cards (416 of the 471 entry cards) needed at least 5 trading sessions to expiry, and the intraday option
  cards (55) need at least 7 calendar days (`options.min_days_to_expiry`). So from Wed 21 Oct every card named the
  **November** contract. November contracts were young and thin that week: 377 of the 439 entry cards with a taped
  quote were THIN (86 %).
- **The October contract at the same strike was far busier.** Same underlying, strike and side, from Kite 1-minute
  bars: on 21 Oct (E-4) October traded a median **1,417 lots** in the day against **62** for November (239 pairs; October
  busier in 237). On 22 Oct (E-3) **943 against 61** (87 pairs). October traded in 61 % of the minutes, November in 9 %:
  with November there is often no one to sell to.
- **What the near month costs.** The October premium is about a third of November's (median Rs 13 against Rs 39 for
  the cards' strikes), so it moves about **3x as much per 1 % move** of the stock (+39 % / -31 % against +13 % / -12 %),
  and loses about **14 % a day to time decay** against 1.7 %. Carried overnight in the money it needs delivery margin.
- **Rule chosen:** the current month while it has **at least 3 trading sessions** to expiry (E-4 and E-3), the next
  month from E-2. Cards inside that window add a line: exit the same day, and why.
- **Expected effect** (replay, section 6): the **204 staged cards of 22 Oct (E-3)** would have named October instead
  of November. Their sent November contracts were THIN on 161 of 202 quoted cards (80 %); with October, volume and
  open interest stop failing and the 2 % spread limit still fails often because October premiums are small, so the
  THIN share is estimated at about 5-7 in 10 (97-141 cards), and the rupee spread per lot falls by about a third. 23
  Oct (E-2, 212 staged cards) is unchanged by design.
- **Not fixed here: the intraday option family.** Its 55 cards (21 Oct: all 18; 22 Oct: 12; 23 Oct: 25) keep
  November, and 52 of them were THIN. Its chooser and its exit cut-off (`options.exit_days_before_expiry` 7, which
  would close a near-month idea within minutes) must change together; that needs its own change and replay
  (section 8).

## 1. Expiry facts (primary sources)

| Fact | Source |
|---|---|
| Stock and index monthly derivatives expire on the last Tuesday of the month (previous trading day if a holiday); stock options have no weekly series | NSE/FAOP/68747, 25 Jun 2025 (https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf, verified in `T-591-banknifty.md`; search-confirmed again 24 Oct 2026, the PDF timed out) |
| Kite list: October expiry 27 Oct 2026, November 23 Nov 2026 (Tue 24 Nov is an NSE holiday) | Kite NFO instrument dump in the backup, `instruments-NFO-2026-10-21.csv.gz` |
| Delivery margin on potential ITM long options from four trading days before expiry (E-4) | NSE Clearing circular 109/2018 (as already cited in `staged.py`) |
| Zerodha: delivery margin at the start of each day on an ITM long: E-4 10 %, E-3 25 %, E-2 45 % of VaR+ELM+adhoc; E-1 25 % and expiry 50 % of contract value | https://support.zerodha.com/category/trading-and-markets/margin-leverage-and-product-and-order-types/articles/policy-on-physical-settlement (retrieved 24 Oct 2026) |
| Zerodha: no fresh long OTM stock option positions in the last two days before expiry (E-1 and expiry day) | https://support.zerodha.com/category/trading-and-markets/trading-faqs/f-otrading/articles/why-am-i-unable-to-buy-stock-options-close-to-the-expiry (retrieved 24 Oct 2026) |
| Zerodha: the delivery margin is charged at the start of day (a position closed the same day is not charged) | https://support.zerodha.com/category/console/portfolio/holdings/articles/new-order-placed-was-rejected-due-to-insufficient-margins-while-having-existing-positions (retrieved 24 Oct 2026) |

Sessions are counted as in `market_schedule.trading_sessions_to_expiry`: entry day not counted, expiry day counted.
For 27 Oct: Mon 19 = 5, Wed 21 = 4 (20 Oct holiday), Thu 22 = 3, Fri 23 = 2, Mon 26 = 1.

## 2. The cards that were sent (21-23 Oct, stock options, entry cards IDEA / NEW_IDEA / ACTIVATED)

471 cards (18 / 216 / 237), all on the November contract. Quote = the taped quote within 120 s of the card.

| Day | Quoted cards | THIN (2 % / 100 / 500 lots) | THIN with OI 250 | Spread median | Day volume median | OI median |
|---|---|---|---|---|---|---|
| 21 Oct (E-4) | 17 | 17 | 17 | 2.87 % | 28 lots | 80 lots |
| 22 Oct (E-3) | 214 | 171 | 156 | 2.07 % | 60 lots | 106 lots |
| 23 Oct (E-2) | 208 | 189 | 166 | 1.81 % | 84 lots | 122 lots |
| All | 439 | **377 (86 %)** | 339 | 2.00 % | 68 lots | 112 lots |

## 3. Near month against next month at the same strike

**Kite 1-minute bars, stock options, every same-strike pair recorded in both months** (no OI or spread in bars):

| Day | Pairs | Day volume, October | Day volume, November | Minutes with a trade, Oct / Nov | Pairs with 100+ lots, Oct / Nov |
|---|---|---|---|---|---|
| 19 Oct (E-5) | 167 | 660 lots | 35 lots | 44 % / 5 % | 145 / 43 |
| 21 Oct (E-4) | 239 | 1,417 lots | 62 lots | 61 % / 9 % | 232 / 98 |
| 22 Oct (E-3) | 87 | 943 lots | 61 lots | 54 % / 8 % | 82 / 32 |

For the 18 carded contracts with bars in both months, the October contract had traded 1,046 lots by the card time
against 50 (a median 23x), and traded in 87 % of the next 30 minutes against 20 %.

**Quote tape, stock options, 5-minute samples 09:30-15:15** (October contracts were taped only where the owner traded):

| Day | Month | Contracts | Spread median | Spread in Rs per lot | Day volume | OI | Passes 2 % / 100 / 500 |
|---|---|---|---|---|---|---|---|
| 21 Oct | October | 8 | 2.03 % | 330 | 1,428 lots | 909 lots | 30 % |
| 21 Oct | November | 17 | 2.52 % | 500 | 79 lots | 101 lots | 0 % |
| 22 Oct | October | 2 | 1.68 % | 135 | 5,647 lots | 1,224 lots | 52 % |
| 22 Oct | November | 194 | 2.64 % | 495 | 42 lots | 59 lots | 9 % |
| 23 Oct | October | 1 | 2.47 % | 190 | 2,388 lots | 788 lots | 14 % |
| 23 Oct | November | 221 | 2.02 % | 440 | 100 lots | 107 lots | 9 % |

November contracts fail on everything (OI 89-100 % of samples, volume 50-66 %, spread 51-70 %). October contracts never
fail on volume; they fail on the spread as a share of a small premium (48-86 %) and sometimes on OI (0-32 %).

**Monthly index options as a check on E-2** (archived Kite chains, strikes within 2 % of spot, 10:00-14:30): the near
month stays the liquid one to the end. MIDCPNIFTY October: spread 0.83-0.91 %, OI 315-470 lots, day volume 2,268-5,222
lots on E-4..E-2; November: spread 4.7-9.4 %, OI 7-9 lots. FINNIFTY October 1.5-1.7 % against 5.7-6.0 % for November.

## 4. Time decay and premium moves (Black-Scholes at each card's own implied volatility, 414 cards with inputs)

| | November (picked) | October (same strike) |
|---|---|---|
| Days to expiry | 31 | 4.2 |
| Premium (median) | Rs 39 | Rs 13 |
| Premium change for a 1 % favourable / adverse stock move | +13 % / -12 % | +39 % / -31 % |
| Time decay over one day | -1.7 % | -14 % |

The card's targets and stop are mapped from stock moves at the entry's time to expiry (`staged_levels`), so both
months get levels in proportion; the near month reaches them, or the stop, faster. An intraday hold of 2-3 hours costs
the October contract roughly 4-6 % of premium in decay.

## 5. Rule and why

`config/ideas.yaml` `staged.stock_min_sessions_to_expiry`: **5 to 3** (UNCALIBRATED, registry row
`rules.staged_stock_min_sessions_to_expiry`). The chooser `staged.choose_staged_contract` is unchanged otherwise
(nearest expiry with enough sessions, first out-of-the-money strike).

- **Lower bound 2 is the broker's.** Below 2 sessions Zerodha blocks fresh OTM buys, and the cards name the first OTM
  strike.
- **3, not 2.** An E-2 entry is the Friday before a Tuesday expiry. If it is carried (D-001 allows carry), the next
  session is E-1: 25 % of the contract value as delivery margin for an ITM position, no fresh OTM buys, and three
  calendar days of decay at about 14 % a day. An E-3 entry carried one night meets 45 % of VaR+ELM, a small amount.
- **Not a liquidity-scored pick.** Choosing by live OI / volume would need quotes for both months at idea time; the
  staged engine has only the instrument list and the chosen contract's bars there. The bars show the current month
  ahead on 237 of 239 pairs at E-4, so the simple rule captures most of the gain. A quote-scored pick is a possible
  later step if the next roll week disagrees.
- **Replaces T-598 / D-22's five sessions** (no new idea inside E-4). D-22 allowed a replay to overturn it; its
  concern, carry into delivery margin, is met by the expiry-week line on every card inside E-4 ("Exit the same day")
  and by the E-3 floor. **Owner to confirm before the next roll week (18-20 Nov 2026)**; going back is the one value.
- Index options are unchanged (`index_min_sessions_to_expiry` 3). The intraday option family's
  `options.min_days_to_expiry` 7 / `exit_days_before_expiry` 7 (calendar days, `choose_contract`) is not changed here
  (section 8). (An earlier draft of this note said that family made no card on 21-23 Oct; it made 55.)

## 6. Replay of the pick (repository chooser on each day's recorded Kite list)

Every stock-option entry card of 21-23 Oct (471: 416 staged, 55 intraday; family from the card's own record), re-picked
with `staged.choose_staged_contract` on that day's Kite NFO list at the watch spot that makes the card's own strike the
first out-of-the-money one. With the old floor (5) this reproduces the card's own contract for **all 416 staged
cards**. THIN = `liquidity.build_quote` with the `risk.yaml option_quality` limits on the taped quote within 120 s of
the card.

| Day | Family | Cards | Old rule (5) | New rule (3) | Sent: quoted / THIN | New pick: quoted / THIN |
|---|---|---|---|---|---|---|
| 21 Oct (E-4) | intraday | 18 | November | November (rule not used) | 17 / 17 | 17 / 17 |
| 22 Oct (E-3) | intraday | 12 | November | November (rule not used) | 12 / 10 | 12 / 10 |
| 22 Oct (E-3) | staged | 204 | November | **October (204)** | 202 / 161 (80 %) | 0 taped (estimate below) |
| 23 Oct (E-2) | intraday | 25 | November | November (rule not used) | 25 / 25 | 25 / 25 |
| 23 Oct (E-2) | staged | 212 | November | November (212) | 183 / 164 | 183 / 164 |

**THIN for the 204 re-picked cards (estimate).** No October contract named by the new rule was on the quote tape at the
card time (October contracts were taped only where the owner traded), so their THIN count is estimated, not judged card
by card. On 22 Oct the same-strike October contract out-traded November in 84 of 87 bar pairs (median 943 against 61
lots a day; 82 of 87 above the 100-lot volume floor, against 32), and the taped October contracts had OI of 790-1,224
lots, above the 500-lot floor. The remaining failure is the 2 % spread: taped October contracts passed all three limits
in 30-52 % of samples on 21-22 Oct, and 47-52 % for October cards on 16 and 19 Oct (24 Oct liquidity study,
`local-data/perf/liquidity-calibration-2026-10-24.md`).

| 22 Oct staged cards, quoted | THIN | Basis |
|---|---|---|
| Sent (November) | 161 of 202 (80 %) | tape, card by card |
| October instead | about 97-141 of 202 (48-70 %) | taped October pass rate (above) |

With the OI floor of 250 lots that study proposes (owner's decision) the October OI failures mostly go, leaving the 2 %
spread as the main cause.

## 7. Confidence and what is missing

- **Moderate on direction, low on the THIN count.** The volume gap (15-23x) is large and consistent across 239 pairs, the
  owner's own fills and the monthly index chains. The October THIN estimate rests on 11 taped contracts.
- One roll week. Re-score in the 17-20 Nov roll week (expiry Mon 23 Nov): tape **both months** for every carded
  underlying from E-5 to E-2 so each card can be judged in both, and compare paper outcomes per month.
- The 2 % spread limit is a percentage of premium; a near-expiry contract with a small premium can fail it while
  costing fewer rupees per lot (Rs 135-330 against Rs 440-500). Whether to judge the spread in rupees per lot or as a
  share of the card's risk is a separate question for the liquidity limits (the 24 Oct liquidity study).

## 8. Follow-up: the intraday option family (not changed here)

`options.min_days_to_expiry` 7 (calendar days, `options.choose_contract`) gave November to all 55 intraday-family cards
of 21-23 Oct (52 THIN), including every card of 21 Oct. It cannot simply take the staged floor: `simulate_options`
force-exits an idea once the session is within `options.exit_days_before_expiry` (7 calendar days) of expiry, at the
latest bar it has, so in the live re-simulation a near-month idea opened on E-4 would be closed within one bar. The
same `choose_contract` also serves the backtest engine, the watchlist scan and the signal router. A fix needs the
chooser and the exit cut-off changed together (for example: the stock session floor, and an expiry-week exit at the
entry day's F&O close instead of at once), with a replay of that family's outcomes. Recommended as its own ticket.

## 9. T-1610: the intraday option family, changed (24 Oct 2026)

**Rule.** `options.min_days_to_expiry` 7 calendar days is replaced by `options.min_sessions_to_expiry` **3 NSE trading
sessions** (UNCALIBRATED, registry row `rules.intraday_option_min_sessions_to_expiry`), through the one floor helper
`options.session_eligible` that the staged cards now also use (no second session count). `options.exit_days_before_expiry`
7 is retired: inside the expiry week (E-4 on, `EXPIRY_WEEK_SESSIONS`, the staged expiry-week window) an idea exits at that
session's **F&O close** (15:40, the last 5-minute bar ending by it), never at the latest bar of a live pass; a thin
contract with no trade in the last slot exits at its last bar before the close once the session is over. The card carries
the expiry-week line. An E-5 idea may be carried one night and exits at the E-4 close (E-4 margin is 10 % of VaR+ELM; an
E-5 same-day exit was tried first and lowered the 10 E-5 ideas of 19 Oct from Rs +2,631 to Rs -5,885 paper net, so it was
dropped). The same chooser serves the watchlist scan, the signal router (its rule set now declares the key) and the
backtest; the backtest labels an expiry-week intraday trade over one session to the F&O close (`engine.expiry_week_cut`).

**Replay** (scratch, read-only Linux copy of the 23 Oct after-close backup: recorded Kite 1-minute option bars,
backtest 5-minute and 1-minute underlying bars, the dated NFO catalogue snapshots, the quote tape; the live lane's
`simulate_options` over 12-23 Oct, once on develop 706a1556 and once on this change; costs from `config/costs.yaml`, 1 lot).
SIMULATED. The replay reproduces 6 of 18, 8 of 20 and 19 of 38 live cards of 21-23 Oct; the rest had no recorded bars for
their contract.

| Day | Signals | Old pick | New pick | Ideas old / new | Lots traded by entry (median) old / new | 100+ lots by entry |
|---|---|---|---|---|---|---|
| 21 Oct (E-4) | 81 | November | **October (80)** | 11 / 11 | 12 / 834 | 2 of 11 / 11 of 11 |
| 22 Oct (E-3) | 30 | November | **October (30)** | 16 / 1 | 31.5 / - | not scorable |
| 23 Oct (E-2) | 84 | November | November | 43 / 48 | 57 / 58.5 | 12 / 14 |

- **THIN.** No October contract the new rule names was on the tape at its card time, so THIN cannot be judged card by
  card for 21-22 Oct (sent cards: 52 of 54 quoted THIN, section 6). By volume the October picks clear the 100-lot floor by
  the entry time in 11 of 11 cases against 2 of 11. 23 Oct is unchanged by design: taped THIN 19 of 23 (old) and 21 of 25
  (new; the 5 extra ideas exist only because the 22 Oct October ideas could not be replayed, so those symbols were free).
- **Paper outcomes, 21 Oct.** New: all 11 closed the same day (7 trailing stop, 3 F&O-close exit, 1 final target), net
  Rs +5,046, 5 winners. Old: 6 closed for Rs +9,888, 5 still carried in November. On the 5 closed in both: Rs +2,847 (new)
  against Rs +10,481 (old). One day, 11 ideas: not evidence of edge either way; the change is made for exit liquidity and
  the delivery-margin carry, not for paper P&L.
- **22 Oct** cannot be scored: October bars were recorded for 5 of 30 picks (the recorder followed the cards' November
  contracts). **19 Oct (E-5)** is unchanged (October in both; all 10 closed the same day).

**Re-score in the 17-20 Nov roll week** with both months taped for every carded underlying (section 7).
