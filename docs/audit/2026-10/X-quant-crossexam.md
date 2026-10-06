# X-quant: adversarial cross-examination of C1 (statistics), C2, C3, C12 (6 Oct 2026)

Reviewer: quant cross-examiner (independent; wrote no earlier report). Read-only on production code. Own tools:
`docs/audit/2026-10/tools/X-quant/` (x1-x4 own code, no production imports; `xrun.py` is a reproduction harness
that imports production code on purpose, like tools/J/rerun.py; all statistics from my own code).
Inputs read: AUDIT-RULES, CONSOLIDATED-CONCLUSIONS, W1-A, W2-G, W3-J, W1-E (E-001/E-010), docs/reviews/2026-10/13 and 16,
tools/A, tools/G (g4 output, NIFTY 5m export), tools/J (raw trade rows, compare/costs/model outputs), costs.yaml at c2a4309.

## 0 Method
For each conclusion: "what would prove this wrong?" -> list candidate artefacts -> test each one with data.
Headline numbers independently re-derived (own code):
1. J-018 10-year option-family table from J's raw rows (x1): gross/net per family reproduced to 0.001 R
   (STAGED_BREAKOUT gross -0.037 [-0.056,-0.020] net -0.169; STAGED_BREAKDOWN -0.066 / -0.212; INTRADAY_BREAKOUT +0.021 / -0.124;
   INTRADAY_BREAKDOWN -0.057 / -0.268).
2. G-004 NIFTY ORB baseline with my own ORB and my own trend label (x3): +0.078 R [+0.036,+0.123], +3.5 bp/trade, 2,336
   trades (G: +0.089 [0.047,0.133], 2,390). Agrees.
3. A-006 / 13 engine cost R from the tariff (x4): Rs 182.7 per Rs 1 lakh round trip, cost R 0.503 at R = 0.363 % (report 0.491).
4. NEW: 10-year re-run of the four option families under the LIVE exit policy (same-session exit) at the published
   IV proxy (x1.15) and at an IV proxy corrected toward market IV for stocks (x1.05) (xrun.py + x1). See sec 2.

## 1 Candidate artefacts tested (C2)

| # | Artefact hypothesis | Test | Result | Can it flip the sign? |
|---|---|---|---|---|
| a | Cost double counting / units | costs.yaml read; J's oracle reproduces cost to Rs 0.00 on 16,253 rows; slippage charged once (0.5 % x (entry+exit) premium x qty: row check 0.005 x (21.4+24.0) x 500 = Rs 113.5 = `slippage_rupees`); R units = gross_rupees / risk_rupees consistently | no double count; units consistent | No |
| b | Cost tariff anachronism | costs.yaml applies TODAY's tariff (options STT 0.15 %, Budget 2026-27, eff. 1 Apr 2026, confirmed by web sources below) and TODAY's lot sizes to 2016-2025 | overstates historical cost slightly; I removed the only lot-dependent term (flat brokerage + GST, Rs 47.2): lot-invariant cost R 0.09-0.14 vs 0.13-0.21 | No: lot-invariant net still -0.08 to -0.20 R (x1 sec A) |
| c | Modelled option prices misprice 8-30 % (J-007b) | Level bias cancels largely in R (stops/targets repriced in the same model; J-007 80-84 % outcome agreement with real candles). Sensitivity: x1.15 -> x1.30 IV costs 0.012-0.033 R gross (x2). Stocks are modelled TOO RICH (proxy IV / market 1.06-1.14), so the published numbers are slightly PESSIMISTIC; linear correction to x1.05: STAGED_BREAKDOWN gross -0.019 -> +0.003, others stay negative (x2); direct 10-year x1.05 run (sec 2): gross +0.005..+0.012 R better than x1.15, net still -0.09..-0.17 | small, favourable to the families | Gross: yes (with live exit); net: No |
| d | Exit rule (2-session horizon is not the live policy, J-008) | J's horizon1 window run (x2): gross ~0 (-0.048..+0.042), net -0.07..-0.15 (CI below 0). 10-year horizon1 run (sec 2): gross +0.005..+0.046, net -0.10..-0.17, 0/11 positive years | exit policy moves gross by +0.04..+0.11 R | Gross: YES (to small positive); net: No |
| e | Corporate actions (E-010: 164 unadjusted >25 % jumps) | Rows with |gross R| > 3 (only place a split/bonus gap could show): 20 of 36,490; trimming or winsorising moves family means by <= 0.006 R (x1 sec D). A split creates a CE loss and a PE gain of similar size, so it cannot bias both families negative | negligible | No |
| f | Survivorship / universe (today's F&O list; e.g. 360ONE from 2019, SWIGGY from 2024) | Survivors carry upward drift: helps CE, hurts PE. Drift-neutral gross (mean of CE and PE family) = -0.052 (staged), -0.018 (intraday); 0 of 28 symbols net-positive, 2 of 28 gross-positive (PFC, RELIANCE) | CE family loses despite the tailwind | No |
| g | 15:15 closing-auction gap (E-001) | J-018 uses sessions before 1 Jul 2026, CAS began 3 Aug 2026: the 10-year result cannot be affected. In the 66-session window it truncates stock bars at 15:10 for 45 sessions; the 15:xx entry bucket is the worst (J-008), but excluding all 15:xx entries leaves every family negative (10-year: STAGED_BREAKOUT net -0.160, STAGED_BREAKDOWN -0.189) | none on 10-year; small on window | No |
| h | Entry timing (fill at trigger premium) | J-006: stop-entries fill at the trigger with no adverse selection: optimistic for the families | biased in their favour | No (makes it worse) |
| i | Session clustering / dependence | J uses session-cluster bootstrap; I reproduce the CIs. Residual: 2-session horizons overlap adjacent sessions (weekly block bootstrap would widen CIs slightly); net CIs exclude zero by 0.09-0.22 R | wider CIs, same sign | No |
| j | Multiple testing | Inflates false POSITIVES; a negative verdict across all cells is not a selection artefact. It matters only for the few positive cells (stack @ chandelier n=18, REAL_OPTION calibration-week cells, INTRADAY_BREAKOUT 2024) which are what noise produces | n/a | No |
| k | "11 of 11 years" robustness | Own recount (x1 sec C): net > 0 in 0/11 years for three families, 1/11 for INTRADAY_BREAKOUT (2024 +0.021); GROSS > 0 in 7/11 years for INTRADAY_BREAKOUT, 2/11 INTRADAY_BREAKDOWN, 0/11 staged. 2016 and 2026 are partial years | C2 wording "every family 11 of 11" is wrong for one family | No for net; yes for gross |
| l | Muhurat / out-of-session rows | 7 rows with entry at 18:xx-19:xx (Diwali muhurat sessions) | negligible | No |

Outcome-conditioned split (diagnostic only, NOT a strategy): trades resolved on the entry session are gross-positive
(+0.09..+0.16 R), carried/NEITHER trades strongly negative (-0.12..-0.41 R) (x1 sec E). This is consistent with J-020:
the 2-session carry (theta + overnight gap) is where the gross loss lives.

## 2 Decisive new test: 10 years under the live exit policy
`xrun.py 1 <iv> 8` (same 28-stock systematic sample, every 8th underlying, sessions before 1 Jul 2026, ctx.horizon = 1 =
same-session exit at the last bar; everything else as J-018), run as root read-only, 7 min each; statistics by x1/x5
(`x1_h1_v115.out.txt`, `x1_h1_v105.out.txt`, `x5_breakeven_slippage.out.txt`). Session-cluster bootstrap 95 %.

| Family | J-018 (2-session) gross / net | LIVE exit, IV x1.15: gross [CI] / net [CI] | LIVE exit, IV x1.05: gross [CI] / net | net > 0 years (live, both IVs) | net at zero slippage, lot-invariant | break-even slippage %/side (lot-invariant) |
|---|---|---|---|---|---|---|
| STAGED_BREAKOUT CE | -0.037 / -0.169 | +0.005 [-0.009,+0.019] / -0.126 [-0.140,-0.112] | +0.017 [+0.003,+0.031] / -0.113 | 0/11 | -0.007 / +0.006 | ~0.0-0.04 |
| STAGED_BREAKDOWN PE | -0.066 / -0.212 | +0.046 [+0.030,+0.062] / -0.100 [-0.116,-0.083] | +0.051 [+0.035,+0.068] / -0.094 | 0/11 | +0.034 / +0.040 | 0.20-0.24 |
| INTRADAY_BREAKOUT CE | +0.021 / -0.124 | +0.017 [-0.007,+0.040] / -0.128 [-0.152,-0.103] | +0.026 [+0.001,+0.050] / -0.121 | 0/11 | +0.005 / +0.015 | 0.03-0.08 |
| INTRADAY_BREAKDOWN PE | -0.057 / -0.268 | +0.044 [+0.016,+0.075] / -0.167 [-0.201,-0.133] | +0.051 [+0.024,+0.081] / -0.168 | 0/11 | +0.033 / +0.041 | 0.13-0.15 |

Reading:
- NET is negative for every family, in every year (0/11, both IV specs), with CIs 0.08-0.20 R below zero. C2's sign survives
  the most favourable standard specification I could construct (live exit + IV corrected toward market).
- GROSS flips to small POSITIVE values under the live exit (+0.005 to +0.051 R; PE families' CIs exclude zero; STAGED_BREAKDOWN
  gross > 0 in 11/11 years). Drift-neutral gross +0.025 to +0.038 R. So the entries are not worthless before costs; they are
  worth ~0.02-0.05 R, which is less than execution costs.
- The loss is therefore entirely COSTS. Statutory charges without the lot-size-dependent brokerage are ~0.011 R; with
  brokerage at the current lot sizes ~0.025-0.03 R (J-003, 66-session window). The families break even only at slippage
  <= ~0.0-0.24 % of premium per side; stock-option half-spreads are typically several times that (J-006; to be measured).
- Not covered: index options (the 28-stock sample has no index). NIFTY/BANKNIFTY ATM options have far tighter spreads, so
  a STAGED_BREAKDOWN-type rule on indices is the one place a positive net is not excluded by this evidence; the only index
  evidence is the 66-session window (J-011: index staged rows worse, n small, VWAP tautology A-001). This is the single most
  important open test.

## 3 Verdicts

### C1 (as it affects statistics) - AGREE WITH CORRECTION
The listed defects are real (not re-tested by me beyond reading the evidence), but none of them produces the
negative expectancy: F-013/K-011 moves staged expectancy <= 0.015 R (J-004); A-001 index VWAP touches 1.4 % of rows (J-011);
E-001 cannot touch the 10-year test (pre-CAS) and excluding 15:xx entries keeps every family negative; EMA200 sliding window
and the live idea store affect LIVE behaviour and replay/live comparability, not the backtest sign. Correction: C1 should say
explicitly that its defects invalidate live-vs-replay comparisons and published card numbers (J-001), but are NOT a
plausible explanation of the negative backtest; otherwise a reader can argue "fix C1 and the edge appears".
Also add E-010 (unadjusted corporate actions) to C1: real, but measured as negligible for option-family statistics (x1 sec D).

### C2 - AGREE WITH CORRECTION (sign robust; two sub-claims wrong)
What would prove it wrong: a standard specification with positive after-cost expectancy. None found: cost arithmetic,
tariff era, lot size, IV bias, exit policy, corporate actions, survivorship, CAS, entry hour, outliers each fail to flip the
NET sign (sec 1, sec 2). Corrections required:
1. "the loss is mostly gross, not costs" is WRONG. On the 10-year test with the backtest's 2-session horizon costs are
   69-117 % of the net loss (gross -0.066..+0.021 R vs cost 0.13-0.21 R); under the LIVE same-session exit gross is small and
   POSITIVE (+0.005..+0.051 R, PE families' CIs above zero) and the whole loss is cost (sec 2). "Mostly gross" holds only for
   the 66-session window with the non-live 2-session carry. Correct statement: "the entries carry a gross edge of at most
   ~0.02-0.05 R per trade under the live exit (negative if carried overnight); execution costs of ~0.10-0.15 R exceed it;
   break-even needs slippage below ~0.0-0.24 % of premium per side, which stock options do not offer". Consequence: the
   slippage assumption decides the magnitude, and measured spreads (J-006) are likely wider, so the true net is probably
   worse. The one untested escape route is index options (tight spreads), see sec 2.
2. "every option idea family loses after costs in 11 of 11 years": under the backtest's 2-session horizon it is three
   families 11/11 and INTRADAY_BREAKOUT 10/11 (2024 +0.021 R); under the LIVE exit it is 0/11 positive years for all four
   (both IV specs). Cite the live-exit re-run; the claim then holds as stated.
3. 44-EMA engine: "-0.08 R gross, -0.5 R net" is correct for the reported spec (cash proxy, Rs 1 lakh, 0.05 %/side slippage,
   R ~0.36 % of price), but the -0.5 R net is spec-dependent: cost R ranges 0.04-0.50 across standard vehicles/notional/slippage
   (x4). The robust statement is "gross <= 0 under all 7 exits and 6 selections tested (16: full-sample gross -0.025..-0.074;
   only n <= 138 subsets reach +0.03..+0.29), so no cost model can make it positive". Gross CI is not published; fold range
   -0.153..+0.025: "gross ~0, not demonstrably negative".
4. The corollary ("no edge/conviction/confidence claim is supportable") stands. Add: NIFTY ORB (not a MIA family) is the only
   rule audited with a significant GROSS edge (+3.5 bp, +0.08 R, 9 of 10 years positive, x3/G-004) and it is not tradable
   after costs either: futures STT 0.05 % since 1 Apr 2026 alone is 5 bp > 3.5 bp gross; at the pre-2026 STT (2 bp) net was
   +1.0 to +1.5 bp with CI spanning 0.

### C3 - AGREE WITH CORRECTION
What would prove it wrong: the label/filter improving a frozen entry rule net of cost. Evidence against value from four
independent angles: G-003 (+0.45 bp/30 min, equal to naive momentum +0.36 bp, both below cost), G-004 eligibility null,
16-variant `index_trend` filter -0.573 vs -0.563 R unfiltered, my side-controlled ORB test (x3): aligned minus against within
longs -0.020 [-0.146,+0.106], within shorts -0.070 [-0.204,+0.066], 20-day-momentum alignment within side -0.08/+0.03 (CIs span 0).
Corrections: (a) +0.45 bp has a CI excluding zero: the label is not information-free, it is momentum restated and economically
below cost: say "no decision value beyond naive momentum and below cost", not "no information". (b) G-004's "alignment has the
OPPOSITE sign (CI excludes 0)" is NOT robust: it is largely a long/short confound (shorts +0.12 R vs longs +0.04 R and the
uptrend makes 'against' mostly shorts); side-controlled the difference is -0.02 to -0.07 R with CIs spanning 0. C3's
neutral wording ("did no better") is the defensible one; do not escalate to "harmful". (c) The 2 bp cost reference fits a
NIFTY futures round trip at the pre-April-2026 STT; under the current 0.05 % futures STT break-even is ~5.5 bp, which
strengthens C3. (d) G-007's volatility state does carry information (range, not expectancy): C3 must stay restricted to
trend/range labels.

### C12 - DISAGREE with one category; AGREE with the rest
- "Signal engine and observed signals: SHADOW MODE READY" is too generous. Shadow mode is only valuable if its record can
  later be scored, and C10 says decisions carry no code/config stamp and intraday inputs are not stored; C1 says the live
  fast pass decides on a forming bar (so shadow records would not match any replayable rule) and the LIVE idea store mixes
  replayed items. Proposed category: "SHADOW OBSERVATION PERMITTED - NOT YET EVALUABLE" (or "SHADOW-READY WITH
  PRECONDITIONS": decision stamping (P), forming-bar fix (F-002), live/replay store separation (K-003/4), pre-registered
  evaluation plan). Otherwise the shadow period produces data no one can certify.
- "No component above T5": agree, but the option families' T5 is T5-NEGATIVE (validated absence of edge). Write it that way
  so no reader takes "T5" as a positive trust grade.
- Exit criterion "a clean out-of-sample test shows a positive after-cost expectancy for something" is too loose given what
  this audit found (19 + 36 + ~220 cells already examined). Tighten to: pre-registered rule and exit policy identical to live,
  >= 250 sessions and >= 2 regimes, real option prices or a model with measured premium-return error, measured spreads,
  session-clustered lower 95 % bound > 0 after a multiplicity count of every variant ever tried (J sec 1.1 item 15), then a
  live shadow period inside the backtest interval.

## 4 Remaining doubts and the test that would settle each
0. Index options (highest priority): the 10-year evidence covers stocks only. Settle: `xrun.py 1 <iv>` restricted to
   NIFTY/BANKNIFTY/FINNIFTY with an index-calibrated IV (India VIX; J-007b says the proxy underprices index options 10-30 %),
   VWAP tautology removed (A-001), cost with measured index half-spreads; pre-register STAGED_BREAKDOWN PE as the hypothesis.
1. Measured spreads: net magnitude depends on 0.5 %/side slippage. Settle: half-spread per underlying/moneyness from archived
   chain snapshots (T-164/T-183), re-cost the 10-year rows.
2. Real option prices over > 20 non-calibration sessions with the live exit policy. Settle: REAL_OPTION layer once the
   option-minute archive covers >= 60 sessions after 1 Oct 2026.
3. Point-in-time universe/lot/expiry for the 10-year test (J-012/J-013). Settle: NSE F&O membership + lot-size archive; re-run
   with PIT universe (my drift-neutral check says the bias is small).
4. Trailing exits as applied live (ideas.yaml trailing `mode: apply`) were not re-run on 10 years. Settle: add a trailing
   variant to xrun (needs the live trailing function) - the 16 engine study found trailing does not create gross edge.
5. G-004 alignment on the stock universe (G's own open question). Settle: same side-controlled test on the 10-year stock caches.

## 5 Sources
- STT Budget 2026-27 (options 0.10 -> 0.15 %, futures 0.02 -> 0.05 %, effective 1 Apr 2026): [5paisa](https://www.5paisa.com/news/stt-hike-on-fo-to-take-effect-from-april-1-amid-rising-options-activity), [ICICI Direct](https://www.icicidirect.com/ilearn/futures-and-options/articles/stt-changes-in-budget-2026-what-f-o-traders-should-know); costs.yaml at c2a4309 already uses these values.
- Own tools/outputs: x1_long_history.py (+ .out.txt, x1_h1_v115.out.txt, x1_h1_v105.out.txt), x2_variants.py, x3_orb_regime.py,
  x4_engine_cost.py, x5_breakeven_slippage.py, xrun.py (reproduction harness; out_h1_v1{15,05}_long8.jsonl are throwaway
  MODELLED rows). Root helper scripts/.tmp_X.sh deleted after use.
- Raw data: tools/J/out_*_win.jsonl, out_baseline_long8.jsonl (J's re-runs), tools/G/_data/nifty_5m.json (G's export).
