# T-633: Custom live condition scanner for NIFTY. Catalogue, rule schema and build plan (RESEARCH ONLY)

Claude quant research agent, 9 Oct 2026 (after the close). Ticket **T-633** (`docs/BOARD.md`). **Nothing was built,
changed or committed.** This is a menu for the user to choose from. MarketMind stays decision support only: a rule
match is an **advisory alert written by the user**. It never approves or sizes a trade, and it never places,
modifies or cancels an order.

> **The request (user, 9 Oct 2026).** During the live session the system should keep watching NIFTY (other
> instruments later) and alert the user the moment *his own* conditions are met. The values must be adjustable. His
> two samples ("just samples"):
> 1. "44 EMA + a big green 15-minute candle"
> 2. "Supertrend green on both the 5-minute and the 15-minute candles"

**How to read the labels.**
- **user value**: a number the user chooses. No source sets it.
- **to calibrate**: a starting value that only a replay can justify.
- **[S#]**: a source in §10, with its URL and the date it was read. Every web source was read on 9 Oct 2026.
- **Evidence grades**:
  - **A**: peer-reviewed or exchange primary source.
  - **B**: a recognised expert book, or broker or platform education.
  - **C**: practitioner consensus without published tests.
  - **D**: folklore. No source was found, or the published tests are negative.

---

## 0. Top findings (read this if nothing else)

1. **Most of the engine already exists.** The signal engine (`core/signal_engine`) runs one Kite WebSocket feed
   (`ws.mode: full`).
   - It builds 1-minute bars from ticks, then 5m, 15m and 60m bars from **closed** 1m bars only (`bars.py`).
   - It already keeps EMA 9/21/44/200, Wilder RSI 14, Wilder ATR 14 and a 20-bar volume average live, for each symbol
     and timeframe (`indicators.py`, `IndicatorSeries`).
   - **Supertrend exists, but not in the live engine.** `core/orchestrator/indicators.py` has
     `supertrend_series(period=7, multiplier=3.0)`. The Orchestrator NIFTY pipeline computes it on closed **5m and
     15m** NIFTY candles every cycle. The values 7 and 3 are hard-coded in `compute_snapshot` and are not read from
     `config/indicators.yaml`.

   The user's sample 2 therefore needs no new maths. It needs a configurable Supertrend inside the streaming engine,
   plus a rule evaluator.
2. **A generic rule evaluator does not exist yet.** The live rule (`signal_engine/rules.py`) is one hard-coded
   family: the 44/200 EMA pullback, observe-only. It already contains an objective "big candle"
   (`big_candle: body_atr_min 0.8, body_to_range_min 0.55, close_in_range_min 0.70, close_beyond_ema_atr 0.25`, all
   UNCALIBRATED). That is a ready template for the user's sample 1.
3. **The one hard data limit is index volume.** NIFTY index ticks carry **no volume** (Kite WebSocket docs [S1]).
   - Any volume, OBV or VWAP condition on NIFTY must use **NIFTY futures**, as the engine already does with
     `index_volume_from: FUT`. It must be labelled "futures volume".
   - VWAP is deliberately not applied to the index (T-364 / D-002).
   - Historical intraday futures data exists only for **live** contracts. `continuous=1` returns day candles only
     [S2]. A futures-volume condition can therefore be replayed over only about the last 2-3 months of intraday data.
4. **Session-clock trap.** Since **3 Aug 2026** the published NIFTY index trades continuously **09:15-15:15** and is
   then frozen until 15:35, while F&O trades to 15:40 (`config/session_schedule.yaml`, closing-auction era).
   - A NIFTY-spot 15m chart now has **24** candles a day, the last one 15:00-15:15. Before 3 Aug it had 25.
   - Any spot-based condition after 15:15 reads stale data. Rules must stop at 15:15 on spot.
5. **Values must match the user's own chart, or he will not trust the alerts.** Kite and other platforms can differ
   from our maths in three ways:
   - **Supertrend inputs**: our 7/3 versus the common 10/3 on TradingView-style platforms [S6]. Kite's chart default
     is not documented in any source found; Kite forum users report mismatches [S5].
   - **ATR smoothing**: Wilder versus SMA.
   - **EMA seeding**: SMA seed versus first value. This difference fades after about 3-4× the length.

   Phase 0 of the build plan is a **parity check**: our value next to his chart value on the same candles.
6. **Evidence check.** No peer-reviewed study shows these intraday rules make money on NIFTY. MarketMind's own replays
   are negative:
   - The repo's 44-EMA pullback family loses about **-0.55 R per trade after costs**, in 36 of 36 cells including the
     held-out period (`docs/reviews/2026-10/13-engine-validation.md`).
   - The staged ideas show **no edge over a random walk** on the underlying (`T-557-exit-study.md`).
   - The academic literature on technical rules says the same: after data-snooping control and costs, the edges
     mostly vanish [S20][S21][S22].

   Custom conditions are therefore best treated as **attention alerts**: "look at the chart now". They are not
   trading signals. Each rule should go through the replay in §7 before the user leans on it.
7. **The GPU is not needed.** Checking rules on closed bars is a few arithmetic operations per bar per symbol, and the
   existing engine runs on 2 CPU threads by design (`cpu.threads: 2`, "GPU is never used"). A GPU only helps for ML
   scoring over thousands of features, or for very large parameter sweeps. Neither is part of this ticket (§6.6).

---

## 1. What we already have

### 1.1 Data sources

| Source | What it gives | Where in the repo | Limits (source) |
|---|---|---|---|
| **Kite WebSocket** (KiteTicker) | Live ticks. `full` mode includes depth; index packets have LTP/OHLC/change and **no volume** | `signal_engine/collector.py`, `service.py`; `ws.connections: 1` hard-asserted | Up to **3000 instruments per connection, 3 connections per API key** [S1]. Packet sizes: ltp 8 B, quote 44 B, full 184 B [S1] |
| **1-minute bars** (built from ticks) | Closed 1m OHLCV. A 1m bar closes when a later-minute tick arrives or at minute end + 2 s grace. Late ticks are dropped and counted, never merged (no repainting) | `signal_engine/bars.py` `BarBuilder` | Minutes without ticks produce no bar (the same as Kite history) |
| **5m / 15m / 60m bars** | Aggregated from closed 1m bars, anchored at 09:15 IST and clipped at the session close from the schedule | `bars.py` `TimeframeStack` (kept in memory: 1m 420, 5m 120, 15m 60, 60m 60 bars) | Supported timeframes: `TF_MINUTES = {5m, 15m, 60m}` plus 1m. **3m, 10m and 30m are not built yet** (cheap to add) |
| **Kite historical API** | Candles for `minute, 3minute, 5minute, 10minute, 15minute, 30minute, 60minute, day`; `oi=1` adds OI; `continuous=1` (NFO/MCX futures) gives **day** candles of expired contracts [S2] | `signal_engine/warmup.py`, `orchestrator/candles.py`, `replay_lab` | **3 requests/s** for historical candles, **1 request/s** for quotes, 10/s for others [S3]. The limit is per API key and is shared across services by the T-374/T-413 limiter. Days per request are not stated in the official docs. The Kite forum and developers report minute ≤ 60 days, 3/5/10-minute ≤ 100, 15/30-minute ≤ 200, 60-minute ≤ 400, day ≤ 2000 [S4] (forum-reported; `docs/BACKTEST.md` uses the same 60 / 100 figures) |
| **Local history archive** | Nightly 1-minute history per symbol (`minute_history` batch) plus the backtest cache | `replay_lab/data/...`, `docs/BACKTEST.md` | Defaults: 730 days of 5m, 60 days of 1m plus the 1m archive. T-557 replayed **about 2 years of 1m underlying bars** (499 sessions). Expired options and futures have **no intraday history** on Kite |
| **Option chain snapshots** | Every minute while the market is open: ATM±20 strikes, both legs (LTP, OI, OI change, volume, IV) | `insight_data/snapshots.py`, `chain.py` | 1-minute cadence; only sessions that were recorded (no backfill exists for older sessions) |

### 1.2 Indicators already computed

| Indicator | Live streaming (signal engine, updated per closed bar) | Elsewhere in the repo (batch/cycle code) | Notes |
|---|---|---|---|
| EMA | **Yes**: 9, 21, 44, 200 on 1m/5m/15m/60m | `orchestrator/indicators.py`, `ideas/series.py` | SMA-seeded (`indicators.py` docstring). **Only those four lengths are allowed** (the `Snapshot` fields). Any other length needs a small generalisation |
| SMA | Function exists (`sma`); not in the snapshot | yes | cheap |
| RSI (Wilder) | **Yes**, length 14 | yes | |
| ATR (Wilder) | **Yes**, length 14 | yes | |
| Volume average (20 bars before the current one) | **Yes** | | For an index the volume comes from the nearest FUT |
| Session VWAP | Stocks: `scanner.vwap_from_bars`; candidate filter `vwap_side` (OFF) | `orchestrator/indicators.vwap/vwap_bands`, `ideas/series.session_vwap` | **Not applied to the NIFTY index** (no volume, T-364) |
| Supertrend | **No** | `orchestrator/indicators.supertrend_series` (Wilder ATR, HL2 bands, ratchet; warm after 2×period). The NIFTY pipeline runs it on 5m and 15m | Hard-coded 7 / 3 |
| Bollinger Bands | No | `orchestrator/indicators.bollinger_bands` (20, 2, population SD) | |
| MACD | No | `ideas/series.macd_histogram` | |
| ROC | No | `orchestrator/indicators.roc(14)` | |
| ADX | No | `insight_data/signals.adx_value(14)`, `replay_lab/selection/regime.adx`, AIAD `wilder_indicators.adx` | |
| AlphaTrend, OTT, TrendDir | No | `insight_data/signals.py` (option-chain analytics, 5m bars from snapshots) | Already published conventions, used in confluence |
| PDC / PDH / PDL, gap, opening range (15 min), relative volume | **Yes** (scanner, from ticks and closed bars) | | Tags: `BREAKOUT_PDH`, `BREAKDOWN_PDL`, `ORB_UP`, `ORB_DOWN`, `INSIDE`, `GAP_UP/DOWN` |
| Big candle | **Yes**, inside the 44-EMA rule (5m) | | Body ≥ 0.8 ATR, body ≥ 55 % of range, close at ≥ 70 % of the range (the top 30 %), ≥ 0.25 ATR beyond EMA44 (UNCALIBRATED) |
| OI, PCR, max pain, OI walls, build-up, IV | Option chain every minute (`insight_data`) | `options.analytics`, `options.buildup`, `signals.py`, `option_guide.iv_percentile` | PCR per window (ATM±2/5/10/all); walls with a margin; build-up quadrants with no materiality threshold by default (none is published) |
| Stochastic, CCI, Ichimoku, Parabolic SAR, Keltner, Donchian, OBV, CPR / floor pivots, candlestick patterns, swing points | **No** | No (AIAD has an unrelated pivot helper) | All CPU-light; see §2-§3 |

### 1.3 Existing rule families (all observe-only, all UNPROVEN)

- **Signal engine CE/PE rule** (`rules.py`, `config/signal_engine.yaml`). All conditions fail closed on unknown input.
  - Macro: 5m close above the 15m EMA200 and 1H RSI > 50.
  - The 5m low touched EMA44 within 0.25 ATR, piercing at most 1 ATR, during the last 6 bars.
  - RSI pulled back into 40-50.
  - Trigger: a big candle, plus RSI crossing 50 and volume > 1.5× its 20-bar average.
  - ATR floor; window 09:30-14:30; cooldown 30 min.
  - This is the closest existing thing to the user's sample 1, but it is a **fixed** recipe on 5m, not a free-form
    rule.
- **Staged option ideas** (`orchestrator/ideas/staged.py`): a break of PDH/PDL that holds, then pullback, then entry
  above the premium high. The T-557 replay found no underlying edge.
- **Insight confluence** (`insight_signals.yaml`): a weighted vote of PCR, writer pressure, build-up, AlphaTrend,
  TrendDir, OTT, wall position and max pain (UNCALIBRATED).

### 1.4 What is cheap to add, and what is not

| Cheap (pure arithmetic on bars we already build) | Moderate | Hard / limited |
|---|---|---|
| EMA/SMA of **any** length; Supertrend; MACD; Stochastic; CCI; ROC; Bollinger; Keltner; Donchian; ADX/DMI; Parabolic SAR; Ichimoku; candle shapes; swing points; PDH/PDL/PWH/PWL; CPR/pivots; opening range of any length; 3m/10m/30m timeframes | Futures VWAP and VWAP bands for NIFTY (a second instrument and contract roll); anchored VWAP (needs an anchor UI); OI/PCR conditions at minute cadence (join with the snapshot store); chart patterns (need swing-point logic and tolerances) | **Volume conditions on NIFTY spot** (no volume, so futures must stand in); **replaying futures-volume or OI conditions further back than the live contracts** (no expired intraday history); IV rank needs a year of daily ATM IV (`option_guide` needs `min_days`) |

---

## 2. Indicator catalogue

Columns:
- **Params**: the adjustable inputs, with their usual defaults from the source.
- **TF**: timeframes that make sense intraday. All of them are possible.
- **Repo**: LIVE (streaming engine) / BATCH (exists elsewhere) / NEW.
- **Cost**: per closed bar per symbol. Every indicator here is O(1) incremental or O(N) over a short window: CPU-light.

### 2.1 Trend

| Indicator | Formula (short) / canonical source | Params (default) | TF | Repo | Evidence |
|---|---|---|---|---|---|
| **EMA** | EMAₜ = α·Close + (1−α)·EMAₜ₋₁, α = 2/(n+1). Zerodha Varsity *Moving Averages* [S8]. Varsity's crossover pairs: 9/21 short term; intraday 15×30 or 5×10 minute | length n (9/21/44/200 in the repo; **44 = user value**); source = close | 5m, 15m, 60m | LIVE (4 lengths only) | B. Simple MA rules: Brock-Lakonishok-LeBaron gains do not survive the data-snooping correction [S21] |
| **SMA** | Mean of the last n closes [S8] | n | any | BATCH | B |
| **Session VWAP** | Σ(typical price × volume) / Σvolume since 09:15. Execution benchmark from Berkowitz, Logue & Noser (1988) [S16]; trend use in Zarattini & Aziz (2023) [S13] | bands k·σ (1, 2) | 1m-15m | BATCH (stocks); **NIFTY: futures only** | A (as a benchmark); C/B as a signal. [S13] is a QQQ backtest by authors with a commercial interest; independent replications report less [S13b] |
| **Anchored VWAP** | VWAP from a chosen anchor bar (gap day, swing high/low, event). Brian Shannon, *Maximum Trading Gains with Anchored VWAP* [S17] | anchor (user value) | 5m-60m | NEW | B/C |
| **Supertrend** | HL2 ± m·ATR(n), bands ratchet, flip on a close through the band. Created by Olivier Seban; calculation on the TradingView help page [S6] | ATR length n, multiplier m. Repo 7/3; common platform default 10/3 [S6b]; **user value** | 5m, 15m | BATCH | C. No peer-reviewed test found. Practitioners say it fails in sideways markets [S5] |
| **ADX / +DI / −DI** | Wilder's directional movement, Wilder-smoothed. Wilder, *New Concepts in Technical Trading Systems* (1978) [S9] | n 14; "trend" ≥ 20-25 (repo `adx.moderate_at 20, strong_at 25`, conventional) | 15m, 60m | BATCH | B |
| **Ichimoku** | Tenkan (9), Kijun (26), Senkou A/B (shifted 26), Chikou. Goichi Hosoda (bibliographic) | 9 / 26 / 52 | 15m, 60m | NEW | C. **Look-ahead trap**: Chikou is plotted 26 bars back, so only use spans already printed at the evaluated bar |
| **Parabolic SAR** | SARₜ₊₁ = SARₜ + AF·(EP − SARₜ), AF from 0.02 in steps of 0.02 up to 0.20. Wilder 1978 [S9] | step 0.02, max 0.20 | 5m, 15m | NEW | B/C |

### 2.2 Momentum

| Indicator | Formula / source | Params (default) | TF | Repo | Evidence |
|---|---|---|---|---|---|
| **RSI** | 100 − 100/(1+RS), Wilder averages. Wilder 1978 [S9]; Varsity *Indicators Part 1* (14; 70/30; the author prefers 80/20) [S10] | n 14; levels 70/30 or 50 cross | 5m-60m | LIVE (14) | B |
| **MACD** | EMA12 − EMA26; signal = EMA9 of MACD; histogram. Gerald Appel; Varsity *Indicators Part 2* (12/26/9) [S11] | 12 / 26 / 9 | 5m, 15m | BATCH (histogram) | B |
| **Stochastic** | %K = (C − LLₙ)/(HHₙ − LLₙ)·100, %D = SMA3(%K). George Lane | 14 / 3 / 3; 80/20 | 5m, 15m | NEW | C |
| **CCI** | (TP − SMAₙ(TP)) / (0.015 · mean deviation). Donald Lambert, *Commodities* magazine, 1980 | n 20; ±100 | 15m | NEW | C |
| **ROC** | (Cₜ/Cₜ₋ₙ − 1)·100 | n 14 (repo), 9/12 common | 5m-60m | BATCH | C |

### 2.3 Volatility

| Indicator | Formula / source | Params (default) | TF | Repo | Evidence |
|---|---|---|---|---|---|
| **ATR** | Wilder average of the true range. Wilder 1978 [S9] | n 14 | all | LIVE | B. Used here as a **ruler**: candle size, stop distance |
| **Bollinger Bands** | SMA20 ± 2σ. John Bollinger; Varsity *Indicators Part 2* [S11]; the repo uses population SD | 20 / 2; %B and bandwidth (squeeze) | 5m, 15m | BATCH | B/C |
| **Keltner Channels** | EMA20 ± 2·ATR10 (Raschke's ATR form of Chester Keltner's channel). StockCharts default "20, 2.0, 10" [S18] | 20 / 2 / 10 | 5m, 15m | NEW | C. Squeeze = Bollinger inside Keltner (practitioner) |
| **Donchian channel** | Highest high / lowest low of n bars. Richard Donchian (bibliographic); the "Turtle" breakout | n 20 | 15m, 60m | NEW | C |
| **India VIX** | NSE index of expected 30-day NIFTY volatility from near and next-month option quotes (CBOE method, adapted) [S19] | level, change | live quote | NEW (quote) | A (definition) |

### 2.4 Volume and flow (NIFTY: futures stands in)

| Indicator | Formula / source | Params | TF | Repo | Notes |
|---|---|---|---|---|---|
| **Volume vs average** | v / SMAₙ(v before the bar) | n 20; ratio (repo 1.5, user spec) | 5m, 15m | LIVE | NIFTY: the nearest-expiry FUT volume. The roll day changes the contract; label it |
| **Relative volume (time of day)** | Volume so far / average volume at the same minute over N sessions | N 10, min 5 | session | LIVE (stocks) | The index shows "unknown" |
| **OBV** | OBVₜ = OBVₜ₋₁ ± volume by close direction. Joseph Granville (1963, bibliographic) | none | 5m-60m | NEW | C. Futures volume only |
| **VWAP bands** | VWAP ± k·σ of price weighted by volume | k 1, 2 | 1m-15m | BATCH | Futures only for NIFTY |
| **Futures volume and OI** | From FUT ticks (`oi` in full mode) | | 1m-15m | partial | Replay only on live contracts [S2] |

### 2.5 India F&O specific (from the option chain, every minute)

| Measure | Definition / source | Params | Repo | Evidence and caveats |
|---|---|---|---|---|
| **OI change** | ΔOI per strike/side over a window | window (`change_window: session`) | LIVE (insight) | A for the definition (exchange data) |
| **Build-up classes** | Price↑ OI↑ long build-up; price↓ OI↑ short build-up; price↓ OI↓ long unwinding; price↑ OI↓ short covering. Zerodha Varsity *Open Interest* [S12] | materiality % (default 0: no published threshold) | LIVE (`options.buildup`) | B. A label of a quadrant, not proof of who traded (repo docstring) |
| **PCR** | Put OI / call OI. Varsity *Max Pain & PCR* [S7]: a contrarian reading, > 1.3 bearish-extreme, < 0.5 bullish-extreme, 0.5-1 normal, "**backtest per index**". Repo bands 1.2/0.8 are conventional and UNCALIBRATED | window ATM±2/5/10/all | LIVE | B. Sources disagree on direction; Varsity treats it as contrarian |
| **Max pain** | The strike where option writers lose least at expiry [S7]. Zerodha itself calls it "a theory" that "may or may not work" [S7b] | | LIVE | D/C |
| **OI walls** | Highest put OI below spot (support), highest call OI above (resistance), with a margin | weak-margin % | LIVE | C |
| **IV (per strike), ATM IV** | Black-Scholes implied volatility from the LTP (`options.implied_volatility`) | rate 6.5 % (repo) | LIVE | A (model), with quote-quality caveats |
| **IV rank / IV percentile** | Rank = (IV − 52w low)/(52w high − 52w low); percentile = % of past days with lower IV (tastylive definition) [S15] | 252 days | BATCH (`option_guide.iv_percentile`) | B. Needs a year of daily ATM IV |
| **Straddle decay** | ATM CE+PE now versus the open | ±5 % | LIVE | C |

---

## 3. Price action and pattern catalogue

### 3.1 Candle conditions: making "big candle" objective

"Big" has to be relative to recent volatility. A fixed number of points means a different thing at VIX 11 and VIX 25.
Four standard rulers, which can be combined with AND:

| Ruler | Definition | Parameter (status) | Note |
|---|---|---|---|
| **Body vs ATR** | \|C − O\| ≥ k · ATR(n) of the same timeframe | k (repo 0.8, **to calibrate**); n 14 | Already in `rules.py` (`body_atr_min`) |
| **Range multiple** | (H − L) ≥ m · average(H − L) of the last N bars | m, N (**user value**) | Crabel's work on range expansion and contraction [S14] is the classic reference for "range expansion" |
| **Body share of range** | \|C − O\| / (H − L) ≥ p | p (repo 0.55, **to calibrate**) | Excludes long-wick candles |
| **Close location** | Green: (C − L)/(H − L) ≥ 1 − X. "Close in the top X % of the range" | X (repo: close at ≥ 70 % of range, i.e. top 30 %; **to calibrate**) | Shows who controlled the close |
| **Percentile body** (adaptive alternative) | Body ≥ the P-th percentile of bodies of the same timeframe over the last N sessions | P, N (**user value**) | Robust to regime change; needs N sessions of warm-up |

Colour: green = C > O, red = C < O. A doji is \|C − O\| ≤ d·(H − L), with d a **user value** (0.1 is a common
convention; no source sets it).

### 3.2 Candlestick patterns

Every pattern can be written objectively from O/H/L/C of 1-3 candles. The tolerances are **user values**: no source
publishes tolerances that work. Evidence is weak.
- **Marshall, Young & Rose (2006)** tested candlestick strategies on US large caps (DJIA stocks). They found they do
  not create value after accounting for risk and costs [S23].
- **Lu, Shiu & Liu (2012)** report some profitable patterns in Taiwan [S24].
- **Bulkowski** publishes practitioner statistics (grade C).

| Pattern | Objective definition (sketch) | Evidence |
|---|---|---|
| Bullish/bearish engulfing | Previous body opposite in colour; current body covers the previous body (O ≤ prev C and C ≥ prev O for bullish) | D/C [S23] |
| Hammer / shooting star | Lower wick ≥ 2 × body, upper wick ≤ 0.1 × range, after a decline of k bars (**user value**) | D/C |
| Inside bar | H < prev H and L > prev L | C. Crabel's contraction patterns (NR4/NR7 inside days) [S14] |
| Outside bar | H > prev H and L < prev L | C |
| NR4 / NR7 | Today's range is the narrowest of the last 4 / 7 bars | C [S14] |
| Doji, marubozu | Body tiny / wicks tiny relative to range | D |
| Morning/evening star, three soldiers | 3-candle sequences with body and gap rules | D |

### 3.3 Structure

| Concept | Objective definition | Params | Evidence |
|---|---|---|---|
| **Swing high / low (fractal)** | Bar i is a swing high if Hᵢ > the highs of k bars either side. **Confirmed only k bars later** (no look-ahead) | k 2 (Williams fractal) or a **user value** | C |
| **Higher highs / higher lows** | The last two confirmed swing highs rise, and the last two swing lows rise (Dow theory) | k | B (Varsity, Dow theory) |
| **Support / resistance** | Varsity: ≥ 3 price-action zones at about the same level, well spaced in time, drawn as a band; 3-6 months of daily data for short term [S25]. Objectively: cluster confirmed swing points within a band of w·ATR | w, touches ≥ 3, lookback | B, but partly subjective in the source itself [S25] |
| **PDH / PDL / PDC, PWH / PWL** | Previous day or week high/low/close | none | LIVE (day). Exchange data |
| **Opening range (OR)** | High/low of the first N minutes from 09:15 | N (repo 15; Zarattini 5 [S13a]) | see §4 |
| **Gap** | (Open − PDC)/PDC ≥ g % | g (repo 0.5, UNCALIBRATED) | LIVE |
| **Floor pivots** | P = (H+L+C)/3 of the previous day; R1 = 2P − L; S1 = 2P − H; R2 = P + (H − L); S2 = P − (H − L) | none | C |
| **CPR (central pivot range)** | P as above, BC = (H+L)/2, TC = 2P − BC (swap them if TC < BC). Width = \|TC − BC\|/P (narrow CPR means a trend day is expected, per practitioners). Frank Ochoa, *Secrets of a Pivot Boss* (2010) [S26]; the concept is also attributed to Mark Fisher's pivot range [S26] | width threshold (**user value**) | C. Popular in India, no published test found |

### 3.4 Chart patterns and objective detection

Lo, Mamaysky & Wang (2000) showed how to detect head-and-shoulders, double tops and similar patterns
algorithmically:
- smooth prices (kernel regression);
- find local extrema;
- match each pattern as a rule on 5 consecutive extrema.

They found that some patterns carry incremental information but are not necessarily profitable [S27]. The same idea
works here with confirmed swing points instead of a kernel.

| Pattern | Rule on confirmed swing points E1…E5 (tolerances are **user values**) |
|---|---|
| Double top | Two swing highs within t·ATR of each other, separated by ≥ s bars, with a swing low between them at least d·ATR lower. "Confirmed" when a close breaks below that low |
| Double bottom | Mirror |
| Head and shoulders | E1 < E3 > E5 (highs), E1 ≈ E5 within t, E2 ≈ E4 (neckline) within t; break of the neckline |
| Flag / pennant | A pole: move ≥ p·ATR within q bars. Then a channel of ≤ r bars whose range is ≤ f × the pole, sloping against the pole; a break of the channel in the pole direction |
| Triangle (sym/asc/desc) | Over the last ≥ 4 swing points: highs falling and lows rising (symmetric), flat highs within t (ascending), flat lows (descending); a breakout close outside |
| Range / rectangle | ≥ 2 highs and ≥ 2 lows each within t·ATR; a breakout close |

Evidence: B/C (Bulkowski's practitioner statistics; [S27] is the academic method). Detection has many free
parameters, which makes it highly exposed to the multiple-testing risk in §7.5.

### 3.5 Multi-timeframe confirmation

- The user's "Supertrend green on 5m and 15m" is a **higher-timeframe filter**. The published form of the idea is
  Alexander Elder's *Triple Screen*: trend from the higher timeframe, entry from the lower one (*Trading for a Living*,
  1993; bibliographic, grade B/C).
- Rule: at every lower-timeframe close, read the higher timeframe from its **last closed** candle only (§6.2).
- Correlation warning: the repo's own `indicators.yaml` says EMA alignment and Supertrend react to the same price move
  and should be counted as **one** trend vote, not several. Stacking correlated conditions makes a rule fire less
  often. It does not make it more independent.

---

## 4. Published setups relevant to NIFTY intraday

| Setup | Source | Definition with adjustable values | What a replay must measure |
|---|---|---|---|
| **Opening Range Breakout (ORB)** | Crabel 1990 [S14]; Zarattini & Aziz 2023 (5-min ORB on QQQ, 2016-2023, net of commissions, leverage-dependent) [S13a]; Zarattini, Barbon & Aziz 2024 ("stocks in play", 5/15/30/60-min OR) [S13c] | OR minutes N (5/15/30, **user value**); trigger = a closed bar beyond the OR high/low (or the live price); optional filter: first-bar direction; stop = the other side of the OR or k·ATR; exit at the session end | Fires per day (at most 1 per side); hit rate and net R by N; **gap-day split**; time of fill; versus a random entry at the same time. Note that [S13] is US data with commercial authors and that QuantConnect replications report weaker numbers |
| **VWAP reclaim / rejection** | Zarattini & Aziz 2023, VWAP trend on QQQ [S13]; Shannon (AVWAP) [S17] | Price crosses and **closes** above (below) VWAP after ≥ n bars on the other side; optional VWAP slope; NIFTY: **futures VWAP** | Whipsaw count per session; net R after the futures costs block; split by trend versus range days |
| **EMA pullback continuation** | Practitioner (Varsity EMA [S8]); the repo's 44/200 engine | Trend: close > EMA_slow on the higher timeframe; pullback: low within t·ATR of EMA_fast in the last N bars; trigger: big candle back in the trend direction | **Already replayed: negative after costs** (T-301, -0.55 R). A new variant must beat that result on held-out data |
| **Supertrend multi-timeframe filter** | Seban (Supertrend) [S6]; Elder Triple Screen (bibliographic) | ST(n, m) on TF1 and TF2 both green (or red); alert on the change to "both green"; optional: only when TF2 flipped within K bars | Flips per day (whipsaw); forward return after the alert; time "both green" lasted; versus a single timeframe |
| **CPR breakout / narrow CPR** | Ochoa 2010 [S26] (practitioner) | CPR width < w % of price (narrow); trigger: a closed bar above TC (below BC); targets R1/S1 | Do narrow-CPR days have a larger range than other days? (a simple base-rate test before any trading rule) |
| **PDH/PDL break and hold** | Repo staged ideas; practitioner | Close beyond PDH/PDL for h minutes | Already replayed in T-557: no edge over a random walk |
| **OI-wall reaction** | Practitioner, India (no published test) | Spot within d points/ATR of the max-put-OI strike (support) or max-call-OI strike (resistance); optionally the wall OI still increasing | Bounce versus break frequency; walls **migrate** intraday (snapshot every minute); replay only on recorded sessions |
| **NR7 / inside-day breakout** | Crabel [S14] | The previous day was NR7 or inside; trade the break of its high/low | Range expansion versus a base rate; net R |
| **Bollinger/Keltner squeeze** | Practitioner (StockCharts [S18]) | BB inside KC for ≥ n bars, then the first close outside BB | Fires per week; follow-through |

---

## 5. Rule-file schema proposal (YAML, editable by a non-programmer)

### 5.1 Principles

- **One file per user**, for example `core/config/user_conditions.yaml`, validated at load.
  - Unknown keys, unknown indicators or impossible values reject **that rule** with a plain message. The other rules
    keep running. This fails closed, like `signal_engine.yaml`.
- **Named building blocks** (`define:`): each indicator is written once with its values, then referred to by name.
- **A condition** = left series + comparison + right side (a number or another series). Optional extras:
  - `within_bars: N`: true on any of the last N closed bars;
  - `for_bars: N`: true on each of the last N bars;
  - `offset_atr` / `offset_pct`: a tolerance.
- **Combining**: `all:` (AND), `any:` (OR), nestable.
- **When it is checked**: `check_on: <timeframe>`, meaning at that timeframe's candle **close**.
- **When it alerts**: `alert_when: becomes_true` (default: alert on the false → true change only) or `every_bar`.
- **Housekeeping**: `cooldown`, `max_per_day`, `active_hours`, `instrument`, alert text.
- Every alert carries `owner: user` and the label "Your rule · advisory · not a trade instruction".

### 5.2 Vocabulary (first release)

| Kind | Allowed values |
|---|---|
| `timeframe` | `1m, 3m, 5m, 10m, 15m, 30m, 60m, day` (3m/10m/30m need the cheap bar change in §1.4) |
| price series | `open, high, low, close, hl2, typical, body, range, upper_wick, lower_wick` (+ `@<tf>`) |
| `indicator` | `ema, sma, rsi, atr, supertrend, vwap(futures), macd, stochastic, cci, roc, bollinger, keltner, donchian, adx, psar, obv, volume_avg` |
| `pattern` | `big_candle, doji, engulfing, hammer, inside_bar, nr7, swing_high, swing_low` |
| levels | `pdh, pdl, pdc, pwh, pwl, or_high, or_low, cpr_tc, cpr_bc, pivot, r1, s1, oi_wall_support, oi_wall_resistance` |
| chain values (NIFTY) | `pcr(window), max_pain, atm_iv, iv_percentile, buildup(strike or side)` |
| comparisons (`op`) | `above, below, at_or_above, at_or_below, between, crosses_above, crosses_below, touches, rising, falling, is` |
| states (`is`) | `green, red` (Supertrend direction, candle colour), `bullish, bearish`, `long_buildup, …` |

### 5.3 The user's samples, encoded exactly

**Sample 1: "44 EMA + a big green 15-minute candle".** The words do not say how the candle relates to the EMA. The
encoding below takes the most common reading: the candle **starts at or near the 44 EMA and closes above it**. The
other readings are one-line switches (see Q1 in §8.2). Every number marked `# user value` is his to change.

```yaml
schema_version: 1
owner: user                      # every alert says "Your rule · advisory"

rules:
  - id: nifty_44ema_big_green_15m
    name: "44 EMA + big green 15-minute candle"
    enabled: true
    instrument: "NIFTY 50"         # price from the index (matches your chart); no volume used
    check_on: 15m                  # checked when each 15-minute candle CLOSES (09:30, 09:45 ... 15:15)
    active_hours: {from: "09:30", to: "15:15"}   # user value; 15:15 = last NIFTY index candle since 3 Aug 2026
    alert_when: becomes_true
    cooldown: {minutes: 45}        # user value
    max_per_day: 3                 # user value

    define:
      ema44:   {indicator: ema, length: 44, source: close, timeframe: 15m}   # <- EMA LENGTH 44 (user value)
      atr14:   {indicator: atr, length: 14, timeframe: 15m}                  # ruler for "big" (user value)
      big_green:
        pattern: big_candle
        timeframe: 15m                 # <- THE 15-MINUTE CANDLE
        colour: green                  # close > open
        body_min_atr: 1.0              # <- body at least 1.0 x ATR14       (user value, to calibrate)
        body_min_pct_of_range: 60      # <- body at least 60 % of the range (user value, to calibrate)
        close_in_top_pct: 25           # <- close in the top 25 % of the range (user value, to calibrate)

    when:
      all:
        - {is: big_green}                                         # the candle that just closed is big and green
        - {left: close, timeframe: 15m, op: above, right: ema44}  # it closed above the 44 EMA
        - {left: low,   timeframe: 15m, op: at_or_below, right: ema44, offset_atr: 0.25}
                                                                  # its low came within 0.25 ATR of the EMA
                                                                  # (user value; delete this line = "anywhere above")
        # optional, off by default:
        # - {left: ema44, op: rising, bars: 3}                    # the 44 EMA slopes up over the last 3 candles

    alert:
      title: "NIFTY: big green 15m candle at the 44 EMA"
      show: [close, ema44, atr14, body_atr, body_pct_of_range, close_location_pct, low]
      chart_marker: {timeframe: 15m, shape: arrow_up, at: low}
```

The alternative readings of "44 EMA +", each as a single change to the `when:` block:

| Reading | Change |
|---|---|
| (A) **starts at the EMA, closes above** (encoded above) | as written |
| (B) closes above the EMA, anywhere | delete the `low … at_or_below` line |
| (C) **crosses** the EMA (open below, close above) | replace both EMA lines with `{left: open, op: below, right: ema44}` and `{left: close, op: above, right: ema44}` |
| (D) a pullback to the EMA in the last N candles, then a big green candle | `{left: low, op: touches, right: ema44, offset_atr: 0.25, within_bars: 6}` |
| SMA instead of EMA | `indicator: sma` |
| Bearish mirror | `colour: red`, `below`, `high … at_or_above`; a separate rule with its own id |

**Sample 2: "Supertrend green on both the 5-minute and the 15-minute candles".**

```yaml
  - id: nifty_supertrend_green_5m_15m
    name: "Supertrend green on 5m and 15m"
    enabled: true
    instrument: "NIFTY 50"
    check_on: 5m                   # checked at every 5-minute close; the 15m value is the LAST CLOSED 15m candle
    active_hours: {from: "09:20", to: "15:15"}   # user value
    alert_when: becomes_true       # alert once when BOTH turn green, not on every bar while they stay green
    cooldown: {minutes: 30}        # user value; also re-arms only after the combined state was false
    max_per_day: 4                 # user value

    define:
      st5:  {indicator: supertrend, timeframe: 5m,  atr_length: 10, multiplier: 3.0}  # <- PERIOD 10, MULTIPLIER 3 (user value)
      st15: {indicator: supertrend, timeframe: 15m, atr_length: 10, multiplier: 3.0}  # <- may differ from 5m (user value)
      # atr_smoothing: wilder        # wilder (RMA, as TradingView and the repo) | sma - set to match your chart

    when:
      all:
        - {left: st5,  is: green}      # 5m close above its Supertrend line
        - {left: st15, is: green}      # 15m close above its Supertrend line
      # optional, off by default - "fresh" alignment only:
      # any:
      #   - {left: st5,  op: crosses_above, within_bars: 1}
      #   - {left: st15, op: crosses_above, within_bars: 3}

    alert:
      title: "NIFTY: Supertrend green on 5m and 15m"
      show: [close_5m, st5_value, close_15m, st15_value, st5_flipped_at, st15_flipped_at]
      chart_marker: {timeframe: 5m, shape: dot_up, at: close}
```

Where each custom value goes:

| User's words | Key | Value now | Status |
|---|---|---|---|
| "44" | `define.ema44.length` | 44 | user value |
| "EMA" | `define.ema44.indicator` | ema | user value (sma possible) |
| "15-minute" | `check_on`, `define.*.timeframe`, `big_green.timeframe` | 15m | user value |
| "big" | `body_min_atr`, `body_min_pct_of_range`, `close_in_top_pct` (+ `atr14.length`) | 1.0 / 60 / 25 / 14 | to calibrate |
| "green" | `big_green.colour` | green | user value |
| Supertrend period | `st5.atr_length`, `st15.atr_length` | 10 | user value; must equal his chart |
| Supertrend multiplier | `st5.multiplier`, `st15.multiplier` | 3.0 | user value; must equal his chart |
| "5-minute and 15-minute" | `st5.timeframe`, `st15.timeframe`, `check_on` | 5m, 15m, 5m | user value |
| "both green" | `when.all` + `is: green` | AND | as said |

---

## 6. Live evaluation design (concept only)

### 6.1 On bar close, per timeframe

- Ticks become 1m bars, then 5m, 15m and 60m bars, all in the existing `TimeframeStack`.
- When a bar of timeframe T closes:
  1. update every indicator defined on T, incrementally (O(1));
  2. evaluate every rule with `check_on: T`.
- Expected latency: the close grace (`close_grace_seconds: 2`) plus milliseconds of arithmetic. The alert lands about
  2-3 s after the candle closes. This is an estimate, **to measure** in Phase 1.
- **Warm-up**: seed each indicator from history before 09:15. The engine already does this with `bars_multiple: 3`.
  - EMA44 on 15m needs 3 × 44 = 132 candles. That is about 5.5 sessions at 24 candles a day, well inside the archive.
  - Supertrend is path-dependent and needs the same treatment.
  - A rule whose inputs are not warm reports "not ready" and never fires (fail closed, as `rules.py` does).

### 6.2 Multi-timeframe alignment and no look-ahead

- Use **closed candles only**. The forming candle never enters a condition, so nothing repaints.
- At a shared boundary (for example 10:00, where a 5m and a 15m candle both close), the engine processes the **higher
  timeframe first**, then evaluates the lower-timeframe rules. The 10:00 5m check then sees the 15m candle that just
  closed (09:45-10:00), never the one before it.
- **Swing points and fractals** are known only k bars after the swing bar. A rule may use them only from then on.
- **Ichimoku**: never use the Chikou line, or a cloud value plotted ahead, as a current input.
- **Session clock**: on NIFTY spot, nothing is evaluated after 15:15, when the index is frozen (§0.4). Daily levels
  (PDH/PDL/CPR) come from the previous session's official values.
- **Unknown input** (data gap, stale feed, missing chain) makes the condition unknown, and the rule does not fire. The
  desk shows "not evaluated: <reason>".

### 6.3 De-duplication and cooldown

- `alert_when: becomes_true`: fire on the false → true change only. A rule that stays true is quiet.
- `cooldown.minutes` after a fire, and `max_per_day`.
- The same rule fires once per bar per instrument, keyed by (rule_id, instrument, bar close time). A restart then
  cannot double-fire: the keyed record is stored, like the existing `engine_signals` rows.
- Load control goes through the existing `config/alerts.yaml` policy (ISA-18.2 / EEMUA 191 principles): the INFO or
  ACTION tier, grouping, no sound by default.

### 6.4 What the alert shows

- The rule name, the instrument, and the timeframe and close time of the candle.
- **Every condition with its value and its threshold**: `close 24,512.3 > EMA44 24,488.9`, `body 1.24 ATR (min 1.0)`.
  This mirrors `Condition(value, threshold, label)` in `rules.py`.
- A data label (LIVE / REPLAY) and the source of the volume (FUT) where relevant.
- A chart marker on the candle that fired, at that timeframe.
- The fixed label: **"Your rule · advisory · not a trade instruction · UNPROVEN until replayed"**. No size, no
  approval button, no order path.

### 6.5 Where it lives

The evaluator belongs next to the signal engine (`core/signal_engine`, CPU, loopback :8005), because it reuses the bars
and warm-up.
- Alerts go to the Orchestrator alert store, like engine signals in `observe` mode.
- They are shown on desk v2. That is Claude's lane until the rebuild. Any Next.js UI goes to Codex's lane, with
  Playwright tests.
- No AI is involved in evaluating a rule. AI may later *explain* a fired rule in AIAD (evidence only, provider
  labelled).

### 6.6 CPU versus GPU

- **Rule evaluation is CPU work.** Each closed bar updates a handful of recurrences (an EMA is one multiply-add) and
  checks a few comparisons.
- Even 300 symbols × 4 timeframes × 20 indicators is about 24,000 small updates per minute. A single CPU core handles
  that in a fraction of a second. This is an order-of-magnitude estimate, **to measure**.
- A GPU would add transfer overhead and gain nothing. The engine is deliberately CPU-only (`cpu.threads: 2`, numba
  CPU JIT, "never any GPU target").
- **When a GPU would matter:**
  - ML scoring, for example a model that turns hundreds of features per bar into a probability, with training on
    years of 1m bars;
  - very large brute-force parameter sweeps in replay, which §7.5 argues against anyway.
- New AI or ML features go to AIAD (`docs/AI_MIGRATION_PLAN.md`). The local GPU is already used by the local LLM
  (`docs/reviews/2026-10/ai-gpu-and-trading-value-2026-10-08.md`).

---

## 7. Replay and validation plan (before the user relies on any rule)

Use the T-301 / T-557 framework that already exists:
- `replay_lab/baseline.py`: Wilson intervals, `no_skill_baseline`, `shuffle_baseline`, session-clustered
  `expectancy_interval`;
- `signal_engine/validation.py`: Holm/Bonferroni;
- `config/costs.yaml`;
- `config/validation.yaml` for the held-out split.

### 7.1 Data

- NIFTY spot 1m archive, about 2 years (T-557 used 499 sessions). Aggregate to 5m and 15m with the **same**
  `bars.aggregate` as live, so live and replay cannot diverge.
- Keep the **era** of each session: 25 versus 24 fifteen-minute candles a day, split at 3 Aug 2026.
- Futures volume and OI conditions: live-contract history only (about 2-3 months, [S2]). Report n and say "short
  sample".
- Option-chain conditions: recorded snapshot sessions only.

### 7.2 What to measure per rule

1. **Frequency**: fires per session (median and spread), time-of-day histogram, share of sessions with zero fires,
   and fires lost to the cooldown.
2. **Forward path from the alert close.** Measure it on the underlying first, as in D-19 / T-596:
   - returns at +15, +30 and +60 min and to 15:15, in points and in ATR units;
   - MFE and MAE.
3. **A pre-registered target/stop outcome**, for example a target of 1.5 ATR and a stop of 1 ATR on 1m bars (**to
   calibrate**, fixed before the run). A bar that touches both counts as the stop (T-053). Gaps fill at the open.
4. **Net of costs** with `config/costs.yaml` (as_of 2026-10-09):
   - the `futures` block for the underlying proxy (NIFTY futures);
   - the options block for the option-buyer view, labelled **MODELLED** (Black-Scholes premiums, as in
     `docs/BACKTEST.md`);
   - slippage at the file's fallback, which is labelled UNCALIBRATED.
5. **Baselines** (the rule must beat both on held-out data):
   - **random-walk / no-skill**: the closed-form b/(a+b) and the *timed* two-barrier version used in T-557;
   - **random-entry**: the same number of alerts at random closed-bar times in the same sessions, matched by time of
     day. This answers whether *any* bar at that hour would have done as well.
6. **Held-out sessions**: development versus the final held-out block (`validation.yaml` holdout fraction), evaluated
   **once**. The results are reported with session-clustered bootstrap intervals, because alerts within a session are
   correlated.

### 7.3 How to read the result (fixed in advance)

| Outcome on held-out data | Label on the rule |
|---|---|
| Beats both baselines **and** net R > 0 with the interval above 0 after correction | "Replayed: positive (n, period)". Still advisory |
| Beats the baselines, net ≤ 0 | "Replayed: direction yes, cost no". An attention alert only |
| Does not beat the baselines | "Replayed: no edge". Kept only if the user wants it as a chart reminder |
| Too few fires (< 30 held-out, **to calibrate**) | "Not enough data" |

### 7.4 Observe before alerting

- After the replay, the rule runs **observe-only for N sessions** (N is a **user value**; 10 is suggested). Its fires
  are logged and shown in the evening report but do not pop up.
- Each live fire is then compared with what the replay predicted.

### 7.5 Guard against testing many variants

Every extra variant tried (44 vs 50 EMA, 1.0 vs 0.8 ATR, 10/3 vs 7/3) raises the chance that the best one looks good
by luck [S20][S21][S22]. Rules:
- **Pre-register** the variants (at most 6 per rule, **user value**) in the rule file *before* the replay runs.
- Report **all** of them, not only the winner.
- Apply **Holm** across them (already in `validation.py`). Where Sharpe is used, report the **Deflated Sharpe Ratio**
  for the number of trials [S22].
- Never tune on the held-out block. A changed value starts a new development/held-out cycle and counts as a new
  trial.
- Keep a counter of variants tried per rule in the replay output.

---

## 8. Build options and decisions for the user

### 8.1 Phases

Effort estimates are in agent-days: S ≤ 1, M 2-4, L ≥ 5. They are **estimates**.

| Phase | What the user gets | Effort | Lane |
|---|---|---|---|
| **P0** Parity check | A table of our EMA44(15m), ATR and Supertrend(5m and 15m) for NIFTY next to his Kite chart values for the same candles. Settle the inputs (10/3 or 7/3, Wilder or SMA ATR) | S | Claude |
| **P1** Rule engine, observe-only | `user_conditions.yaml` loader and validator; any-length EMA/SMA; streaming Supertrend; `big_candle` pattern; compare, cross, within/for bars; becomes_true; cooldown. Fires logged only. The two samples run on NIFTY | M | Claude (signal engine) |
| **P2** Replay report per rule | `python -m signal_engine.user_rules_replay --rule <id>` prints the §7 report (frequency, forward path, net costs, baselines, held-out, variant counter) | M | Claude |
| **P3** Desk alert and chart marker | Alert with trigger values and the advisory label; marker on the candle; alerts.yaml tier; Playwright e2e plus a baseline (UI testing rule) | M | Claude (desk v2) / Codex (Next.js) |
| **P4** More building blocks | MACD, Stochastic, CCI, ADX, Bollinger, Keltner, Donchian, PSAR, Ichimoku (closed spans only), PDH/PDL/PWH/PWL, CPR/pivots, ORB(N), inside bar/NR7, swing points; futures VWAP for NIFTY; chain conditions (PCR window, wall distance, build-up, ATM IV) at minute cadence | M-L | Claude |
| **P5** Editor and more instruments | A form-based rule editor in the app (no YAML typing); BANKNIFTY and F&O stocks (the subscription already exists); chart patterns (double top, flags, triangles) | L | Codex (UI) + Claude |

Recommended order: P0 → P1 → P2. The two samples then run observe-only with a replay report before any pop-up. P3
follows once the user has seen the report.

### 8.2 Decisions (multiple choice; the recommendation is listed first)

1. **What does "44 EMA + big green 15m candle" mean?**
   - **(A, recommended)** The candle starts at or near the 44 EMA (low within 0.25 ATR) and closes above it.
   - (B) It closes above the 44 EMA, anywhere.
   - (C) It crosses the 44 EMA (open below, close above).
   - (D) A pullback to the 44 EMA in the last N candles, then the big green candle.
2. **How should "big" be defined?**
   - **(A, recommended)** Body ≥ k × ATR14 and the close in the top X % of the range, with k and X his values. This is
     the same idea as the repo's existing rule.
   - (B) Range ≥ m × the average range of the last N candles.
   - (C) Body above the P-th percentile of recent bodies.
3. **Which Supertrend inputs?**
   - **(A, recommended)** Exactly what his Kite chart uses (he tells us), confirmed by the P0 parity check.
   - (B) 10 / 3.
   - (C) 7 / 3 (the repo's current value).
4. **When should sample 2 alert?**
   - **(A, recommended)** Once, when both turn green, then a cooldown.
   - (B) Only when the 15m turns green while the 5m is already green.
   - (C) At every 5m close while both are green.
5. **Where should alerts appear?**
   - **(A, recommended)** A desk alert with a chart marker, quiet tier, no sound.
   - (B) Also the ACTION tier with a badge.
   - (C) Telegram. This stays OFF under the safe defaults and would need its own decision.
6. **Replay before live?**
   - **(A, recommended)** The replay report plus 10 observe-only sessions, then pop-ups.
   - (B) Pop-ups immediately, labelled UNPROVEN.
7. **Which instruments first?**
   - **(A, recommended)** NIFTY spot only, with futures used only for volume.
   - (B) NIFTY and BANKNIFTY.
   - (C) Add the F&O stocks.
8. **How should rules be edited?**
   - **(A, recommended)** The YAML file, with lead help, at first; a form editor in P5.
   - (B) Build the form editor first.

---

## 9. Honest limits of this report

- The book sources (Wilder, Appel, Lane, Lambert, Bollinger, Donchian, Granville, Hosoda, Elder, Crabel, Ochoa,
  Shannon) are cited by their bibliographic records. **Their text was not re-read** for this ticket. The formulas given
  are the standard ones and match the repo code and platform documentation where checked.
- Kite's own chart defaults (Supertrend, ATR smoothing) were **not** found in any primary source. That is why P0
  exists.
- The Kite days-per-request limits come from the developer forum, not the official docs.
- No number in §5 is calibrated. Every one is a user value or "to calibrate".

## 10. Sources (all read 9 Oct 2026)

| Id | Source | URL |
|---|---|---|
| S1 | Kite Connect v3, WebSocket streaming (3000 instruments per connection, 3 connections per key, index packets without volume, mode sizes) | https://kite.trade/docs/connect/v3/websocket/ |
| S2 | Kite Connect v3, Historical candle data (intervals; `oi`, `continuous` = day candles for expired NFO/MCX futures) | https://kite.trade/docs/connect/v3/historical/ |
| S3 | Kite Connect v3, Exceptions and rate limits (quote 1/s, historical 3/s, orders 10/s, other 10/s) | https://kite.trade/docs/connect/v3/exceptions/ |
| S4 | Kite developer forum, per-request interval limits (forum-reported) | https://kite.trade/forum/discussion/comment/52670/ ; https://kite.trade/forum/discussion/6184/kiteconnect-exceptions-inputexception-interval-exceeds-limit-185-days ; https://medium.com/@algotrading0103/extracting-historical-data-through-kites-historical-api-for-algorithmic-trading-6b1a82e1e293 |
| S5 | Kite forum, Supertrend values differ from Zerodha's chart; practitioner notes | https://kite.trade/forum/discussions/tagged/supertrend-indicator/p1 ; https://www.kotakneo.com/stockshaala/swing-trading-strategies/the-supertrend-indicator/ |
| S6 | TradingView Help Center, Supertrend (created by Olivier Seban; band calculation) | https://www.tradingview.com/support/solutions/43000634738-supertrend/ |
| S6b | TradingView community scripts stating the built-in defaults ATR 10, factor 3 | https://pl.tradingview.com/script/nu03eHXg/ ; https://es.tradingview.com/script/HjyQu7WT-Supertrend-Oscillator-TR/ |
| S7 | Zerodha Varsity, Module 6 ch. 13 *Max Pain & PCR Ratio* (contrarian PCR; 1.3 / 0.5; backtest per index) | https://zerodha.com/varsity/chapter/max-pain-pcr-ratio/ |
| S7b | Zerodha Z-Connect, Open interest, max pain, PCR ("a theory, may or may not work") | https://zerodha.com/z-connect/queries/stock-and-fo-queries/open-interest-maxpain-put-call-ratiopcr |
| S8 | Zerodha Varsity, Module 2 ch. 13 *Moving Averages* | https://zerodha.com/varsity/chapter/moving-averages/ |
| S9 | Wilder, *New Concepts in Technical Trading Systems*, Trend Research 1978, ISBN 978-0-89459-027-6 (RSI, ATR, ADX/DMI, Parabolic SAR); bibliographic record | https://www.abebooks.com/9780894590276/New-Concepts-Technical-Trading-Systems-0894590278/plp ; https://www.macroption.com/new-concepts-in-technical-trading-systems/ |
| S10 | Zerodha Varsity, Module 2 *Indicators (Part 1)* (RSI 14; 70/30) | https://zerodha.com/varsity/chapter/indicators-part-1/ |
| S11 | Zerodha Varsity, Module 2 ch. 15 *Indicators (Part 2)*: MACD 12/26/9, Bollinger 20/2 | https://zerodha.com/varsity/chapter/indicators-part-2/ |
| S12 | Zerodha Varsity, *Open Interest* (build-up table) | https://zerodha.com/varsity/chapter/open-interest/ |
| S13 | Zarattini & Aziz (2023), *Volume Weighted Average Price (VWAP): The Holy Grail for Day Trading Systems*, SSRN 4631351 | https://concretumgroup.com/volume-weighted-average-price-vwap-the-holy-grail-for-day-trading-systems/ |
| S13a | Zarattini & Aziz (2023), *Can Day Trading Really Be Profitable?* (5-min ORB, QQQ 2016-2023), SSRN 4416622 | https://papers.ssrn.com/abstract=4416622 |
| S13b | QuantConnect replications reporting weaker results | https://www.quantconnect.com/research/18444/opening-range-breakout-for-stocks-in-play/ |
| S13c | Zarattini, Barbon & Aziz (2024), *A Profitable Day Trading Strategy for the U.S. Equity Market*, SSRN 4729284 / SFI WP 24-98 | https://ideas.repec.org/p/chf/rpseri/rp2498.html |
| S14 | Crabel, *Day Trading with Short Term Price Patterns and Opening Range Breakout*, Traders Press 1990, ISBN 0934380171; bibliographic | https://en.wikipedia.org/wiki/Toby_Crabel ; https://oxfordstrat.com/trading-strategies/narrow-range/ |
| S15 | tastylive, IV rank versus IV percentile | https://tastylive.com/shows/options-jive/episodes/difference-between-iv-rank-and-iv-percentile-02-19-2016 |
| S16 | Berkowitz, Logue & Noser (1988), *The Total Cost of Transactions on the NYSE*, J. Finance 43(1) 97-112 (VWAP benchmark); secondary record | https://en.wikipedia.org/wiki/Volume-weighted_average_price |
| S17 | Shannon, *Maximum Trading Gains with Anchored VWAP* (author page) | https://alphatrends.net/anchored-vwap-book/ |
| S18 | StockCharts, *Using Keltner Channels* (default 20, 2.0, 10) | https://articles.stockcharts.com/article/articles-chartwatchers-2008-08-using-keltner-channels/ |
| S19 | NSE, India VIX (methodology summary) | https://www.nseindia.com/products-services/indices-indiavix-index |
| S20 | Bajgrowicz & Scaillet (2012), *Technical trading revisited: False discoveries, persistence tests, and transaction costs*, JFE 106(3) 473-491 | https://ideas.repec.org/a/eee/jfinec/v106y2012i3p473-491.html |
| S21 | Sullivan, Timmermann & White (1999), *Data-Snooping, Technical Trading Rule Performance, and the Bootstrap*, J. Finance 54(5) 1647-1691 | https://ideas.repec.org/p/fmg/fmgdps/dp303.html |
| S22 | Bailey & López de Prado (2014), *The Deflated Sharpe Ratio*, JPM 40(5) | https://papers.ssrn.com/abstract=2460551 |
| S23 | Marshall, Young & Rose (2006), *Candlestick technical trading strategies: Can they create value for investors?*, JBF 30(8) 2303-2323 | https://ideas.repec.org/a/eee/jbfina/v30y2006i8p2303-2323.html |
| S24 | Lu, Shiu & Liu (2012), *Profitable candlestick trading strategies: the evidence from a new perspective*, Review of Financial Economics 21(2) 63-68 | https://ideas.repec.org/a/wly/revfec/v21y2012i2p63-68.html |
| S25 | Zerodha Varsity, Module 2 ch. 11 *Support and Resistance* | https://zerodha.com/varsity/chapter/support-resistance/ |
| S26 | Ochoa, *Secrets of a Pivot Boss* (2010); CPR formula and attribution (secondary) | https://optionstradingiq.com/book-review-of-secrets-of-a-pivot-boss/ ; https://en.wikipedia.org/wiki/Pivot_point_(technical_analysis) |
| S27 | Lo, Mamaysky & Wang (2000), *Foundations of Technical Analysis*, J. Finance 55(4) 1705-1765 | https://www.nber.org/papers/w7613 |
| S28 | Park & Irwin (2007), *What do we know about the profitability of technical analysis?*, J. Econ. Surveys 21(4) 786-826 (survey) | https://ideas.repec.org/a/bla/jecsur/v21y2007i4p786-826.html |

Repo evidence used:
- `core/signal_engine/{bars,indicators,rules,scanner,filters,warmup}.py`
- `core/config/{signal_engine,indicators,insight_signals,costs,session_schedule,alerts}.yaml`
- `core/orchestrator/{indicators,pipeline}.py`, `core/orchestrator/ideas/{staged,series}.py`
- `core/insight_data/{options,signals,snapshots}.py`, `core/orchestrator/option_guide.py`
- `core/replay_lab/baseline.py`, `docs/BACKTEST.md`
- `docs/reviews/2026-10/13-engine-validation.md`, `docs/reviews/2026-10/postsession-2026-10-09/T-557-exit-study.md`
