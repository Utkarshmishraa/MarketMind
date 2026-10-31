# T-634: backtest of the user's two NIFTY conditions (REPLAY / RESEARCH ONLY)

Claude quant agent, 9 Oct 2026, after the close. Board ticket T-634. **This is a research replay. Nothing live was
changed.** No setting, idea, database or service was touched, Kite was not called, and the system stays in SHADOW
mode and never places orders. The user decides what to build from it. AI does not approve, size or execute trades.

## 1. Pre-declaration (written to this file BEFORE any outcome was computed)

The only things run before this section was written were: data coverage (bar counts and session dates) and the
development / held-out split (`python -m replay_lab.tools.user_conditions_study split`). No signal outcome, rate
or P&L had been computed.

### 1.1 The user's conditions, his words ("samples", 9 Oct 2026 ~23:10)

- **C1** "44 EMA + a big green 15-minute candle"
- **C2** "Supertrend green on both the 5-minute and the 15-minute charts"

Both are bullish, so both are tested as **long / CE** only. The mirror (bearish, PE) is not tested here (section 9).

### 1.2 Objective definitions

**C1** on 15-minute bars:
- EMA(44) of 15-minute closes.
- "Big green candle": a closed 15-minute bar with close > open, body (close - open) >= **k** x ATR(14, 15m) of the
  *previous* closed bar, **k in {1.0, 1.5}**, and a close in the top 25 % of its own range
  ((close - low) >= 0.75 x (high - low)).
- Relation to the EMA, two variants:
  - **(a) reclaim**: low <= EMA(44) < close (the bar opened below or touched the EMA and closed above it).
  - **(b) trend**: close > EMA(44) and EMA(44) now minus EMA(44) three bars earlier > 0.
- Entry: the next 15-minute open, which is the open of the 5-minute bar that starts at the signal bar's close.

**C2** on 5-minute and 15-minute bars:
- Supertrend (ATR period, multiplier) in **{(10, 3), (7, 3)}** on both timeframes.
- At each 5-minute close, the 15-minute state is that of the last **closed** 15-minute bar (close time <= the
  5-minute close time).
- Trigger: both are green at this 5-minute close, and at least one has just turned green. That means either the
  5-minute flipped on this bar, or the 15-minute state sampled at this close differs from the one sampled at the
  previous 5-minute close.
- Entry: the next 5-minute open.

**Both conditions:**
- Indicators run on the continuous series across sessions, as a chart does.
- Session window per date from `core/market_schedule.py`, INDEX segment: 09:15-15:30 before the closing-auction era,
  and 09:15-15:15 since 3 Aug 2026 (`config/session_schedule.yaml`). Bars outside it are dropped, and in the CAS era
  the index is frozen after 15:15.
- No entry in the first `risk.yaml opening_session_no_trade_minutes` = 15 minutes.
- No entry after `risk.yaml last_new_entry_time_ist` = 14:45.
- Frequency variants:
  - **(i)** the first eligible trigger of the day;
  - **(ii)** every trigger, with at least **60 minutes** between taken entries on a day. The 60 minutes is a choice
    still to calibrate.

**Variant grid:**
- C1: 2 (k) x 2 (relation) x 2 (frequency) = 8 variants.
- C2: 2 (parameters) x 2 (frequency) = 4 variants.
- Each variant is scored at 2 target distances (section 1.4).

**Primary variants, fixed now.** The verdict is judged on these alone; the other variants are sensitivity checks.
- **C1: k = 1.0, relation (b), frequency (ii)**, T1 = 1.0 ATR.
- **C2: Supertrend (10, 3), frequency (ii)**, T1 = 1.0 ATR. (10, 3) is the common chart default.

### 1.3 Formulas (implemented exactly; sources read 9 Oct 2026)

| Indicator | Definition | Source |
|---|---|---|
| EMA(n) | alpha = 2 / (n + 1), first value = SMA of the first n closes | [TradingView EMA](https://www.tradingview.com/support/solutions/43000502589-exponential-moving-average-ema/) |
| ATR(n) | TR = max(H - L, abs(H - prev C), abs(L - prev C)); ATR = RMA(TR, n) (Wilder: alpha 1/n, SMA seed) | [TradingView ATR](https://www.tradingview.com/support/solutions/43000501823-average-true-range-atr/); J. W. Wilder, *New Concepts in Technical Trading Systems* (1978) |
| RSI(n) | 100 - 100 / (1 + RMA(gain, n) / RMA(loss, n)) | [TradingView RSI](https://www.tradingview.com/support/solutions/43000502338-relative-strength-index-rsi/); Wilder (1978) |
| ADX(n) | +DM / -DM (the larger positive move, else 0); DI = 100 x RMA(DM) / RMA(TR); ADX = 100 x RMA(abs(+DI - -DI) / (+DI + -DI)) | [TradingView DMI](https://www.tradingview.com/support/solutions/43000502250-directional-movement-dmi/); Wilder (1978) |
| Supertrend(p, m) | see the rules below | [TradingView Supertrend](https://www.tradingview.com/support/solutions/43000634738-supertrend/), indicator credited to Olivier Seban |

Supertrend rules:
- Basic bands: hl2 -/+ m x ATR(p).
- The final lower band only rises, unless the previous close fell below it. The final upper band only falls, unless
  the previous close rose above it.
- The trend is down until the ATR exists.
- If the previous line was the upper band, the trend turns up when close > upper band. Otherwise it turns down when
  close < lower band.
- Line = lower band in an up-trend, upper band in a down-trend.

The code uses +1 for green / up (TradingView reports -1 for up). The test
`core/orchestrator/tests/test_user_conditions_study.py` checks EMA, RSI, ATR and Supertrend against hand-worked
examples, and checks that rewriting every bar after a cut-off never changes a signal at or before it (no look-ahead).

### 1.4 Outcomes

**Underlying first (D-19).** ATR below means ATR(14) of the last closed 15-minute bar at the signal.
- Forward return at +15, +30 and +60 minutes and at the session's INDEX close, in ATR units. It is "-" when the horizon
  passes the session end.
- MFE / MAE from entry to the exit, in ATR units.
- **T1 before stop:**
  - stop = 1.0 ATR below entry; T1 = **1.0 ATR** and **1.5 ATR** above entry;
  - exit at `early_exit.yaml last_exit_ist` = 15:15 at the latest (the last 5-minute bar closing by then);
  - on 5-minute bars, a bar that touches both levels counts as the stop (T-053 stop_first);
  - a gap through a level fills at the open.
- **R:** gross R = (exit - entry) / risk.
- **Net R:** subtracts the `costs.yaml` `futures` block for one NIFTY lot. That block has no slippage line, so the
  cost is a lower bound.

**No-skill comparisons:**
1. **Timed driftless random walk** (the T-557 method, `target_exit_study.no_skill_rate_timed`): P(T1 before stop
   *and* before the exit), with the trade's own per-minute variance and minutes left.
2. **Every-bar baseline** (empirical): a long entry at **every** eligible 5-minute open in the same sessions, with the
   same distances and exit. For each signal, the comparison uses the baseline at the **same entry slot**, so the
   time-of-day mix matches. This carries NIFTY's long-run upward drift and the same 5-minute resolution. A long-only
   rule over 2016-2026 must beat it to show timing skill, not just drift.

**Premium (secondary): MODELLED ATM CE**, never a real option price.
- Contract: the nearest NIFTY expiry with >= 3 trading sessions to go (`ideas.yaml staged.index_min_sessions_to_expiry`),
  from the backtest's modelled calendar (`engine.modelled_expiries`). The strike is the nearest one on the catalogue
  step scaled to price.
- Pricing: Black-Scholes, with IV = the backtest's realised-volatility proxy (20 sessions x 1.15, uncalibrated) and a
  constant IV.
- Bought at the entry; sold when the underlying exits (stop / T1 / time), at that bar's close time.
- Net of `costs.yaml` `costs_for` for one lot at today's catalogue lot size (65). Slippage uses the fallback of 0.5 %
  of premium per side.

### 1.5 Split (fixed before any outcome was computed)

`replay_lab/splits.chronological_split`: the latest 25 % of sessions (`validation.yaml`) is held out. Never held out:
the calibration sessions 29 Sep-1 Oct 2026, and **9 Oct 2026**, the day the conditions were posted (T-219 rule).

| Part | Sessions | Dates |
|---|---|---|
| Development | 1,853 | 10 Oct 2016 - 9 Apr 2024, plus 29 Sep-1 Oct and 9 Oct 2026 |
| Held-out | 613 | 10 Apr 2024 - 8 Oct 2026 |

### 1.6 Verdict rule (fixed now; primary variant, T1 = 1.0 ATR)

- **too few signals**: fewer than 30 held-out signals.
- **has an edge on held-out data**: requires ALL of the following.
  - Held-out T1-before-stop: the Wilson 95 % lower bound is above the timed random-walk rate, AND the point estimate
    is above the slot-matched every-bar baseline.
  - Held-out mean net R: the session-bootstrap 95 % lower bound is above 0, AND the mean is above the slot-matched
    every-bar baseline.
  - Development agrees: T1 rate > random walk and mean net R > 0.
- **no evidence of edge**: anything else.

The premium result is reported, but it cannot create an edge that the underlying does not show.

**Multiple testing.** There are 12 signal variants x 2 targets, plus 13 context dimensions. Some differences will
look real by chance. Context findings are **hypotheses to test**, not rules, and every bucket shows its n.

*End of the pre-declaration. sha256 of this file when section 1 was complete and no outcome had been computed:
`1547fbd9...6fef` (9 Oct 2026 22:59 IST). The run started after that. Nothing in section 1 was changed afterwards.*

## 2. Verdict

> **C1 ("44 EMA + big green 15-min candle"): no evidence of edge.**
> - The primary variant (k = 1.0, rising EMA, 60-minute cooldown) reaches T1 before the stop 49.0 % of the time on
>   held-out data (n = 261, 95 % CI 43-55 %). The timed random walk gives 46.3 %, and a long entry at every 5-minute
>   bar at the same times of day gives 43.4 %.
> - The direction is right in both periods: about +5 to +6 points over the every-bar baseline. But the interval
>   includes the random-walk rate.
> - Gross it makes +0.05 R per trade held-out (+0.09 dev). After the futures cost proxy it loses -0.31 R
>   (95 % CI -0.43 to -0.19).
> - The MODELLED ATM CE loses Rs 86 per lot held-out (95 % CI -268 to +105). Every-bar entries lose Rs 244.
> - Read: C1 picks better moments than a random entry, but not by enough to pay costs at a 1-ATR(15m) stop.
>
> **C2 ("Supertrend green on 5-min and 15-min"): no evidence of edge.**
> - The primary variant (10, 3, 60-minute cooldown) reaches T1 47.7 % held-out (n = 302, CI 42-53 %). The random walk
>   gives 45.7 % and the every-bar baseline 42.8 %. In development it is 47.6 %, 46.4 % and 46.3 %.
> - Gross R is +0.01 dev and +0.05 held-out; net R is -0.34 and -0.31.
> - The MODELLED CE loses Rs 123 per lot dev (CI -190 to -58) and Rs 117 held-out.
> - Read: the double-Supertrend flip behaves almost like a random entry.
>
> **Neither condition passes the pre-declared rule (section 1.6). No variant of either condition passes it.** That
> includes the 10 non-primary variants: `verdicts_all_variants` in the tool output.

One non-primary variant deserves a mention, with the multiple-testing warning in full. **C1 with k = 1.5 and a rising
EMA** (a bigger candle) is the best of the 12 variants in both periods:
- held-out T1 before stop: 55.8 % (n = 95, CI 46-65 %), against a 47.0 % random walk and a 43.6 % every-bar baseline;
- gross +0.17 R;
- MODELLED CE +Rs 170 per lot (CI -126 to +506), and +Rs 376 at T1 = 1.5 ATR (CI -17 to +805);
- net R on the futures proxy is still negative (-0.18, CI -0.39 to +0.03).

It does not pass the rule, because the Wilson lower bound of 46 % is below 47 %. It was also not the pre-declared
primary, and it was found by looking at 24 cells. **It is a hypothesis to test on new data (section 9), not a
result.** The held-out sessions have now been looked at, so they cannot confirm it.

C1 relation (a), the EMA reclaim, is a warning case. It looked good in development (54.8 %, n = 314) and then fell
below every baseline on held-out data (43.3 %, n = 134). That is what an in-sample-only finding looks like.

## 3. Data coverage

| Item | Value |
|---|---|
| Source | Deployed backtest cache `/opt/marketmind/mia/replay_lab/data/backtest/5minute/NIFTY_50` (Kite historical, read only via `replay_lab.backtest.data.Cache`). Nothing was fetched. |
| Bars | 185,110 five-minute bars; 184,797 kept inside the INDEX window (CAS-era bars after 15:15 dropped as frozen); 61,601 fifteen-minute bars built from them, aligned to the session open |
| Sessions | 2,466 (10 Oct 2016 - 9 Oct 2026) |
| Dropped | 13 short sessions: muhurat days, special Saturday sessions and the 24 Feb 2021 NSE outage day |
| Daily bars | 2,584 (from 10 May 2016): previous-day levels, daily ATR regime and the realised-volatility IV proxy |
| 1-minute set (D-15) | Present (7 Oct 2024 - 9 Oct 2026). Not used, so one bar resolution covers dev and held-out alike (a mixed resolution would bias the stop_first rule between the periods). |
| VWAP | **Not available.** The index has no volume (Kite volume = 0). A session TWAP of the typical price stands in, labelled "VWAP proxy". |
| Futures volume | **Not available.** The cache has no continuous NIFTY futures history. |
| PCR / OI | Insight archive `/var/lib/mia/insight-data/archive`: **5 sessions only, 5-9 Oct 2026**. Only 1-3 signals fall in them, so the PCR rows carry no information. |
| Lot / costs | NIFTY lot 65 (current catalogue, CURRENT_CATALOGUE basis); `costs.yaml` as_of 2026-10-09 (hash 9c2d50b9e1e1) applied to all history |
| Run | `user_conditions_study run`, one process under `nice`, 36 s; no GPU, no Ollama |

Signals per variant (n = trades, sessions = days with at least one):

| Variant | Dev n (sessions) | Held-out n (sessions) |
|---|---|---|
| C1 k1.0 a-reclaim i / ii | 314 (314) / 331 (314) | 134 (134) / 151 (134) |
| C1 k1.0 b-trend i / ii | 675 (675) / 844 (675) | 209 (209) / 261 (209) |
| C1 k1.5 a-reclaim i / ii | 127 (127) / 127 (127) | 66 (66) / 72 (66) |
| C1 k1.5 b-trend i / ii | 246 (246) / 259 (246) | 88 (88) / 95 (88) |
| C2 ST10x3 i / ii | 889 (889) / 1,027 (889) | 259 (259) / 302 (259) |
| C2 ST7x3 i / ii | 885 (885) / 1,025 (885) | 271 (271) / 311 (271) |
| Every-bar baseline | 118,546 | 39,232 |

How often they fire:
- C1 (k = 1.0, rising EMA) fires on about 35 % of sessions.
- C2 fires on about 45 % of sessions (it fires on 48 % of dev days).
- C1 with the bigger candle (k = 1.5) fires on about 14 %.

## 4. How to read the baselines

- **Costs dominate net R on the underlying.**
  - A 1-ATR(15m) stop on NIFTY is about 0.15 % of the index.
  - A futures round trip costs about 0.06 % of notional. Most of that is STT 0.05 % on the sell side (Finance Act
    2026, applied to all ten years here).
  - So every trade starts about **0.37 R** behind. The every-bar baseline nets -0.36 R (dev) and -0.41 R (held-out).
  - That is why every net R in the tables is negative. Compare gross R and the baseline columns for timing skill.
  - The pre-declared rule still required net R > 0, because a rule that cannot pay its costs is not tradable.
- **The every-bar baseline sits slightly below the random walk** (dev 45.5 % vs 46 %). Two causes: the 5-minute
  stop_first rule counts ambiguous bars as stops, and NIFTY intraday has mild negative drift after the opening window
  (mean forward returns of every-bar entries are about -0.01 to -0.06 ATR).
- **Premium baselines** lose Rs 150-250 per lot per entry. That is spread/slippage, statutory costs and theta on an
  ATM weekly CE held for minutes to hours. A signal has to overcome that to be worth buying options on.

## 5. Outcome tables (underlying first, then MODELLED premium)

Columns:
- "Random walk (timed)" = the mean of each trade's own driftless-walk probability.
- "Every-bar baseline (slot-matched)" = random entries at the same entry times.
- The session 95 % intervals come from a session-clustered bootstrap (2,000 resamples, seed 634).

#### Underlying, stop 1 ATR, T1 1 ATR (exit by the session exit time)

| Variant | Part | n | Sessions | T1 before stop [95 %] | Random walk (timed) | Every-bar baseline (slot-matched) | Stop first | Time exit | Gross R | Net R (futures cost) [session 95 %] | Baseline net R |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 k1.0 a-reclaim i | dev | 314 | 314 | 54.8 % [49-60] | 46.0 % | 45.5 % | 41.1 % | 4.1 % | +0.146 | -0.200 [-0.310 to -0.091] | -0.381 |
| C1 k1.0 a-reclaim i | held-out | 134 | 134 | 43.3 % [35-52] | 46.8 % | 43.4 % | 53.0 % | 3.7 % | -0.098 | -0.444 [-0.606 to -0.268] | -0.412 |
| C1 k1.0 a-reclaim ii | dev | 331 | 314 | 54.7 % [49-60] | 45.8 % | 45.4 % | 40.8 % | 4.5 % | +0.150 | -0.196 [-0.305 to -0.091] | -0.381 |
| C1 k1.0 a-reclaim ii | held-out | 151 | 134 | 42.4 % [35-50] | 46.2 % | 42.7 % | 53.6 % | 4.0 % | -0.118 | -0.461 [-0.617 to -0.294] | -0.414 |
| C1 k1.0 b-trend i | dev | 675 | 675 | 52.4 % [49-56] | 46.7 % | 45.8 % | 42.7 % | 4.9 % | +0.103 | -0.265 [-0.340 to -0.194] | -0.387 |
| C1 k1.0 b-trend i | held-out | 209 | 209 | 50.7 % [44-57] | 47.3 % | 44.1 % | 44.0 % | 5.3 % | +0.078 | -0.280 [-0.414 to -0.143] | -0.407 |
| C1 k1.0 b-trend ii | dev | 844 | 675 | 50.9 % [48-54] | 45.8 % | 45.6 % | 41.9 % | 7.1 % | +0.094 | -0.284 [-0.356 to -0.213] | -0.384 |
| C1 k1.0 b-trend ii | held-out | 261 | 209 | 49.0 % [43-55] | 46.3 % | 43.4 % | 44.8 % | 6.1 % | +0.047 | -0.311 [-0.434 to -0.188] | -0.409 |
| C1 k1.5 a-reclaim i | dev | 127 | 127 | 52.8 % [44-61] | 45.3 % | 44.8 % | 42.5 % | 4.7 % | +0.114 | -0.229 [-0.396 to -0.058] | -0.384 |
| C1 k1.5 a-reclaim i | held-out | 66 | 66 | 40.9 % [30-53] | 46.7 % | 43.4 % | 53.0 % | 6.1 % | -0.121 | -0.456 [-0.701 to -0.207] | -0.413 |
| C1 k1.5 a-reclaim ii | dev | 127 | 127 | 52.8 % [44-61] | 45.3 % | 44.8 % | 42.5 % | 4.7 % | +0.114 | -0.229 [-0.396 to -0.058] | -0.384 |
| C1 k1.5 a-reclaim ii | held-out | 72 | 66 | 40.3 % [30-52] | 46.6 % | 43.1 % | 54.2 % | 5.6 % | -0.139 | -0.471 [-0.707 to -0.217] | -0.413 |
| C1 k1.5 b-trend i | dev | 246 | 246 | 57.7 % [52-64] | 47.7 % | 44.7 % | 39.4 % | 2.8 % | +0.179 | -0.186 [-0.308 to -0.062] | -0.399 |
| C1 k1.5 b-trend i | held-out | 88 | 88 | 54.5 % [44-64] | 47.3 % | 43.7 % | 40.9 % | 4.5 % | +0.145 | -0.203 [-0.407 to +0.020] | -0.416 |
| C1 k1.5 b-trend ii | dev | 259 | 246 | 57.5 % [51-63] | 47.5 % | 44.7 % | 39.0 % | 3.5 % | +0.182 | -0.185 [-0.304 to -0.061] | -0.398 |
| C1 k1.5 b-trend ii | held-out | 95 | 88 | 55.8 % [46-65] | 47.0 % | 43.6 % | 40.0 % | 4.2 % | +0.165 | -0.183 [-0.390 to +0.031] | -0.416 |
| C2 ST10x3 i | dev | 889 | 889 | 48.8 % [46-52] | 47.0 % | 46.3 % | 46.8 % | 4.4 % | +0.022 | -0.331 [-0.396 to -0.270] | -0.381 |
| C2 ST10x3 i | held-out | 259 | 259 | 47.1 % [41-53] | 46.1 % | 43.4 % | 44.8 % | 8.1 % | +0.027 | -0.324 [-0.449 to -0.208] | -0.410 |
| C2 ST10x3 ii | dev | 1027 | 889 | 47.6 % [45-51] | 46.4 % | 46.3 % | 46.3 % | 6.1 % | +0.014 | -0.343 [-0.403 to -0.283] | -0.380 |
| C2 ST10x3 ii | held-out | 302 | 259 | 47.7 % [42-53] | 45.7 % | 42.8 % | 43.4 % | 8.9 % | +0.046 | -0.308 [-0.420 to -0.206] | -0.416 |
| C2 ST7x3 i | dev | 885 | 885 | 48.0 % [45-51] | 46.6 % | 46.1 % | 47.0 % | 5.0 % | +0.013 | -0.339 [-0.404 to -0.272] | -0.382 |
| C2 ST7x3 i | held-out | 271 | 271 | 44.6 % [39-51] | 46.0 % | 43.4 % | 46.1 % | 9.2 % | -0.008 | -0.358 [-0.472 to -0.244] | -0.413 |
| C2 ST7x3 ii | dev | 1025 | 885 | 47.6 % [45-51] | 46.1 % | 46.1 % | 46.2 % | 6.1 % | +0.015 | -0.343 [-0.403 to -0.281] | -0.381 |
| C2 ST7x3 ii | held-out | 311 | 271 | 44.7 % [39-50] | 45.4 % | 42.8 % | 45.7 % | 9.6 % | -0.001 | -0.356 [-0.461 to -0.245] | -0.419 |

#### Underlying, stop 1 ATR, T1 1.5 ATR (exit by the session exit time)

| Variant | Part | n | Sessions | T1 before stop [95 %] | Random walk (timed) | Every-bar baseline (slot-matched) | Stop first | Time exit | Gross R | Net R (futures cost) [session 95 %] | Baseline net R |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 k1.0 a-reclaim i | dev | 314 | 314 | 36.9 % [32-42] | 33.2 % | 32.6 % | 50.0 % | 13.1 % | +0.110 | -0.236 [-0.366 to -0.101] | -0.372 |
| C1 k1.0 a-reclaim i | held-out | 134 | 134 | 32.8 % [26-41] | 34.1 % | 31.0 % | 57.5 % | 9.7 % | -0.062 | -0.407 [-0.593 to -0.209] | -0.411 |
| C1 k1.0 a-reclaim ii | dev | 331 | 314 | 37.5 % [32-43] | 32.9 % | 32.4 % | 49.2 % | 13.3 % | +0.126 | -0.221 [-0.347 to -0.088] | -0.372 |
| C1 k1.0 a-reclaim ii | held-out | 151 | 134 | 32.5 % [26-40] | 33.5 % | 30.0 % | 58.3 % | 9.3 % | -0.082 | -0.425 [-0.609 to -0.227] | -0.415 |
| C1 k1.0 b-trend i | dev | 675 | 675 | 38.7 % [35-42] | 34.3 % | 33.6 % | 50.8 % | 10.5 % | +0.113 | -0.256 [-0.349 to -0.162] | -0.379 |
| C1 k1.0 b-trend i | held-out | 209 | 209 | 41.1 % [35-48] | 34.9 % | 32.2 % | 47.8 % | 11.0 % | +0.164 | -0.193 [-0.349 to -0.027] | -0.402 |
| C1 k1.0 b-trend ii | dev | 844 | 675 | 38.2 % [35-42] | 33.0 % | 33.0 % | 48.9 % | 12.9 % | +0.122 | -0.256 [-0.342 to -0.168] | -0.375 |
| C1 k1.0 b-trend ii | held-out | 261 | 209 | 39.5 % [34-46] | 33.7 % | 31.0 % | 48.7 % | 11.9 % | +0.128 | -0.230 [-0.374 to -0.077] | -0.407 |
| C1 k1.5 a-reclaim i | dev | 127 | 127 | 38.6 % [31-47] | 32.3 % | 31.9 % | 51.2 % | 10.2 % | +0.101 | -0.241 [-0.445 to -0.025] | -0.375 |
| C1 k1.5 a-reclaim i | held-out | 66 | 66 | 31.8 % [22-44] | 34.8 % | 31.4 % | 59.1 % | 9.1 % | -0.107 | -0.443 [-0.716 to -0.154] | -0.410 |
| C1 k1.5 a-reclaim ii | dev | 127 | 127 | 38.6 % [31-47] | 32.3 % | 31.9 % | 51.2 % | 10.2 % | +0.101 | -0.241 [-0.445 to -0.025] | -0.375 |
| C1 k1.5 a-reclaim ii | held-out | 72 | 66 | 31.9 % [22-43] | 34.5 % | 30.9 % | 59.7 % | 8.3 % | -0.112 | -0.444 [-0.714 to -0.158] | -0.412 |
| C1 k1.5 b-trend i | dev | 246 | 246 | 45.5 % [39-52] | 35.3 % | 32.9 % | 47.2 % | 7.3 % | +0.231 | -0.134 [-0.289 to +0.024] | -0.393 |
| C1 k1.5 b-trend i | held-out | 88 | 88 | 45.5 % [36-56] | 35.0 % | 32.0 % | 46.6 % | 8.0 % | +0.252 | -0.096 [-0.345 to +0.166] | -0.411 |
| C1 k1.5 b-trend ii | dev | 259 | 246 | 45.6 % [40-52] | 35.0 % | 32.8 % | 46.3 % | 8.1 % | +0.243 | -0.124 [-0.278 to +0.032] | -0.392 |
| C1 k1.5 b-trend ii | held-out | 95 | 88 | 46.3 % [37-56] | 34.6 % | 31.7 % | 45.3 % | 8.4 % | +0.274 | -0.074 [-0.320 to +0.186] | -0.413 |
| C2 ST10x3 i | dev | 889 | 889 | 37.6 % [34-41] | 34.2 % | 33.8 % | 52.2 % | 10.2 % | +0.071 | -0.281 [-0.363 to -0.204] | -0.374 |
| C2 ST10x3 i | held-out | 259 | 259 | 33.2 % [28-39] | 33.5 % | 30.9 % | 53.3 % | 13.5 % | -0.004 | -0.355 [-0.493 to -0.225] | -0.411 |
| C2 ST10x3 ii | dev | 1027 | 889 | 36.3 % [33-39] | 33.4 % | 33.5 % | 51.7 % | 12.0 % | +0.059 | -0.298 [-0.373 to -0.225] | -0.373 |
| C2 ST10x3 ii | held-out | 302 | 259 | 33.4 % [28-39] | 32.8 % | 30.0 % | 51.7 % | 14.9 % | +0.010 | -0.344 [-0.472 to -0.224] | -0.419 |
| C2 ST7x3 i | dev | 885 | 885 | 35.7 % [33-39] | 33.8 % | 33.5 % | 52.5 % | 11.8 % | +0.045 | -0.307 [-0.383 to -0.230] | -0.375 |
| C2 ST7x3 i | held-out | 271 | 271 | 31.0 % [26-37] | 33.1 % | 30.7 % | 55.0 % | 14.0 % | -0.056 | -0.406 [-0.539 to -0.270] | -0.416 |
| C2 ST7x3 ii | dev | 1025 | 885 | 34.6 % [32-38] | 33.0 % | 33.2 % | 51.8 % | 13.6 % | +0.042 | -0.316 [-0.389 to -0.243] | -0.373 |
| C2 ST7x3 ii | held-out | 311 | 271 | 31.2 % [26-36] | 32.3 % | 29.9 % | 53.7 % | 15.1 % | -0.042 | -0.396 [-0.519 to -0.270] | -0.422 |

#### Underlying forward moves (ATR15 units; baseline = every-bar mean at the same entry slots)

| Variant | Part | +15 min mean (base) | +15 % up | +30 min mean (base) | +30 % up | +60 min mean (base) | +60 % up | Close mean (base) | Close % up | MFE median | MAE median |
|---|---|---|---|---|---|---|---|---|---|---|---|
| C1 k1.0 a-reclaim i | dev | -0.008 (-0.019) | 51 % | +0.108 (-0.025) | 55 % | -0.007 (-0.045) | 52 % | +0.060 (-0.084) | 54 % | 1.32 | 1.16 |
| C1 k1.0 a-reclaim i | held-out | -0.037 (-0.014) | 47 % | +0.013 (-0.026) | 49 % | -0.085 (-0.040) | 52 % | -0.255 (-0.159) | 49 % | 1.29 | 1.58 |
| C1 k1.0 a-reclaim ii | dev | -0.010 (-0.018) | 50 % | +0.099 (-0.024) | 54 % | +0.031 (-0.044) | 52 % | +0.110 (-0.081) | 55 % | 1.34 | 1.11 |
| C1 k1.0 a-reclaim ii | held-out | -0.035 (-0.014) | 46 % | -0.011 (-0.026) | 48 % | -0.129 (-0.040) | 51 % | -0.287 (-0.154) | 47 % | 1.19 | 1.48 |
| C1 k1.0 b-trend i | dev | +0.033 (-0.024) | 53 % | +0.100 (-0.033) | 56 % | +0.082 (-0.052) | 55 % | +0.076 (-0.106) | 55 % | 1.40 | 1.22 |
| C1 k1.0 b-trend i | held-out | +0.063 (-0.016) | 56 % | +0.055 (-0.027) | 49 % | +0.093 (-0.042) | 55 % | +0.065 (-0.166) | 51 % | 1.56 | 1.41 |
| C1 k1.0 b-trend ii | dev | +0.028 (-0.021) | 52 % | +0.100 (-0.028) | 55 % | +0.111 (-0.048) | 56 % | +0.113 (-0.092) | 54 % | 1.35 | 1.15 |
| C1 k1.0 b-trend ii | held-out | +0.033 (-0.014) | 54 % | +0.031 (-0.026) | 48 % | +0.057 (-0.041) | 53 % | +0.075 (-0.160) | 50 % | 1.48 | 1.32 |
| C1 k1.5 a-reclaim i | dev | +0.066 (-0.021) | 53 % | +0.156 (-0.026) | 58 % | +0.123 (-0.048) | 51 % | -0.004 (-0.087) | 54 % | 1.38 | 1.28 |
| C1 k1.5 a-reclaim i | held-out | -0.017 (-0.017) | 53 % | -0.028 (-0.027) | 48 % | -0.138 (-0.044) | 52 % | -0.409 (-0.165) | 47 % | 1.41 | 1.79 |
| C1 k1.5 a-reclaim ii | dev | +0.066 (-0.021) | 53 % | +0.156 (-0.026) | 58 % | +0.123 (-0.048) | 51 % | -0.004 (-0.087) | 54 % | 1.38 | 1.28 |
| C1 k1.5 a-reclaim ii | held-out | -0.034 (-0.016) | 51 % | -0.038 (-0.026) | 47 % | -0.187 (-0.043) | 52 % | -0.421 (-0.162) | 47 % | 1.41 | 1.75 |
| C1 k1.5 b-trend i | dev | +0.068 (-0.033) | 54 % | +0.199 (-0.043) | 60 % | +0.250 (-0.065) | 56 % | +0.284 (-0.132) | 55 % | 1.63 | 1.35 |
| C1 k1.5 b-trend i | held-out | +0.049 (-0.018) | 56 % | +0.077 (-0.029) | 50 % | +0.121 (-0.045) | 55 % | +0.349 (-0.169) | 56 % | 1.95 | 1.45 |
| C1 k1.5 b-trend ii | dev | +0.070 (-0.032) | 54 % | +0.213 (-0.042) | 60 % | +0.261 (-0.064) | 57 % | +0.303 (-0.128) | 55 % | 1.63 | 1.28 |
| C1 k1.5 b-trend ii | held-out | +0.051 (-0.018) | 56 % | +0.114 (-0.029) | 52 % | +0.179 (-0.044) | 55 % | +0.502 (-0.168) | 57 % | 1.95 | 1.29 |
| C2 ST10x3 i | dev | +0.009 (-0.020) | 49 % | +0.039 (-0.028) | 51 % | +0.008 (-0.044) | 52 % | +0.004 (-0.093) | 53 % | 1.30 | 1.23 |
| C2 ST10x3 i | held-out | +0.021 (-0.013) | 51 % | -0.013 (-0.025) | 48 % | -0.091 (-0.039) | 51 % | -0.095 (-0.160) | 50 % | 1.29 | 1.34 |
| C2 ST10x3 ii | dev | +0.007 (-0.018) | 48 % | +0.043 (-0.025) | 51 % | +0.016 (-0.040) | 52 % | +0.018 (-0.085) | 53 % | 1.26 | 1.19 |
| C2 ST10x3 ii | held-out | +0.032 (-0.014) | 53 % | -0.012 (-0.026) | 48 % | -0.076 (-0.040) | 50 % | -0.042 (-0.155) | 51 % | 1.27 | 1.26 |
| C2 ST7x3 i | dev | -0.004 (-0.020) | 47 % | +0.028 (-0.028) | 52 % | +0.008 (-0.043) | 52 % | -0.046 (-0.091) | 52 % | 1.28 | 1.29 |
| C2 ST7x3 i | held-out | +0.000 (-0.014) | 48 % | -0.030 (-0.025) | 48 % | -0.166 (-0.042) | 47 % | -0.202 (-0.160) | 48 % | 1.23 | 1.40 |
| C2 ST7x3 ii | dev | -0.005 (-0.018) | 47 % | +0.028 (-0.024) | 52 % | +0.026 (-0.039) | 53 % | +0.000 (-0.083) | 53 % | 1.24 | 1.18 |
| C2 ST7x3 ii | held-out | -0.003 (-0.014) | 49 % | -0.043 (-0.025) | 48 % | -0.144 (-0.043) | 48 % | -0.161 (-0.156) | 49 % | 1.19 | 1.27 |

#### MODELLED ATM CE premium, net of costs (Rs per lot, current lot; exit at the underlying's exit)

| Variant | Part | n | T1 1 ATR: net Rs/lot [session 95 %] | win % | baseline Rs/lot | T1 1.5 ATR: net Rs/lot [session 95 %] | win % | baseline Rs/lot |
|---|---|---|---|---|---|---|---|---|
| C1 k1.0 a-reclaim i | dev | 314 | -13 [-134 to +110] | 57 % | -166 | -29 [-176 to +122] | 45 % | -150 |
| C1 k1.0 a-reclaim i | held-out | 134 | -316 [-575 to -46] | 45 % | -245 | -259 [-559 to +63] | 38 % | -224 |
| C1 k1.0 a-reclaim ii | dev | 331 | -4 [-123 to +109] | 57 % | -165 | -6 [-150 to +133] | 46 % | -149 |
| C1 k1.0 a-reclaim ii | held-out | 151 | -332 [-577 to -75] | 44 % | -245 | -269 [-565 to +50] | 37 % | -227 |
| C1 k1.0 b-trend i | dev | 675 | -36 [-113 to +36] | 55 % | -174 | -16 [-111 to +72] | 45 % | -158 |
| C1 k1.0 b-trend i | held-out | 209 | -41 [-246 to +175] | 54 % | -242 | +81 [-172 to +344] | 46 % | -217 |
| C1 k1.0 b-trend ii | dev | 844 | -54 [-126 to +14] | 54 % | -168 | -18 [-103 to +67] | 45 % | -152 |
| C1 k1.0 b-trend ii | held-out | 261 | -86 [-268 to +105] | 52 % | -244 | +37 [-195 to +281] | 45 % | -223 |
| C1 k1.5 a-reclaim i | dev | 127 | -65 [-257 to +131] | 56 % | -168 | -24 [-257 to +203] | 45 % | -152 |
| C1 k1.5 a-reclaim i | held-out | 66 | -267 [-656 to +134] | 44 % | -247 | -225 [-677 to +260] | 36 % | -224 |
| C1 k1.5 a-reclaim ii | dev | 127 | -65 [-257 to +131] | 56 % | -168 | -24 [-257 to +203] | 45 % | -152 |
| C1 k1.5 a-reclaim ii | held-out | 72 | -269 [-641 to +136] | 43 % | -245 | -195 [-654 to +288] | 36 % | -225 |
| C1 k1.5 b-trend i | dev | 246 | +20 [-97 to +144] | 59 % | -185 | +63 [-89 to +217] | 50 % | -169 |
| C1 k1.5 b-trend i | held-out | 88 | +131 [-185 to +493] | 57 % | -251 | +332 [-76 to +764] | 50 % | -226 |
| C1 k1.5 b-trend ii | dev | 259 | +27 [-89 to +144] | 59 % | -183 | +81 [-70 to +234] | 51 % | -167 |
| C1 k1.5 b-trend ii | held-out | 95 | +170 [-126 to +506] | 58 % | -252 | +376 [-17 to +805] | 51 % | -228 |
| C2 ST10x3 i | dev | 889 | -120 [-192 to -50] | 50 % | -167 | -45 [-136 to +44] | 43 % | -153 |
| C2 ST10x3 i | held-out | 259 | -139 [-333 to +51] | 50 % | -240 | -166 [-401 to +69] | 39 % | -224 |
| C2 ST10x3 ii | dev | 1027 | -123 [-190 to -58] | 50 % | -164 | -56 [-142 to +24] | 43 % | -150 |
| C2 ST10x3 ii | held-out | 302 | -117 [-299 to +53] | 51 % | -245 | -147 [-360 to +57] | 39 % | -230 |
| C2 ST7x3 i | dev | 885 | -127 [-197 to -54] | 50 % | -167 | -80 [-164 to +11] | 42 % | -152 |
| C2 ST7x3 i | held-out | 271 | -222 [-405 to -30] | 49 % | -243 | -289 [-503 to -55] | 38 % | -228 |
| C2 ST7x3 ii | dev | 1025 | -120 [-180 to -55] | 50 % | -164 | -78 [-158 to +6] | 42 % | -149 |
| C2 ST7x3 ii | held-out | 311 | -216 [-389 to -35] | 49 % | -247 | -274 [-482 to -64] | 39 % | -232 |

## 6. Random-walk comparison (primary variants, T1 = 1.0 ATR)

| Condition | Part | n | T1 before stop [95 %] | Timed random walk | Lower bound above it? | Every-bar (slot-matched) | Gross R |
|---|---|---|---|---|---|---|---|
| C1 primary | dev | 844 | 50.9 % [47.6-54.3] | 45.8 % | yes | 45.6 % | +0.094 |
| C1 primary | held-out | 261 | 49.0 % [43.0-55.1] | 46.3 % | **no** | 43.4 % | +0.047 |
| C2 primary | dev | 1,027 | 47.6 % [44.6-50.7] | 46.4 % | no | 46.3 % | +0.014 |
| C2 primary | held-out | 302 | 47.7 % [42.1-53.3] | 45.7 % | **no** | 42.8 % | +0.046 |

The every-bar baseline's gross R is about 0 (its net R of -0.36 / -0.41 is almost all cost).

## 7. Premium net of costs (MODELLED ATM CE, Rs per lot)

| Condition | Part | T1 1 ATR: net [95 %] | Every-bar | T1 1.5 ATR: net [95 %] | Every-bar |
|---|---|---|---|---|---|
| C1 primary | dev | -54 [-126 to +14] | -168 | -18 [-103 to +67] | -152 |
| C1 primary | held-out | -86 [-268 to +105] | -244 | +37 [-195 to +281] | -223 |
| C2 primary | dev | -123 [-190 to -58] | -164 | -56 [-142 to +24] | -150 |
| C2 primary | held-out | -117 [-299 to +53] | -245 | -147 [-360 to +57] | -230 |

Both conditions lose less than a random entry, but neither makes money with confidence. The premium layer is
MODELLED: it uses a constant IV and cannot show IV crush or expansion. Its absolute level is uncalibrated; only the
comparison with the baseline is meaningful.

## 8. Market context at the trigger

**Read this first.** There are 13 dimensions with 3-5 buckets each, for two conditions: about 100 cells. At a 5 %
level, about 5 cells will look "significant" by chance alone. Every bucket shows its n. Buckets with n below about 100
(and held-out n below about 30) are anecdotes. The "every-bar" columns show what a random entry in the **same
bucket** did, which removes effects that belong to the bucket and not to the signal. The trend/range day type is
known only after the close (HINDSIGHT) and cannot be used to trade.

What stands out, all as **hypotheses to test, not rules**:

1. **C1 has no timing skill within a day type.**
   - On trend-up days, C1 reaches T1 67.7 % of the time; random entries manage 70.6 %.
   - On range days it is 43.9 % vs 46.2 %. On trend-down days it is 17.6 % vs 27.3 %.
   - C1's small overall lift comes from firing more often on days that turn out to be up-trend days. It does not come
     from better entries within the day.
   - C2 shows the same pattern (69.8 % vs 70.6 %; 43.4 % vs 46.2 %; 16.5 % vs 27.3 %).
   - So both conditions are, at best, weak "today may trend up" detectors. On a down day they do worse than random.
2. **C1 below the opening range or below the TWAP does worse.**
   - Below the OR low: 34.7 % (n = 49) vs 44.7 % for random entries.
   - Below or at the TWAP: 41.8 % (n = 55).
   - Above the OR high: 53.6 % (n = 576) vs 49.2 %.
   - C2 shows the same: 28.0 % below the OR low (n = 75), 50.1 % above the OR high.
   - Hypothesis: take these signals only above the opening-range high. This is plausible as a trend-day filter, but
     it was found here, so it needs fresh data.
3. **C1 and the time of day.**
   - The 09:30-10:30 window: 54.0 % (n = 430) vs 47.0 % random; held-out 52.5 % (n = 120).
   - Mid-day 10:30-12:30 shows no lift (48.2 % vs 48.6 %).
   - For C2 the order is reversed: mid-day is best (55.3 %, n = 244), the afternoon worst (43.1 %, n = 634).
   - The two disagree, which points to noise.
4. **C1 on expiry days**: 51.9 % (n = 206) vs 43.6 % random; held-out 54.8 % (n = 62). There is no such effect for
   C2. Hypothesis only. Expiry days come from the backtest's modelled calendar (weekday rule; holiday shifts only
   for verified years).
5. **ADX for C1 is not monotonic.**
   - Below 20: 56.6 % (n = 311). 25-40: 41.7 % (n = 417). 40 and above: 55.6 % (n = 151).
   - A U-shape without a mechanism is the typical look of noise. Do not filter on it.
6. **C1 and how far the day had already run.**
   - 0.5-1 daily ATR above the open: 55.9 % (n = 179).
   - Above 1 ATR: 73.9 % (n = 23, too few).
   - Below the open: 41.5 % (n = 188).
   - Momentum days again, the same effect as point 1.
7. **The ATR regime.** C1 does better in the high-volatility third (53.4 % vs 46.7 % random, n = 363; held-out 55.9 %,
   n = 118). Net R also hurts less there, because costs are a smaller share of a wider ATR.
8. **Distance from the EMA (C1).** Most C1 signals are already 2 or more ATR above the EMA (744 of 1,105), because a
   big candle closing above a rising EMA is usually far from it. No bucket stands out reliably.
9. **PCR** cannot be judged: there are only 5 recorded sessions and 1-3 signals.

## 9. Suggested next variants (for the user to choose; each must be pre-declared and tested on NEW sessions)

The held-out period (10 Apr 2024 - 8 Oct 2026) has now been looked at. Confirmation therefore has to come from
sessions after 9 Oct 2026 (forward SHADOW record), or from another instrument used as an out-of-sample check
(BANKNIFTY 5-minute, 10 years in the same cache).

1. **C1-big:** k = 1.5 with a rising EMA as a new pre-declared primary. Forward-test it in SHADOW and check it on
   BANKNIFTY history. This was the best variant here, so it is the most likely to be a chance finding; test it
   before trusting it.
2. **Opening-range filter:** C1 or C2 only when the entry is above the first-15-minute high (context point 2).
3. **Wider exits for the cost problem:** stop 1.5 ATR, T1 2-3 ATR, or hold to the 15:15 exit. At a 1-ATR(15m) stop,
   costs take about 0.37 R on futures before any edge, which no weak signal can pay.
4. **C1 AND C2 together** (a big green candle above a rising EMA while both Supertrends are green). This gives fewer,
   possibly cleaner signals.
5. **The bearish mirrors** (big red candle below a falling EMA; both Supertrends red) as PE ideas. Not tested here.
6. **1-minute exit resolution** for the 2-year 1-minute window, to measure how much the 5-minute stop_first rule
   understates hit rates. The judgement must stay on one resolution.
7. Do **not** pursue: the C1 EMA reclaim (a), Supertrend (7, 3), ADX buckets or day-of-week filters. They failed on
   held-out data or look like noise.

## 10. Reproduce

```
# WSL, read-only cache, one process
export MIA_BACKTEST_DATA_DIR=/opt/marketmind/mia/replay_lab/data
cd mia && nice -n 10 /opt/mia/.venv/bin/python -m replay_lab.tools.user_conditions_study split
nice -n 10 /opt/mia/.venv/bin/python -m replay_lab.tools.user_conditions_study run --json r.json --md tables.md
/opt/mia/.venv/bin/python -m pytest -q -p no:cacheprovider orchestrator/tests/test_user_conditions_study.py
```

Files:
- Tool: `core/replay_lab/tools/user_conditions_study.py`.
- Tests: `core/orchestrator/tests/test_user_conditions_study.py`. They hand-check EMA, RSI, ATR and Supertrend, check
  stop_first and gap fills, check that the 15-minute state comes only from closed bars, check that entries are the
  next open inside the repo window, and check that rewriting future bars never changes a past signal.
- Reused code: `market_schedule` (windows, expiry instant, sessions to expiry), `replay_lab.splits`,
  `replay_lab.backtest.data.Cache`, `engine.modelled_expiries` / `realised_vol` / `nice_step` / `equity_costs`,
  `outcomes.costs_for`, and from T-557 `target_exit_study.no_skill_rate_timed` / `wilson` / `_bootstrap`.

## Appendix: full context tables (primary variants)

#### Context: C1 k1.0 b-trend ii (primary C1) (all sessions; T1 = 1 ATR; baseline = every-bar entries in the same bucket)


**time of day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 09:30-10:30 | 430 | 54.0 % | 47.0 % | -0.260 | -0.370 | +0.055 | 120 | 52.5 % |
| 10:30-12:30 | 193 | 48.2 % | 48.6 % | -0.378 | -0.353 | -0.081 | 69 | 44.9 % |
| 12:30-14:45 | 482 | 48.3 % | 44.3 % | -0.282 | -0.396 | +0.226 | 72 | 47.2 % |

**gap**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| +0.1 to +0.5 % | 532 | 50.0 % | 47.3 % | -0.323 | -0.391 | +0.107 | 110 | 50.0 % |
| -0.1 to +0.1 % | 230 | 54.8 % | 46.6 % | -0.269 | -0.427 | +0.102 | 66 | 57.6 % |
| -0.5 to -0.1 % | 137 | 42.3 % | 44.0 % | -0.410 | -0.431 | -0.162 | 46 | 34.8 % |
| < -0.5 % | 38 | 50.0 % | 45.9 % | -0.193 | -0.280 | +0.467 | 7 | 28.6 % |
| >= +0.5 % | 168 | 53.0 % | 46.7 % | -0.141 | -0.262 | +0.189 | 32 | 53.1 % |

**vs TWAP (VWAP proxy)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above | 1050 | 51.0 % | 47.7 % | -0.281 | -0.344 | +0.106 | 254 | 50.0 % |
| at/below | 55 | 41.8 % | 45.1 % | -0.469 | -0.407 | -0.078 | 7 | 14.3 % |

**vs previous day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above PDH | 706 | 51.3 % | 47.1 % | -0.267 | -0.362 | +0.162 | 163 | 54.0 % |
| below PDL | 1 | 0.0 % | 44.3 % | -1.541 | -0.412 | - | 0 | - |
| inside | 398 | 49.2 % | 47.0 % | -0.328 | -0.366 | -0.016 | 98 | 40.8 % |

**vs opening range (first 15 min)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above OR high | 576 | 53.6 % | 49.2 % | -0.205 | -0.310 | +0.233 | 151 | 50.3 % |
| below OR low | 49 | 34.7 % | 44.7 % | -0.588 | -0.413 | +0.016 | 8 | 37.5 % |
| inside OR | 480 | 48.3 % | 45.7 % | -0.362 | -0.393 | -0.046 | 102 | 48.0 % |

**RSI(14, 15m)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 50-60 | 263 | 46.8 % | 46.8 % | -0.348 | -0.366 | +0.010 | 55 | 30.9 % |
| 60-70 | 462 | 50.2 % | 46.7 % | -0.294 | -0.373 | +0.039 | 121 | 53.7 % |
| < 50 | 13 | 46.2 % | 45.2 % | -0.431 | -0.394 | -0.068 | 2 | 0.0 % |
| >= 70 | 367 | 53.7 % | 50.0 % | -0.238 | -0.322 | +0.237 | 83 | 55.4 % |

**ADX(14, 15m)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 20-25 | 226 | 54.9 % | 46.8 % | -0.195 | -0.365 | +0.274 | 57 | 47.4 % |
| 25-40 | 417 | 41.7 % | 45.8 % | -0.440 | -0.390 | -0.046 | 95 | 38.9 % |
| < 20 | 311 | 56.6 % | 46.5 % | -0.185 | -0.377 | +0.080 | 78 | 56.4 % |
| >= 40 | 151 | 55.6 % | 47.5 % | -0.237 | -0.345 | +0.257 | 31 | 64.5 % |

**ATR regime (daily ATR % pctile, 1y)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| high third | 363 | 53.4 % | 46.7 % | -0.157 | -0.279 | +0.159 | 118 | 55.9 % |
| low third | 397 | 49.6 % | 47.4 % | -0.378 | -0.453 | +0.120 | 77 | 44.2 % |
| middle third | 345 | 48.4 % | 44.9 % | -0.330 | -0.397 | +0.007 | 66 | 42.4 % |

**day type (HINDSIGHT)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| range / mixed | 656 | 43.9 % | 46.2 % | -0.423 | -0.375 | -0.108 | 160 | 45.0 % |
| trend down | 68 | 17.6 % | 27.3 % | -1.014 | -0.782 | -1.047 | 11 | 18.2 % |
| trend up | 381 | 67.7 % | 70.6 % | +0.067 | +0.124 | +0.661 | 90 | 60.0 % |

**expiry day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| expiry day | 206 | 51.9 % | 43.6 % | -0.254 | -0.419 | +0.164 | 62 | 54.8 % |
| not expiry | 899 | 50.2 % | 47.0 % | -0.299 | -0.366 | +0.082 | 199 | 47.2 % |

**day of week**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| Fri | 224 | 50.4 % | 47.2 % | -0.280 | -0.346 | +0.077 | 56 | 44.6 % |
| Mon | 199 | 54.3 % | 46.6 % | -0.176 | -0.346 | +0.139 | 47 | 55.3 % |
| Sat | 1 | 0.0 % | 33.3 % | -1.370 | -0.565 | -0.540 | 0 | - |
| Thu | 250 | 48.8 % | 44.6 % | -0.341 | -0.421 | +0.023 | 65 | 49.2 % |
| Tue | 206 | 53.9 % | 46.6 % | -0.239 | -0.379 | +0.187 | 42 | 52.4 % |
| Wed | 225 | 46.2 % | 47.2 % | -0.387 | -0.380 | +0.085 | 51 | 45.1 % |

**distance from EMA44 (ATR15)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 0-0.5 | 13 | 23.1 % | 47.4 % | -0.879 | -0.354 | -0.289 | 3 | 0.0 % |
| 0.5-1 | 78 | 52.6 % | 46.6 % | -0.244 | -0.378 | +0.100 | 20 | 50.0 % |
| 1-2 | 270 | 51.1 % | 47.9 % | -0.256 | -0.350 | +0.013 | 71 | 39.4 % |
| >= 2 | 744 | 50.5 % | 47.6 % | -0.297 | -0.367 | +0.134 | 167 | 53.9 % |

**run from open (daily ATR)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| -0.5-0 | 188 | 41.5 % | 45.4 % | -0.503 | -0.409 | -0.107 | 34 | 44.1 % |
| 0-0.5 | 710 | 50.7 % | 48.0 % | -0.291 | -0.342 | +0.083 | 171 | 49.1 % |
| 0.5-1 | 179 | 55.9 % | 48.9 % | -0.150 | -0.316 | +0.321 | 44 | 47.7 % |
| < -0.5 | 5 | 60.0 % | 43.3 % | -0.034 | -0.415 | +0.605 | 2 | 0.0 % |
| >= 1 | 23 | 73.9 % | 53.1 % | +0.307 | -0.055 | +0.467 | 10 | 80.0 % |

**PCR (insight archive)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 0.8-1.0 | 1 | 0.0 % | 33.3 % | -1.322 | -0.493 | -0.356 | 1 | 0.0 % |
| not recorded | 1104 | 50.5 % | 46.4 % | -0.289 | -0.375 | +0.098 | 260 | 49.2 % |

#### Context: C2 ST10x3 ii (primary C2) (all sessions; T1 = 1 ATR; baseline = every-bar entries in the same bucket)


**time of day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 09:30-10:30 | 451 | 49.9 % | 47.0 % | -0.306 | -0.370 | -0.066 | 115 | 45.2 % |
| 10:30-12:30 | 244 | 55.3 % | 48.6 % | -0.201 | -0.353 | +0.150 | 71 | 54.9 % |
| 12:30-14:45 | 634 | 43.1 % | 44.3 % | -0.407 | -0.396 | -0.023 | 116 | 45.7 % |

**gap**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| +0.1 to +0.5 % | 586 | 46.9 % | 47.3 % | -0.373 | -0.391 | +0.016 | 113 | 46.9 % |
| -0.1 to +0.1 % | 233 | 51.1 % | 46.6 % | -0.343 | -0.427 | +0.054 | 77 | 53.2 % |
| -0.5 to -0.1 % | 173 | 45.1 % | 44.0 % | -0.433 | -0.431 | -0.258 | 55 | 49.1 % |
| < -0.5 % | 82 | 48.8 % | 45.9 % | -0.193 | -0.280 | +0.082 | 18 | 38.9 % |
| >= +0.5 % | 255 | 47.5 % | 46.7 % | -0.218 | -0.262 | +0.033 | 39 | 41.0 % |

**vs TWAP (VWAP proxy)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above | 1224 | 48.1 % | 47.7 % | -0.325 | -0.344 | +0.018 | 282 | 48.6 % |
| at/below | 105 | 41.9 % | 45.1 % | -0.450 | -0.407 | -0.263 | 20 | 35.0 % |

**vs previous day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above PDH | 471 | 46.7 % | 47.1 % | -0.357 | -0.362 | +0.071 | 95 | 47.4 % |
| below PDL | 42 | 47.6 % | 44.3 % | -0.290 | -0.412 | -0.101 | 9 | 55.6 % |
| inside | 816 | 48.2 % | 47.0 % | -0.324 | -0.366 | -0.043 | 198 | 47.5 % |

**vs opening range (first 15 min)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| above OR high | 621 | 50.1 % | 49.2 % | -0.284 | -0.310 | +0.067 | 158 | 50.0 % |
| below OR low | 75 | 28.0 % | 44.7 % | -0.696 | -0.413 | -0.282 | 12 | 33.3 % |
| inside OR | 633 | 47.6 % | 45.7 % | -0.341 | -0.393 | -0.042 | 132 | 46.2 % |

**RSI(14, 15m)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 50-60 | 602 | 45.2 % | 46.8 % | -0.371 | -0.366 | -0.046 | 143 | 43.4 % |
| 60-70 | 585 | 50.9 % | 46.7 % | -0.291 | -0.373 | +0.040 | 130 | 50.8 % |
| < 50 | 76 | 38.2 % | 45.2 % | -0.453 | -0.394 | -0.169 | 15 | 60.0 % |
| >= 70 | 66 | 51.5 % | 50.0 % | -0.253 | -0.322 | +0.157 | 14 | 50.0 % |

**ADX(14, 15m)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 20-25 | 287 | 44.9 % | 46.8 % | -0.402 | -0.365 | -0.006 | 59 | 47.5 % |
| 25-40 | 435 | 46.4 % | 45.8 % | -0.362 | -0.390 | -0.023 | 99 | 40.4 % |
| < 20 | 481 | 51.1 % | 46.5 % | -0.261 | -0.377 | +0.033 | 114 | 53.5 % |
| >= 40 | 126 | 44.4 % | 47.5 % | -0.368 | -0.345 | -0.081 | 30 | 50.0 % |

**ATR regime (daily ATR % pctile, 1y)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| high third | 498 | 48.8 % | 46.7 % | -0.235 | -0.279 | +0.037 | 149 | 45.6 % |
| low third | 467 | 48.2 % | 47.4 % | -0.404 | -0.453 | -0.035 | 92 | 51.1 % |
| middle third | 364 | 45.3 % | 44.9 % | -0.381 | -0.397 | -0.022 | 61 | 47.5 % |

**day type (HINDSIGHT)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| range / mixed | 861 | 43.4 % | 46.2 % | -0.414 | -0.375 | -0.113 | 201 | 46.8 % |
| trend down | 127 | 16.5 % | 27.3 % | -1.015 | -0.782 | -1.126 | 20 | 20.0 % |
| trend up | 341 | 69.8 % | 70.6 % | +0.120 | +0.124 | +0.676 | 81 | 56.8 % |

**expiry day**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| expiry day | 218 | 44.5 % | 43.6 % | -0.409 | -0.419 | -0.095 | 61 | 44.3 % |
| not expiry | 1111 | 48.2 % | 47.0 % | -0.320 | -0.366 | +0.013 | 241 | 48.5 % |

**day of week**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| Fri | 250 | 45.6 % | 47.2 % | -0.338 | -0.346 | -0.066 | 60 | 43.3 % |
| Mon | 248 | 53.2 % | 46.6 % | -0.184 | -0.346 | +0.192 | 62 | 53.2 % |
| Sat | 1 | 0.0 % | 33.3 % | -1.370 | -0.565 | -0.540 | 0 | - |
| Sun | 1 | 100.0 % | 39.1 % | +0.702 | -0.442 | +0.338 | 1 | 100.0 % |
| Thu | 270 | 45.2 % | 44.6 % | -0.430 | -0.421 | -0.062 | 63 | 47.6 % |
| Tue | 295 | 47.5 % | 46.6 % | -0.349 | -0.379 | -0.033 | 55 | 43.6 % |
| Wed | 264 | 47.0 % | 47.2 % | -0.360 | -0.380 | -0.037 | 61 | 49.2 % |

**distance from EMA44 (ATR15)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 0-0.5 | 115 | 45.2 % | 47.4 % | -0.356 | -0.354 | -0.124 | 29 | 58.6 % |
| 0.5-1 | 149 | 48.3 % | 46.6 % | -0.283 | -0.378 | +0.148 | 39 | 35.9 % |
| 1-2 | 383 | 50.1 % | 47.9 % | -0.280 | -0.350 | +0.067 | 85 | 51.8 % |
| < 0 | 156 | 43.6 % | 45.1 % | -0.369 | -0.389 | -0.297 | 38 | 55.3 % |
| >= 2 | 526 | 47.3 % | 47.6 % | -0.375 | -0.367 | +0.015 | 111 | 43.2 % |

**run from open (daily ATR)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| -0.5-0 | 331 | 45.0 % | 45.4 % | -0.408 | -0.409 | -0.126 | 65 | 44.6 % |
| 0-0.5 | 822 | 49.1 % | 48.0 % | -0.304 | -0.342 | +0.042 | 177 | 48.0 % |
| 0.5-1 | 147 | 46.9 % | 48.9 % | -0.335 | -0.316 | +0.001 | 55 | 49.1 % |
| < -0.5 | 16 | 25.0 % | 43.3 % | -0.730 | -0.415 | -0.520 | 3 | 66.7 % |
| >= 1 | 13 | 53.8 % | 53.1 % | +0.078 | -0.055 | +0.629 | 2 | 50.0 % |

**PCR (insight archive)**

| Bucket | n | T1 before stop | Every-bar T1 (bucket) | Net R | Every-bar net R (bucket) | +60 min mean ATR | held-out n | held-out T1 |
|---|---|---|---|---|---|---|---|---|
| 0.8-1.0 | 1 | 0.0 % | 33.3 % | -1.250 | -0.493 | -0.082 | 1 | 0.0 % |
| < 0.8 | 2 | 50.0 % | 22.7 % | -0.226 | -0.750 | +0.784 | 1 | 0.0 % |
| not recorded | 1326 | 47.7 % | 46.4 % | -0.334 | -0.375 | -0.006 | 300 | 48.0 % |
