# Price-action pre-filter replay (R-088 / T-312) - REPLAY, descriptive only

> **Status: REPLAY data. Not live recommendations. UNPROVEN family, UNCALIBRATED thresholds. No option P&L, no costs, no slippage; a few weeks of one market regime. Nothing was tuned: the pre-filter values are the committed defaults. This report describes what happened; it does not show that the pre-filter improves anything.**

## 1. Method

- The SAME replay (`signal_engine.replay_report`: same bars, `IndicatorSeries`, `rules.evaluate`, `state.step`, outcome measurement as `08-signal-engine-replay.md`) is run for three configs that differ ONLY in `scanner.prefilter`:
  - `off`: pre-filter OFF (scanner.prefilter.enabled=false)
  - `on`: pre-filter ON (CE only while Rising, PE only while Falling)
  - `on_tag`: pre-filter ON + require_tag (also BREAKOUT_PDH/ORB_UP for CE, BREAKDOWN_PDL/ORB_DOWN for PE)
- Pre-filter (design `docs/designs/T-310-scanner.md` section 2) on the CLOSED 5m bar: change = (5m close - PDC) / PDC; CE needs change >= 0.5%, PE needs <= -0.5% (`scanner.min_move_pct`, UNCALIBRATED). With `require_tag` a CE also needs BREAKOUT_PDH or ORB_UP and a PE BREAKDOWN_PDL or ORB_DOWN, confirmed on CLOSED 5m bars (`scanner.confirm_on_close=true`, opening range = first 15 min). Unknown inputs (no PDC / PDH) = condition not satisfied (fail closed). PDH/PDL/PDC come from the previous session in the file.
- Outcome measurement unchanged: underlying only, entry = trigger 5m close, stop = engine invalidation, R = |entry - stop|, targets 1R / 1.5R, ambiguous 1m bar = stop, time exit 14:30. Hit rates carry Wilson 95% intervals (signals within a day/symbol are correlated, so they are optimistic).
- Each variant has its own state machine (cooldown / arming), so a signal blocked by the pre-filter can change what is armed later (and the pullback-low stop of a signal with the same id); 'kept' / 'removed' / 'added' below compare signal ids across variants and use each variant's own outcome rows.
- Evaluated sessions: 42; 235 symbols replayed (all selected files). Determinism was NOT re-checked here (the default replay does that; the tracker is incremental and covered by unit tests).

## 2. Reproducibility

```
cd /mnt/d/Projects/MarketMind/mia && /opt/marketmind/mia/.venv/bin/python -m signal_engine.replay_report --prefilter-compare --out docs/reviews/2026-10/10-prefilter-replay.md --data-dir "/mnt/d/Projects/Market Inteli Assist/replay_lab/data/minute_history/minute"
```
- Config file sha256 `6ca864b9991867b6`; data `/mnt/d/Projects/Market Inteli Assist/replay_lab/data/minute_history/minute` (235 files selected), fingerprint `57e5bcf07bf97685`; sessions in files 2026-07-01 to 2026-10-01 (66).

## 3. Results by variant

| Variant | Signals | CE | PE | Measurable | Hit rate to 1R (k/n) [Wilson 95%] | Hit rate to 1.5R (k/n) [Wilson 95%] | Mean R at 1R | Mean R at 1.5R |
|---|---|---|---|---|---|---|---|---|
| off | 1155 | 504 | 651 | 1123 | 27.8% (312/1123) [25.2% - 30.5%] | 16.5% (185/1123) [14.4% - 18.8%] | -0.074 | -0.070 |
| on | 681 | 316 | 365 | 664 | 26.7% (177/664) [23.4% - 30.1%] | 16.1% (107/664) [13.5% - 19.1%] | -0.065 | -0.051 |
| on_tag | 620 | 277 | 343 | 604 | 26.2% (158/604) [22.8% - 29.8%] | 15.7% (95/604) [13.0% - 18.8%] | -0.057 | -0.045 |

### Difference to the unfiltered replay

| Set | Signals | CE | PE | Measurable | Hit rate to 1R (k/n) [Wilson 95%] | Hit rate to 1.5R (k/n) [Wilson 95%] | Mean R at 1R | Mean R at 1.5R |
|---|---|---|---|---|---|---|---|---|
| pre-filter on: kept (same signal id also in off) | 679 | 315 | 364 | 662 | 26.7% (177/662) [23.5% - 30.2%] | 16.2% (107/662) [13.6% - 19.2%] | -0.066 | -0.053 |
| pre-filter on: removed (only in off) | 476 | 189 | 287 | 461 | 29.9% (138/461) [25.9% - 34.3%] | 16.9% (78/461) [13.8% - 20.6%] | -0.080 | -0.092 |
| pre-filter on: added (only in this variant) | 2 | 1 | 1 | 2 | 0.0% (0/2) [0.0% - 65.8%] | 0.0% (0/2) [0.0% - 65.8%] | 0.531 | 0.531 |
| pre-filter on + require_tag: kept (same signal id also in off) | 619 | 277 | 342 | 603 | 26.2% (158/603) [22.9% - 29.9%] | 15.8% (95/603) [13.1% - 18.9%] | -0.058 | -0.047 |
| pre-filter on + require_tag: removed (only in off) | 536 | 227 | 309 | 520 | 30.0% (156/520) [26.2% - 34.1%] | 17.3% (90/520) [14.3% - 20.8%] | -0.090 | -0.095 |
| pre-filter on + require_tag: added (only in this variant) | 1 | 0 | 1 | 1 | 0.0% (0/1) [0.0% - 79.3%] | 0.0% (0/1) [0.0% - 79.3%] | 0.692 | 0.692 |

The Wilson 95% intervals of the 1R hit rate for `off` and `on` OVERLAP; with samples this small and correlated that cannot support a claim either way.

Of the 1155 signals of the unfiltered replay, 680 would have passed the pre-filter on their trigger bar and 475 would not (their PDC condition already requires price on the right side of PDC; the pre-filter adds the minimum-move threshold).

## 4. Scanner list activity (descriptive)

At the 10:15 and 14:30 5m closes of each evaluated session, per stock: Rising = change vs PDC >= +0.5%, Falling = <= -0.5%, plus the breakout / breakdown / ORB tags (closed-bar confirmation). Counts are stocks (not capped at top_n=15).

| Session | Stocks with PDC | Rising 10:15 | Falling 10:15 | Rising 14:30 | Falling 14:30 | BREAKOUT_PDH 14:30 | BREAKDOWN_PDL 14:30 | ORB_UP 14:30 | ORB_DOWN 14:30 |
|---|---|---|---|---|---|---|---|---|---|
| 2026-07-02 | 235 | 93 | 31 | 117 | 48 | 112 | 47 | 135 | 118 |
| 2026-07-03 | 235 | 118 | 39 | 88 | 67 | 141 | 61 | 109 | 149 |
| 2026-07-06 | 235 | 85 | 54 | 94 | 65 | 92 | 81 | 142 | 102 |
| 2026-07-07 | 235 | 48 | 103 | 63 | 103 | 91 | 102 | 85 | 167 |
| 2026-07-08 | 235 | 48 | 99 | 10 | 202 | 36 | 187 | 130 | 196 |
| 2026-07-09 | 235 | 153 | 23 | 173 | 24 | 52 | 47 | 179 | 72 |
| 2026-07-10 | 235 | 178 | 9 | 167 | 19 | 171 | 10 | 176 | 76 |
| 2026-07-13 | 235 | 33 | 120 | 66 | 98 | 77 | 121 | 155 | 83 |
| 2026-07-14 | 235 | 34 | 142 | 40 | 147 | 59 | 116 | 85 | 159 |
| 2026-07-15 | 235 | 144 | 21 | 95 | 46 | 123 | 55 | 153 | 111 |
| 2026-07-16 | 235 | 61 | 53 | 52 | 95 | 80 | 101 | 108 | 151 |
| 2026-07-17 | 235 | 50 | 85 | 71 | 95 | 54 | 126 | 114 | 125 |
| 2026-07-20 | 235 | 93 | 46 | 133 | 32 | 122 | 65 | 164 | 63 |
| 2026-07-21 | 235 | 61 | 41 | 68 | 69 | 120 | 56 | 112 | 148 |
| 2026-07-22 | 235 | 18 | 157 | 25 | 170 | 52 | 159 | 48 | 204 |
| 2026-07-23 | 235 | 52 | 64 | 32 | 142 | 49 | 152 | 132 | 146 |
| 2026-07-24 | 235 | 10 | 191 | 55 | 88 | 40 | 182 | 159 | 148 |
| 2026-07-27 | 235 | 147 | 8 | 149 | 20 | 191 | 12 | 129 | 114 |
| 2026-07-28 | 235 | 48 | 88 | 74 | 92 | 106 | 112 | 123 | 140 |
| 2026-07-29 | 235 | 112 | 45 | 138 | 38 | 137 | 44 | 134 | 102 |
| 2026-07-30 | 235 | 42 | 100 | 45 | 119 | 87 | 92 | 101 | 144 |
| 2026-07-31 | 235 | 105 | 45 | 119 | 48 | 128 | 50 | 142 | 99 |
| 2026-08-03 | 235 | 157 | 14 | 154 | 34 | 160 | 31 | 135 | 81 |
| 2026-08-04 | 235 | 97 | 37 | 61 | 88 | 80 | 73 | 115 | 133 |
| 2026-08-05 | 235 | 125 | 20 | 86 | 60 | 93 | 69 | 104 | 137 |
| 2026-08-06 | 235 | 66 | 41 | 61 | 84 | 71 | 93 | 116 | 132 |
| 2026-08-07 | 235 | 62 | 46 | 64 | 82 | 69 | 119 | 111 | 133 |
| 2026-08-10 | 235 | 53 | 57 | 84 | 60 | 105 | 97 | 124 | 147 |
| 2026-08-11 | 235 | 37 | 94 | 48 | 102 | 52 | 117 | 78 | 179 |
| 2026-08-12 | 235 | 46 | 102 | 53 | 108 | 58 | 134 | 70 | 164 |
| 2026-08-13 | 235 | 56 | 54 | 83 | 56 | 88 | 58 | 113 | 133 |
| 2026-08-14 | 235 | 39 | 62 | 55 | 89 | 68 | 116 | 89 | 158 |
| 2026-08-17 | 235 | 37 | 76 | 79 | 58 | 69 | 128 | 126 | 107 |
| 2026-08-18 | 235 | 34 | 107 | 39 | 116 | 51 | 96 | 78 | 149 |
| 2026-08-19 | 235 | 32 | 82 | 34 | 123 | 38 | 165 | 87 | 162 |
| 2026-08-20 | 235 | 141 | 10 | 146 | 12 | 134 | 30 | 142 | 108 |
| 2026-08-21 | 235 | 51 | 60 | 59 | 69 | 77 | 103 | 113 | 148 |
| 2026-08-24 | 235 | 70 | 26 | 45 | 82 | 99 | 110 | 90 | 155 |
| 2026-08-25 | 235 | 27 | 56 | 56 | 66 | 58 | 118 | 110 | 149 |
| 2026-08-26 | 235 | 114 | 17 | 93 | 57 | 162 | 43 | 108 | 136 |
| 2026-08-27 | 235 | 31 | 92 | 48 | 105 | 53 | 127 | 64 | 168 |
| 2026-08-28 | 235 | 62 | 41 | 50 | 89 | 54 | 130 | 106 | 139 |
| 2026-08-31 | 235 | 12 | 166 | 25 | 144 | 32 | 181 | 73 | 177 |
| 2026-09-01 | 235 | 42 | 90 | 40 | 131 | 65 | 120 | 83 | 176 |
| 2026-09-02 | 235 | 21 | 146 | 44 | 116 | 31 | 195 | 126 | 91 |
| 2026-09-03 | 235 | 102 | 29 | 88 | 60 | 141 | 36 | 112 | 125 |
| 2026-09-04 | 235 | 73 | 27 | 72 | 72 | 87 | 81 | 134 | 136 |
| 2026-09-07 | 235 | 33 | 108 | 40 | 122 | 43 | 148 | 82 | 154 |
| 2026-09-08 | 235 | 48 | 72 | 56 | 73 | 56 | 132 | 132 | 138 |
| 2026-09-09 | 235 | 32 | 119 | 63 | 88 | 75 | 120 | 107 | 140 |
| 2026-09-10 | 235 | 37 | 79 | 38 | 84 | 53 | 125 | 89 | 148 |
| 2026-09-11 | 235 | 18 | 158 | 47 | 86 | 33 | 186 | 150 | 76 |
| 2026-09-15 | 235 | 33 | 143 | 20 | 197 | 56 | 148 | 25 | 215 |
| 2026-09-16 | 235 | 26 | 106 | 102 | 61 | 16 | 180 | 113 | 191 |
| 2026-09-17 | 235 | 124 | 13 | 128 | 32 | 153 | 30 | 190 | 63 |
| 2026-09-18 | 235 | 130 | 18 | 143 | 19 | 156 | 30 | 143 | 80 |
| 2026-09-21 | 235 | 58 | 58 | 91 | 50 | 125 | 43 | 111 | 113 |
| 2026-09-22 | 235 | 64 | 33 | 52 | 85 | 79 | 114 | 79 | 189 |
| 2026-09-23 | 235 | 94 | 29 | 147 | 24 | 102 | 49 | 168 | 99 |
| 2026-09-24 | 235 | 17 | 135 | 11 | 184 | 39 | 164 | 109 | 152 |
| 2026-09-25 | 235 | 68 | 31 | 83 | 45 | 35 | 128 | 113 | 137 |
| 2026-09-28 | 235 | 9 | 188 | 11 | 192 | 24 | 186 | 38 | 202 |
| 2026-09-29 | 235 | 9 | 180 | 45 | 122 | 18 | 203 | 101 | 200 |
| 2026-09-30 | 235 | 104 | 47 | 71 | 91 | 106 | 83 | 110 | 121 |
| 2026-10-01 | 235 | 50 | 90 | 25 | 184 | 25 | 197 | 117 | 201 |

Sessions with at least one stock: 65. Sessions where the Rising list was non-empty at 10:15: 65, Falling: 65; at 14:30: Rising 65, Falling 65. Stock-days Rising at 10:15: 4274, Falling: 4723 (of 15275 stock-days).

## 5. Limitations

- Underlying movement only, no option premium or costs; the intervals assume independent signals and are too narrow.
- A few weeks of one regime: whether Rising/Falling stocks continue is regime-dependent. No conclusion about the pre-filter is drawn here.
- The pre-filter threshold (0.5%) is a common default, not calibrated; any later tuning needs a holdout.
- PDC here is the stored previous 1m close; live prefers the tick's previous close (small differences on corporate-action days).
- Relative volume is not part of the pre-filter and is not replayed (it needs a time-of-day profile; it stays an attribute).
- `require_tag` removes most candidates by construction (a tag needs a breakout beyond PDH/PDL or the opening range).

**The signal family stays UNPROVEN and held by the backtest gate (`backtest_gate.mode: shadow`). This replay changes nothing about that, and the pre-filter stays observe-only.**
