# T-869: why the staged breakout / breakdown option ideas lose, and what was tried (REPLAY ONLY)

Run 18 Oct 2026 (02:05-03:50 IST) by Claude (research agent for the product owner). Pre-registered in
`t869-preregistration.md` (fixed 03:10 IST, before any candidate was scored). Read-only: repo code unchanged, a copy of
the backtest cache, no live rule, config, idea or database touched. Kite was not contacted.

## In plain words

**What is wrong.** Over ten years of modelled history (78,225 staged trades on stocks), the staged CE and PE ideas
are, before costs, almost exactly break-even: the stock moves our way about as often as a coin flip with the same
distances would (slightly less often on the older years). The option itself is not the problem: in the model the
premium tracks the stock exactly as designed, there is no over-paying at entry, and theta costs only about 0.06-0.08 R
per trade. **The loss is mainly the trading costs**: about 0.17 R (CE) and 0.20 R (PE) per trade, i.e. 73 % and 87 % of
the whole loss. A target that is only 0.70 of the risk away needs a hit rate of about 58.5 % just to break even
before costs, and the ideas reach it 54-56 % of the time. With no real edge in the entry, the fixed costs per trade
decide the result.

**Where it is worst.** Ideas that fire when the stock has already run far past the level; PE ideas after 14:00;
ideas against the NIFTY's direction that day; cheap contracts (premium per lot under Rs 2,000, where costs alone are 0.36-0.39
R per trade).

**What was tried.** Seven pre-registered changes, scored on the most recent 614 sessions (Apr 2024 - Oct 2026) that
were not looked at while designing them.

**Result.** Four changes for CE and five for PE lose measurably less than today's rule on the held-out sessions (Holm-
corrected), and all of them point the same way on the older sessions. **None of them makes money**: every variant's
net result is still below zero, and the best one (PE with all four filters together) only reaches "not
distinguishable from zero" (-0.03 R per trade, interval -0.08 to +0.03, 1,741 trades). The best for CE (all four
filters) is -0.064 R per trade (interval -0.103 to -0.025) against -0.115 today, about Rs 243 lost per trade instead of
Rs 479, on 27 % of today's trades.

**Recommendation for the next deliberate backtest rebuild** (owner's call, D-18; no live change from this study):
add the three filters that improved both families and both splits, measured in rupees as well as in R:
(1) the NIFTY 50 must be moving the trade's way since the open, (2) skip the idea when the round-trip cost of a T1
exit is more than 15 % of the T1 reward, (3) for PE, no activation after 14:00; the 0.2 ATR "close to the level"
filter only as part of the combination. Keep the family labelled UNPROVEN: these filters cut losses, they do not create
an edge. Doubling the stop and target distances (V5) passes the test in R but barely changes the rupees lost per trade
(CE -462 vs -479 Rs), because it doubles the risk per trade; it is NOT recommended.

**Next research step.** (a) The 10-year cells only test the "immediate 5-minute volume-surge" entry on stocks: the
watch -> pullback -> "buy above the premium high" entry the Desk mostly shows, and every index idea, never activate on
5-minute bars (see Evidence 1). That coverage gap should be its own ticket before the cells are read as a verdict on
the live staged rule. (b) Re-score V7 (+ V5 as a pre-registered combination) on the sessions after 16 Oct 2026 as a
fresh holdout and on the 1-minute and REAL_OPTION layers as they grow. (c) An entry with an actual edge is still
needed: the T-294 underlying-first candidates (T-869 step 2) remain the route.

## Evidence

### 1. What the 10-year cells actually contain

All 48,875 CE and 29,350 PE MODELLED|5minute staged trades are cycle-1 immediate entries with the basis "5-minute
breakout close with a volume surge". The watch path never posts an idea on 5-minute bars because `plan_idea`'s
`last_5m_high` rule builds 5-minute premium highs from five consecutive 1-minute bars (`_five_minute_highs`), and a
5-minute bar presented through `as_last_minute` is one bar per bucket. Indices have no immediate path
(`first_stage`), so no index idea appears in this layer. The re-run reproduced every trade exactly (78,225 keys, net
rupees identical), so this is how the cells were built, not a re-run artefact. (Found, not fixed: code is out of scope.)

### 2. Diagnosis (development split, 1,852 sessions, 2016-10-21 to 2024-04-18)

| | CE (n 38,434) | PE (n 23,473) |
|---|---|---|
| net R per trade [95 % CI, session-clustered] | -0.211 [-0.224, -0.198] | -0.249 [-0.269, -0.230] |
| gross R per trade | -0.043 | -0.054 |
| costs per trade (R) / share of the net loss | 0.168 / 73 % | 0.196 / 87 % |
| T1 / stop / neither | 56.0 / 41.5 / 2.5 % | 54.4 / 41.7 / 3.9 % |
| premium reward:risk (median) -> gross break-even T1 rate | 0.70 -> 58.8 % | 0.72 -> 58.3 % |
| entry over fair premium (median) / levels IV vs model IV | 0.0 % / 1.000 | 0.0 % / 1.000 |
| premium-equivalent underlying distances (median) | T1 0.280 / stop 0.444 ATR | T1 0.280 / stop 0.445 ATR |
| theta over the hold (R) / delta part (R) | -0.064 / +0.076 | -0.075 / +0.064 |
| D-19: underlying T1-before-stop vs timed no-skill | 58.4 vs 60.0 % | 57.2 vs 59.5 % |
| "stock went our way, option still lost" | 10.4 % of trades | 12.4 % |

Breakdown highlights (net R per trade, development):

| Factor | CE | PE |
|---|---|---|
| Minutes from the first level cross to activation | 0-5 min (67 %): -0.214; no bucket better than -0.165 | 0-5 min (65 %): -0.258; all -0.22 to -0.26 |
| Time of day | <10:15 -0.232, 13-14 -0.171, 14:30+ -0.205 | to 13:00 about -0.20; 14-14:30 -0.312; 14:30+ -0.424 (underlying 49 % vs 59 % no-skill) |
| Spot beyond the level at activation | <0.1 ATR -0.165; 0.5-0.8 ATR -0.349 | <0.1 ATR -0.215; >=0.8 ATR -0.660 |
| NIFTY 50 since the open agrees / disagrees | -0.184 / -0.246 | -0.235 / -0.286 |
| Premium per lot < Rs 2,000 (costs) | -0.428 (costs 0.36 R) | -0.460 (costs 0.39 R) |
| Days to expiry < 15 / >= 22 | -0.25 / -0.18 to -0.20 | no clear pattern |
| IV (realised proxy) < 0.2 / >= 0.7 | -0.167 / -0.264 | -0.226 / -0.412 |
| Regime cells | every cell negative, -0.15 to -0.31; no cell's CI reaches zero | same |

Not the cause: the entry timing after the cross (no bucket is materially better), the strike distance, IV mispricing
or over-paying (none in the model), and the regime (every cell loses).

### 3. Pre-registered candidates, holdout (614 sessions, 2024-04-23 to 2026-10-16)

Difference = variant minus today's rule, mean net R per trade, paired session bootstrap (2,000, seed 869); Holm over
the 14 tests. D-19 = underlying T1-before-stop minus the timed no-skill rate (points).

| Family | Variant | n (kept) | net R [95 % CI] | difference [95 % CI] | Holm p | Rs per trade | D-19 [95 % CI] |
|---|---|---|---|---|---|---|---|
| CE | V0 today | 10,413 | -0.115 [-0.139, -0.091] | - | - | -479 | +1.5 [+0.1, +2.9] |
| CE | V1 NEAR | 7,631 (73 %) | -0.118 [-0.145, -0.091] | -0.003 [-0.013, +0.007] | 1.00 | -489 | +1.6 [+0.0, +3.2] |
| CE | V2 CUT14 | 8,863 (85 %) | -0.110 [-0.135, -0.085] | +0.005 [-0.003, +0.013] | 0.45 | -466 | +1.1 [-0.4, +2.5] |
| CE | V3 NIFTY | 6,217 (60 %) | -0.088 [-0.118, -0.058] | **+0.027 [+0.009, +0.044]** | **0.009** | -350 | +3.2 [+1.5, +5.0] |
| CE | V4 COST | 7,412 (71 %) | -0.082 [-0.108, -0.055] | **+0.033 [+0.022, +0.045]** | **0.007** | -328 | +1.7 [+0.2, +3.2] |
| CE | V5 WIDE | 10,413 | -0.057 [-0.084, -0.030] | **+0.058 [+0.040, +0.075]** | **0.007** | -462 | +2.3 [+0.8, +3.8] |
| CE | V6 DTE15 | 7,570 (73 %) | -0.112 [-0.140, -0.084] | +0.003 [-0.013, +0.017] | 1.00 | -479 | +1.3 [-0.3, +2.9] |
| CE | V7 COMBO | 2,828 (27 %) | -0.064 [-0.103, -0.025] | **+0.051 [+0.021, +0.081]** | **0.012** | -243 | +2.9 [+0.7, +5.1] |
| PE | V0 today | 5,872 | -0.128 [-0.164, -0.093] | - | - | -442 | +1.1 [-0.8, +3.1] |
| PE | V1 NEAR | 4,623 (79 %) | -0.126 [-0.164, -0.088] | +0.002 [-0.010, +0.015] | 1.00 | -444 | +1.9 [-0.1, +4.0] |
| PE | V2 CUT14 | 4,854 (83 %) | -0.100 [-0.137, -0.062] | **+0.029 [+0.016, +0.042]** | **0.007** | -359 | +1.9 [-0.2, +4.0] |
| PE | V3 NIFTY | 4,149 (71 %) | -0.099 [-0.142, -0.057] | **+0.029 [+0.006, +0.050]** | **0.030** | -350 | +2.6 [+0.3, +4.9] |
| PE | V4 COST | 3,934 (67 %) | -0.104 [-0.144, -0.064] | **+0.024 [+0.008, +0.041]** | **0.018** | -351 | +0.3 [-1.9, +2.4] |
| PE | V5 WIDE | 5,871 | -0.049 [-0.089, -0.010] | **+0.079 [+0.051, +0.107]** | **0.007** | -305 | +1.3 [-0.9, +3.5] |
| PE | V6 DTE15 | 4,431 (75 %) | -0.113 [-0.153, -0.072] | +0.016 [-0.006, +0.036] | 0.40 | -399 | +1.9 [-0.3, +4.1] |
| PE | V7 COMBO | 1,741 (30 %) | -0.029 [-0.084, +0.026] | **+0.099 [+0.057, +0.137]** | **0.007** | -133 | +3.8 [+0.8, +6.8] |

Development (same rules, no refit), difference vs today: CE V3 +0.027, V4 +0.081, V5 +0.106, V7 +0.112; PE V2 +0.037,
V3 +0.014, V4 +0.117, V5 +0.133, V7 +0.169 (all p <= 0.005). V2 for CE (-0.002) and V6 for PE (-0.010) were worse on
development, and V1 was not better on the holdout for either family.

Reading against the pre-registered rule:
- **Recommended for the next deliberate rebuild (harm reduction only):** CE V3, V4, V7; PE V2, V3, V4, V7. V5 passes
  the R test in both families but in rupees per trade it changes little for CE (-462 vs -479) because it doubles the
  rupee risk per trade; it is not recommended on its own (R is not the right yardstick for a change that rescales R).
- **Working signal:** none. No variant's holdout net R interval lies above zero (PE V7 includes zero, n 1,741), and the
  D-19 gain is +2 to +4 points at most, not enough to cover costs at a 0.70 reward:risk.
- The baseline's D-19 sign flips between splits (development -1.6 / -2.3 points, holdout +1.5 / +1.1): the immediate
  entry has no stable edge on the underlying, matching T-858 / T-869 step 1.

### Limitations

MODELLED premiums (constant realised-vol IV; no IV changes, bid-ask only through the costs.yaml slippage); 5-minute
bars (stop-first on ambiguous bars); immediate stock entries only (Evidence 1); 2-session horizon (overnight carry);
current-catalogue lot sizes for every year; the T-976 THIN verdict cannot be replayed (premium per lot and V4 are
proxies); the thresholds were read from development tables, so only the holdout result counts; the REAL_OPTION layer
(2 sessions, 114 staged trades) is too small to confirm any of this.

### Reproduction

Scratch scripts (not committed): `t869_extract.py` (re-run of the engine's MODELLED|5minute staged path with features;
verified identical to `trades.jsonl`), `t869_diag.py` (development tables), `t869_wide.py` (V5 relabel through
`levels_from_inputs` + `label_option_trade`), `t869_score.py` (candidates, bootstrap, Holm). Inputs: backtest
`trades.jsonl` / `stats.json` of 17 Oct 2026 19:31 UTC and the 5minute / day / minute / catalogue caches copied from
`marketmind-local-scheduler-1`; repo at develop `b33bc31f`.
