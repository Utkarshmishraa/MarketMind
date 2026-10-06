# Signal engine variants: exits, selection, vehicle (T-316) - REPLAY, UNPROVEN, observe-only

> **Status: REPLAY data on about two months of one market regime. Not live recommendations. Nothing here is promoted, enabled or changed: the engine stays in observe mode and the backtest gate stays shadow. Every variant and parameter was fixed in `mia/config/signal_variants.yaml` (sha256 `0bc9cfa97bc1f35a`) before any result was read; nothing was tuned. The option leg is MODELLED, never real premiums.**

## 1. Verdict (computed from the data below)

**None qualifies.** No variant has a held-out expectancy after costs that is positive with its interval above zero after the multiple-testing adjustment over all 19 variants (Holm, Bonferroni). Nothing is promoted.

| Variant (selection @ exit) | Verdict | n dev | Net R dev | n held-out | Net R held-out | Held-out 95% CI | Holm p (held-out) |
|---|---|---|---|---|---|---|---|
| `all @ fixed_1r` | negative | 909 | -0.565 | 232 | -0.545 | [-0.611, -0.475] | 1.0000 |
| `all @ fixed_2r` | negative | 909 | -0.546 | 232 | -0.520 | [-0.620, -0.403] | 1.0000 |
| `all @ fixed_3r` | negative | 909 | -0.539 | 232 | -0.513 | [-0.624, -0.377] | 1.0000 |
| `all @ chandelier` | negative | 909 | -0.537 | 232 | -0.480 | [-0.612, -0.299] | 1.0000 |
| `all @ swing_trail` | negative | 909 | -0.515 | 232 | -0.502 | [-0.639, -0.323] | 1.0000 |
| `all @ partial_trail` | negative | 909 | -0.574 | 232 | -0.541 | [-0.621, -0.445] | 1.0000 |
| `all @ time_exit` | negative | 909 | -0.530 | 232 | -0.486 | [-0.610, -0.318] | 1.0000 |
| `rvol_1_5 @ fixed_1r` | no edge (n < 30: not testable) | 115 | -0.332 | 28 | -0.349 | [-0.742, -0.120] | 1.0000 |
| `rvol_1_5 @ chandelier` | no edge (n < 30: not testable) | 115 | -0.318 | 28 | -0.263 | [-0.652, +0.000] | 1.0000 |
| `rvol_2_0 @ fixed_1r` | no edge (n < 30: not testable) | 54 | -0.340 | 18 | -0.650 | [-1.000, -0.342] | 1.0000 |
| `rvol_2_0 @ chandelier` | no edge (n < 30: not testable) | 54 | -0.312 | 18 | -0.647 | [-0.929, -0.396] | 1.0000 |
| `first_90m @ fixed_1r` | no edge (n < 30: not testable) | 99 | -0.400 | 27 | -0.410 | [-0.628, -0.249] | 1.0000 |
| `first_90m @ chandelier` | no edge (n < 30: not testable) | 99 | -0.271 | 27 | -0.352 | [-0.664, -0.037] | 1.0000 |
| `index_trend @ fixed_1r` | negative | 515 | -0.609 | 131 | -0.437 | [-0.563, -0.331] | 1.0000 |
| `index_trend @ chandelier` | negative | 515 | -0.594 | 131 | -0.303 | [-0.509, -0.035] | 1.0000 |
| `cost_to_risk @ fixed_1r` | negative | 103 | -0.259 | 36 | -0.446 | [-0.613, -0.302] | 1.0000 |
| `cost_to_risk @ chandelier` | negative | 103 | -0.193 | 36 | -0.298 | [-0.485, -0.049] | 1.0000 |
| `stack @ fixed_1r` | no edge (n < 30: not testable) | 13 | -0.194 | 5 | +0.056 | [-0.422, +0.537] | 1.0000 |
| `stack @ chandelier` | no edge (n < 30: not testable) | 13 | -0.022 | 5 | +0.235 | [-0.654, +1.814] | 1.0000 |

## 2. What was run (fixed up front)

- **Signals:** the committed `signal_engine.yaml` rules replayed by `signal_engine.replay_report` with the pre-filter OFF (the baseline family of T-301): 1141 measurable signals, of which 1141 on single stocks; relative volume is known for 1141 of them (indices carry no volume: not selected by the volume filters), NIFTY 50 trend is known for 1141.
- **Trade:** enter at the trigger 5m close; initial stop = engine invalidation (R = |entry - stop|); CE = long, PE = short on the underlying (cash/futures-like: no theta, equity intraday costs). Intra-bar ties = stop. Trailing stops move only on COMPLETED 5m bars, only in the favourable direction; open trades close at the last 1m close before 14:30 IST.
- **Exits:** `fixed_1r` = {'kind': 'target', 'r': 1.0}; `fixed_2r` = {'kind': 'target', 'r': 2.0}; `fixed_3r` = {'kind': 'target', 'r': 3.0}; `chandelier` = {'kind': 'chandelier', 'atr_period': 22, 'atr_mult': 3.0}; `swing_trail` = {'kind': 'swing_trail', 'fractal_bars': 2}; `partial_trail` = {'kind': 'partial_trail', 'partial_r': 1.0, 'partial_fraction': 0.5, 'atr_period': 22, 'atr_mult': 3.0}; `time_exit` = {'kind': 'time'}.
- **Selection:** `rvol_1_5` = {'kind': 'rvol_min', 'value': 1.5}; `rvol_2_0` = {'kind': 'rvol_min', 'value': 2.0}; `first_90m` = {'kind': 'window_end', 'value': '10:45'}; `index_trend` = {'kind': 'index_aligned', 'index': 'NIFTY 50'}; `cost_to_risk` = {'kind': 'cost_r_max', 'value': 0.25}; `stack` = {'kind': 'all_of', 'of': ['rvol_1_5', 'first_90m', 'index_trend']}; each is evaluated under `fixed_1r`, `chandelier`. India VIX / volatility regime: not tested - no VIX series in the cached history (no proxy invented).
- **Costs (underlying), `costs.yaml` `equity_intraday` as_of `2026-10-05`, hash `e88ca28c82ff`:** brokerage 0.03% per order capped at Rs 20, STT 0.025% sell, exchange 0.00297%, SEBI Rs 10/crore, stamp 0.003% buy, GST 18%, slippage 0.05% per side (UNCALIBRATED; the equity tariff was recalled, not re-fetched). Units = floor(Rs 100,000 / entry); cost in R = cost / (units x R). A partial exit is costed as two round trips.
- **COMMITTEE NOTE (6 Oct, review 20-committee2-trading.md):** the two date ranges below overlap as printed (development ends 2026-10-01, held out starts 2026-09-18) and the three calibration sessions 2026-09-29, 2026-09-30 and 2026-10-01 appear in both. The signals themselves are partitioned (909 + 232 = 1141, none counted twice), but the held-out result must be treated as CONTAMINATED by sessions that were seen when the rules were calibrated. Every cell is negative or untestable either way, so the verdict (nothing qualifies) does not change; a clean chronological split with the held-out sessions after every calibration session must be re-run before any positive claim (T-346).
- **Split:** development 35 sessions (2026-08-04 to 2026-10-01); held out 8 sessions (2026-09-18 to 2026-10-05); calibration sessions 2026-09-29, 2026-09-30, 2026-10-01 can never be held out. The held-out period is evaluated once, here.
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
| `all @ fixed_1r` | 909 | 35 | 44.6% [41.4% - 47.8%] | +0.75 | 0.74 | 82.6% | -0.075 | 0.490 | -0.565 | [-0.639, -0.487] | [-0.678, -0.442] | 1.0000 | -206 |
| `all @ fixed_2r` | 909 | 35 | 40.7% [37.6% - 43.9%] | +0.94 | 0.74 | 73.3% | -0.056 | 0.490 | -0.546 | [-0.643, -0.439] | [-0.685, -0.383] | 1.0000 | -200 |
| `all @ fixed_3r` | 909 | 35 | 40.3% [37.1% - 43.5%] | +0.97 | 0.74 | 71.8% | -0.049 | 0.490 | -0.539 | [-0.644, -0.422] | [-0.692, -0.342] | 1.0000 | -200 |
| `all @ chandelier` | 909 | 35 | 38.8% [35.7% - 42.0%] | +0.90 | 0.65 | 73.3% | -0.047 | 0.490 | -0.537 | [-0.636, -0.417] | [-0.677, -0.349] | 1.0000 | -195 |
| `all @ swing_trail` | 909 | 35 | 38.8% [35.7% - 42.0%] | +0.91 | 0.62 | 72.6% | -0.025 | 0.490 | -0.515 | [-0.609, -0.405] | [-0.655, -0.343] | 1.0000 | -186 |
| `all @ partial_trail` | 909 | 35 | 44.6% [41.4% - 47.8%] | +0.77 | 0.74 | 82.7% | -0.067 | 0.507 | -0.574 | [-0.659, -0.479] | [-0.702, -0.402] | 1.0000 | -212 |
| `all @ time_exit` | 909 | 35 | 40.2% [37.0% - 43.4%] | +1.00 | 0.74 | 70.7% | -0.040 | 0.490 | -0.530 | [-0.645, -0.399] | [-0.696, -0.331] | 1.0000 | -196 |
| `rvol_1_5 @ fixed_1r` | 115 | 34 | 49.6% [40.6% - 58.6%] | +0.83 | 0.76 | 70.4% | +0.032 | 0.363 | -0.332 | [-0.482, -0.177] | [-0.562, -0.074] | 1.0000 | -180 |
| `rvol_1_5 @ chandelier` | 115 | 34 | 41.7% [33.1% - 50.9%] | +1.03 | 0.66 | 60.6% | +0.046 | 0.363 | -0.318 | [-0.520, -0.097] | [-0.617, +0.053] | 1.0000 | -153 |
| `rvol_2_0 @ fixed_1r` | 54 | 27 | 48.1% [35.4% - 61.1%] | +0.81 | 0.76 | 69.8% | -0.007 | 0.333 | -0.340 | [-0.551, -0.135] | [-0.660, -0.033] | 1.0000 | -140 |
| `rvol_2_0 @ chandelier` | 54 | 27 | 38.9% [27.0% - 52.2%] | +1.06 | 0.64 | 57.3% | +0.021 | 0.333 | -0.312 | [-0.544, -0.046] | [-0.640, +0.152] | 1.0000 | -150 |
| `first_90m @ fixed_1r` | 99 | 32 | 43.4% [34.1% - 53.3%] | +0.91 | 0.88 | 65.8% | -0.106 | 0.294 | -0.400 | [-0.567, -0.218] | [-0.650, -0.117] | 1.0000 | -241 |
| `first_90m @ chandelier` | 99 | 32 | 35.4% [26.6% - 45.2%] | +1.26 | 0.65 | 49.6% | +0.023 | 0.294 | -0.271 | [-0.497, +0.016] | [-0.593, +0.157] | 1.0000 | -181 |
| `index_trend @ fixed_1r` | 515 | 35 | 41.9% [37.8% - 46.2%] | +0.75 | 0.72 | 83.2% | -0.105 | 0.504 | -0.609 | [-0.718, -0.488] | [-0.775, -0.432] | 1.0000 | -223 |
| `index_trend @ chandelier` | 515 | 35 | 35.7% [31.7% - 40.0%] | +0.92 | 0.65 | 73.7% | -0.090 | 0.504 | -0.594 | [-0.741, -0.418] | [-0.792, -0.319] | 1.0000 | -204 |
| `cost_to_risk @ fixed_1r` | 103 | 34 | 47.6% [38.2% - 57.1%] | +0.67 | 0.73 | 66.0% | -0.063 | 0.196 | -0.259 | [-0.413, -0.111] | [-0.517, -0.044] | 1.0000 | -253 |
| `cost_to_risk @ chandelier` | 103 | 34 | 42.7% [33.6% - 52.4%] | +0.73 | 0.54 | 57.9% | +0.003 | 0.196 | -0.193 | [-0.361, -0.012] | [-0.444, +0.087] | 1.0000 | -170 |
| `stack @ fixed_1r` | 13 | 11 | 53.8% [29.1% - 76.8%] | +0.88 | 0.91 | 64.7% | +0.058 | 0.252 | -0.194 | [-0.732, +0.368] | [-0.981, +0.587] | 1.0000 | -44 |
| `stack @ chandelier` | 13 | 11 | 46.2% [23.2% - 70.9%] | +0.99 | 0.42 | 47.7% | +0.230 | 0.252 | -0.022 | [-0.522, +0.659] | [-0.695, +1.098] | 1.0000 | +12 |

### HELD-OUT final period

| Variant | n | Sessions | Win rate [Wilson 95%] | Avg win R | Avg loss R | Break-even win rate | Gross R | Cost R | Net R | Net R 95% CI | Bonferroni CI | Holm p | Net Rs/trade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `all @ fixed_1r` | 232 | 8 | 44.0% [37.7% - 50.4%] | +0.73 | 0.69 | 82.3% | -0.069 | 0.476 | -0.545 | [-0.611, -0.475] | [-0.642, -0.446] | 1.0000 | -236 |
| `all @ fixed_2r` | 232 | 8 | 41.4% [35.2% - 47.8%] | +0.88 | 0.70 | 74.3% | -0.044 | 0.476 | -0.520 | [-0.620, -0.403] | [-0.660, -0.337] | 1.0000 | -227 |
| `all @ fixed_3r` | 232 | 8 | 40.9% [34.8% - 47.4%] | +0.92 | 0.70 | 72.7% | -0.037 | 0.476 | -0.513 | [-0.624, -0.377] | [-0.672, -0.286] | 1.0000 | -231 |
| `all @ chandelier` | 232 | 8 | 37.5% [31.5% - 43.9%] | +1.00 | 0.61 | 67.5% | -0.005 | 0.476 | -0.480 | [-0.612, -0.299] | [-0.680, -0.190] | 1.0000 | -203 |
| `all @ swing_trail` | 232 | 8 | 37.1% [31.1% - 43.4%] | +0.92 | 0.58 | 70.6% | -0.026 | 0.476 | -0.502 | [-0.639, -0.323] | [-0.695, -0.205] | 1.0000 | -217 |
| `all @ partial_trail` | 232 | 8 | 44.0% [37.7% - 50.4%] | +0.78 | 0.69 | 80.7% | -0.048 | 0.493 | -0.541 | [-0.621, -0.445] | [-0.657, -0.389] | 1.0000 | -234 |
| `all @ time_exit` | 232 | 8 | 40.9% [34.8% - 47.4%] | +0.98 | 0.70 | 69.8% | -0.010 | 0.476 | -0.486 | [-0.610, -0.318] | [-0.673, -0.187] | 1.0000 | -222 |
| `rvol_1_5 @ fixed_1r` | 28 | 8 | 50.0% [32.6% - 67.4%] | +0.61 | 0.59 | 79.0% | +0.007 | 0.356 | -0.349 | [-0.742, -0.120] | [-0.939, -0.060] | 1.0000 | -254 |
| `rvol_1_5 @ chandelier` | 28 | 8 | 42.9% [26.5% - 60.9%] | +0.89 | 0.50 | 61.8% | +0.093 | 0.356 | -0.263 | [-0.652, +0.000] | [-0.866, +0.200] | 1.0000 | -168 |
| `rvol_2_0 @ fixed_1r` | 18 | 8 | 33.3% [16.3% - 56.3%] | +0.43 | 0.67 | 92.1% | -0.304 | 0.345 | -0.650 | [-1.000, -0.342] | [-1.135, -0.236] | 1.0000 | -472 |
| `rvol_2_0 @ chandelier` | 18 | 8 | 22.2% [9.0% - 45.2%] | +0.59 | 0.56 | 78.7% | -0.301 | 0.345 | -0.647 | [-0.929, -0.396] | [-1.071, -0.292] | 1.0000 | -453 |
| `first_90m @ fixed_1r` | 27 | 8 | 40.7% [24.5% - 59.3%] | +0.92 | 0.85 | 64.0% | -0.129 | 0.282 | -0.410 | [-0.628, -0.249] | [-0.720, -0.189] | 1.0000 | -378 |
| `first_90m @ chandelier` | 27 | 8 | 29.6% [15.9% - 48.5%] | +0.96 | 0.50 | 53.7% | -0.070 | 0.282 | -0.352 | [-0.664, -0.037] | [-0.870, +0.189] | 1.0000 | -256 |
| `index_trend @ fixed_1r` | 131 | 8 | 50.4% [41.9% - 58.8%] | +0.75 | 0.64 | 81.9% | +0.063 | 0.500 | -0.437 | [-0.563, -0.331] | [-0.642, -0.282] | 1.0000 | -179 |
| `index_trend @ chandelier` | 131 | 8 | 45.0% [36.8% - 53.6%] | +1.13 | 0.57 | 62.9% | +0.197 | 0.500 | -0.303 | [-0.509, -0.035] | [-0.622, +0.164] | 1.0000 | -121 |
| `cost_to_risk @ fixed_1r` | 36 | 8 | 33.3% [20.2% - 49.7%] | +0.59 | 0.67 | 68.6% | -0.253 | 0.193 | -0.446 | [-0.613, -0.302] | [-0.736, -0.244] | 1.0000 | -462 |
| `cost_to_risk @ chandelier` | 36 | 8 | 25.0% [13.8% - 41.1%] | +0.90 | 0.44 | 47.2% | -0.105 | 0.193 | -0.298 | [-0.485, -0.049] | [-0.588, +0.053] | 1.0000 | -319 |
| `stack @ fixed_1r` | 5 | 4 | 60.0% [23.1% - 88.2%] | +0.70 | 0.39 | 54.8% | +0.263 | 0.207 | +0.056 | [-0.422, +0.537] | [-0.782, +0.816] | 1.0000 | +108 |
| `stack @ chandelier` | 5 | 4 | 40.0% [11.8% - 76.9%] | +1.58 | 0.32 | 27.6% | +0.442 | 0.207 | +0.235 | [-0.654, +1.814] | [-0.918, +2.724] | 1.0000 | +287 |

### Exit mix (held-out): how trades ended

| Variant | TARGET | STOP | TRAIL | TIME |
|---|---|---|---|---|
| `all @ fixed_1r` | 62 | 73 | 0 | 97 |
| `all @ fixed_2r` | 25 | 77 | 0 | 130 |
| `all @ fixed_3r` | 6 | 78 | 0 | 148 |
| `all @ chandelier` | 0 | 38 | 83 | 111 |
| `all @ swing_trail` | 0 | 44 | 97 | 91 |
| `all @ partial_trail` | 0 | 73 | 29 | 130 |
| `all @ time_exit` | 0 | 78 | 0 | 154 |
| `rvol_1_5 @ fixed_1r` | 5 | 6 | 0 | 17 |
| `rvol_1_5 @ chandelier` | 0 | 2 | 11 | 15 |
| `rvol_2_0 @ fixed_1r` | 0 | 6 | 0 | 12 |
| `rvol_2_0 @ chandelier` | 0 | 2 | 9 | 7 |
| `first_90m @ fixed_1r` | 10 | 11 | 0 | 6 |
| `first_90m @ chandelier` | 0 | 1 | 23 | 3 |
| `index_trend @ fixed_1r` | 42 | 33 | 0 | 56 |
| `index_trend @ chandelier` | 0 | 16 | 42 | 73 |
| `cost_to_risk @ fixed_1r` | 6 | 13 | 0 | 17 |
| `cost_to_risk @ chandelier` | 0 | 0 | 29 | 7 |
| `stack @ fixed_1r` | 2 | 0 | 0 | 3 |
| `stack @ chandelier` | 0 | 0 | 4 | 1 |

## 5. Vehicle: modelled option (descriptive, outside the multiple-testing family)

Black-Scholes at-the-money premium as in T-301 (`backtest.yaml` `engine.modelled`, IV = realised-vol proxy), bought at the trigger close and sold when the underlying reaches the variant's exit price; option costs without the flat per-lot brokerage. Misses IV change, skew and real spreads. Partial exits have no single option exit and are not modelled. Percent of premium, mean net per trade.

| Variant | n dev | Net % of premium dev | n held-out | Net % of premium held-out |
|---|---|---|---|---|
| `all @ fixed_1r` | 909 | -2.56% | 232 | -3.78% |
| `all @ fixed_2r` | 909 | -2.42% | 232 | -2.35% |
| `all @ fixed_3r` | 909 | -2.22% | 232 | -0.74% |
| `all @ chandelier` | 909 | -2.20% | 232 | +0.30% |
| `all @ swing_trail` | 909 | -1.81% | 232 | -0.61% |
| `all @ partial_trail` | 654 | -7.48% | 170 | -10.27% |
| `all @ time_exit` | 909 | -2.11% | 232 | -0.19% |
| `rvol_1_5 @ fixed_1r` | 115 | -0.14% | 28 | -4.46% |
| `rvol_1_5 @ chandelier` | 115 | +0.35% | 28 | -1.44% |
| `rvol_2_0 @ fixed_1r` | 54 | -0.11% | 18 | -10.62% |
| `rvol_2_0 @ chandelier` | 54 | +0.50% | 18 | -10.81% |
| `first_90m @ fixed_1r` | 99 | -1.99% | 27 | -7.20% |
| `first_90m @ chandelier` | 99 | +0.19% | 27 | -3.06% |
| `index_trend @ fixed_1r` | 515 | -2.99% | 131 | -2.29% |
| `index_trend @ chandelier` | 515 | -2.48% | 131 | +5.52% |
| `cost_to_risk @ fixed_1r` | 103 | -1.61% | 36 | -8.20% |
| `cost_to_risk @ chandelier` | 103 | -0.10% | 36 | -3.40% |
| `stack @ fixed_1r` | 13 | +9.31% | 5 | +6.94% |
| `stack @ chandelier` | 13 | +10.57% | 5 | +16.71% |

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
- signal_engine.yaml sha256 `b9af103d590c9576`; signal_variants.yaml `0bc9cfa97bc1f35a`; costs.yaml `e88ca28c82ff`; data `/opt/marketmind/mia/replay_lab/data/minute_history/minute` fingerprint `546b1dee13ff29d9`; elapsed 522s.

**The engine stays observe-only. This report changes no engine value, no gate and no config; the lead and the user decide.**

## 8. Reading of the results (written by hand after the run; sections 1-7 are generated)

- Baseline reproduces T-301: `all @ fixed_1r` net R -0.565 development (T-301: -0.567), cost 0.490 R. Win rate here counts any exit with gross R > 0 (time exits included), so it is higher than T-301's target-hit rate.
- Wider or trailing exits barely move expectancy: held-out net R is -0.545 (1R), -0.520 (2R), -0.513 (3R), -0.480 (Chandelier), -0.502 (swing trail), -0.541 (partial then trail), -0.486 (time exit). Gross R stays about zero because the entries show no measurable continuation edge; the break-even win rate falls as the target grows (82% to 67-73%), but the observed win rate falls with it.
- Selection lowers cost R (0.49 to 0.19-0.36) yet every selected set still loses; `index_trend` is the only one with a large held-out sample (131) and it is negative (-0.30 to -0.44).
- Cells with fewer than 30 held-out trades (`rvol_*`, `first_90m`, `cost_to_risk` dev aside, `stack`) cannot support a verdict; the only positive held-out means are the 5-trade `stack` cells, whose intervals span zero widely.
- Conclusion: none of the textbook fixes qualifies. Nothing is promoted; the lead and the user decide.
