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
