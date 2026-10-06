# Signal engine variants: exits, selection, vehicle (T-316) - REPLAY, UNPROVEN, observe-only

> **Status: REPLAY data on about two months of one market regime. Not live recommendations. Nothing here is promoted, enabled or changed: the engine stays in observe mode and the backtest gate stays shadow. Every variant and parameter was fixed in `mia/config/signal_variants.yaml` (sha256 `2c30273dcd9319bb`) before any result was read; nothing was tuned. The option leg is MODELLED, never real premiums.**

## 1. Verdict (computed from the data below)

**None qualifies.** No variant has a held-out expectancy after costs that is positive with its interval above zero after the multiple-testing adjustment over all 19 variants (Holm, Bonferroni). Nothing is promoted.

| Variant (selection @ exit) | Verdict | n dev | Net R dev | n held-out | Net R held-out | Held-out 95% CI | Holm p (held-out) |
|---|---|---|---|---|---|---|---|
| `all @ fixed_1r` | no edge (n < 30: not testable) | 1123 | -0.563 | 18 | -0.442 | [-0.442, -0.442] | 1.0000 |
| `all @ fixed_2r` | no edge (n < 30: not testable) | 1123 | -0.543 | 18 | -0.390 | [-0.390, -0.390] | 1.0000 |
| `all @ fixed_3r` | no edge (n < 30: not testable) | 1123 | -0.535 | 18 | -0.460 | [-0.460, -0.460] | 1.0000 |
| `all @ chandelier` | no edge (n < 30: not testable) | 1123 | -0.525 | 18 | -0.524 | [-0.524, -0.524] | 1.0000 |
| `all @ swing_trail` | no edge (n < 30: not testable) | 1123 | -0.514 | 18 | -0.416 | [-0.416, -0.416] | 1.0000 |
| `all @ partial_trail` | no edge (n < 30: not testable) | 1123 | -0.568 | 18 | -0.505 | [-0.505, -0.505] | 1.0000 |
| `all @ time_exit` | no edge (n < 30: not testable) | 1123 | -0.522 | 18 | -0.460 | [-0.460, -0.460] | 1.0000 |
| `rvol_1_5 @ fixed_1r` | no edge (n < 30: not testable) | 138 | -0.332 | 5 | -0.416 | [-0.416, -0.416] | 1.0000 |
| `rvol_1_5 @ chandelier` | no edge (n < 30: not testable) | 138 | -0.315 | 5 | -0.094 | [-0.094, -0.094] | 1.0000 |
| `rvol_2_0 @ fixed_1r` | no edge (n < 30: not testable) | 70 | -0.391 | 2 | -1.345 | [-1.345, -1.345] | 1.0000 |
| `rvol_2_0 @ chandelier` | no edge (n < 30: not testable) | 70 | -0.373 | 2 | -1.189 | [-1.189, -1.189] | 1.0000 |
| `first_90m @ fixed_1r` | no edge (n < 30: not testable) | 123 | -0.395 | 3 | -0.675 | [-0.675, -0.675] | 1.0000 |
| `first_90m @ chandelier` | no edge (n < 30: not testable) | 123 | -0.267 | 3 | -1.158 | [-1.158, -1.158] | 1.0000 |
| `index_trend @ fixed_1r` | no edge (n < 30: not testable) | 643 | -0.573 | 3 | -0.753 | [-0.753, -0.753] | 1.0000 |
| `index_trend @ chandelier` | no edge (n < 30: not testable) | 643 | -0.533 | 3 | -0.942 | [-0.942, -0.942] | 1.0000 |
| `cost_to_risk @ fixed_1r` | no edge (n < 30: not testable) | 136 | -0.292 | 3 | -0.988 | [-0.988, -0.988] | 1.0000 |
| `cost_to_risk @ chandelier` | no edge (n < 30: not testable) | 136 | -0.213 | 3 | -0.559 | [-0.559, -0.559] | 1.0000 |
| `stack @ fixed_1r` | no edge (n < 30: not testable) | 18 | -0.125 | 0 | n/a | n/a | 1.0000 |
| `stack @ chandelier` | no edge (n < 30: not testable) | 18 | +0.049 | 0 | n/a | n/a | 1.0000 |

## 2. What was run (fixed up front)

- **Signals:** the committed `signal_engine.yaml` rules replayed by `signal_engine.replay_report` with the pre-filter OFF (the baseline family of T-301): 1141 measurable signals, of which 1141 on single stocks; relative volume is known for 1141 of them (indices carry no volume: not selected by the volume filters), NIFTY 50 trend is known for 1141.
- **Trade:** enter at the trigger 5m close; initial stop = engine invalidation (R = |entry - stop|); CE = long, PE = short on the underlying (cash/futures-like: no theta, equity intraday costs). Intra-bar ties = stop. Trailing stops move only on COMPLETED 5m bars, only in the favourable direction; open trades close at the last 1m close before 14:30 IST.
- **Exits:** `fixed_1r` = {'kind': 'target', 'r': 1.0}; `fixed_2r` = {'kind': 'target', 'r': 2.0}; `fixed_3r` = {'kind': 'target', 'r': 3.0}; `chandelier` = {'kind': 'chandelier', 'atr_period': 22, 'atr_mult': 3.0}; `swing_trail` = {'kind': 'swing_trail', 'fractal_bars': 2}; `partial_trail` = {'kind': 'partial_trail', 'partial_r': 1.0, 'partial_fraction': 0.5, 'atr_period': 22, 'atr_mult': 3.0}; `time_exit` = {'kind': 'time'}.
- **Selection:** `rvol_1_5` = {'kind': 'rvol_min', 'value': 1.5}; `rvol_2_0` = {'kind': 'rvol_min', 'value': 2.0}; `first_90m` = {'kind': 'window_end', 'value': '10:45'}; `index_trend` = {'kind': 'index_aligned', 'index': 'NIFTY 50'}; `cost_to_risk` = {'kind': 'cost_r_max', 'value': 0.25}; `stack` = {'kind': 'all_of', 'of': ['rvol_1_5', 'first_90m', 'index_trend']}; each is evaluated under `fixed_1r`, `chandelier`. India VIX / volatility regime: not tested - no VIX series in the cached history (no proxy invented).
- **Costs (underlying), `costs.yaml` `equity_intraday` as_of `2026-10-05`, hash `e88ca28c82ff`:** brokerage 0.03% per order capped at Rs 20, STT 0.025% sell, exchange 0.00297%, SEBI Rs 10/crore, stamp 0.003% buy, GST 18%, slippage 0.05% per side (UNCALIBRATED; the equity tariff was recalled, not re-fetched). Units = floor(Rs 100,000 / entry); cost in R = cost / (units x R). A partial exit is costed as two round trips.
- **Split:** development 42 sessions (2026-08-04 to 2026-10-01); held out 1 sessions (2026-10-05 to 2026-10-05); calibration sessions 2026-09-29, 2026-09-30, 2026-10-01 can never be held out; held-out = the last N sessions strictly after every calibration and development session (T-346), so the ranges never overlap. The held-out period is evaluated once, here.
- **Statistics:** Wilson 95% for win rates; session-clustered bootstrap (4000 resamples, seed 20261016) for mean net R: 95% interval, plus the Bonferroni-adjusted interval at level 1 - 0.05/19. One-sided p ('net expectancy <= 0'), Holm over all 19 variants, separately for development and held-out. Signals of one session are correlated; intervals remain optimistic about independence.

## 3. Break-even arithmetic (why wider targets can help, and why they still need a real win rate)

With a win paying W (in R), a loss costing L (1 R at the stop) and a round-trip cost c (in R), break-even win rate p* = (L + c) / (W + L). For a fixed target T it is (1 + c) / (T + 1): it FALLS as T grows. At the measured c = 0.49 R (T-301):

| Target T | Break-even win rate, no cost | Break-even with c = 0.49 R | Cost penalty |
|---|---|---|---|
| 1R | 50.0% | 74.5% | 24.5% |
| 1.5R | 40.0% | 59.6% | 19.6% |
| 2R | 33.3% | 49.7% | 16.3% |
| 3R | 25.0% | 37.2% | 12.2% |

The catch: a wider target is also hit less often. Whether it pays depends on the observed win rate against the break-even rate in the tables below, not on the arithmetic alone. Cost R is per trade and does not shrink with the target; it shrinks only when R (the stop distance) is wider relative to price, which is what the `cost_to_risk` selection tests.

## 4. Results after costs (underlying, MODELLED costs)

### Development

| Variant | n | Sessions | Win rate [Wilson 95%] | Avg win R | Avg loss R | Break-even win rate | Gross R | Cost R | Net R | Net R 95% CI | Bonferroni CI | Holm p | Net Rs/trade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `all @ fixed_1r` | 1123 | 42 | 44.4% [41.6% - 47.4%] | +0.74 | 0.73 | 82.7% | -0.074 | 0.489 | -0.563 | [-0.625, -0.500] | [-0.658, -0.462] | 1.0000 | -212 |
| `all @ fixed_2r` | 1123 | 42 | 40.8% [37.9% - 43.7%] | +0.92 | 0.73 | 73.6% | -0.055 | 0.489 | -0.543 | [-0.624, -0.454] | [-0.663, -0.392] | 1.0000 | -205 |
| `all @ fixed_3r` | 1123 | 42 | 40.3% [37.5% - 43.2%] | +0.96 | 0.73 | 72.0% | -0.046 | 0.489 | -0.535 | [-0.625, -0.437] | [-0.668, -0.380] | 1.0000 | -206 |
| `all @ chandelier` | 1123 | 42 | 38.6% [35.8% - 41.4%] | +0.93 | 0.64 | 72.1% | -0.037 | 0.489 | -0.525 | [-0.611, -0.425] | [-0.651, -0.363] | 1.0000 | -196 |
| `all @ swing_trail` | 1123 | 42 | 38.4% [35.6% - 41.3%] | +0.91 | 0.61 | 72.1% | -0.025 | 0.489 | -0.514 | [-0.596, -0.420] | [-0.637, -0.367] | 1.0000 | -192 |
| `all @ partial_trail` | 1123 | 42 | 44.4% [41.6% - 47.4%] | +0.77 | 0.73 | 82.4% | -0.062 | 0.506 | -0.568 | [-0.639, -0.489] | [-0.676, -0.438] | 1.0000 | -216 |
| `all @ time_exit` | 1123 | 42 | 40.2% [37.4% - 43.1%] | +1.00 | 0.73 | 70.5% | -0.034 | 0.489 | -0.522 | [-0.618, -0.418] | [-0.666, -0.351] | 1.0000 | -201 |
| `rvol_1_5 @ fixed_1r` | 138 | 41 | 49.3% [41.1% - 57.5%] | +0.80 | 0.72 | 71.2% | +0.029 | 0.361 | -0.332 | [-0.475, -0.191] | [-0.559, -0.126] | 1.0000 | -193 |
| `rvol_1_5 @ chandelier` | 138 | 41 | 41.3% [33.4% - 49.6%] | +1.00 | 0.62 | 60.7% | +0.046 | 0.361 | -0.315 | [-0.493, -0.115] | [-0.604, +0.009] | 1.0000 | -162 |
| `rvol_2_0 @ fixed_1r` | 70 | 34 | 45.7% [34.6% - 57.3%] | +0.74 | 0.72 | 72.5% | -0.055 | 0.336 | -0.391 | [-0.573, -0.210] | [-0.665, -0.129] | 1.0000 | -208 |
| `rvol_2_0 @ chandelier` | 70 | 34 | 35.7% [25.5% - 47.4%] | +0.98 | 0.60 | 59.2% | -0.037 | 0.336 | -0.373 | [-0.570, -0.156] | [-0.655, -0.023] | 1.0000 | -214 |
| `first_90m @ fixed_1r` | 123 | 39 | 43.1% [34.7% - 51.9%] | +0.91 | 0.87 | 65.3% | -0.105 | 0.290 | -0.395 | [-0.542, -0.246] | [-0.609, -0.168] | 1.0000 | -267 |
| `first_90m @ chandelier` | 123 | 39 | 35.0% [27.1% - 43.7%] | +1.20 | 0.61 | 49.7% | +0.023 | 0.290 | -0.267 | [-0.457, -0.038] | [-0.528, +0.106] | 1.0000 | -187 |
| `index_trend @ fixed_1r` | 643 | 42 | 43.7% [39.9% - 47.6%] | +0.75 | 0.71 | 83.0% | -0.070 | 0.503 | -0.573 | [-0.666, -0.474] | [-0.714, -0.422] | 1.0000 | -213 |
| `index_trend @ chandelier` | 643 | 42 | 37.6% [34.0% - 41.4%] | +0.97 | 0.63 | 70.9% | -0.030 | 0.503 | -0.533 | [-0.668, -0.380] | [-0.726, -0.295] | 1.0000 | -186 |
| `cost_to_risk @ fixed_1r` | 136 | 41 | 44.9% [36.8% - 53.2%] | +0.66 | 0.71 | 66.2% | -0.098 | 0.195 | -0.292 | [-0.411, -0.170] | [-0.487, -0.125] | 1.0000 | -296 |
| `cost_to_risk @ chandelier` | 136 | 41 | 39.0% [31.2% - 47.4%] | +0.76 | 0.52 | 55.6% | -0.018 | 0.195 | -0.213 | [-0.349, -0.064] | [-0.417, +0.016] | 1.0000 | -203 |
| `stack @ fixed_1r` | 18 | 15 | 55.6% [33.7% - 75.4%] | +0.83 | 0.78 | 63.3% | +0.115 | 0.240 | -0.125 | [-0.553, +0.307] | [-0.740, +0.483] | 1.0000 | -2 |
| `stack @ chandelier` | 18 | 15 | 44.4% [24.6% - 66.3%] | +1.14 | 0.39 | 41.2% | +0.289 | 0.240 | +0.049 | [-0.433, +0.707] | [-0.592, +1.075] | 1.0000 | +88 |

### HELD-OUT final period

| Variant | n | Sessions | Win rate [Wilson 95%] | Avg win R | Avg loss R | Break-even win rate | Gross R | Cost R | Net R | Net R 95% CI | Bonferroni CI | Holm p | Net Rs/trade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `all @ fixed_1r` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.84 | 0.77 | 71.9% | -0.052 | 0.390 | -0.442 | [-0.442, -0.442] | [-0.442, -0.442] | 1.0000 | -250 |
| `all @ fixed_2r` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.96 | 0.77 | 67.0% | -0.000 | 0.390 | -0.390 | [-0.390, -0.390] | [-0.390, -0.390] | 1.0000 | -223 |
| `all @ fixed_3r` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.80 | 0.77 | 73.8% | -0.071 | 0.390 | -0.460 | [-0.460, -0.460] | [-0.460, -0.460] | 1.0000 | -244 |
| `all @ chandelier` | 18 | 1 | 38.9% [20.3% - 61.4%] | +0.70 | 0.67 | 77.1% | -0.134 | 0.390 | -0.524 | [-0.524, -0.524] | [-0.524, -0.524] | 1.0000 | -247 |
| `all @ swing_trail` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.78 | 0.67 | 73.0% | -0.026 | 0.390 | -0.416 | [-0.416, -0.416] | [-0.416, -0.416] | 1.0000 | -198 |
| `all @ partial_trail` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.73 | 0.77 | 78.2% | -0.102 | 0.403 | -0.505 | [-0.505, -0.505] | [-0.505, -0.505] | 1.0000 | -270 |
| `all @ time_exit` | 18 | 1 | 44.4% [24.6% - 66.3%] | +0.80 | 0.77 | 73.8% | -0.071 | 0.390 | -0.460 | [-0.460, -0.460] | [-0.460, -0.460] | 1.0000 | -244 |
| `rvol_1_5 @ fixed_1r` | 5 | 1 | 60.0% [23.1% - 88.2%] | +0.63 | 1.00 | 85.5% | -0.024 | 0.392 | -0.416 | [-0.416, -0.416] | [-0.416, -0.416] | 1.0000 | -214 |
| `rvol_1_5 @ chandelier` | 5 | 1 | 60.0% [23.1% - 88.2%] | +1.06 | 0.84 | 64.9% | +0.298 | 0.392 | -0.094 | [-0.094, -0.094] | [-0.094, -0.094] | 1.0000 | -2 |
| `rvol_2_0 @ fixed_1r` | 2 | 1 | 0.0% [0.0% - 65.8%] | +0.00 | 1.00 | 134.5% | -1.000 | 0.345 | -1.345 | [-1.345, -1.345] | [-1.345, -1.345] | 1.0000 | -746 |
| `rvol_2_0 @ chandelier` | 2 | 1 | 0.0% [0.0% - 65.8%] | +0.00 | 0.84 | 140.9% | -0.843 | 0.345 | -1.189 | [-1.189, -1.189] | [-1.189, -1.189] | 1.0000 | -631 |
| `first_90m @ fixed_1r` | 3 | 1 | 33.3% [6.1% - 79.2%] | +1.00 | 1.00 | 67.1% | -0.333 | 0.341 | -0.675 | [-0.675, -0.675] | [-0.675, -0.675] | 1.0000 | -380 |
| `first_90m @ chandelier` | 3 | 1 | 0.0% [0.0% - 56.1%] | +0.00 | 0.82 | 141.8% | -0.817 | 0.342 | -1.158 | [-1.158, -1.158] | [-1.158, -1.158] | 1.0000 | -614 |
| `index_trend @ fixed_1r` | 3 | 1 | 33.3% [6.1% - 79.2%] | +1.00 | 1.00 | 71.0% | -0.333 | 0.420 | -0.753 | [-0.753, -0.753] | [-0.753, -0.753] | 1.0000 | -399 |
| `index_trend @ chandelier` | 3 | 1 | 33.3% [6.1% - 79.2%] | +0.43 | 1.00 | 99.2% | -0.523 | 0.420 | -0.942 | [-0.942, -0.942] | [-0.942, -0.942] | 1.0000 | -467 |
| `cost_to_risk @ fixed_1r` | 3 | 1 | 0.0% [0.0% - 56.1%] | +0.00 | 0.76 | 129.5% | -0.763 | 0.225 | -0.988 | [-0.988, -0.988] | [-0.988, -0.988] | 1.0000 | -810 |
| `cost_to_risk @ chandelier` | 3 | 1 | 0.0% [0.0% - 56.1%] | +0.00 | 0.33 | 167.4% | -0.334 | 0.225 | -0.559 | [-0.559, -0.559] | [-0.559, -0.559] | 1.0000 | -434 |
| `stack @ fixed_1r` | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |
| `stack @ chandelier` | 0 | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |

### Exit mix (held-out): how trades ended

| Variant | TARGET | STOP | TRAIL | TIME |
|---|---|---|---|---|
| `all @ fixed_1r` | 5 | 7 | 0 | 6 |
| `all @ fixed_2r` | 2 | 7 | 0 | 9 |
| `all @ fixed_3r` | 0 | 7 | 0 | 11 |
| `all @ chandelier` | 0 | 5 | 6 | 7 |
| `all @ swing_trail` | 0 | 5 | 6 | 7 |
| `all @ partial_trail` | 0 | 7 | 3 | 8 |
| `all @ time_exit` | 0 | 7 | 0 | 11 |
| `rvol_1_5 @ fixed_1r` | 1 | 2 | 0 | 2 |
| `rvol_1_5 @ chandelier` | 0 | 1 | 1 | 3 |
| `rvol_2_0 @ fixed_1r` | 0 | 2 | 0 | 0 |
| `rvol_2_0 @ chandelier` | 0 | 1 | 1 | 0 |
| `first_90m @ fixed_1r` | 1 | 2 | 0 | 0 |
| `first_90m @ chandelier` | 0 | 1 | 2 | 0 |
| `index_trend @ fixed_1r` | 1 | 2 | 0 | 0 |
| `index_trend @ chandelier` | 0 | 2 | 0 | 1 |
| `cost_to_risk @ fixed_1r` | 0 | 2 | 0 | 1 |
| `cost_to_risk @ chandelier` | 0 | 0 | 2 | 1 |

## 5. Vehicle: modelled option (descriptive, outside the multiple-testing family)

Black-Scholes at-the-money premium as in T-301 (`backtest.yaml` `engine.modelled`, IV = realised-vol proxy), bought at the trigger close and sold when the underlying reaches the variant's exit price; option costs without the flat per-lot brokerage. Misses IV change, skew and real spreads. Partial exits have no single option exit and are not modelled. Percent of premium, mean net per trade.

| Variant | n dev | Net % of premium dev | n held-out | Net % of premium held-out |
|---|---|---|---|---|
| `all @ fixed_1r` | 1123 | -2.84% | 18 | -0.90% |
| `all @ fixed_2r` | 1123 | -2.44% | 18 | -0.61% |
| `all @ fixed_3r` | 1123 | -1.94% | 18 | -0.98% |
| `all @ chandelier` | 1123 | -1.68% | 18 | -2.40% |
| `all @ swing_trail` | 1123 | -1.58% | 18 | -0.76% |
| `all @ partial_trail` | 811 | -8.09% | 13 | -5.93% |
| `all @ time_exit` | 1123 | -1.73% | 18 | -0.98% |
| `rvol_1_5 @ fixed_1r` | 138 | -0.93% | 5 | -2.56% |
| `rvol_1_5 @ chandelier` | 138 | -0.09% | 5 | +2.41% |
| `rvol_2_0 @ fixed_1r` | 70 | -2.42% | 2 | -14.13% |
| `rvol_2_0 @ chandelier` | 70 | -2.07% | 2 | -11.17% |
| `first_90m @ fixed_1r` | 123 | -3.08% | 3 | -4.12% |
| `first_90m @ chandelier` | 123 | -0.23% | 3 | -11.91% |
| `index_trend @ fixed_1r` | 643 | -2.84% | 3 | -4.28% |
| `index_trend @ chandelier` | 643 | -0.84% | 3 | -5.62% |
| `cost_to_risk @ fixed_1r` | 136 | -3.13% | 3 | -11.87% |
| `cost_to_risk @ chandelier` | 136 | -0.81% | 3 | -7.49% |
| `stack @ fixed_1r` | 18 | +8.65% | 0 | n/a |
| `stack @ chandelier` | 18 | +12.28% | 0 | n/a |

## 6. Limitations

- About two months of one regime; autocorrelated signals; a short held-out window with wide intervals: 'no edge' there means 'not shown', not 'disproved'.
- Equity costs use an uncalibrated slippage estimate and a recalled tariff; the option leg is modelled. Index rows would use the equity block as a proxy.
- No parameter was optimised; all values are textbook defaults fixed beforehand. A variant changed after this run is a new experiment and enlarges the family.
- Stops fill at the stop price (no gap/slippage beyond the cost model); trailing stops update on completed 5m bars only.
- Relative volume uses the engine's time-of-day profile (10 sessions, at least 5); symbols with fewer sessions or no volume are never selected.
- Replay results are comparison evidence, not verified broker executions.

## 7. Reproducibility

```
cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m signal_engine.variants --out docs/reviews/2026-10/16-variant-replay.md --data-dir "/opt/marketmind/mia/replay_lab/data/minute_history/minute"
```
- signal_engine.yaml sha256 `b9af103d590c9576`; signal_variants.yaml `2c30273dcd9319bb`; costs.yaml `e88ca28c82ff`; data `/opt/marketmind/mia/replay_lab/data/minute_history/minute` fingerprint `546b1dee13ff29d9`; elapsed 413s.

**The engine stays observe-only. This report changes no engine value, no gate and no config; the lead and the user decide.**
