# Signal engine: cost-aware walk-forward validation (T-301) - REPLAY, UNPROVEN, observe-only

> **Status: REPLAY data on a few weeks of one market regime. Not live recommendations. The family stays UNPROVEN and observe-only (not in `strategies.yaml`, backtest gate unchanged). Every rule and cost value was fixed before the numbers were read; nothing was tuned. The option leg is MODELLED, never real premiums.**

## 1. Verdict (computed from the data below)

- `off` to 1R, development: mean net R -0.568 (NEGATIVE) after costs, n=890; the interval is entirely below zero.
- `on` to 1R, development: mean net R -0.548 (NEGATIVE) after costs, n=518; the interval is entirely below zero.
- `on_tag` to 1R, development: mean net R -0.554 (NEGATIVE) after costs, n=472; the interval is entirely below zero.
- `off` to 1.5R, development: mean net R -0.567 (NEGATIVE) after costs, n=890; the interval is entirely below zero.
- `on` to 1.5R, development: mean net R -0.542 (NEGATIVE) after costs, n=518; the interval is entirely below zero.
- `on_tag` to 1.5R, development: mean net R -0.550 (NEGATIVE) after costs, n=472; the interval is entirely below zero.

- `off` to 1R, HELD-OUT final period: mean net R -0.548 (NEGATIVE) after costs, n=233; the interval is entirely below zero.
- `on` to 1R, HELD-OUT final period: mean net R -0.494 (NEGATIVE) after costs, n=146; the interval is entirely below zero.
- `on_tag` to 1R, HELD-OUT final period: mean net R -0.455 (NEGATIVE) after costs, n=132; the interval is entirely below zero.
- `off` to 1.5R, HELD-OUT final period: mean net R -0.530 (NEGATIVE) after costs, n=233; the interval is entirely below zero.
- `on` to 1.5R, HELD-OUT final period: mean net R -0.455 (NEGATIVE) after costs, n=146; the interval is entirely below zero.
- `on_tag` to 1.5R, HELD-OUT final period: mean net R -0.417 (NEGATIVE) after costs, n=132; the interval is entirely below zero.

In 36 of 36 cells the mean net R after costs is negative - **after-cost expectancy is negative; there is no evidence of a tradable edge.**
The family remains UNPROVEN; this report is evidence for a human and approves nothing.

## 2. Rules and cost model (fixed up front)

- **Signals:** the committed `mia/config/signal_engine.yaml` rules, replayed by `signal_engine.replay_report` (config hash `6b0d39d57dd998af`), for the three pre-filter variants: `off` = pre-filter OFF (scanner.prefilter.enabled=false); `on` = pre-filter ON (CE only while Rising, PE only while Falling); `on_tag` = pre-filter ON + require_tag (also BREAKOUT_PDH/ORB_UP for CE, BREAKDOWN_PDL/ORB_DOWN for PE).
- **Trade (underlying):** enter at the trigger 5m close; stop at the engine's invalidation, R = |entry - stop|; exit at +1R or +1.5R (reported separately); a 1m bar touching stop and target counts as the stop; unresolved trades are closed at the last 1m close before 14:30 IST. CE signal = long, PE signal = short (intraday cash proxy for the option the family would buy). Signals with no later bar or R <= 0 are excluded.
- **Costs (underlying), `costs.yaml` `equity_intraday`, as_of `2026-10-06`, file hash `7637afa831f8`:** brokerage 0.03% per order capped at Rs 20 x 2 orders, STT 0.025% on sell value, NSE exchange charge 0.00307%, SEBI Rs 10/crore, stamp duty 0.003% on buy value, GST 18% on brokerage + exchange + SEBI, slippage/spread 0.05% of value per side. costs.yaml records that the equity block was recalled, not re-fetched, and its slippage is an UNCALIBRATED estimate; verify both before relying on these numbers.
- **Sizing for costs:** floor(Rs 100,000 / entry) units (`backtest.yaml` `equity.notional_rupees`); cost in R = total cost / (units x R). Index rows (NIFTY ...) use the same block as a proxy because an index is not tradable in cash; a futures vehicle would cost less. Results for single stocks only are in section 4.
- **Walk-forward:** nothing is fitted (all parameters are the committed ones), so the folds test stability through time. Development sessions are cut into 4 contiguous out-of-sample blocks; the final 8 sessions are held out (`validation.yaml` holdout fraction; calibration sessions 2026-09-29, 2026-09-30, 2026-10-01 can never be holdout) and are evaluated once.
- **Intervals:** Wilson 95% for hit rates; session-clustered bootstrap (2000 resamples, whole sessions, seed 20261006) for mean net R. Signals of one session are correlated (one market), so even clustered intervals are optimistic about independence across days.
- **Break-even hit rate:** p* = (1 + mean cost R) / (target + 1), assuming a win pays the target and a loss costs 1R (time exits make this approximate).

## 3. Data and split

- 235 symbol files; sessions with signals possible: 42 (2026-08-04 to 2026-09-28).
- Development: 34 sessions (2026-08-04 to 2026-10-01); held out: 8 sessions (2026-09-17 to 2026-09-28).
- Folds: F1 2026-08-04 to 2026-08-14 (9); F2 2026-08-17 to 2026-08-27 (9); F3 2026-08-28 to 2026-09-08 (8); F4 2026-09-09 to 2026-10-01 (8).
- Signals per variant (measurable): `off` 1123, `on` 664, `on_tag` 604.

## 4. Results after costs

### Target 1R

| Cell | n | Sessions | Hit rate [Wilson 95%] | Break-even rate | Gross R | Cost R | Net R | Net R bootstrap 95% | Net Rs / trade |
|---|---|---|---|---|---|---|---|---|---|
| `off` development (all folds) | 890 | 34 | 28.0% [25.1% - 31.0%] | 74.6% | -0.077 | 0.491 | -0.568 | [-0.644, -0.491] | -206 |
| `off` fold F1 | 257 | 9 | 24.1% [19.3% - 29.7%] | 74.3% | -0.153 | 0.486 | -0.639 | [-0.759, -0.507] | -232 |
| `off` fold F2 | 235 | 9 | 26.0% [20.8% - 31.9%] | 75.7% | -0.115 | 0.514 | -0.628 | [-0.749, -0.527] | -198 |
| `off` fold F3 | 215 | 8 | 27.0% [21.5% - 33.3%] | 74.3% | -0.019 | 0.486 | -0.505 | [-0.583, -0.411] | -193 |
| `off` fold F4 | 183 | 8 | 37.2% [30.5% - 44.4%] | 73.7% | +0.012 | 0.475 | -0.462 | [-0.699, -0.190] | -197 |
| `off` HELD OUT | 233 | 8 | 27.0% [21.7% - 33.1%] | 74.1% | -0.066 | 0.482 | -0.548 | [-0.609, -0.481] | -233 |
| `on` development (all folds) | 518 | 34 | 27.0% [23.4% - 31.0%] | 73.7% | -0.074 | 0.474 | -0.548 | [-0.641, -0.451] | -209 |
| `on` fold F1 | 140 | 9 | 22.1% [16.1% - 29.7%] | 72.7% | -0.183 | 0.454 | -0.637 | [-0.818, -0.432] | -247 |
| `on` fold F2 | 139 | 9 | 25.9% [19.3% - 33.8%] | 75.0% | -0.078 | 0.501 | -0.579 | [-0.702, -0.462] | -194 |
| `on` fold F3 | 114 | 8 | 24.6% [17.6% - 33.2%] | 73.5% | -0.041 | 0.470 | -0.511 | [-0.664, -0.341] | -190 |
| `on` fold F4 | 125 | 8 | 36.0% [28.1% - 44.7%] | 73.4% | +0.020 | 0.468 | -0.448 | [-0.669, -0.160] | -203 |
| `on` HELD OUT | 146 | 8 | 25.3% [19.0% - 33.0%] | 73.2% | -0.029 | 0.465 | -0.494 | [-0.567, -0.419] | -218 |
| `on_tag` development (all folds) | 472 | 34 | 26.3% [22.5% - 30.4%] | 73.9% | -0.075 | 0.479 | -0.554 | [-0.656, -0.447] | -205 |
| `on_tag` fold F1 | 123 | 9 | 23.6% [16.9% - 31.8%] | 73.3% | -0.148 | 0.466 | -0.613 | [-0.820, -0.399] | -221 |
| `on_tag` fold F2 | 124 | 9 | 22.6% [16.1% - 30.7%] | 75.3% | -0.122 | 0.506 | -0.627 | [-0.758, -0.520] | -207 |
| `on_tag` fold F3 | 107 | 8 | 23.4% [16.4% - 32.2%] | 73.6% | -0.046 | 0.473 | -0.519 | [-0.672, -0.349] | -189 |
| `on_tag` fold F4 | 118 | 8 | 35.6% [27.5% - 44.6%] | 73.5% | +0.022 | 0.469 | -0.448 | [-0.680, -0.159] | -203 |
| `on_tag` HELD OUT | 132 | 8 | 25.8% [19.1% - 33.8%] | 73.2% | +0.008 | 0.464 | -0.455 | [-0.530, -0.359] | -209 |

### Target 1.5R

| Cell | n | Sessions | Hit rate [Wilson 95%] | Break-even rate | Gross R | Cost R | Net R | Net R bootstrap 95% | Net Rs / trade |
|---|---|---|---|---|---|---|---|---|---|
| `off` development (all folds) | 890 | 34 | 16.4% [14.1% - 19.0%] | 59.6% | -0.076 | 0.491 | -0.567 | [-0.658, -0.470] | -207 |
| `off` fold F1 | 257 | 9 | 14.4% [10.6% - 19.2%] | 59.5% | -0.154 | 0.486 | -0.640 | [-0.753, -0.509] | -234 |
| `off` fold F2 | 235 | 9 | 15.3% [11.3% - 20.5%] | 60.6% | -0.121 | 0.514 | -0.635 | [-0.739, -0.520] | -196 |
| `off` fold F3 | 215 | 8 | 14.4% [10.3% - 19.7%] | 59.4% | -0.018 | 0.486 | -0.505 | [-0.588, -0.393] | -200 |
| `off` fold F4 | 183 | 8 | 23.0% [17.5% - 29.6%] | 59.0% | +0.025 | 0.475 | -0.450 | [-0.786, -0.061] | -191 |
| `off` HELD OUT | 233 | 8 | 16.7% [12.5% - 22.1%] | 59.3% | -0.048 | 0.482 | -0.530 | [-0.627, -0.430] | -227 |
| `on` development (all folds) | 518 | 34 | 15.6% [12.8% - 19.0%] | 58.9% | -0.068 | 0.474 | -0.542 | [-0.653, -0.423] | -201 |
| `on` fold F1 | 140 | 9 | 12.1% [7.7% - 18.6%] | 58.2% | -0.186 | 0.454 | -0.640 | [-0.835, -0.416] | -247 |
| `on` fold F2 | 139 | 9 | 16.5% [11.3% - 23.6%] | 60.0% | -0.056 | 0.501 | -0.557 | [-0.706, -0.418] | -163 |
| `on` fold F3 | 114 | 8 | 13.2% [8.1% - 20.6%] | 58.8% | -0.025 | 0.470 | -0.495 | [-0.660, -0.273] | -181 |
| `on` fold F4 | 125 | 8 | 20.8% [14.6% - 28.7%] | 58.7% | +0.012 | 0.468 | -0.457 | [-0.748, -0.090] | -208 |
| `on` HELD OUT | 146 | 8 | 17.8% [12.5% - 24.8%] | 58.6% | +0.010 | 0.465 | -0.455 | [-0.590, -0.335] | -203 |
| `on_tag` development (all folds) | 472 | 34 | 15.0% [12.1% - 18.5%] | 59.2% | -0.071 | 0.479 | -0.550 | [-0.670, -0.425] | -199 |
| `on_tag` fold F1 | 123 | 9 | 12.2% [7.5% - 19.1%] | 58.6% | -0.159 | 0.466 | -0.625 | [-0.851, -0.362] | -228 |
| `on_tag` fold F2 | 124 | 9 | 16.1% [10.7% - 23.6%] | 60.2% | -0.080 | 0.506 | -0.586 | [-0.739, -0.457] | -170 |
| `on_tag` fold F3 | 107 | 8 | 11.2% [6.5% - 18.6%] | 58.9% | -0.044 | 0.473 | -0.516 | [-0.676, -0.297] | -186 |
| `on_tag` fold F4 | 118 | 8 | 20.3% [14.1% - 28.5%] | 58.8% | +0.005 | 0.469 | -0.464 | [-0.767, -0.050] | -211 |
| `on_tag` HELD OUT | 132 | 8 | 18.2% [12.5% - 25.6%] | 58.6% | +0.046 | 0.464 | -0.417 | [-0.538, -0.293] | -196 |

### Single stocks only (index proxy rows removed), 1R target

| Cell | n | Sessions | Hit rate [Wilson 95%] | Break-even rate | Gross R | Cost R | Net R | Net R bootstrap 95% | Net Rs / trade |
|---|---|---|---|---|---|---|---|---|---|
| `off` development | 890 | 34 | 28.0% [25.1% - 31.0%] | 74.6% | -0.077 | 0.491 | -0.568 | [-0.642, -0.487] | -206 |
| `off` held out | 233 | 8 | 27.0% [21.7% - 33.1%] | 74.1% | -0.066 | 0.482 | -0.548 | [-0.611, -0.481] | -233 |
| `on` development | 518 | 34 | 27.0% [23.4% - 31.0%] | 73.7% | -0.074 | 0.474 | -0.548 | [-0.640, -0.446] | -209 |
| `on` held out | 146 | 8 | 25.3% [19.0% - 33.0%] | 73.2% | -0.029 | 0.465 | -0.494 | [-0.566, -0.416] | -218 |
| `on_tag` development | 472 | 34 | 26.3% [22.5% - 30.4%] | 73.9% | -0.075 | 0.479 | -0.554 | [-0.653, -0.448] | -205 |
| `on_tag` held out | 132 | 8 | 25.8% [19.1% - 33.8%] | 73.2% | +0.008 | 0.464 | -0.455 | [-0.526, -0.368] | -209 |

### Break-even comparison

| Cell | Observed hit rate | Wilson 95% | Break-even rate | Comparison |
|---|---|---|---|---|
| `off` 1R development | 28.0% | 25.1% - 31.0% | 74.6% | interval entirely BELOW break-even |
| `off` 1R held out | 27.0% | 21.7% - 33.1% | 74.1% | interval entirely BELOW break-even |
| `on` 1R development | 27.0% | 23.4% - 31.0% | 73.7% | interval entirely BELOW break-even |
| `on` 1R held out | 25.3% | 19.0% - 33.0% | 73.2% | interval entirely BELOW break-even |
| `on_tag` 1R development | 26.3% | 22.5% - 30.4% | 73.9% | interval entirely BELOW break-even |
| `on_tag` 1R held out | 25.8% | 19.1% - 33.8% | 73.2% | interval entirely BELOW break-even |
| `off` 1.5R development | 16.4% | 14.1% - 19.0% | 59.6% | interval entirely BELOW break-even |
| `off` 1.5R held out | 16.7% | 12.5% - 22.1% | 59.3% | interval entirely BELOW break-even |
| `on` 1.5R development | 15.6% | 12.8% - 19.0% | 58.9% | interval entirely BELOW break-even |
| `on` 1.5R held out | 17.8% | 12.5% - 24.8% | 58.6% | interval entirely BELOW break-even |
| `on_tag` 1.5R development | 15.0% | 12.1% - 18.5% | 59.2% | interval entirely BELOW break-even |
| `on_tag` 1.5R held out | 18.2% | 12.5% - 25.6% | 58.6% | interval entirely BELOW break-even |

## 5. Multiple testing

Six hypotheses 'net expectancy <= 0' were compared (3 pre-filter variants x 2 targets), once on development and once on the held-out period. One-sided session-clustered bootstrap p-values, Holm step-down and Bonferroni adjusted over m = 6 (alpha 0.05). A cell 'rejects' only if its adjusted p <= alpha AND its mean net R is positive.

| Cell | Net R | Raw p | Holm p | Bonferroni p | H0 'expectancy <= 0' |
|---|---|---|---|---|---|
| `off` 1R development | -0.568 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `off` 1.5R development | -0.567 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on` 1R development | -0.548 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on` 1.5R development | -0.542 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on_tag` 1R development | -0.554 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on_tag` 1.5R development | -0.550 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `off` 1R held out | -0.548 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `off` 1.5R held out | -0.530 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on` 1R held out | -0.494 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on` 1.5R held out | -0.455 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on_tag` 1R held out | -0.455 | 1.0000 | 1.0000 | 1.0000 | not rejected |
| `on_tag` 1.5R held out | -0.417 | 1.0000 | 1.0000 | 1.0000 | not rejected |

## 6. Option leg (MODELLED, not real premiums)

Black-Scholes premium of the at-the-money contract (strike grid and expiry calendar from `backtest.yaml` `modelled`, first expiry after the session, IV = realised-volatility proxy x multiplier from that block), bought at the trigger close and sold when the underlying reaches its exit level (or at 14:30). Option costs: `costs.yaml` option block without the flat brokerage (Rs 20 x 2 + GST per lot is extra and depends on the lot size, which is not modelled here). It misses IV change, skew, spread beyond the configured slippage and expiry-day gamma. Descriptive, outside the multiple-testing family.

| Cell | n | Gross % of premium | Net % of premium | Net bootstrap 95% |
|---|---|---|---|---|
| `off` 1R development MODELLED | 890 | -0.45% | -2.56% | [-3.60%, -1.62%] |
| `off` 1R held out MODELLED | 233 | -0.59% | -3.90% | [-4.69%, -3.08%] |
| `on` 1R development MODELLED | 518 | -0.38% | -2.43% | [-3.76%, -1.09%] |
| `on` 1R held out MODELLED | 146 | -0.11% | -3.97% | [-5.67%, -2.39%] |
| `on_tag` 1R development MODELLED | 472 | -0.24% | -2.32% | [-3.61%, -1.02%] |
| `on_tag` 1R held out MODELLED | 132 | +0.61% | -3.39% | [-4.94%, -1.80%] |
| `off` 1.5R development MODELLED | 890 | -0.46% | -2.57% | [-3.91%, -1.28%] |
| `off` 1.5R held out MODELLED | 233 | +0.18% | -3.13% | [-4.49%, -1.44%] |
| `on` 1.5R development MODELLED | 518 | -0.07% | -2.12% | [-3.80%, -0.37%] |
| `on` 1.5R held out MODELLED | 146 | +1.48% | -2.40% | [-4.54%, -0.35%] |
| `on_tag` 1.5R development MODELLED | 472 | +0.05% | -2.03% | [-3.72%, -0.25%] |
| `on_tag` 1.5R held out MODELLED | 132 | +2.32% | -1.69% | [-3.45%, +0.03%] |

## 7. Limitations

- A few weeks of one regime; autocorrelated signals; the held-out period is short, so its intervals are wide and a 'not rejected' there is weak evidence either way.
- The underlying proxy is not the traded instrument: real option premiums, spreads and IV changes are not observed (MODELLED only), and index rows use an equity cost proxy.
- costs.yaml slippage is an uncalibrated estimate and the equity tariff was recalled, not re-fetched.
- No parameter was optimised, so there is no in-sample/out-of-sample gap to measure; the folds only show stability.
- Reference screenshots and replay results are comparison evidence, not verified broker executions.
- Selection among variants and targets is controlled by Holm/Bonferroni only for the six compared cells, not for the earlier design choices of the engine.

## 8. Reproducibility

```
cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m signal_engine.validation --out /mnt/d/Projects/MarketMind/docs/audit/2026-10/tools/J/13-rerun.md --folds 4
```
- signal_engine.yaml sha256 `b9af103d590c9576`; costs.yaml `7637afa831f8`; data `/mnt/d/Projects/Market Inteli Assist/replay_lab/data/minute_history/minute` fingerprint `57e5bcf07bf97685`; elapsed 1789s.

**The signal family stays UNPROVEN and observe-only. This report changes no engine value, no gate and no config.**
