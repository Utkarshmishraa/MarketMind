# Strategy research: why every idea family loses after costs, and what replay-tested change could fix it (30 Oct 2026)

REPLAY ONLY. Nothing in this study changes a live rule, a strategy value, an idea, the board or a database. The
backtest is advisory (D-011); every value proposed here stays UNCALIBRATED until the owner approves it and a
rebuild re-scores it. Data: the nightly backtest cache of 29 Oct 2026 (`trades.jsonl` written 17:29 IST,
`rejected_candidates.jsonl` 17:01 IST), read through throwaway `--network none` containers with read-only mounts.

## 1. Pre-registration (written and committed before any result below was computed)

Owner question (29 Oct): why does every idea family lose after costs, in every regime and worst on sideways (RANGE)
days, and which replay-tested change makes them positive?

### Population

* Rule in force = the "all three filters (in force)" rows of `trades.jsonl` (T-1006 loss filters enforced for the
  STAGED families; the INTRADAY families have no loss filters). Only labelled, priced rows whose holding window has
  closed (`regime_report.scored`, the gate's verdict population).
* Families x side: STAGED_BREAKOUT CE, STAGED_BREAKDOWN PE, INTRADAY_BREAKOUT CE, INTRADAY_BREAKDOWN PE.
* Deciding layer: MODELLED|5minute (risk.yaml `backtest_gate.layers.OPTION`). MODELLED|minute is reported for the
  filter hypotheses as a secondary check; REAL_OPTION|minute has 75-186 trades per family and is not judged.
* Split: the gate's one global calendar split (`replay_lab.splits.embargoed_split` with validation.yaml
  `holdout_fraction` 0.25, the calibration sessions and the embargo, widened per layer to the labelling horizon by
  `widen_embargo(horizon_embargo(...))`, exactly as `replay_lab.backtest.stats.build`). Embargo sessions are scored in
  neither set.

### Metrics (per family x side x hypothesis, development and holdout separately)

n, sessions, expectancy (Rs per lot after costs), stressed expectancy (slippage x backtest.yaml
`gate_cache.cost_stress_multiplier` 2.0), T1 rate vs the cost-adjusted break-even rate, net R per trade (net rupees /
initial rupee risk) with the 90 % session-clustered bootstrap interval (`stats.bootstrap`, 2000 samples, seed 225),
all through `regime_report.cell` = `stats.cell_metrics`, the gate's own code.

### Hypotheses (each changes ONE thing against the rule in force)

| id | change | how it is applied in replay |
|---|---|---|
| B | rule in force (baseline) | as recorded |
| H1 | skip RANGE days | drop rows whose `regime` (NIFTY daily trend as of the previous close, the gate's) is RANGE |
| H2a | no entry in the first 15 minutes | drop rows with `entry_at` before 09:30 IST |
| H2b | no entry in the first 30 minutes | drop rows with `entry_at` before 09:45 IST |
| H2c | no entry after 14:00 for every exposure | drop rows with `entry_at` at or after 14:00 IST (today only PE has this cut) |
| H2d | H2b + H2c | both |
| H3a | time stop: flat by the session close | re-simulated: exit at the close of the last 5-minute bar ending by 15:15 IST of the entry session if neither T1 nor the stop traded (no overnight carry; today's labelling holds up to 2 sessions) |
| H3b | T1 partial + stop to cost + runner | re-simulated, per 2 lots reported per lot: half exits at T1; the other half moves its stop to the entry price and exits at T2 = entry + 2 x (T1 - entry), at the moved stop, or at the horizon close |
| H3c | H3b + the 15:15 time stop of H3a | both |
| H4 | cost share cap 10 % (in force: 15 %) | drop rows whose modelled round-trip cost of a T1 exit (`loss_filters.round_trip_cost`, the live filter's formula) is above 10 % of the T1 reward; STAGED only (INTRADAY has no cost filter, the same cap is applied to it as H4 too) |
| H5 | NIFTY intraday 5-minute regime agrees | keep CE rows only when the live classifier (`staged_replay.intraday_regimes`, as `regime_report --regime-source intraday`) says TREND_UP at the last 5-minute bar closed by the entry, PE rows only on TREND_DOWN; unknown = dropped (fails closed) |
| C1 | combination | every single hypothesis (best variant of H2 and of H3 by development net R) whose development net R beats B's by at least 0.02 R, applied together; chosen on development only |

H3 re-simulation uses the trade's own recorded levels (entry, stop, T1), contract (strike, expiry, lot), IV
(`iv`, the realised proxy) and the engine's own Black-Scholes premium bars (`engine.premium_bars`, risk-free rate
backtest.yaml) over the cached underlying 5-minute bars of the trade's horizon, stop-first on ambiguous bars and
gap fills at the open (`outcomes.label_option_trade` rules); costs `outcomes.costs_for` with the dated fee schedule.
A reproduction check of B by the same code must match the recorded net rupees on >= 99 % of rows, otherwise H3 is
reported as not testable.

### Pass rule (fixed now)

A hypothesis passes for a family x side only if ALL of these hold on MODELLED|5minute:

1. development: net R above the baseline's development net R (it was chosen on development);
2. holdout: n >= 200 and sessions >= 40 (risk.yaml `backtest_gate.min_trades` / `min_sessions`);
3. holdout: the lower end of the 90 % session-clustered net R interval is above 0;
4. holdout: expectancy after costs > 0 AND stressed expectancy > 0 (risk.yaml `min_stressed_expectancy_rupees` 0).

About 11 variants x 4 families = 44 holdout looks: at a one-sided 5 % level about 2 false passes could appear by
chance if nothing works, so a lone pass in one family with neighbouring variants negative is reported as weak.
If nothing passes, the report says so plainly and lists what the evidence does support.

A diagnostic section (not a hypothesis, no pass/fail) decomposes the baseline into gross edge before costs, cost per
trade in R and the reward:risk shape, to answer the "why".

### Amendment A1 (30 Oct, before the full run; after a 3-underlying smoke run of the code)

The smoke run (3 of ~220 underlyings, about 1 % of the trades) showed that the gate's split leaves a holdout of only
**12 sessions** (7-28 Oct 2026): `embargoed_split` puts the holdout strictly after the last calibration session
(1 Oct 2026, validation.yaml `split.calibration_sessions`), so no cell can ever reach the 40 holdout sessions the pass
rule needs. Judged on the gate's split as written, nothing can pass by construction. Therefore, fixed before the full
run:

* **S2 (judging split):** the same chronological rule without the calibration cut-off: the most recent 25 % of the
  sessions are holdout, a gap of the labelling horizon (2 sessions) before it, and the three calibration sessions are
  dropped from both sets. Development (S2) chooses C1 and is the "development" of pass rule 1; pass rules 2-4 are read
  on the S2 holdout.
* **Gate split:** still reported (its development and its 12-session holdout) as a consistency check only.
* Caveat recorded now: the T-1006 loss filters in the rule in force were read from the T-869 development tables and
  "confirmed" on a 614-session holdout that overlaps S2's holdout, so S2's holdout is not untouched for the filter
  choice already in force; it is untouched for every hypothesis H1-H5 here.
* Reproduction tolerance: the smoke run reproduced recorded net rupees within Rs 1 on 98-100 % of rows and the
  misses were Rs 1-5 (premium rounding); the reproduction check is read at Rs 10.

## 2. Method as run

* Code: `mia/replay_lab/tools/strategy_research_study.py` (this branch; after the run its 09:30 / 09:45 / 14:00 /
  15:15 literals were replaced by `market_schedule` anchors CM_CAS.open+15m/+30m/+285m/+360m, checked to resolve to
  exactly those times in all 2,475 cached sessions, so the results are unchanged), run once on the full cache in a throwaway
  `marketmind/jobs:prod` container (`--network none`, branch code and the `marketmind-prod-replay-data` volume both
  mounted read-only, `nice -n 19`, 8 GB cap; host memory stayed at 66-75 %). Output JSON kept outside the repo.
* Population: 117,486 scored trades in the cache; this study uses the four families on MODELLED|5minute (84,184
  rows) and MODELLED|minute.
* S2 split (amendment A1): development 18 Oct 2016 - 22 Apr 2024 (1,851 sessions), gap 2 sessions, holdout
  25 Apr 2024 - 28 Oct 2026 (618 sessions). Gate split: development to 1 Oct 2026, holdout 7-28 Oct 2026 (15
  sessions in the trade calendar).
* H3 reproduction check: the re-simulation reproduced the recorded net rupees within Rs 10 on 99.8-99.9 % of rows
  of every family (within Rs 1 on 93.8-98.3 %; the misses are Rs 1-5 premium rounding). H3 is testable.
* Two facts that shaped the table: (a) the MODELLED|minute layer and both INTRADAY families have **no rows in S2
  development** (their history starts after April 2024), so they can be scored on the holdout only and cannot pass
  rule 1; (b) no STAGED or INTRADAY entry happens before 09:45 today (the engines already wait for the 30-minute
  opening range), so H2a / H2b equal the baseline exactly.
* In the H3 rows the "T1 vs BE" column still shows the recorded first-touch outcome (the exit changes the rupees, not
  whether T1 traded first).

## 3. Why the families lose (diagnostics, rule in force, MODELLED|5minute, all sessions)

| family | n | median reward:risk | gross R / trade (before costs) | cost R / trade | net R | resolved next session | median cost share of the T1 reward |
|---|---:|---:|---:|---:|---:|---:|---:|
| STAGED_BREAKOUT CE | 40,223 | 0.71 | +0.002 | 0.078 | -0.076 | 32 % | 11.6 % |
| STAGED_BREAKDOWN PE | 36,427 | 0.73 | +0.018 | 0.079 | -0.062 | 28 % | 11.4 % |
| INTRADAY_BREAKOUT CE | 3,442 | 1.00 | -0.028 | 0.087 | -0.115 | 38 % | 8.6 % |
| INTRADAY_BREAKDOWN PE | 4,092 | 1.00 | -0.006 | 0.102 | -0.108 | 38 % | 8.8 % |

Plain reading:

1. **The entry signals have almost no edge before costs.** Gross R per trade is between -0.03 and +0.02: a T1 hit
   rate of 58 % with T1 at 0.71-0.73 R of the stop is a coin flip priced fairly (0.58 x 0.72 - 0.42 x 1 = about 0).
   Costs (charges + modelled slippage, both sides) then take about 0.08 R from every trade. That is the whole loss.
2. **The targets are closer than the stops** (median reward:risk 0.71-0.73 for STAGED), so the break-even hit rate
   is 62-63 % after costs; a 3-5 point shortfall in hit rate is exactly the -0.06 to -0.08 R.
3. **Holding overnight hurts.** 28-38 % of trades are only resolved in the next session (the labelling horizon is 2
   sessions, and carry is allowed, D-001). Flat by 15:15 (H3a) alone moves STAGED development net R from -0.084 to
   -0.051 (CE) and from -0.073 to +0.005 (PE): the overnight part of the trades is a net loser (theta of a long
   option over the night and opening gaps against the trade). In MODELLED this is Black-Scholes time decay at a
   constant IV; real option prices also decay overnight, but the size must be confirmed on REAL_OPTION data.
4. **RANGE days are not worse per trade for the STAGED families.** Skipping RANGE (H1) leaves STAGED_BREAKOUT CE
   development unchanged (-0.082 vs -0.084) and makes STAGED_BREAKDOWN PE worse (-0.085 vs -0.073). RANGE looks
   worst in rupees because it is the most common regime (about half of all trades), not because each trade is worse.
   The INTRADAY families are worse on RANGE days (T-2246 table), but they have no development history to test it on.
5. Late-day entries are mixed: INTRADAY_BREAKOUT CE entries from 12:00 lose 0.16-0.24 R each; STAGED entries are
   roughly flat by hour (14:00 is the best STAGED_BREAKOUT hour), so a 14:00 cut (H2c) does not help STAGED.

## 4. Results (MODELLED|5minute; dev = S2 development, hold = S2 holdout; Rs per lot after costs)

Pass = rule 1-4 of the pre-registration (dev net R above baseline; hold n >= 200 and >= 40 sessions; hold 90 % net R
interval above 0; hold expectancy and stressed expectancy above 0). The gate-holdout column (7-28 Oct 2026, 11-15
sessions) is a consistency check only.

**STAGED_BREAKOUT CE** (MODELLED|5minute)

| hyp | dev n / sess | dev net R [90% CI] | hold n / sess | hold exp Rs | hold stressed Rs | hold T1 vs BE | hold net R [90% CI] | gate-holdout net R (n) | pass |
|---|---|---|---|---:|---:|---|---|---|---|
| B | 24,400 / 1463 | -0.084 [-0.10, -0.07] | 15,739 / 509 | -254 | -449 | 58.4% vs 62.7% | -0.062 [-0.09, -0.03] | -0.110 [-0.26, +0.02] (380) | baseline |
| H1 | 13,776 / 829 | -0.082 [-0.11, -0.06] | 6,827 / 222 | -152 | -356 | 59.7% vs 62.7% | -0.040 [-0.09, +0.01] | -0.194 [-0.38, -0.01] (241) | fail |
| H2a | 24,400 / 1463 | -0.084 [-0.10, -0.07] | 15,739 / 509 | -254 | -449 | 58.4% vs 62.7% | -0.062 [-0.09, -0.03] | -0.110 [-0.26, +0.02] (380) | fail |
| H2b | 24,400 / 1463 | -0.084 [-0.10, -0.07] | 15,739 / 509 | -254 | -449 | 58.4% vs 62.7% | -0.062 [-0.09, -0.03] | -0.110 [-0.26, +0.01] (380) | fail |
| H2c | 20,768 / 1404 | -0.090 [-0.11, -0.07] | 13,878 / 500 | -241 | -435 | 58.7% vs 62.7% | -0.057 [-0.09, -0.03] | -0.103 [-0.24, +0.01] (347) | fail |
| H2d | 20,768 / 1404 | -0.090 [-0.11, -0.07] | 13,878 / 500 | -241 | -435 | 58.7% vs 62.7% | -0.057 [-0.09, -0.03] | -0.103 [-0.23, +0.01] (347) | fail |
| H4 | 5,754 / 947 | -0.097 [-0.13, -0.06] | 5,648 / 366 | -187 | -329 | 57.4% vs 60.6% | -0.047 [-0.09, -0.00] | -0.104 [-0.32, +0.14] (57) | fail |
| H5 | 19,304 / 1258 | -0.082 [-0.10, -0.06] | 12,176 / 422 | -228 | -422 | 58.9% vs 62.7% | -0.053 [-0.09, -0.02] | -0.080 [-0.24, +0.06] (321) | fail |
| H3a | 24,094 / 1460 | -0.051 [-0.06, -0.04] | 15,629 / 508 | -69 | -265 | 58.5% vs 62.7% | -0.015 [-0.04, +0.01] | -0.036 [-0.15, +0.06] (380) | fail |
| H3b | 24,400 / 1463 | -0.062 [-0.08, -0.04] | 15,739 / 509 | -175 | -371 | 58.4% vs 62.7% | -0.041 [-0.08, -0.00] | -0.116 [-0.27, +0.02] (380) | fail |
| H3c | 24,094 / 1460 | -0.032 [-0.05, -0.02] | 15,629 / 508 | -1 | -198 | 58.5% vs 62.7% | +0.002 [-0.02, +0.03] | -0.020 [-0.14, +0.08] (380) | fail |
| C1=H3c | 24,094 / 1460 | -0.032 [-0.05, -0.02] | 15,629 / 508 | -1 | -198 | 58.5% vs 62.7% | +0.002 [-0.02, +0.03] | -0.020 [-0.14, +0.07] (380) | fail |

**STAGED_BREAKDOWN PE** (MODELLED|5minute)

| hyp | dev n / sess | dev net R [90% CI] | hold n / sess | hold exp Rs | hold stressed Rs | hold T1 vs BE | hold net R [90% CI] | gate-holdout net R (n) | pass |
|---|---|---|---|---:|---:|---|---|---|---|
| B | 21,886 / 1426 | -0.073 [-0.10, -0.05] | 14,450 / 498 | -169 | -342 | 59.8% vs 62.4% | -0.044 [-0.09, -0.01] | +0.161 [-0.13, +0.37] (534) | baseline |
| H1 | 11,838 / 794 | -0.085 [-0.12, -0.05] | 7,543 / 227 | -85 | -271 | 61.3% vs 62.5% | -0.022 [-0.08, +0.03] | +0.227 [-0.34, +0.37] (187) | fail |
| H2a | 21,886 / 1426 | -0.073 [-0.10, -0.05] | 14,450 / 498 | -169 | -342 | 59.8% vs 62.4% | -0.044 [-0.09, -0.01] | +0.161 [-0.16, +0.37] (534) | fail |
| H2b | 21,886 / 1426 | -0.073 [-0.10, -0.05] | 14,450 / 498 | -169 | -342 | 59.8% vs 62.4% | -0.044 [-0.09, -0.01] | +0.161 [-0.15, +0.36] (534) | fail |
| H2c | 21,383 / 1410 | -0.072 [-0.10, -0.05] | 14,214 / 496 | -169 | -342 | 59.7% vs 62.4% | -0.045 [-0.09, -0.00] | +0.164 [-0.14, +0.37] (529) | fail |
| H2d | 21,383 / 1410 | -0.072 [-0.10, -0.05] | 14,214 / 496 | -169 | -342 | 59.7% vs 62.4% | -0.045 [-0.09, -0.00] | +0.164 [-0.14, +0.36] (529) | fail |
| H4 | 6,040 / 859 | -0.016 [-0.06, +0.03] | 4,991 / 369 | -76 | -208 | 59.6% vs 60.2% | -0.013 [-0.08, +0.05] | +0.145 [-0.37, +0.50] (205) | fail |
| H5 | 15,875 / 1005 | -0.061 [-0.09, -0.03] | 11,320 / 367 | -130 | -304 | 60.6% vs 62.4% | -0.032 [-0.08, +0.02] | +0.108 [-0.20, +0.33] (390) | fail |
| H3a | 21,886 / 1426 | +0.005 [-0.01, +0.03] | 14,450 / 498 | -17 | -191 | 59.8% vs 62.4% | -0.003 [-0.04, +0.03] | +0.177 [-0.11, +0.36] (534) | fail |
| H3b | 21,886 / 1426 | -0.058 [-0.09, -0.03] | 14,450 / 498 | -83 | -257 | 59.8% vs 62.4% | -0.019 [-0.07, +0.03] | +0.235 [-0.16, +0.49] (534) | fail |
| H3c | 21,886 / 1426 | +0.025 [-0.00, +0.05] | 14,450 / 498 | 24 | -150 | 59.8% vs 62.4% | +0.011 [-0.03, +0.05] | +0.234 [-0.10, +0.45] (534) | fail |
| C1=H3c+H4 | 6,040 / 859 | +0.095 [+0.05, +0.14] | 4,991 / 369 | 157 | 24 | 59.6% vs 60.2% | +0.051 [-0.01, +0.11] | +0.204 [-0.31, +0.55] (205) | fail |

**INTRADAY_BREAKOUT CE** (MODELLED|5minute)

| hyp | dev n / sess | dev net R [90% CI] | hold n / sess | hold exp Rs | hold stressed Rs | hold T1 vs BE | hold net R [90% CI] | gate-holdout net R (n) | pass |
|---|---|---|---|---:|---:|---|---|---|---|
| B | 0 / - | - | 3,431 / 196 | -461 | -767 | 42.9% vs 53.8% | -0.113 [-0.17, -0.06] | -0.290 [-0.45, -0.10] (167) | baseline |
| H1 | 0 / - | - | 1,145 / 74 | -397 | -685 | 41.0% vs 53.7% | -0.097 [-0.19, +0.00] | -0.314 [-0.51, -0.09] (116) | no dev |
| H2a | 0 / - | - | 3,431 / 196 | -461 | -767 | 42.9% vs 53.8% | -0.113 [-0.17, -0.05] | -0.290 [-0.45, -0.10] (167) | no dev |
| H2b | 0 / - | - | 3,431 / 196 | -461 | -767 | 42.9% vs 53.8% | -0.113 [-0.17, -0.05] | -0.290 [-0.45, -0.11] (167) | no dev |
| H2c | 0 / - | - | 3,050 / 193 | -421 | -729 | 43.4% vs 53.8% | -0.106 [-0.17, -0.05] | -0.313 [-0.48, -0.13] (153) | no dev |
| H2d | 0 / - | - | 3,050 / 193 | -421 | -729 | 43.4% vs 53.8% | -0.106 [-0.16, -0.05] | -0.313 [-0.49, -0.12] (153) | no dev |
| H4 | 0 / - | - | 2,881 / 195 | -386 | -612 | 42.7% vs 53.6% | -0.088 [-0.15, -0.03] | -0.262 [-0.44, -0.03] (136) | no dev |
| H5 | 0 / - | - | 1,975 / 132 | -410 | -714 | 43.1% vs 53.8% | -0.096 [-0.18, -0.01] | -0.201 [-0.40, +0.06] (115) | no dev |
| H3a | 0 / - | - | 3,380 / 195 | -188 | -494 | 43.1% vs 53.8% | -0.049 [-0.08, -0.02] | -0.099 [-0.24, +0.03] (167) | no dev |
| H3b | 0 / - | - | 3,431 / 196 | -436 | -742 | 42.9% vs 53.8% | -0.107 [-0.17, -0.04] | -0.311 [-0.48, -0.08] (167) | no dev |
| H3c | 0 / - | - | 3,380 / 195 | -146 | -453 | 43.1% vs 53.8% | -0.036 [-0.07, -0.01] | -0.109 [-0.25, +0.03] (167) | no dev |

**INTRADAY_BREAKDOWN PE** (MODELLED|5minute)

| hyp | dev n / sess | dev net R [90% CI] | hold n / sess | hold exp Rs | hold stressed Rs | hold T1 vs BE | hold net R [90% CI] | gate-holdout net R (n) | pass |
|---|---|---|---|---:|---:|---|---|---|---|
| B | 0 / - | - | 3,907 / 193 | -504 | -788 | 42.3% vs 54.0% | -0.108 [-0.18, -0.04] | +0.065 [-0.11, +0.23] (376) | baseline |
| H1 | 0 / - | - | 1,721 / 73 | -352 | -606 | 44.8% vs 53.8% | -0.069 [-0.21, +0.05] | +0.147 [-0.23, +0.29] (174) | no dev |
| H2a | 0 / - | - | 3,907 / 193 | -504 | -788 | 42.3% vs 54.0% | -0.108 [-0.18, -0.04] | +0.065 [-0.12, +0.23] (376) | no dev |
| H2b | 0 / - | - | 3,907 / 193 | -504 | -788 | 42.3% vs 54.0% | -0.108 [-0.18, -0.04] | +0.065 [-0.14, +0.23] (376) | no dev |
| H2c | 0 / - | - | 3,319 / 192 | -499 | -783 | 42.9% vs 54.0% | -0.102 [-0.18, -0.02] | +0.098 [-0.12, +0.29] (344) | no dev |
| H2d | 0 / - | - | 3,319 / 192 | -499 | -783 | 42.9% vs 54.0% | -0.102 [-0.18, -0.03] | +0.098 [-0.12, +0.29] (344) | no dev |
| H4 | 0 / - | - | 2,878 / 188 | -498 | -678 | 39.9% vs 53.5% | -0.096 [-0.18, -0.02] | +0.035 [-0.15, +0.22] (275) | no dev |
| H5 | 0 / - | - | 2,694 / 141 | -405 | -687 | 43.2% vs 53.9% | -0.075 [-0.16, +0.01] | +0.001 [-0.25, +0.19] (252) | no dev |
| H3a | 0 / - | - | 3,855 / 193 | -240 | -525 | 42.3% vs 54.0% | -0.047 [-0.10, +0.01] | +0.186 [+0.01, +0.33] (376) | no dev |
| H3b | 0 / - | - | 3,907 / 193 | -465 | -749 | 42.3% vs 54.0% | -0.092 [-0.18, -0.01] | +0.081 [-0.15, +0.30] (376) | no dev |
| H3c | 0 / - | - | 3,855 / 193 | -224 | -509 | 42.3% vs 54.0% | -0.039 [-0.10, +0.02] | +0.209 [-0.03, +0.39] (376) | no dev |

MODELLED|minute (holdout only, no development rows) tells the same story: no hypothesis puts a holdout interval above
0; best STAGED_BREAKDOWN PE H4 -0.000 [-0.07, +0.06], STAGED_BREAKOUT CE H4 -0.025 [-0.08, +0.03] (JSON output).

## 5. What passed

**Nothing passed.** No family x hypothesis has a holdout net R interval above zero with a positive stressed
expectancy. The owner's question "which change makes them positive" has, on this evidence, the honest answer: none of
the five pre-registered single changes does, and the families cannot be called positive after costs.

What the evidence does support (ranked by size and consistency across development, S2 holdout and the gate holdout):

1. **Exit management is the largest lever; entry filters are small.** The exit variants improve every family in
   development and holdout; the regime and time-of-day filters move net R by 0.00-0.02 R and often the wrong way.
   Best single change: **H3c (half at T1, stop to cost on the rest, runner to 2 x the T1 distance, everything flat by
   15:15)**: STAGED_BREAKOUT CE dev -0.084 -> -0.032 R, holdout -0.062 -> +0.002 [-0.02, +0.03] (stressed Rs -198,
   fails); STAGED_BREAKDOWN PE dev -0.073 -> +0.025, holdout -0.044 -> +0.011 [-0.03, +0.05] (stressed Rs -150,
   fails). INTRADAY (holdout only): -0.113 -> -0.036 (CE), -0.108 -> -0.039 (PE), still negative.
2. **Closest to passing: STAGED_BREAKDOWN PE C1 = H3c + cost share cap 10 %.** Development +0.095 [+0.05, +0.14] R
   with stressed expectancy +Rs 130; S2 holdout +0.051 [-0.01, +0.11] R, expectancy +Rs 157, stressed +Rs 24, 4,991
   trades in 369 sessions; gate holdout +0.204 (205 trades, 8 sessions). It fails rule 3 by 0.01 R at the lower end.
   It is the one combination positive in all three windows, but with about 44 looks a near miss must not be
   promoted: it is a candidate for a forward paper trial, not a rule.
3. H4 (cost cap 10 %) alone is close to break-even for PE (dev -0.016, hold -0.013) but cuts trades by 72 %; for CE it
   makes development worse (-0.097).
4. H1 (skip RANGE), H2 (time windows) and H5 (NIFTY 5-minute regime agrees) do not help the STAGED families.

## 6. Proposed changes (NOT applied; owner decision first; every value UNCALIBRATED)

| # | proposal | exact place | evidence | status asked |
|---|---|---|---|---|
| P1 | Make the backtest score the exit the trader is shown: add a replay exit policy "half at T1, stop to cost, runner to 2 x T1 distance, flat at INDEX.close" next to `t1_or_stop`, scored in its own cells (the in-force labelling unchanged until approved) | `mia/config/validation.yaml` `labelling.exit_policy` (today `t1_or_stop`) and `labelling.horizon_sessions` (2); `mia/replay_lab/outcomes.py` `label_option_trade` (one more policy; the runner of `strategy_research_study._runner`); the close from `market_schedule.resolve_time("INDEX.close", day)` (time-aware rule), never a 15:15 literal | H3c: best variant in every family, both splits | ticket for the lead (data correctness, cross-cutting) |
| P2 | Forward paper trial of STAGED_BREAKDOWN PE with C1 (cost cap 10 % for BEARISH + the P1 exit) for 40+ sessions before any live change | `mia/config/ideas.yaml` `staged.loss_filters.cost_share` (today `max_pct: 15.0` for every exposure; needs an exposure-scoped cap like `late_cutoff.exposures`, code in `mia/orchestrator/ideas/loss_filters.py` `verdicts`, cost_share block); exits `staged.exits` (partial booking = `replay_lab/tools/partial_booking_study.py` P1 in live-engine form); trial runner `replay_lab/tools/forward_paper_trial.py` | C1 PE: dev +0.095, S2 holdout +0.051 [-0.01, +0.11], gate holdout +0.204 | owner: approve a paper trial (no live change) |
| P3 | Owner question on D-001 (carry allowed): replay says the overnight part of a bought option loses about 0.03-0.08 R per trade; offer "flat by INDEX.close" as the default card plan, carry as the trader's explicit choice | `mia/config/ideas.yaml` `options` block (D-001 comment, line 77) and `staged.exits.time_stop` (today a minutes-after-entry variant, `enabled: false`); `mia/config/early_exit.yaml` `time_stop.last_exit_ist: INDEX.close` is a reminder only | H3a: STAGED PE dev -0.073 -> +0.005, CE -0.084 -> -0.051; INTRADAY holdout loss halved | owner decision (changes D-001) |
| P4 | Fix the gate's holdout: with the calibration cut-off the holdout is 15 sessions, so no cell can reach the 40 holdout sessions certification asks for | `mia/config/validation.yaml` `split.calibration_sessions` and `mia/replay_lab/splits.py` `embargoed_split` (holdout strictly after the last calibration session) | amendment A1 | ticket for the lead; owner decides the split rule |
| P5 | Research next, not rules: the entry signals have about zero gross edge (section 3). A T1 of at least 1 R of the stop, or a deeper pullback entry (lower premium, same stop), changes the break-even rate itself; pre-register as a separate study with the same pass rule | `mia/orchestrator/ideas/options.py` `premium_levels` (T1 : stop) and `staged.entry_timing` in `mia/config/ideas.yaml` | diagnostics only | new study ticket |

Nothing here is applied: no rule, config value, board row or database was changed by this study.

## 7. What this means for the trader (plain words)

* After costs the idea cards lose a little on average in every kind of market, trending days included. Sideways days
  are not the special problem: they are simply the most common days, so most of the rupees are lost there.
* The reason is simple: the setups pick the right direction about as often as chance, the first target sits closer
  than the stop, and every round trip costs about 8 % of the risk. A fair coin with costs loses slowly.
* What helps most is how you get out, not which day you trade: take half at the first target, move the stop on the
  rest to your entry price, and be flat by the 15:15 notice. In replay that turns the put-buying family from a loser
  into about break-even, and with the 10 % cost cap into a small winner that is not yet proven.
* Until a family is proven, treat a card as information, size small, and avoid carrying a bought option overnight.

## 8. Teaching section (KT-5 lesson draft): "A coin flip with costs"

**Goal.** Read a backtest line and know in one minute whether the problem is the entry, the exit or the cost.

1. **Break-even hit rate.** With the target at T R and the stop at 1 R, and cost c R per trade, you break even when
   p x T - (1 - p) - c = 0, so p = (1 + c) / (1 + T). For T = 0.72 and c = 0.08: p = 1.08 / 1.72 = 63 %. The STAGED
   families hit 58 %. Five points short is about -0.07 R per trade.
2. **Gross edge first.** Add the cost back: net R + cost R. If that is near zero (here -0.03 to +0.02), the entry has
   no edge; a filter on top can only remove the worst trades. A filter that drops 70 % of trades to gain 0.01 R is
   noise.
3. **Exits change the payoff shape.** Booking half at T1 and letting the rest run with the stop at cost makes the
   average winner larger without making the average loser larger. Being flat by the close removes the overnight decay
   and gap risk of a bought option. In replay the exit rules moved net R by 0.05-0.10 R; the entry filters by
   0.00-0.02 R.
4. **Pre-register, then look once.** Write the hypothesis and the pass rule before the numbers (section 1 of this study
   was committed before the run). With 44 looks, one or two look good by chance; a near miss like PE C1 (+0.051 R,
   interval down to -0.01) earns a paper trial, not a live rule.
5. **The holdout must be big enough.** A 15-session holdout proves nothing: the rule asks for 40 sessions and 200
   trades because one market day moves every card together.

Exercise: STAGED_BREAKOUT CE has reward:risk 0.71, cost 0.078 R and a T1 rate of 58.4 %. Compute the break-even rate
and the expected net R. (Answer: (1 + 0.078) / 1.71 = 63 %; 0.584 x 0.71 - 0.416 - 0.078 = about -0.08 R.)
