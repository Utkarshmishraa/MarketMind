# Signal engine replay over cached 1-minute history (R-084 / T-246) - REPLAY, descriptive only

> **Status: REPLAY data. Not live recommendations. No option P&L, no costs, no slippage. A few weeks of one market regime is a tiny, autocorrelated sample: nothing here claims an edge, and no parameter was tuned on it.**

## 1. Method

- Code: `mia/signal_engine/replay_report.py` drives the SAME `IndicatorSeries`, `rules.evaluate` and `state.step` the live service uses. Nothing in `mia/config/signal_engine.yaml` was changed; the defaults below are what ran.
- Bars: 1-minute history -> 5m / 15m / 1H with `bars.aggregate` (closed bars only, 09:15-anchored, last 1H bucket 15:15-15:30). At every 5m close the engine sees the latest CLOSED 15m snapshot (EMA200) and CLOSED 1H snapshot (RSI), exactly like `service._on_5m`.
- Warm-up: indicators are pushed bar by bar from the first session in the file; `warm` needs 3 x period bars (5m EMA200: 600 bars, 15m EMA200: 600 bars = about 24 sessions, 1H RSI/ATR/vol: 60 bars). The state machine blocks (`WARMUP`) until all three are warm - nothing is loosened or fabricated.
- PDC = last stored 1m close of the previous session in the file (live prefers the tick's previous close; `bars.check_pdc` cross-checks the two). The first session has no PDC and cannot signal.
- Volume: stock volume is the 1m volume sum. Indices carry no volume in these files (the live engine borrows the nearest FUT); here an index without volume has `volume` unknown and can never signal.
- Outcome (UNDERLYING only): entry = trigger 5m close; stop = the engine's invalidation level (pullback low for CE / high for PE), R = |entry - stop|; targets at 1R and 1.5R (config-free constants of this report). Only CLOSED 1m bars after the trigger bar's close and before 14:30 IST are used. A 1m bar touching both stop and target is AMBIGUOUS = stop. If neither is hit the trade is marked to market in R at the last 1m close before 14:30 ("TIME"). MAE/MFE in R run to the stop or the 14:30 exit (the stop bar's own high is not counted; MAE clipped at -1R). Signals with no bar after them (14:30 close) or R <= 0 are excluded from rates.
- Hit rates carry the Wilson 95% interval. Signals within one symbol and one day are not independent and many symbols move together, so the intervals are optimistic.

## 2. Reproducibility

```
cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m signal_engine.replay_report --out docs/reviews/2026-10/08-signal-engine-replay.md --data-dir "/mnt/d/Projects/Market Inteli Assist/replay_lab/data/minute_history/minute"
```
- Config file sha256 `303223eaa2fcee9e`; engine `config_hash` (rules+gateway) `6b0d39d57dd998af`.
- Data: `/mnt/d/Projects/Market Inteli Assist/replay_lab/data/minute_history/minute`; 235 symbol files; fingerprint (sha256 of name:size list) `57e5bcf07bf97685`; sessions in files 2026-07-01 to 2026-10-01 (66).
- Indicator backend: pure Python (`IndicatorSeries.push`). Determinism: each symbol was replayed twice from scratch and the full result digests were IDENTICAL for every symbol.

Rules block used (from the YAML, UNCALIBRATED except the user-spec values):

```json
{
  "atr": {
    "min_abs_by_symbol": {},
    "min_pct_of_price": 0.1
  },
  "big_candle": {
    "body_atr_min": 0.8,
    "body_to_range_min": 0.55,
    "close_beyond_ema_atr": 0.25,
    "close_in_range_min": 0.7
  },
  "cooldown": {
    "max_signals_per_symbol_day": 2,
    "minutes": 30
  },
  "indicators": {
    "atr": 14,
    "ema": [
      9,
      21,
      44,
      200
    ],
    "rsi": 14,
    "vol_ma": 20
  },
  "invalidate_below_ema_atr": 1.0,
  "macro": {
    "ema200_tf": "15m",
    "rsi_1h_level": 50,
    "rsi_tf": "60m"
  },
  "pdc": {
    "mismatch_warn_pct": 0.3
  },
  "pullback": {
    "arm_lookback_bars": 6,
    "armed_max_bars": 12,
    "max_pierce_atr": 1.0,
    "touch_tolerance_atr": 0.25
  },
  "rsi": {
    "cross_level": 50,
    "disarm_below": 35,
    "pe_zone_mirror": true,
    "zone_hi": 50,
    "zone_lo": 40
  },
  "volume": {
    "ma_excludes_trigger_bar": true,
    "ratio_min": 1.5
  },
  "window": {
    "end": "14:30",
    "start": "09:30"
  }
}
```

## 3. Data coverage

- Symbols with data: 235; with volume: 213; fully warm (5m+15m+1H) at some 09:30+ bar: 235.
- Sessions in the files: 66 (2026-07-01 to 2026-10-01). Sessions evaluated for signals: 42.
- The 15m EMA200 needs about 24 sessions of warm-up, so the first evaluable session is 2026-08-04 (235 symbols); every earlier session produced no signal by construction (`WARMUP`, counted below), not by market behaviour.

| Session | Symbols with data | Symbols fully warm | Signals |
|---|---|---|---|
| 2026-07-01 (warm-up only) | 235 | 0 | 0 |
| 2026-07-02 (warm-up only) | 235 | 0 | 0 |
| 2026-07-03 (warm-up only) | 235 | 0 | 0 |
| 2026-07-06 (warm-up only) | 235 | 0 | 0 |
| 2026-07-07 (warm-up only) | 235 | 0 | 0 |
| 2026-07-08 (warm-up only) | 235 | 0 | 0 |
| 2026-07-09 (warm-up only) | 235 | 0 | 0 |
| 2026-07-10 (warm-up only) | 235 | 0 | 0 |
| 2026-07-13 (warm-up only) | 235 | 0 | 0 |
| 2026-07-14 (warm-up only) | 235 | 0 | 0 |
| 2026-07-15 (warm-up only) | 235 | 0 | 0 |
| 2026-07-16 (warm-up only) | 235 | 0 | 0 |
| 2026-07-17 (warm-up only) | 235 | 0 | 0 |
| 2026-07-20 (warm-up only) | 235 | 0 | 0 |
| 2026-07-21 (warm-up only) | 235 | 0 | 0 |
| 2026-07-22 (warm-up only) | 235 | 0 | 0 |
| 2026-07-23 (warm-up only) | 235 | 0 | 0 |
| 2026-07-24 (warm-up only) | 235 | 0 | 0 |
| 2026-07-27 (warm-up only) | 235 | 0 | 0 |
| 2026-07-28 (warm-up only) | 235 | 0 | 0 |
| 2026-07-29 (warm-up only) | 235 | 0 | 0 |
| 2026-07-30 (warm-up only) | 235 | 0 | 0 |
| 2026-07-31 (warm-up only) | 235 | 0 | 0 |
| 2026-08-03 (warm-up only) | 235 | 0 | 0 |
| 2026-08-04 | 235 | 235 | 29 |
| 2026-08-05 | 235 | 235 | 31 |
| 2026-08-06 | 235 | 235 | 31 |
| 2026-08-07 | 235 | 235 | 18 |
| 2026-08-10 | 235 | 235 | 30 |
| 2026-08-11 | 235 | 235 | 29 |
| 2026-08-12 | 235 | 235 | 26 |
| 2026-08-13 | 235 | 235 | 36 |
| 2026-08-14 | 235 | 235 | 34 |
| 2026-08-17 | 235 | 235 | 17 |
| 2026-08-18 | 235 | 235 | 34 |
| 2026-08-19 | 235 | 235 | 26 |
| 2026-08-20 | 235 | 235 | 24 |
| 2026-08-21 | 235 | 235 | 25 |
| 2026-08-24 | 235 | 235 | 35 |
| 2026-08-25 | 235 | 235 | 28 |
| 2026-08-26 | 235 | 235 | 23 |
| 2026-08-27 | 235 | 235 | 31 |
| 2026-08-28 | 235 | 235 | 31 |
| 2026-08-31 | 235 | 235 | 29 |
| 2026-09-01 | 235 | 235 | 23 |
| 2026-09-02 | 235 | 235 | 21 |
| 2026-09-03 | 235 | 235 | 27 |
| 2026-09-04 | 235 | 235 | 27 |
| 2026-09-07 | 235 | 235 | 32 |
| 2026-09-08 | 235 | 235 | 33 |
| 2026-09-09 | 235 | 235 | 34 |
| 2026-09-10 | 235 | 235 | 19 |
| 2026-09-11 | 235 | 235 | 29 |
| 2026-09-15 | 235 | 235 | 25 |
| 2026-09-16 | 235 | 235 | 22 |
| 2026-09-17 | 235 | 235 | 21 |
| 2026-09-18 | 235 | 235 | 43 |
| 2026-09-21 | 235 | 235 | 30 |
| 2026-09-22 | 235 | 235 | 40 |
| 2026-09-23 | 235 | 235 | 31 |
| 2026-09-24 | 235 | 235 | 19 |
| 2026-09-25 | 235 | 235 | 33 |
| 2026-09-28 | 235 | 235 | 23 |
| 2026-09-29 | 235 | 235 | 22 |
| 2026-09-30 | 235 | 235 | 24 |
| 2026-10-01 | 235 | 235 | 10 |

## 4. Results - signals

Total TRIGGERED signals: **1155** (CE 504, PE 651) across 213 symbols and 42 sessions. Evaluable symbol-sessions (warm, in window): 9870.

Per session: min 10, median 28.5, max 43 (over sessions with at least one signal; 0 evaluated sessions had none).

| Trigger bar close (hour) | Signals |
|---|---|
| 09:00-09:59 | 58 |
| 10:00-10:59 | 87 |
| 11:00-11:59 | 228 |
| 12:00-12:59 | 273 |
| 13:00-13:59 | 292 |
| 14:00-14:59 | 217 |

Per symbol (top 15 of 213): CROMPTON 13, M&M 11, AMBER 11, SBICARD 11, NTPC 11, UPL 11, UNITDSPR 10, SUPREMEIND 10, BHARATFORG 10, BRITANNIA 10, PIIND 10, VBL 10, FORCEMOT 10, LT 9, ZYDUSLIFE 9.

Invalidation distance R in ATR units: median 2.13, min 0.84, max 8.40; quality labels: OK 985, WIDE 170.

### Outcomes on the underlying (not option P&L)

Measurable signals: 1123 of 1155 (excluded: {'NO_BARS': 32}).

| Set | Target | n | Target first | Stop first | of which ambiguous | Time exit 14:30 | Hit rate | Wilson 95% | Mean R (gross) | Median min to target |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 1R | 1123 | 312 | 377 | 0 | 434 | 27.8% | 25.2% - 30.5% | -0.07 | 32 |
| all | 1.5R | 1123 | 185 | 398 | 0 | 540 | 16.5% | 14.4% - 18.8% | -0.07 | 41 |
| CE | 1R | 483 | 118 | 168 | 0 | 197 | 24.4% | 20.8% - 28.5% | -0.11 | 30 |
| CE | 1.5R | 483 | 74 | 175 | 0 | 234 | 15.3% | 12.4% - 18.8% | -0.09 | 36 |
| PE | 1R | 640 | 194 | 209 | 0 | 237 | 30.3% | 26.9% - 34.0% | -0.05 | 34 |
| PE | 1.5R | 640 | 111 | 223 | 0 | 306 | 17.3% | 14.6% - 20.5% | -0.05 | 43 |

MFE (R): median 0.52, mean 0.85; MAE (R): median -0.71, mean -0.65; median minutes to the stop when stopped: 38. Mean R is gross underlying movement: no option premium, theta, spread, costs or slippage, so it says nothing about option profitability.

## 5. ARMED states that never triggered

WATCH -> ARMED transitions: **19536** (CE 7557, PE 11979). Of those, 1155 reached TRIGGERED (409 on the same bar that armed them), 18381 were disarmed, 0 still armed at the end of the data. Armed -> trigger conversion: 5.9%.

| Why an ARMED setup ended without a trigger | Count |
|---|---|
| price closed beyond EMA44 by more than the invalidation ATR | 8089 |
| armed longer than armed_max_bars | 6074 |
| window closed (14:30 reached) | 2725 |
| macro trend lost (15m EMA200 / 1H RSI flipped) | 1465 |
| RSI beyond the disarm level | 28 |

## 6. Binding constraints (calibration aid, descriptive)

For every evaluated 5m bar (in window, all indicators warm, PDC known, state WATCH or ARMED, not in cooldown) the side nearest to firing is chosen (fewest conditions not satisfied; ties -> CE). "Only failing" counts the bars on which that condition was the single unsatisfied one while the other ten engine conditions held. A condition that is UNKNOWN (missing input) counts as not satisfied, as in the engine. The 8 user conditions map to the 11 engine ids (C1 = macro_ema200_15m + macro_rsi_60m, C2 = touch_ema44 + big_candle, C3 = rsi_zone + rsi_cross). Window and cooldown cannot fail here by construction.

**WATCH** stage - 463,625 evaluated bars. Bars by number of unsatisfied conditions: 0: 409, 1: 1,970, 2: 9,750, 3: 45,269, 4: 137,924, 5: 209,885, 6: 55,723, 7: 2,695.

| Condition | Unsatisfied bars | Share of bars | Only failing (binding) | Share | Unknown |
|---|---|---|---|---|---|
| volume | 403,659 | 87.1% | 674 | 0.15% | 43,893 |
| pdc | 136,927 | 29.5% | 348 | 0.08% | 0 |
| rsi_cross | 439,568 | 94.8% | 308 | 0.07% | 0 |
| big_candle | 431,075 | 93.0% | 228 | 0.05% | 0 |
| touch_ema44 | 301,526 | 65.0% | 194 | 0.04% | 0 |
| macro_rsi_60m | 50,736 | 10.9% | 97 | 0.02% | 0 |
| macro_ema200_15m | 55,542 | 12.0% | 87 | 0.02% | 0 |
| rsi_zone | 268,708 | 58.0% | 28 | 0.01% | 0 |
| atr | 23,860 | 5.1% | 6 | 0.00% | 0 |

**ARMED** stage - 131,567 evaluated bars. Bars by number of unsatisfied conditions: 0: 746, 1: 4,356, 2: 20,576, 3: 87,936, 4: 17,242, 5: 689, 6: 22.

| Condition | Unsatisfied bars | Share of bars | Only failing (binding) | Share | Unknown |
|---|---|---|---|---|---|
| volume | 114,868 | 87.3% | 1,931 | 1.47% | 12,471 |
| rsi_cross | 120,484 | 91.6% | 1,597 | 1.21% | 0 |
| big_candle | 124,163 | 94.4% | 813 | 0.62% | 0 |
| atr | 8,206 | 6.2% | 11 | 0.01% | 0 |
| pdc | 12,646 | 9.6% | 4 | 0.00% | 0 |
| macro_ema200_15m | 1,299 | 1.0% | 0 | 0.00% | 0 |
| macro_rsi_60m | 195 | 0.1% | 0 | 0.00% | 0 |
| touch_ema44 | 0 | 0.0% | 0 | 0.00% | 0 |
| rsi_zone | 0 | 0.0% | 0 | 0.00% | 0 |

Bars in the window not evaluated: MAX_SIGNALS reached 648, WARMUP (indicator not warm) 344,040, in COOLDOWN 6,230.

## 7. Sanity checks

| Check | Result | Detail |
|---|---|---|
| no signal outside 09:30-14:30 (bar close) | PASS | 0 violations |
| no two signals on one symbol closer than 30 min | PASS | 0 violations |
| at most 2 signals per symbol per day | PASS | 0 violations |
| signal ids unique | PASS | 1155 signals |

Replay of the whole data set twice from scratch gave identical per-symbol result digests.

## 8. Signal list (first 60 of 1155)

Condition cells: close vs 15m EMA200 (%), 1H RSI, big-candle body in ATR, 5m RSI after the cross, close vs PDC (%), volume ratio to its 20-bar average, 5m ATR. All eight user conditions held for every row (that is what TRIGGERED means); the engine's full per-condition values are in the replay rows (`--signals-csv`).

| Session | Symbol | Side | Close | Entry | Stop | vs EMA200 | 1H RSI | Body ATR | RSI5 | vs PDC | Vol x | ATR | 1R | 1.5R | MFE R | MAE R |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-08-04 | LT | CE | 09:35 | 4018.20 | 3996.00 | 2.86% | 70.3 | 2.49 | 66.0 | 0.46% | 2.40x | 7.30 | TARGET | TIME | 1.09 | -0.82 |
| 2026-08-04 | M&M | CE | 09:35 | 3402.00 | 3384.60 | 3.27% | 65.0 | 1.61 | 53.3 | 0.17% | 1.66x | 9.05 | TARGET | TARGET | 1.84 | -0.59 |
| 2026-08-04 | CAMS | CE | 09:40 | 810.90 | 801.00 | 2.70% | 50.8 | 2.01 | 65.7 | 1.80% | 1.74x | 4.92 | TARGET | TARGET | 1.98 | -0.65 |
| 2026-08-04 | INOXWIND | CE | 09:40 | 79.75 | 79.25 | 2.52% | 63.0 | 1.69 | 59.6 | 0.48% | 1.76x | 0.28 | TARGET | TARGET | 1.86 | -1.00 |
| 2026-08-04 | ICICIBANK | CE | 09:45 | 1452.10 | 1444.90 | 1.08% | 56.9 | 2.19 | 62.7 | 0.54% | 1.60x | 2.64 | STOP | STOP | 0.18 | -1.00 |
| 2026-08-04 | HAL | CE | 10:35 | 4699.50 | 4667.00 | 2.14% | 63.9 | 2.26 | 61.5 | 0.91% | 2.39x | 12.59 | STOP | STOP | 0.57 | -1.00 |
| 2026-08-04 | RBLBANK | CE | 10:55 | 380.05 | 377.20 | 2.52% | 59.9 | 1.60 | 59.0 | 0.29% | 1.59x | 0.97 | TARGET | TARGET | 1.56 | -0.07 |
| 2026-08-04 | MARUTI | CE | 11:00 | 14165.00 | 14100.00 | 1.68% | 57.6 | 1.43 | 58.5 | 0.46% | 3.10x | 26.66 | TARGET | STOP | 1.37 | -1.00 |
| 2026-08-04 | TMPV | CE | 11:00 | 348.65 | 346.95 | 3.87% | 76.8 | 2.03 | 62.9 | 0.71% | 10.03x | 0.66 | STOP | STOP | 0.53 | -1.00 |
| 2026-08-04 | AMBER | CE | 11:15 | 7480.00 | 7425.00 | 0.43% | 55.9 | 2.43 | 62.1 | 0.78% | 8.56x | 17.90 | STOP | STOP | 0.45 | -1.00 |
| 2026-08-04 | BIOCON | PE | 11:35 | 425.00 | 426.90 | -0.91% | 45.4 | 1.04 | 45.4 | -1.05% | 2.50x | 0.92 | TARGET | TIME | 1.24 | -0.71 |
| 2026-08-04 | LT | CE | 12:05 | 4031.70 | 4013.90 | 2.90% | 74.9 | 1.72 | 57.2 | 0.80% | 2.67x | 6.80 | STOP | STOP | 0.47 | -1.00 |
| 2026-08-04 | YESBANK | CE | 12:10 | 22.91 | 22.82 | 0.04% | 52.9 | 1.96 | 59.1 | 0.44% | 7.19x | 0.04 | TARGET | STOP | 1.11 | -1.00 |
| 2026-08-04 | UNITDSPR | CE | 12:35 | 1533.20 | 1528.00 | 2.47% | 56.8 | 1.21 | 56.4 | 0.64% | 2.68x | 2.65 | STOP | STOP | 0.31 | -1.00 |
| 2026-08-04 | KEI | CE | 13:05 | 5378.00 | 5218.60 | 7.72% | 81.0 | 1.45 | 58.7 | 7.07% | 1.61x | 32.02 | TIME | TIME | 0.61 | -0.15 |
| 2026-08-04 | ZYDUSLIFE | CE | 13:10 | 1122.80 | 1117.30 | 0.21% | 51.3 | 2.15 | 56.1 | 0.65% | 5.22x | 2.32 | STOP | STOP | 0.00 | -1.00 |
| 2026-08-04 | GODREJCP | PE | 13:15 | 1069.60 | 1073.40 | -0.26% | 45.7 | 1.36 | 44.3 | -0.57% | 10.11x | 2.13 | TARGET | TARGET | 3.16 | -0.21 |
| 2026-08-04 | VMM | CE | 13:15 | 111.84 | 111.33 | 1.92% | 65.6 | 1.86 | 54.6 | 0.94% | 1.93x | 0.24 | STOP | STOP | 0.00 | -1.00 |
| 2026-08-04 | ANANDRATHI | PE | 13:25 | 2041.20 | 2047.90 | -0.73% | 42.0 | 1.96 | 41.3 | -0.58% | 5.44x | 3.32 | TIME | TIME | 0.33 | -0.54 |
| 2026-08-04 | BAJAJ-AUTO | CE | 13:25 | 11598.00 | 11560.00 | 2.39% | 64.0 | 0.87 | 56.7 | 0.76% | 4.15x | 16.06 | STOP | STOP | 0.05 | -1.00 |
| 2026-08-04 | SOLARINDS | CE | 13:25 | 18738.00 | 18665.00 | 1.61% | 64.0 | 1.13 | 53.2 | 0.74% | 1.61x | 37.01 | TIME | TIME | 0.71 | -0.56 |
| 2026-08-04 | PREMIERENE | CE | 13:40 | 1039.20 | 1034.70 | 1.15% | 56.3 | 1.43 | 57.2 | 1.09% | 2.81x | 2.59 | TIME | TIME | 0.42 | -0.56 |
| 2026-08-04 | TRENT | CE | 13:50 | 3084.00 | 3074.10 | 3.17% | 69.0 | 1.16 | 54.4 | 1.45% | 2.44x | 5.45 | TIME | TIME | 0.00 | -0.93 |
| 2026-08-04 | JSWSTEEL | CE | 14:00 | 1287.40 | 1285.10 | 1.61% | 64.2 | 0.94 | 55.5 | 0.37% | 2.15x | 1.92 | TARGET | TARGET | 3.52 | -0.35 |
| 2026-08-04 | HEROMOTOCO | CE | 14:05 | 5577.00 | 5554.00 | 5.44% | 80.9 | 1.44 | 51.7 | 3.01% | 1.54x | 12.84 | TIME | TIME | 0.46 | -0.22 |
| 2026-08-04 | HINDPETRO | CE | 14:15 | 374.15 | 373.20 | 0.24% | 53.1 | 1.79 | 62.1 | 0.09% | 1.78x | 0.39 | TIME | TIME | 0.16 | -0.42 |
| 2026-08-04 | BAJFINANCE | CE | 14:20 | 1146.80 | 1144.30 | 4.66% | 63.1 | 1.11 | 55.4 | 0.44% | 1.83x | 1.89 | STOP | STOP | 0.12 | -1.00 |
| 2026-08-04 | ITC | CE | 14:20 | 287.10 | 286.30 | 0.69% | 52.7 | 1.47 | 51.7 | 0.21% | 2.10x | 0.41 | TIME | TIME | 0.31 | -0.62 |
| 2026-08-04 | SHRIRAMFIN | CE | 14:20 | 1083.10 | 1078.00 | 2.86% | 63.6 | 0.99 | 55.5 | 0.56% | 1.97x | 1.91 | TIME | TIME | 0.12 | -0.61 |
| 2026-08-05 | SUPREMEIND | CE | 09:45 | 3521.00 | 3507.50 | 1.62% | 59.3 | 1.38 | 57.3 | 0.05% | 1.81x | 9.78 | STOP | STOP | 0.22 | -1.00 |
| 2026-08-05 | RBLBANK | CE | 09:50 | 383.30 | 379.85 | 2.81% | 58.6 | 1.57 | 58.0 | 0.72% | 3.70x | 1.12 | TARGET | TARGET | 1.83 | -0.25 |
| 2026-08-05 | PFC | PE | 10:25 | 418.55 | 419.80 | -0.30% | 42.5 | 1.02 | 47.8 | -0.11% | 3.21x | 1.03 | TARGET | TARGET | 3.32 | -0.12 |
| 2026-08-05 | LTF | CE | 10:45 | 321.60 | 319.35 | 2.72% | 66.0 | 1.55 | 53.9 | 0.82% | 2.05x | 1.03 | STOP | STOP | 0.60 | -1.00 |
| 2026-08-05 | UNIONBANK | CE | 10:50 | 176.27 | 174.72 | 2.49% | 67.5 | 1.81 | 55.8 | 1.64% | 2.41x | 0.70 | TIME | TIME | 0.11 | -0.95 |
| 2026-08-05 | VOLTAS | PE | 10:55 | 1313.40 | 1327.00 | -1.02% | 49.2 | 2.40 | 37.0 | -0.12% | 2.96x | 4.76 | TIME | TIME | 0.66 | -0.46 |
| 2026-08-05 | SBICARD | CE | 11:15 | 664.70 | 660.50 | 1.34% | 55.3 | 1.58 | 56.6 | 0.48% | 1.57x | 1.97 | STOP | STOP | 0.10 | -1.00 |
| 2026-08-05 | HINDPETRO | CE | 11:30 | 377.75 | 376.55 | 1.09% | 61.0 | 1.07 | 55.8 | 1.30% | 3.06x | 0.75 | TARGET | STOP | 1.13 | -1.00 |
| 2026-08-05 | CGPOWER | CE | 11:40 | 882.35 | 879.35 | 1.80% | 64.0 | 1.13 | 56.3 | 0.11% | 3.26x | 1.91 | STOP | STOP | 0.22 | -1.00 |
| 2026-08-05 | TITAN | CE | 11:40 | 4919.00 | 4899.90 | 1.85% | 64.4 | 2.27 | 66.0 | 0.56% | 18.87x | 7.18 | TIME | TIME | 0.08 | -0.81 |
| 2026-08-05 | BAJAJFINSV | CE | 11:45 | 2100.30 | 2085.50 | 5.28% | 75.8 | 1.64 | 52.3 | 0.88% | 35.36x | 5.78 | TIME | TIME | 0.07 | -0.93 |
| 2026-08-05 | AUBANK | CE | 11:50 | 1047.00 | 1043.20 | 0.98% | 52.1 | 1.19 | 53.2 | 0.38% | 1.96x | 2.51 | STOP | STOP | 0.18 | -1.00 |
| 2026-08-05 | GVT&D | CE | 11:55 | 4400.90 | 4363.00 | 2.23% | 60.4 | 1.46 | 59.4 | 0.75% | 2.26x | 14.28 | STOP | STOP | 0.20 | -1.00 |
| 2026-08-05 | NTPC | CE | 12:30 | 346.55 | 345.65 | 0.14% | 51.4 | 1.12 | 54.1 | 1.35% | 2.38x | 0.49 | STOP | STOP | 0.00 | -1.00 |
| 2026-08-05 | UNITDSPR | CE | 12:30 | 1534.00 | 1526.00 | 2.04% | 55.4 | 1.94 | 60.8 | 0.60% | 5.44x | 3.10 | TIME | TIME | 0.36 | -0.90 |
| 2026-08-05 | PFC | PE | 12:45 | 416.40 | 417.25 | -0.73% | 38.5 | 1.19 | 50.0 | -0.62% | 2.95x | 0.72 | TIME | TIME | 0.82 | -0.94 |
| 2026-08-05 | POWERINDIA | CE | 12:45 | 32405.00 | 32235.00 | 1.25% | 53.0 | 2.50 | 62.6 | 0.84% | 3.59x | 66.05 | TIME | TIME | 0.68 | -0.74 |
| 2026-08-05 | TORNTPHARM | PE | 12:45 | 4985.50 | 5012.00 | -0.10% | 47.3 | 1.94 | 44.4 | -0.87% | 3.28x | 11.35 | TIME | TIME | 0.21 | -0.92 |
| 2026-08-05 | M&M | CE | 12:55 | 3469.00 | 3458.40 | 3.92% | 70.2 | 1.04 | 54.0 | 1.67% | 1.63x | 6.47 | STOP | STOP | 0.45 | -1.00 |
| 2026-08-05 | MOTILALOFS | CE | 13:05 | 874.65 | 870.00 | 0.08% | 59.3 | 1.87 | 61.5 | 0.88% | 2.83x | 1.74 | TIME | TIME | 0.08 | -0.99 |
| 2026-08-05 | DIVISLAB | CE | 13:10 | 8385.50 | 8363.00 | 5.23% | 67.5 | 1.70 | 51.6 | 0.17% | 1.54x | 12.38 | TIME | TIME | 0.33 | -0.58 |
| 2026-08-05 | INDUSTOWER | PE | 13:20 | 374.25 | 376.50 | -0.79% | 46.4 | 0.89 | 48.3 | -0.37% | 1.72x | 0.95 | TIME | TIME | 0.80 | -0.76 |
| 2026-08-05 | LTF | CE | 13:20 | 320.50 | 319.15 | 2.15% | 57.8 | 1.92 | 56.4 | 0.47% | 6.81x | 0.63 | STOP | STOP | 0.26 | -1.00 |
| 2026-08-05 | MFSL | CE | 13:20 | 1526.60 | 1520.80 | 0.47% | 51.6 | 1.40 | 52.4 | 1.35% | 1.58x | 3.14 | STOP | STOP | 0.03 | -1.00 |
| 2026-08-05 | MOTILALOFS | CE | 13:50 | 873.95 | 872.00 | 0.00% | 60.6 | 1.05 | 55.7 | 0.80% | 2.04x | 1.71 | STOP | STOP | 0.03 | -1.00 |
| 2026-08-05 | SHRIRAMFIN | CE | 14:05 | 1104.10 | 1096.50 | 3.93% | 68.5 | 1.63 | 57.3 | 2.18% | 1.80x | 2.14 | TIME | TIME | 0.38 | -0.20 |
| 2026-08-05 | BAJAJHLDNG | CE | 14:25 | 11487.00 | 11440.00 | 2.88% | 58.1 | 1.97 | 61.4 | 1.08% | 4.20x | 15.76 | TIME | TIME | 0.09 | -0.79 |
| 2026-08-05 | KPITTECH | CE | 14:25 | 627.55 | 623.30 | 3.79% | 58.4 | 3.22 | 63.9 | 0.31% | 8.24x | 1.31 | TIME | TIME | 0.56 | -0.08 |
| 2026-08-05 | MFSL | CE | 14:25 | 1524.70 | 1522.00 | 0.34% | 52.1 | 0.83 | 53.3 | 1.22% | 2.53x | 2.90 | STOP | STOP | 0.00 | -1.00 |
| 2026-08-05 | POLYCAB | CE | 14:25 | 9214.50 | 9195.00 | 1.24% | 58.7 | 0.91 | 55.4 | 0.46% | 2.29x | 12.15 | TIME | TIME | 0.15 | -0.23 |
| 2026-08-05 | PETRONET | CE | 14:30 | 281.65 | 281.15 | 1.01% | 56.6 | 1.18 | 51.7 | 0.64% | 1.51x | 0.38 | NO_BARS | NO_BARS | n/a | n/a |

## 9. Limitations

- Underlying movement only: no option premium, delta/gamma/theta/IV, spreads, costs or slippage. Option P&L after costs is NOT computed.
- Short, single-regime sample (42 evaluated sessions); signals cluster on the same days across correlated symbols; intervals assume independence and are therefore too narrow.
- Index signals are impossible here (no volume in the files); live uses FUT volume. Stock-only.
- PDC comes from the stored previous 1m close; live uses the tick's previous close. Corporate-action days may differ.
- Minutes without trades are absent from Kite history; no gap handling beyond what `aggregate` does. The live `gap_open` and reconciliation paths are not exercised.
- Stop/target fills are idealised at the exact level; the 1m bar order inside a minute is unknown (ambiguous = stop).
- Parameters are UNCALIBRATED. They were not tuned on this sample; any later tuning needs a holdout.
- Data window ends at the last archived nightly file; sessions after that are not included.

**The signal family stays UNPROVEN and held by the backtest gate (`backtest_gate.mode: shadow`, `HOLD UNPROVEN_FAMILY`). This replay changes nothing about that.**
