# Rules verification matrix: hard-coded market rules and exchange constants (6 Oct 2026)

Scope: committed state c2a4309 (exported with `git archive`), files under mia/config/*.yaml|json, deploy/ops.conf, and Python in mia/orchestrator, signal_engine, replay_lab, athena/app/ai/src, insight_data, market_events, trade_tracker, batch_scheduler. Method: grep for clock literals, session lengths, weekday logic, lot/strike/tick values, cost rates, ban rules, expiry logic, constituents/sectors; compare with primary sources. Source keys P1-P11, S1-S6 are defined in W4-EXPERT-decisions.md section 0 (OPENED = primary text read 6 Oct 2026).
Status: VERIFIED (matches an opened primary source) / VERIFIED-S (matches search-confirmed source only) / WRONG / OUTDATED / UNVERIFIED / OK-DESIGN (not a market constant; reads the live source).

## A. Contract specifications
| ID | Rule | file:line | Value | Primary source says | Status | Effective |
|---|---|---|---|---|---|---|
| R-01 | NIFTY lot | config/instruments.yaml:20 | 65 | 65 (NSE/FAOP/70616, S2) | VERIFIED-S (fallback only; live lot from Kite) | weekly from 6 Jan 2026 |
| R-02 | BANKNIFTY lot | instruments.yaml:35 | 30 | 30 (S2) | VERIFIED-S | Jan 2026 expiries |
| R-03 | FINNIFTY lot | instruments.yaml:50 | 60 | 60 (S2) | VERIFIED-S | Jan 2026 |
| R-04 | MIDCPNIFTY lot | instruments.yaml:65 | 120 | 120 (S2) | VERIFIED-S | Jan 2026 |
| R-05 | NIFTY strike step | instruments.yaml:19 | 50 | 50 (35-1-35) + 100 (50-1-50), all weekly/monthly (P7) | VERIFIED | P7 cites NSE/FAOP/67775 30 Apr 2025 |
| R-06 | BANKNIFTY strike step | instruments.yaml:34 | 100 | 100 within 500-grid (P7) | VERIFIED | same |
| R-07 | FINNIFTY strike step | instruments.yaml:49 | 50 | 50 near month; 100 middle/far (P7) | VERIFIED (near month only) | same |
| R-08 | MIDCPNIFTY strike step | instruments.yaml:64 | 25 | 25 within 100-grid (P7) | VERIFIED | same |
| R-09 | Live strike step | insight_data/chain.py:234 | mode of Kite strike gaps, fallback 50 | Kite catalogue | OK-DESIGN | |
| R-10 | Option tick | ideas.yaml:72,107; costs.yaml:48 | 0.05 | 0.05 for options (NSE spec, SEARCH); chain.py:208 reads Kite `tick_size` | VERIFIED-S | |
| R-11 | Expiry dates (live) | instruments.yaml:5; market_events/sources.py:290-305 | from Kite NFO catalogue | S1: NSE Tuesday, previous trading day if holiday | OK-DESIGN | 1 Sep 2025 |
| R-12 | Expiry weekday (modelled backtest) | config/backtest.yaml:106; replay_lab/backtest/engine.py:131; signal_engine/validation.py:148 | Thu before 2025-09-01, Tue after; holiday shift ignored | S1: holiday -> previous trading day; 2026 Tuesday holidays 20 Oct, 10 Nov, 24 Nov (P5) | VERIFIED (T-377, 7 Oct 2026: engine.previous_trading_day + signal_engine/validation.py mirror shift a holiday expiry to the previous trading day, holidays from market_calendar.json; years without a verified holiday list keep the plain weekday rule; tests test_t377_rules_verification.py) | |
| R-13 | Weekly series (modelled) | backtest.yaml:111-115 | NIFTY only weekly from 20 Nov 2024 | SEBI Oct 2024 framework / S1 | VERIFIED-S | |
| R-14 | Index-option expiry instant for pricing | ideas/options.py:171; ideas/staged.py:294; option_guide.py:28; replay_lab/backtest/engine.py:51,180; selection/features.py:97; insight_data/options.py:63; market_events/sources.py:303 | 15:30 (`index_option_expiry_instant`) | NSE final settlement uses the closing value of the relevant underlying index; CAS price discovery ends around 15:30, while index and stock derivatives continue trading to 15:40 (NSE Settlement Price: https://www.nseindia.com/static/products-services/equity-derivatives-settlement-price; NSE CAS timings and circular NSE/FAOP/74467, 29 May 2026: https://www.nseindia.com/static/products-services/closing-auction-session) | VERIFIED (T-360 / XD-007, 9 Oct 2026: keep the 15:30 index-settlement pricing instant; the 15:40 F&O close is not the settlement reference) | 3 Aug 2026 |
| R-15 | Exercise style | config/option_guide.yaml:6 | "stock options are American: labelled" | All NSE stock options European since expiries from 27 Jan 2011 (SEBI CIR/DNPD/6/2010; NSE circular 120, 28 Oct 2010; SEARCH) | VERIFIED (T-377, 7 Oct 2026: SEBI circular CIR/DNPD/6/2010 of 27 Oct 2010, https://www.sebi.gov.in/legal/circulars/oct-2010/european-style-stock-options_6846.html, header opened; label and MODEL_NOTE now say European) | Jan 2011 |
| R-16 | Settlement | costs.yaml:18-20 (STT on exercise) | ITM exercise STT 0.15 percent of intrinsic | P8 "0.15% of the intrinsic value on options that are bought and exercised"; index options cash-settled, stock options physically settled (SEARCH) | VERIFIED (rate); physical settlement of stock options not modelled anywhere (OBS: exit_days_before_expiry avoids it) | 1 Apr 2026 |
| R-17 | Time-to-expiry annualisation | option_guide.py:29; staged.py:294; insight_data/options.py:64; athena engines/positioning.py:98 | /365 calendar | Model choice, must match IV convention (B-002) | UNVERIFIED (model, not a rule) | |
| R-18 | Risk-free rate | ideas.yaml:45; backtest.yaml:96; option_guide.yaml:6; option_guide.py:45 | 6.5 percent | 91-day T-bill cut-off yield ~5.21-5.26 percent (Sep 2026 RBI auction releases, SEARCH); repo 5.25 percent (SEARCH) | VERIFIED (T-377, 7 Oct 2026: 0.052 in new dated config/market_rates.yaml, RBI 9 Sep 2026 91-day cut-off 5.2089 percent, https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=63554 opened; all four feature yamls and code defaults equal it; repo 5.25 percent is secondary only) | |

## B. Sessions, holidays, special sessions
| ID | Rule | file:line | Value | Primary source says | Status | Effective |
|---|---|---|---|---|---|---|
| R-20 | Continuous session end (engine) | signal_engine/bars.py:26-27,50; collector.py:284,319 | 09:15-15:30 all symbols | CAS stocks CTS to 15:15; non-F&O to 15:30; FO to 15:40 (P1, P2) | FIXED 9 Oct (T-360, bc562e9: bars.py reads config/session_schedule.yaml) | 3 Aug 2026 |
| R-21 | Session minutes | signal_engine/scanner.py:28; orchestrator/ideas/equity.py:164; orchestrator/candles.py:35; orchestrator/replay.py:25; ideas/router.py:215,222; selection.yaml:62; backtest.yaml:65 | 375 | CAS stocks 360 continuous minutes; FO 385; non-F&O 375 (P1, P2) | PARTLY 9 Oct: engine reads the schedule; literals remain in selection.yaml:62, backtest.yaml:65, equity.py (T-492) | 3 Aug 2026 |
| R-22 | Ideas session close / lapse | ideas.yaml:142; ideas/simulate.py:19; ideas/service.py:185,270; ideas/levels.py:253; orchestrator/replay.py:106 | 15:30 | as R-20; daily bar final only after CAS (15:35) + post-close | PARTLY 9 Oct: ideas.yaml session_close literal remains (T-492) | 3 Aug 2026 |
| R-23 | Picks session end | picks.yaml:24 | 15:30 | CAS stocks stop continuous trading at 15:15 | PARTLY 9 Oct: picks.yaml session_end_ist literal remains (T-492) | 3 Aug 2026 |
| R-24 | Orchestrator session phases | orchestrator/session.py:31-37 | PRE 09:00, OPENING 09:15, ACTIVE 09:30, LATE 15:00, CLOSING 15:20, POST 15:30 | CAS 15:15-15:35; FO to 15:40 | FIXED 9 Oct (T-360, bc562e9: session.py phases from the schedule) | 3 Aug 2026 |
| R-25 | Insight market_session | insight_data/chain.py:37-48; archive.py:112 | PRE-OPEN 09:00-09:15, OPEN 09:15-15:30 | FO open to 15:40 (P1); recorder misses 15:30-15:40 (E-014) | FIXED 9 Oct (T-360, bc562e9: chain.py session and archive.py:114 F&O close from the schedule) | 3 Aug 2026 |
| R-26 | Athena market state | athena/app/ai/src/services/market_state_service.py:22-23,35 | 09:15-15:30, weekday only, no holidays | P1, P2, P5 | FIXED 9 Oct (T-360 / RV-011: market_state_service.py:64-104 reads the holiday calendar and schedule) | |
| R-27 | Trade tracker manual/personal trade window | trade_tracker/manual_trades.py:21-22,52; personal_trades.py:91-92 | 09:15-15:30 | FO fills valid to 15:40 (P1): a 15:35 NIFTY option fill is rejected | FIXED 9 Oct (T-360: manual_trades.py:27-62 and personal_trades.py accept 15:30-15:40 F&O fills) | 3 Aug 2026 |
| R-28 | Batch market close / live window | batch_scheduler/jobs.py:64-69; batches.yaml:14,23-24 | 15:30 | FO 15:40, trade modification to 16:15 (P1); Kite-heavy jobs at 15:30-15:40 would run while FO trades | FIXED 9 Oct (T-360: batch_scheduler/jobs.py and batches.yaml live window end FO.close) | 3 Aug 2026 |
| R-29 | Pre-open | risk.yaml:69 market_open 09:15; session.py:32 09:00 | 09:00-09:15 | 09:00-09:15 (P1, P2); internal split changed 7 Sep 2026 (S3) | VERIFIED (window) | |
| R-30 | Signal engine idle / watch | signal_engine.yaml:30-31 | 08:45 / 15:40 | 15:40 FO close (P1) | VERIFIED | |
| R-31 | Change-freeze / backtest blackout | deploy/ops.conf:8-9; backtest.yaml:37 | 08:30-15:45 / 08:45-15:45 | FO trade modification ends 16:15, CAS post-close to 16:00 (P1, P2) | UNVERIFIED as policy (not an exchange rule); recommend end >= 16:15 | |
| R-32 | Holidays 2026 | config/market_calendar.json | 16 dates incl. 15 Jan | P5 (15 dates) + P6 API (adds 15 Jan election) | VERIFIED | 2026 |
| R-33 | Holidays 2027 | market_calendar.json `year: 2026` | none | not yet published | UNVERIFIED (must fail closed from 1 Jan 2027; session.py:52 does; insight_data reports OPEN, L-MED) | |
| R-34 | Muhurat 2026 | market_calendar.json special_sessions_pending_times | 2026-11-08 pending | P5: Sunday 8 Nov 2026, timings to be notified | VERIFIED (date); times UNVERIFIED (not yet notified) | |
| R-35 | Holiday approximation | athena services/data_fetcher.py:279,291 | 15 holidays/year, prorated | P5: 15 weekday holidays in 2026 (16 incl. 15 Jan) | UNVERIFIED approximation (display windows only) | |
| R-36 | Expiry-day caution | risk.yaml:53; session.py:41 | until 11:00 | not an exchange rule (practice) | UNVERIFIED (policy) | |
| R-37 | Last new entry | risk.yaml:28; ideas/options.py:84 (14:30 default); signal_engine.yaml:83; observed_signals.py:32 | 14:45 / 14:30 | policy; consistent with CAS (>= 30 min before 15:15) | OK (policy, consistent) | |
| R-38 | Intraday last exit | early_exit.yaml:44 | 15:15 | broker MIS square-off FO 15:26 (P9); CAS start 15:15 (P2) | OK (policy, consistent) | |
| R-39 | Index bars 15:15-15:35 | not handled anywhere | treated as live | index uses CTS LTP of CAS stocks during CAS (P3 6.5.2) = frozen | PARTLY 9 Oct: index_frozen flag in chain.py:64 + UI pill + stop_check.py:87; spot-derived IV/delta flagged, not yet UNAVAILABLE (T-492) | 3 Aug 2026 |

## C. Costs and taxes (broker Zerodha; P8 opened 6 Oct 2026)
| ID | Rule | file:line | Value | P8 says | Status |
|---|---|---|---|---|---|
| R-40 | Options brokerage | costs.yaml:11 | Rs 20/order | "Flat Rs. 20 per executed order" | VERIFIED |
| R-41 | Options STT sell | costs.yaml:17 | 0.15 percent premium | "0.15% on sell side (on premium)" | VERIFIED (Budget 2026-27, from 1 Apr 2026) |
| R-42 | Options STT on exercise | costs.yaml:20 | 0.15 percent intrinsic | same | VERIFIED |
| R-43 | Options NSE txn | costs.yaml:25 | 0.03553 percent | "0.03553% (on premium)" | VERIFIED |
| R-44 | IPFT | costs.yaml:28,93 | Rs 0.01/crore | "Rs 0.01 per crore + GST" | VERIFIED |
| R-45 | SEBI fee | costs.yaml:31,65,77,91 | Rs 10/crore | "Rs 10 / crore" | VERIFIED |
| R-46 | Options stamp | costs.yaml:34 | 0.003 percent buy | "0.003% ... on buy side" | VERIFIED |
| R-47 | GST | costs.yaml:37-38 | 18 percent on brokerage+exchange+SEBI(+IPFT) | "18% on (brokerage + SEBI charges + transaction charges)"; IPFT "+ GST" | VERIFIED |
| R-48 | Equity intraday | costs.yaml:60-68 | 0.03 percent/Rs 20; STT 0.025 sell; txn 0.00307; stamp 0.003 | identical | VERIFIED |
| R-49 | Equity delivery NSE txn | costs.yaml:76 | 0.00297 percent | "0.00307%" | VERIFIED (T-377, 7 Oct 2026: costs.yaml and registry default now 0.00307) |
| R-50 | Equity delivery other | costs.yaml:73-80 | brokerage 0; STT 0.1 both; stamp 0.015; DP 15.34 | brokerage zero; STT 0.1 buy and sell; stamp 0.015; DP not on the opened table | VERIFIED (DP UNVERIFIED) |
| R-51 | Futures block | costs.yaml:87-94 | STT 0.05 sell; txn 0.00183; stamp 0.002 | identical | VERIFIED (data only; unused) |
| R-52 | Slippage floor / fallback | costs.yaml:46-48 | 0.5 percent per side, min 0.05 | not an exchange rule | UNVERIFIED (labelled UNCALIBRATED) |

## D. Bans, liquidity, margin/product
| ID | Rule | file:line | Value | Primary source says | Status |
|---|---|---|---|---|---|
| R-60 | Ban list source | market_events.yaml:58-73 | NSE fo_secban.csv, evening list = next day | NSE publishes the securities-in-ban file (P: archive URL, file not opened this session) | OK-DESIGN (file content UNVERIFIED today) |
| R-61 | Ban exempt underlyings | risk.yaml:89 | indices incl. SENSEX/BANKEX | MWPL ban applies to single stocks (SEBI framework; SEARCH: entry > 95 percent MWPL, exit < 80 percent, FutEq OI from 2025, intraday MWPL monitoring from 3 Nov 2025) | VERIFIED-S |
| R-62 | Ban thresholds in code | none (reads NSE list) | n/a | 95/80 percent (SEARCH) | OK-DESIGN |
| R-63 | Product / margin | not modelled; risk.yaml idea_gate lots 1 | full premium for option buying; MIS squared off 15:26 (P9) | n/a | OBS: no MIS/NRML label on cards (see Decision 1) |
| R-64 | Liquidity thresholds | risk.yaml:33-40 | spread 2 percent, vol 100, OI 500 (+ NIFTY block disabled) | no exchange standard | UNVERIFIED (policy, labelled UNVALIDATED) |
| R-65 | Price bands / circuits | not in config | n/a | stock futures band reset to +/-3 percent at 15:15; CAS band +/-3 percent; options LPP unchanged (P3) | OBS: not modelled; gap-through-band fills not simulated |
| R-66 | Index volume | signal_engine.yaml:17 | indices carry no volume; FUT supplies it | index has no trades (Decision 2) | VERIFIED (fact); hybrid VWAP labelled in Decision 2 |

## E. Universe, constituents, sectors, corporate actions
| ID | Rule | file:line | Value | Primary source says | Status |
|---|---|---|---|---|---|
| R-70 | NIFTY 50 constituents | instruments.yaml:125-175 | 50 symbols | P11 (official list, opened 6 Oct 2026): config has 8 symbols NOT in the index (BPCL, BRITANNIA, DIVISLAB, HEROMOTOCO, INDUSINDBK, LTIM, TATAMOTORS, WIPRO) and misses 8 members (BEL, BSE, ETERNAL, INDIGO, JIOFIN, MAXHEALTH, TMPV, TRENT) | VERIFIED (T-377, 7 Oct 2026: dated file config/nifty50_constituents.json from the official download of 6 Oct 2026, 50 symbols; read via mia/index_constituents.py by the registry and insight_data/chain.py; refreshed nightly by market_events source nifty50_constituents; STALE after 200 days. Legacy yaml lists remain in instruments.yaml as unused fallback: lead to delete) |
| R-71 | NIFTY 50 sector map | instruments.yaml:69-121 | "NSE GICS-aligned" labels | P11 uses NSE industry names; 19 of 42 common symbols differ (e.g. ADANIENT Capital Goods vs official Metals & Mining; ADANIPORTS Capital Goods vs Services; COALINDIA Energy vs Oil Gas & Consumable Fuels; LT Capital Goods vs Construction; others are naming only) | VERIFIED (T-377, 7 Oct 2026: sector labels are the official NSE Industry column of the same file, served by InstrumentRegistry.sector_map) |
| R-72 | F&O universe | signal_engine.yaml universe fno_all; ideas.yaml:11-12 | from Kite NFO catalogue + turnover filter | NSE F&O list changes by circular; Kite catalogue reflects it daily | OK-DESIGN |
| R-73 | Corporate actions | athena services/market_data/corporate_actions.py (yfinance-style splits/dividends); replay history | 164 unadjusted jumps > 25 percent (E-OTHER) | adjusted prices required for indicators across ex-dates | WRONG for replay history (E-OTHER, already ledgered) |
| R-74 | Index weights | none (breadth is equal-weight count) | n/a | free-float weights in NSE factsheets | OBS (no hard-coded weights) |

## E2. BSE SENSEX (added 8 Oct 2026; config/instruments.yaml SENSEX row, enabled false, no option_root)
K = Kite public instrument dump https://api.kite.trade/instruments/BFO and /instruments/BSE, downloaded 8 Oct 2026 (no login; the exchange's contract master as Kite serves it). BSE pages and the BSE notice PDF returned HTTP 403 to the fetcher on 8 Oct 2026, so BSE text was read only through broker relays.
| ID | Rule | file:line | Value | Primary source says | Status | Effective |
|---|---|---|---|---|---|---|
| R-80 | SENSEX derivatives segment | instruments.yaml SENSEX `kite_option_exchange` | BFO | K: exchange BFO, segment BFO-OPT / BFO-FUT, name "SENSEX" | VERIFIED (K, 8 Oct 2026) | |
| R-81 | SENSEX Kite symbols | instruments.yaml SENSEX `zerodha_symbol`/`zerodha_token`/`kite_option_name` | BSE:SENSEX, token 265, option name SENSEX | K: index row 265 SENSEX segment INDICES exchange BSE; weekly option SENSEX{YY}{M}{DD}{strike}{CE/PE} (e.g. SENSEX26O0871500PE, expiry 2026-10-08), monthly SENSEX{YY}{MON}{strike}{CE/PE} (SENSEX26OCT72600PE), future SENSEX26OCTFUT | VERIFIED (K) | |
| R-82 | SENSEX lot (in force) | instruments.yaml SENSEX `lot_size` | 20 | K: lot 20 on every listed SENSEX contract, 8 Oct 2026 | VERIFIED (K; fallback only, live lot from Kite) | |
| R-83 | SENSEX lot revision | not in config | 20 -> 25 for expiries Jan 2027 onward | BSE notice 20260930-58 (https://www.bseindia.com/downloads/UploadDocs/Notices/20260930-58/20260930-58.pdf, 403 to fetcher) as relayed by Zerodha bulletin 460276 dated 7 Oct 2026 (https://zerodha.com/marketintel/bulletin/460276/revision-in-market-lot-of-derivative-contracts-on-indices-from-october-30-2026) | VERIFIED-S (BSE PDF not opened) | from 30 Oct 2026; Dec 2026 and earlier expiries keep 20. K still shows 20 on Mar 2027+ contracts (not yet applied) |
| R-84 | SENSEX weekly expiry weekday | none (expiries from Kite) | Thursday | K: every SENSEX expiry Oct 2026 to Dec 2031 is a Thursday; broker relays: BSE moved SENSEX weekly from Tuesday to Thursday, first Thursday expiry 4 Sep 2025 (SEBI approval Jun 2025) | VERIFIED (K, weekday); change date VERIFIED-S | 1 Sep 2025 |
| R-85 | SENSEX strike step | instruments.yaml SENSEX `strike_step` | 100 | K: 100-point gaps on all weekly and monthly expiries listed (Dec 2026 also 200/1000 at the wings; long-dated quarterly/half-yearly 1000) | VERIFIED (K; near expiries) | |
| R-86 | BSE F&O trading hours / closing session | instruments.yaml SENSEX `market_session` BSE_EQUITY_DERIVATIVES (label only, no code reads it) | not modelled | NSE moved F&O close to 15:40 from 3 Aug 2026 (P1); no BSE notice found on 8 Oct 2026 saying BFO also closes at 15:40 | UNVERIFIED (do not assume 15:40 for SENSEX until a BSE notice is opened) | |

## F. Findings from this matrix (WRONG / OUTDATED items)
RV-001 | HIGH | Session constants 15:30/375 in at least 25 code/config sites (R-20 to R-28) predate the 3 Aug 2026 CAS change (P1, P2 OPENED). R-14 is resolved separately: 15:30 remains the index-option settlement pricing instant (XD-007), although derivatives trade until 15:40. T-360 moved session timings to one effective-dated file; remaining literals are listed in R-21..R-23. RESOLVED for R-14 and schedule-backed sites; residual literals remain T-492.
RV-002 | HIGH | NIFTY 50 constituent list is 8 of 50 out of date (R-70, P11 opened): breadth and any constituent-based context (insight_data/chain.py _build_indices) quote 8 non-members and miss 8 members. Extends E-015 (which found only LTIM/TATAMOTORS). Action: derive from the official niftyindices CSV at each rebalance with a fetched_on stamp; fail to UNVERIFIED if older than the last semi-annual review. SAFE (data refresh) but needs a loader to stay correct.
RV-003 | MEDIUM | Index spot is frozen 15:15-15:35 by exchange design (P3 6.5.2) while NIFTY options/futures trade to 15:40 (R-39): any spot-based IV, delta, ATR, VWAP, "spot vs strike" after 15:15 is stale. Action: mark spot-derived values UNAVAILABLE after 15:15; use futures for 15:15-15:40. BUILD.
RV-004 | MEDIUM | Sector map labelled "NSE GICS-aligned" differs from the official NSE industry of 19 constituents (R-71). Action: take sector from the official list; relabel. SAFE (data).
RV-005 | MEDIUM | Trade tracker rejects valid FO fills 15:30-15:40 (R-27, manual_trades.py:52). Action: segment-aware window from the session file. BUILD (small).
RV-006 | LOW | Modelled backtest expiry ignores holiday shifts (R-12); 2026 has six Tuesday holidays (3 Mar, 31 Mar, 14 Apr, 20 Oct, 10 Nov, 24 Nov). Primary source for the shift (7 Oct 2026): NSE equity derivatives contract specifications 'Expiry Day' row (https://www.nseindia.com/static/products-services/equity-derivatives-contract-specifications) and NSE/FAOP/68747 of 25 Jun 2025 (https://nsearchives.nseindia.com/content/circulars/FAOP68747.pdf); SEBI CIR/2025/76 of 26 May 2025 only limits expiries to Tuesday/Thursday and does not mention holidays. Action: take modelled expiries from the holiday file (previous trading day). BUILD.
RV-007 | LOW | Superseded (9 Oct 2026, T-449 / XD-007): 15:30 is the index-option settlement pricing instant; NSE's primary settlement source specifies the underlying index closing value. F&O trading to 15:40 does not extend the expiry variance clock. See R-14 and https://www.nseindia.com/static/products-services/equity-derivatives-settlement-price.
RV-008 | LOW | option_guide.yaml:6 says NSE stock options are American; they are European since Jan 2011 (R-15, SEARCH of SEBI CIR/DNPD/6/2010). SAFE (comment/label).
RV-009 | LOW | costs.yaml:76 equity delivery NSE txn 0.00297 should be 0.00307 (R-49, P8 opened). Only the T-225 equity layer reads it. SAFE (config) but changes gate_config_version: batch with other cost edits after the close, then run backtest_run (as advised in review 21).
RV-010 | LOW | Risk-free 6.5 percent vs ~5.2-5.3 percent 91-day T-bill (R-18, SEARCH). Negligible for weeklies. SAFE (config) with RV-009 batch.
RV-011 | MEDIUM | Athena market state ignores holidays (R-26), already E-016; listed for completeness.
RV-012 | OBS | No 2027 holiday data (R-33); fail-closed behaviour differs per service (L-MED). Covered by Decision 3.3.2.

Counts: rows 66; VERIFIED/VERIFIED-S 34; OK-DESIGN/policy 13; WRONG 8 (R-12, R-15, R-26, R-39, R-49, R-71, R-73, R-70 also outdated); OUTDATED 10; UNVERIFIED 10.
UNVERIFIED overall: lot-size and expiry circulars read via broker relays only; ban CSV not opened; currency segment hours; Muhurat 2026 times (not yet notified); non-CAS post-close timing; pre-open internal split (S3).

## Status update 9 Oct 2026 (T-449, after T-360 / bc562e9)

R-20, R-24, R-25, R-26, R-27 and R-28 are FIXED: every service reads the effective-dated `config/session_schedule.yaml`
through `market_schedule.py` (forensic status check 9 Oct, `docs/reviews/2026-10/stakeholder-findings-status-2026-10-09.md`).
R-21, R-22, R-23 and R-39 are PARTLY fixed; the leftover literals and the frozen-index spot values are T-492.
R-14 is VERIFIED against NSE's index-option final-settlement price definition and CAS schedule (15:30 index settlement reference; options trade to 15:40; see the R-14 citations above and X-derivatives-crossexam XD-007). R-73 (unadjusted corporate actions in replay
history) is still open (T-498). Rows not named here are unchanged.
