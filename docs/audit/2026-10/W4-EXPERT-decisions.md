# W4 Market expert decisions: carry policy, index VWAP, session timings (6 Oct 2026)

Author: market-domain expert / rules verifier (subagent of lead Claude). READ-ONLY on code; audited commit c2a4309 (`git archive c2a4309`; note: branch HEAD has since moved to 1a17f96, not audited).
Authority rule (user, 6 Oct): exchange/regulator/broker documents decide; the user's own statements about market rules are NOT evidence. Every claim below names its source and fetch status. "OPENED" = primary text read this session (PDF downloaded with curl and converted with pdftotext, or page fetched). "SEARCH" = search-engine summary only (UNVERIFIED in full text).

## 0 Primary sources opened this session (6 Oct 2026, 16:20-17:30 IST)
| Ref | Document | Status |
|---|---|---|
| P1 | NSE/FAOP/74467, 29 May 2026 "Introduction of CAS in the Equity Cash segment - Change in trading modalities in the Equity Derivatives segment" https://nsearchives.nseindia.com/content/circulars/FAOP74467.zip | OPENED |
| P2 | NSE/CMTR/74466, 29 May 2026 "Introduction of CAS in the Equity Cash segment - Trading Modalities" https://nsearchives.nseindia.com/content/circulars/CMTR74466.zip (incl. Annexure B FAQs, updated 29 May 2026) | OPENED |
| P3 | NSE/CMTR/73362, 18 Mar 2026 "Operational guidelines and SOP on Introduction of CAS" https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf | OPENED |
| P4 | NSE/FAOP/75472 and NSE/CMTR/75479, 30 Jul 2026 (mock 1 Aug; confirm go-live 3 Aug 2026) https://nsearchives.nseindia.com/content/circulars/FAOP75472.pdf , .../CMTR75479.pdf | OPENED |
| P5 | NSE/FAOP/71777, 12 Dec 2025 "Trading holidays for the calendar year 2026" https://nsearchives.nseindia.com/content/circulars/FAOP71777.pdf | OPENED |
| P6 | NSE holiday API https://www.nseindia.com/api/holiday-master?type=trading (JSON, FO and CM keys) | OPENED (adds 15 Jan 2026 Maharashtra municipal election holiday, not in P5) |
| P7 | NSE Strike Interval File https://nsearchives.nseindia.com/web/sites/default/files/inline-files/Strike%20Interval%20File.pdf (refers to NSE/FAOP/67775, 30 Apr 2025) | OPENED (file undated) |
| P8 | Zerodha charges https://zerodha.com/charges | OPENED |
| P9 | Zerodha auto square-off timings https://support.zerodha.com/category/trading-and-markets/trading-faqs/market-sessions/articles/intraday-auto-square-off-timings | OPENED: CAS stocks 15:12, non-CAS stocks 15:25, F&O 15:26 |
| P10 | Kite Connect market quotes https://kite.trade/docs/connect/v3/market-quotes/ and historical https://kite.trade/docs/connect/v3/historical/ | OPENED: `average_price` = "volume weighted average price ... during the day"; `ohlc.close` = previous trading day close; `continuous=1` only for NFO/MCX futures day candles |
| P11 | niftyindices.com official NIFTY 50 list https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv | OPENED |
| S1 | SEBI circular SEBI/HO/MRD/MRD-TPD-1/P/CIR/2025/76, 26 May 2025 (expiry Tuesday/Thursday; one weekly benchmark; other contracts monthly, last expiry weekday) | SEARCH (taxmann, business-standard) |
| S2 | NSE/FAOP/70616 (Oct 2025) lot sizes NIFTY 65, BANKNIFTY 30, FINNIFTY 60, MIDCPNIFTY 120 | SEARCH (broker relays) |
| S3 | Pre-open restructure from 7 Sep 2026 (09:00-09:05 all orders, 09:05-09:10 limit only, 09:10-09:12 matching, 09:12-09:15 buffer) | SEARCH (choiceindia, kotakneo, 5paisa); P2 FAQ Q2 OPENED confirms the 7 Sep 2026 date only |
| S4 | Jones & Shemesh (2018) "Option Mispricing Around Nontrading Periods", J. Finance 73(2) 861-900 https://ideas.repec.org/a/bla/jfinan/v73y2018i2p861-900.html | SEARCH (abstract) |
| S5 | SEBI FY25 study of individual F&O traders (91 percent net loss makers) | SEARCH (theweek/PTI, business-standard) |
| S6 | Muhurat 2026: P5 says "Sunday, November 08, 2026. Timings ... shall be notified subsequently" | OPENED (P5); no timing circular found by search: UNVERIFIED |

## 1 DECISION 1: Overnight carry of long options (B-001)

### 1.1 Facts (sourced)
- Product: options are bought for full premium in both MIS and NRML (no leverage for buyers; Zerodha margin policy, SEARCH). MIS is auto-squared off at 15:26 for F&O (P9, OPENED); carrying requires NRML. So "carry" for a buyer is a pure choice, not a margin question.
- Contract calendar: NIFTY weekly expires Tuesday; if Tuesday is a holiday, the previous trading day (S1, SEARCH; NSE product page via SEARCH). 2026 Tuesday holidays: 20 Oct, 10 Nov, 24 Nov (P5/P6 OPENED), so those weeklies expire on Monday 19 Oct, 9 Nov and 23 Nov.
- Holiday clusters in the rest of 2026 (P5/P6 OPENED): Fri 2 Oct (3-day weekend, already passed), Sat/Sun + Tue 20 Oct (Monday is a bridge day), Sun 8 Nov Muhurat + Tue 10 Nov holiday (Mon 9 Nov = expiry day sandwiched between a Sunday special session and a holiday), Tue 24 Nov, Fri 25 Dec (3-day weekend).
- Non-trading-period economics: option returns are significantly lower over non-trading periods (mostly weekends) because prices do not fully discount the decay that accrues while the market is shut (S4, peer-reviewed; abstract only). The audit's own oracle (B-001) puts flat-spot Friday-to-Monday decay on a Tuesday weekly at -27 to -32 percent (calendar BS), larger than the 12 percent stop floor; B-002 measured real intraday decay at 2-13x calendar-BS.
- Gap risk: an overnight gap opens through any stop; the premium stop cannot be honoured (B-012 also shows the lifecycle fills stops at the stop price on gaps, which overstates carried results).
- MIA evidence: every option family is negative after costs (A-011, A-006, S-01); Friday-entry index trades resolved Monday hit the stop 8 of 11 times vs 50 percent same-day (tiny n). There is NO evidence anywhere in the repository that carried trades have positive expectancy.
- Population evidence: about 91 percent of individual F&O traders lost money in FY25 (S5). Not specific to carry, but the base rate is hostile.

### 1.2 Decision: NO CARRY. Intraday only, for every family, until the carry test in 1.4 passes.
Reasoning: (a) the only positive argument for carry is a multi-day thesis, and no MIA family has a measured edge even intraday; (b) the costs of carry (non-trading-period decay, gap through stop, event risk) are documented by peer-reviewed evidence and by the audit's own numbers; (c) "high conviction" has no calibrated measure in MIA (D-007: certainty/confluence have no statistical meaning; S-08/A-017: scores are uncalibrated points). A rule keyed to an uncalibrated score would inject exactly the bias the user asked to remove.

Concrete rule set (testable):
1. Every option idea carries `holding_policy: INTRADAY`. Planned exit = `last_exit` (currently 15:15 in early_exit.yaml; see Decision 3: express it as F&O continuous close minus 25 min, which is also 11 min before the broker's 15:26 MIS square-off).
2. Outcome labelling for option families: horizon ends at the same `last_exit` of the ENTRY session (replace `validation.yaml:47 horizon_sessions: 2` for option families). Stock cash/swing families keep their own multi-session horizon, labelled separately.
3. The card shows "Intraday: exit by HH:MM. Not designed to be held overnight." No carry suggestion is ever generated.
4. Re-label published statistics: any table built with horizon 2 is marked "includes overnight holds, not the advised trade".

### 1.3 What a future carry rule would have to look like (NOT enabled; shadow research only)
If the user later wants carry tested, only these checkable conditions are admissible (each from a market mechanism, none from a score). A trade is a CARRY CANDIDATE only if ALL hold at 15:00 on the entry day:
- C1 Calendar: the next session is the next calendar day (no Saturday/Sunday/holiday between: computed from the official holiday file P5/P6), the next session is not a special session (Muhurat/DR/mock) and not a day listed with changed timings. Never on Friday, never before a holiday, never on the day before a holiday cluster.
- C2 Expiry: at least 5 TRADING days to expiry remain after the carry night (the carry night must not cross into the final 2 sessions where gamma/theta dominate; MIA's D-22 default of 3 is for intraday entries). For the NIFTY weekly this means carry is only possible on the Tuesday-Wednesday nights of the following weekly, i.e. in practice the NEXT weekly contract must be used.
- C3 Moneyness: |delta| >= 0.60 at 15:00 (ITM; less time value per rupee of exposure). Delta from a model whose IV is the same-tenor chain IV (fix B-009 first).
- C4 Volatility: same-tenor ATM IV percentile <= 80 over >= 60 sessions (avoid paying a vol peak that mean-reverts overnight); UNAVAILABLE blocks.
- C5 Events: no scheduled event before the next open for the underlying or the market (results for a stock; RBI policy, Union Budget, index rebalance effective date, major global data released during Indian night hours from a reviewed calendar). Empty calendar = UNAVAILABLE = no carry.
- C6 Trade state: position already at or beyond +1R on premium at 15:00 AND underlying trend condition still valid on closed bars (the thesis has been confirmed, not hoped for).
- C7 Overnight risk budget: modelled premium loss under an adverse gap of 2 x the 1-year 95th percentile NIFTY overnight gap (to be measured from MIA's own daily history; UNVERIFIED value) plus one night of trading-time theta must be <= the per-trade rupee limit. Otherwise no carry (never shrink the stop to fit).
- Exits for a carried trade: stop on premium AND on underlying re-evaluated at 09:15-09:20 on the next day; exit at the first 5m close beyond the underlying invalidation; hard time exit at next-day last_exit; no second carry night. Stops are assumed filled at the opening price, not the stop price, in all simulations.
- Product: NRML; card must say "carry = NRML, gap risk, stop cannot protect overnight".
Enable condition (what would change my mind): a replay with point-in-time data (F-013/F-002 fixed), opening-price fills, >= 200 carry-candidate trades over >= 40 sessions, showing the carried subset beats the same trades exited at last_exit by a positive, session-clustered bootstrap lower bound after costs, with t >= 3 (the D-16 bar). Until then: research table only.

### 1.4 Trade-offs
- Intraday-only lowers T1 hit rates for slow moves (B-001 estimate: some of the 32 percent later-session resolutions were wins). This is honest: those wins were not the trade the user is told to take.
- Removing carry removes an upside tail on trend days; the evidence says the downside tail (gap, weekend decay) is larger for buyers (S4).

### 1.5 Safety classification
SAFE in config/display: card wording, holding_policy label, and marking old statistics. NEEDS BUILD: horizon change in labeller/backtest per family (validation.yaml + outcomes/backtest code), regenerate stats, and any carry-candidate research tool.

## 2 DECISION 2: Index volume and VWAP (C-002 / A-001)

### 2.1 Facts
- An index is a computed number; it has no trades and therefore no volume (Kite forum report that NIFTY ATP shows 0: https://kite.trade/forum/discussion/10392/vwap-for-nifty-index, OPENED, user post, no staff answer). MIA data: 0 of 25,125 NIFTY bars have volume (C-002, verified twice).
- VWAP definition: sum(price x quantity of each trade) / sum(quantity), from the session start, on ONE instrument. Kite `average_price` is the exchange's volume-weighted average traded price of that instrument for the day (P10 OPENED). Any bar-based VWAP using (H+L+C)/3 is an approximation of it.
- Futures are the traded instrument for the index: NIFTY futures are monthly (three serial months, expire last Tuesday, previous trading day if holiday; S1 + NSE product page via SEARCH). Kite NFO-FUT rows carry `instrument_token` and `expiry`; `continuous=1` works only for day candles (P10), so intraday futures history must be fetched per contract.
- NEW from primary text: under CAS, the NIFTY value disseminated during 15:15-15:35 uses the LTP of the continuous session for every CAS stock (P3 6.5.2, P2 FAQ Q7) and all NIFTY 50 stocks are F&O stocks, so the published index is FROZEN from 15:15 while NIFTY options and futures keep trading to 15:40 (P1). This independently explains E-002 (14 flat index bars 15:15-15:28) and means: after 15:15 any index-based VWAP, ATR, spot-based IV/delta, or "spot vs strike" check is computed on a stale spot.

### 2.2 Decision (exact rule)
1. Remove volume from every index-instrument calculation. Any indicator whose definition requires volume (VWAP, RVOL, volume ratio, OBV, volume filters) must return UNAVAILABLE for an index token, never a substitute value. Remove the `vwap = pv / vol if vol else close` fallback (staged.py:50, :167): a missing VWAP must make the VWAP condition UNAVAILABLE and the card must print "VWAP unavailable (index has no volume)".
2. Interim behaviour (SAFE now, config/display): for index ideas, drop the "above/below VWAP" condition from the decision (require_vwap_side false for INDEX), show "VWAP: not used (index has no volume)", and re-label historic index results as "no VWAP filter applied" (it never actually filtered). In the Orchestrator regime, VWAP evidence weight for an index must be redistributed or reported as missing, never silently zero-weighted inside a total that still claims 100 percent.
3. Target design (BUILD): index VWAP = the near-month NIFTY FUTURES contract's own VWAP compared with the FUTURES price (not with spot). Source: Kite full-mode ticks `average_price` (exchange ATP) for the futures token; bar-based fallback = cumulative (typical price x volume) on futures 1m bars, labelled APPROX. Decision test: futures LTP vs futures VWAP. If a spot-level line is wanted on a chart, display futures VWAP minus the current basis (futures LTP minus spot LTP at the same timestamp), labelled "basis-adjusted".
   - Contract choice: the near-month contract, EXCEPT from the trading day on which next-month volume exceeds near-month volume (normally in the last few sessions before the last-Tuesday expiry), switch to next month for the whole session (never switch intraday; the VWAP resets on switch). Record which contract was used on every decision.
   - Window: 09:15 to 15:15 only for the decision (spot is frozen afterwards; futures VWAP after 15:15 reflects CAS-period trading, which is fine for futures-vs-futures comparisons but not for any spot comparison).
   - The current signal_engine approach (index_volume_from: FUT, signal_engine/service.py:620-631: index OHLC with the future's 1m volume grafted on) is a hybrid "index price weighted by futures volume". It avoids basis error but is not the exchange VWAP of anything; keep it only if labelled "index price, futures-volume weighted (proxy)" and exclude bars at or after 15:15. Two VWAP definitions in two engines must not both be called "VWAP" (L-002).
4. Alternative rejected: constituent-weighted VWAP (sum over 50 stocks of weight x stock VWAP). Theoretically valid (it is the VWAP-equivalent of the index basket) but needs 50 tick streams plus free-float weights that change on rebalance and corporate actions (P11 list already differs from MIA's, see RULES-VERIFICATION R-30); more failure points for no evidence of better decisions.

### 2.3 Trade-offs and what would change my mind
- Futures VWAP includes basis drift (carry decays over the month, about r x days/365 of spot) and rollover volume distortion in the last week; acceptable for a same-instrument comparison.
- I would change to "no VWAP for index at all" if a replay shows the futures-VWAP filter does not change the index families' net R versus no filter (n >= 200); a filter with no measured value should not stay in the decision.
- Safety: interim rule SAFE (display + disable a vacuous filter). Futures-VWAP needs BUILD (token resolution, rollover rule, tests).

## 3 DECISION 3: Session timings and a design that stays correct when rules change (E-001 / F-004 / E-016 / L-MED)

### 3.1 Current NSE schedule (effective dates from primary text)
Equity cash (CM), all trading days, from 3 Aug 2026 (P2, P4 OPENED):
| Phase | Time IST | Applies to | Source |
|---|---|---|---|
| Pre-open (order entry, matching, buffer) | 09:00-09:15 (internal split changed from 7 Sep 2026: 09:00-09:05 all orders, 09:05-09:10 limit only, 09:10-09:12 matching, 09:12-09:15 buffer) | all equity | P2 FAQ Q2 (date OPENED), split S3 (SEARCH) |
| Continuous trading (CTS) | 09:15-15:15 | stocks with derivatives on any exchange ("CAS stocks") | P2 section A/B |
| Continuous trading (CTS) | 09:15-15:30 | non-F&O stocks | P2 FAQ Q26 |
| CAS: reference price / transition | 15:15-15:20 | CAS stocks | P2 B |
| CAS: order entry | 15:20-15:25 (limit and market) | CAS stocks | P2 B |
| CAS: limit-only entry, random close | 15:25-15:30 (random closure in last 2 min) | CAS stocks | P2 B, FAQ Q17/22 |
| CAS: matching / confirmation | 15:30-15:35 | CAS stocks | P2 B |
| Transition to post-close | 15:35-15:50 | CAS stocks | P2 B |
| Post-close session | 15:50-16:00 | CAS stocks (non-CAS post-close timing per existing rules: UNVERIFIED in the opened text) | P2 B |
| CAS price band | +/-3 percent of reference price (VWAP 15:00-15:15) | CAS stocks | P3 2.1, 3.1 |
| Closing price | CAS equilibrium price; fallback reference price (VWAP 15:00-15:15) or LTP | CAS stocks | P2 C, P3 5.1 |
| Closing price | existing method (VWAP of last 30 min) | non-CAS stocks | P2 C2 |
| Index value during CAS | actual index uses CTS LTP of CAS stocks (frozen); "indicative index close" disseminated separately | all indices | P3 6.5 |
| CAS not held | index circuit halt for the day; scheme-of-arrangement ex-date without SPOS price | | P2 A, C3 |

Equity derivatives (F&O), index and stock, from 3 Aug 2026 (P1 OPENED):
| Phase | Time IST | Source |
|---|---|---|
| Pre-open | 09:00-09:08 (random close in last minute) | P1 A |
| Normal market | 09:15-15:40 | P1 A, FAQ Q4 ("applicable for both index and stock derivatives") |
| Trade modification end | 16:15 | P1 A |
| Stock futures price band | reset at 15:15 to +/-3 percent of stock-future VWAP 15:00-15:15; orders outside cancelled; dynamic flexing suspended 15:15-15:40 | P3 3.2.1 |
| Options price band / LPP | unchanged 09:00-15:40 | P3 3.2.2 |
| Contract close price | VWAP of 15:10-15:40 (was last 30 min to 15:30) | P1 D |
| Index option final settlement | closing value of the underlying index on expiry day (now built from CAS closing prices) | NSE contract spec (SEARCH); inference for CAS: P3 5.1 + 6.5 |
Broker layer (not exchange): Zerodha MIS auto square-off: CAS stocks 15:12, non-CAS stocks 15:25, F&O 15:26 (P9 OPENED; "may adjust ... based on market volatility").
Currency derivatives: out of MIA scope; not verified (NSE CD hours 09:00-17:00 by memory = UNVERIFIED; no code uses them).
Special sessions: Muhurat 2026 on Sunday 8 Nov 2026, timings "shall be notified subsequently" (P5 OPENED); MIA data shows earlier Muhurat sessions at 18:00-18:59 (2024) and 13:45-14:44 (2025) (E-013), so start times vary year to year and must come from that year's circular. Saturday mock/DR sessions (e.g. 1 Aug 2026, three sessions incl. a DR-site session, P4) are NOT trading days for MIA (no financial obligation, P4 Annexure 1) and must be excluded from data and calendars.
Holidays 2026 (P5 + P6, OPENED; FO and CM identical): 15 Jan (added after P5), 26 Jan, 3 Mar, 26 Mar, 31 Mar, 3 Apr, 14 Apr, 1 May, 28 May, 26 Jun, 14 Sep, 2 Oct, 20 Oct, 10 Nov, 24 Nov, 25 Dec. MIA's market_calendar.json matches all 16 (VERIFIED). 2027 not published in MIA (fail-closed behaviour required from 1 Jan 2027).

### 3.2 How changes are announced (so software can follow them)
- NSE circulars (department FAOP for F&O, CMTR for cash, MSD for market data) are dated and state an effective date; the CAS change had a ~10-week lead (29 May for 3 Aug), with SOP (18 Mar) and SEBI circular (16 Jan 2026) before that; mocks on Saturdays precede go-live (P4). Circular archive: https://www.nseindia.com/resources/exchange-communication-circulars (and nsearchives.nseindia.com/content/circulars/<DEPT><number>.pdf|.zip).
- Holiday list: one circular per year in December (P5) plus ad-hoc additions (15 Jan 2026 election holiday is in the API but not in P5): the API P6 is the more current source; both must agree or the day is UNVERIFIED.
- Lot sizes: periodic revision circulars (S2) with contract-cycle-dependent effective dates; Kite instrument dump carries the live value daily.
- Expiry days: SEBI framework (S1) + NSE circulars; holiday shifts follow the "previous trading day" rule; Kite instrument dump carries the actual expiry dates.

### 3.3 Recommended design (BUILD; design only, nothing applied)
1. One file `mia/config/market_sessions.yaml` (effective-dated), single reader module used by ALL services (replaces the 12 calendar parsers and 5 session definitions, L-MED/E-016). Schema per segment (CM_CAS, CM_NONCAS, FO, INDEX_PUBLICATION) and per date range:
   `valid_from`, `valid_to`, `phases: [{name, start, end, kind: preopen|continuous|auction|closing|postclose}]`, `last_continuous_bar_open`, `official_close_method`, `source_urls`, `circular_ids`, `verified_on`, `verified_by`. Special sessions as dated entries with their own phases (Muhurat once notified; 'pending' blocks the day). Holidays per year with `source_urls` from P5 and P6.
   First rows: (a) `valid_from 2000-01-01, valid_to 2026-08-02`: CM and FO continuous 09:15-15:30, close = VWAP 15:00-15:30; (b) `valid_from 2026-08-03`: the tables in 3.1.
2. Startup validation (fail closed): if the current date has no verified holiday year or no session row covering it, the services run in UNVERIFIED mode: no new ideas/alerts, banner "Exchange calendar/session schedule not verified for <date>". Same if P6 (API) lists a holiday that the file does not (daily check, read-only GET, cached).
3. Data-vs-schedule monitor (daily, after close): for each segment compare observed last 1m bar time, bar count and frozen-bar pattern with the schedule (CAS stocks: last bar 15:14, 360 bars; FO: last bar 15:39; index: frozen 15:15-15:28). Any contradiction raises a HIGH operations alert and marks the session's data UNVERIFIED for replay until reviewed. This is how an unannounced or missed change (like CAS) is caught within one day instead of two months.
4. Circular watch (daily, read-only): fetch the NSE circular list for FAOP/CMTR/MSD; flag titles containing "timing", "trading hours", "session", "holiday", "lot size", "expiry", "closing", "pre-open", "Muhurat", "mock" for human review. Never auto-apply.
5. Bars and data tagged with `session_regime_id` so backtests can split pre/post-CAS (E-001 recommendation; required because the close mechanism changed).
6. Key trading rules to schedule anchors, not clock literals:
   - `last_new_entry` = FO continuous close of the underlying's cash market minus 30 min. For CAS underlyings and NIFTY (spot frozen after 15:15): 15:15 - 30 = 14:45 (equals today's risk.yaml value; no behaviour change).
   - `last_exit` (intraday options) = min(cash CTS end of the underlying, broker MIS square-off minus 10 min) = min(15:15, 15:16) = 15:15 (equals early_exit.yaml; no change). Keyed so that a future change of CAS start or broker square-off moves it automatically.
   - `session_end_for_ideas/picks` = 15:15 for CAS stocks and index-based ideas; 15:30 only for non-F&O cash ideas.
   - `daily_bar_final_after` = CAS close + transition = 15:50 for CAS stocks (F-005; current 15:30 can capture pre-auction values; use 16:15 after FO trade modification end for anything derivative-related).
   - `expiry_instant` for pricing = 15:40 FO close (currently 15:30 in five places; 10 min error on expiry day, LOW).
   - `option bars` 15:15-15:40 are valid data for options/futures; spot-derived quantities after 15:15 are UNAVAILABLE.
7. Display: every card and page that shows a time rule shows its anchor ("last entry 14:45 = 30 min before 15:15 continuous close, NSE/CMTR/74466"), and the Settings page shows the active session row with `verified_on` and source links.

### 3.4 Safety classification
- SAFE now (config/display): no time-rule value needs to change today (14:45 entry, 15:15 exit already consistent with CAS); add display of the source; set `session_close` in ideas.yaml/picks.yaml to 15:15 for option/index ideas is a behaviour change (lapse time of untriggered ideas) and should go through the normal change path, but is low risk.
- NEEDS BUILD: the session file + single reader, holiday API cross-check, data-vs-schedule monitor, circular watch, regime tagging, re-runs of backtests split at 3 Aug 2026.

## 4 Cross-examination (what would prove me wrong)
- If NSE has issued a later circular changing CAS times or the FO close (after 30 Jul 2026), section 3.1 is outdated: the circular watch in 3.3.4 is exactly the test. Search on 6 Oct found none.
- If Kite's NIFTY index token carried volume on some day (it does not in 25,125 bars), Decision 2 rule 1 still holds (an index has no trades by construction).
- If a point-in-time replay shows carried candidates with positive lower-bound expectancy (1.3 enable condition), Decision 1 changes to "carry allowed under C1-C7".
- The internal pre-open split from 7 Sep 2026 is SEARCH-only; not used by any MIA rule.

## 5 Trust table
| component | purpose | implementation | reference | evidence | tests | replay | failure modes | severity | trust | action |
|---|---|---|---|---|---|---|---|---|---|---|
| Holding horizon | intraday vs carry | validation.yaml:47, early_exit.yaml:44, ideas.yaml:76 | S4, P9, B-001 | audit oracle + this review | none | none | stats describe overnight holds | HIGH | T1 | Decision 1 |
| Index VWAP | trend filter | staged.py:50,167; pipeline.py:85-115; signal_engine/service.py:620-631 | P10, P3 6.5 | C-002 data | none for UNAVAILABLE path | vacuous filter | close printed as VWAP; frozen spot after 15:15 | HIGH | T2 | Decision 2 |
| Session model | timings | 5+ definitions (E-016) | P1-P4 | E-001 data + circulars opened | none CAS-aware | Aug-Oct mixed regimes | wrong closes, exits, PDC | CRITICAL (E-001) | T2 | Decision 3 |
| Holiday calendar | trading days | market_calendar.json | P5, P6 | matched 16/16 | some | n/a | no 2027; 12 parsers | MEDIUM | T3 (2026 data) | 3.3 |
