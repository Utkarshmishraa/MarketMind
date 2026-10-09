# Post-session review 9 Oct 2026, part A: signals and ideas (quant / index-options)

Claude quant review agent, 9 Oct 2026, after the close (16:00-18:30 IST). This was a read-only review. The live services
received GET requests only (Orchestrator :8001, Insight :8004, signal engine :8005). Files on the live machine were only
read: the signal-engine Parquet bars, `replay_lab/data/minute_history`, and the `mia-collector` journal. No settings
were changed, nothing was restarted, no secrets were read, and nothing was committed. The probe scripts are in the
session scratchpad and are not part of the repository.

Client feedback being answered: "none of the targets were better suggestion or idea", and "we didn't get a single Nifty
CE buying option... market went so much up... also it went sideways later."

## Summary of findings

| # | Finding | Severity | Evidence |
|---|---|---|---|
| F1 | **The signal engine used a stale previous close (PDC) all day: 7 Oct's close instead of 8 Oct's.** It affected 203 of 215 symbols, NIFTY 50 and NIFTY BANK included. The first tick at 08:46 carried Kite's `close` field for the session before. The engine latches that value for the whole session (`service.py` `pdc_from_tick`) and logs the conflict with its own stored close only as an INFO `pdc_mismatch`, which it repeated 203 times at every rebuild. As a result, on a +1.3 % NIFTY day the desk scanner showed 133 falling vs 53 rising and tagged NIFTY GAP_DOWN (it actually opened +0.37 %). The CE `pdc` and pre-filter conditions failed for NIFTY all day, and 15 of the engine's 22 signals (all PE) would have failed the pdc / pre-filter checks with the correct close. | **HIGH (data-correctness bug)** | §1.3 |
| F2 | **No NIFTY rule could fire today, by design.** 9 Oct was an **inside day**: high 22,580.75 (14:18) < PDH 22,599.05, and low 22,294.75 > PDL 22,179.90. The staged PDH/PDL rule cannot fire on an inside day. NIFTY came within **18.3 points (0.08 daily ATR)** of the trigger. Over the last 348 sessions, 35 were inside days (10 %), and **only 4 (1.1 %) were inside days with a range of at least 1 ATR**, as today's was (1.2 ATR). So today was a rare trend-inside-the-range day that the rule set has no setup for. | Design gap | §1.1, §1.2 |
| F3 | **The signal engine would not have given a NIFTY CE even with the correct PDC.** On every 5-minute bar its macro filter failed: the 5m close stayed below the 15m EMA200 (22,629-22,658), and 1H RSI was below 50 until 14:15. That filter admits only continuation of the multi-day trend, and the multi-day trend was down (22,776 on 6 Oct to 22,232 on 8 Oct). From 12:40 the 5m ATR floor (0.10 % of price, "UNCALIBRATED placeholder") also failed for both indices. BANKNIFTY passed the macro filter from 10:15 but never pulled back to the 5m EMA44. | Design | §1.3 |
| F4 | **The targets are structurally weak.** T1 is a median **0.73 R** from entry, because `target_atr` 0.28 sits against `stop_atr` 0.44 plus a 12 % premium floor. Exiting at T1 therefore needs a T1 hit rate above 1 / 1.73 = **57.8 % to break even before costs**. Today's rate was 17 of 52 (33 %). The 49-session development backtest shows 51.7-52.3 % (audit A-012). Varsity's checklist asks for at least 1.3 reward per unit of risk. `target_atr` is an imitation fit to an external service (A-012), not an edge fit. | HIGH (method) | §2, §3.1 |
| F5 | **When T1 is hit, the recorded result is ₹0.** There is no partial booking (`realised_legs: []`, `final: false`), and trailing (`lock_r` 0.75) sets the stop to about entry once T1 (0.73 R) prints. So COLPAL, TCS, EICHERMOT, SUPREMEIND, APOLLOHOSP, SAGILITY, MANAPPURAM, ITC and BSE show "T1 hit", then close at 0.0 %. Of 25 closed option ideas, 11 were stopped at -14.6 to -26.3 %, 2 won (+15.4 %, +21.8 %), and 12 closed between 0 and -5.4 %. | HIGH (product + method) | §2.3 |
| F6 | **The premium targets are priced once, at IDEA time, with the IDEA's IV and no time decay.** They are not re-priced at activation, even when activation comes hours later (median lag 7 min, 7 ideas lagged 60 min or more, maximum 301 min). In 5 ideas the underlying reached the T1 underlying level but the premium never reached T1. For example, HDFCLIFE activated at 14:46 with the spot 0.31 ATR past the IDEA spot, which is beyond the T1 move, while the premium sat only at entry. | MEDIUM-HIGH | §2.2 |
| F7 | **The targets are far for the time left.** From the activation spot, T1 needed a median of 0.22 daily ATR more and T3 needed 0.70 ATR. The median favourable move actually available before the close was 0.16 ATR. Only 2 of 52 ideas saw the underlying reach the T3 level, and 21 of 52 saw it reach T1. Of the 11 ideas activated after 12:30, none reached T2. | MEDIUM | §2.2 |
| F8 | The APPROACHING notice **can never fire for an index**, because it needs a volume ratio and Kite index bars have no volume. NIFTY closed within 0.25 ATR of PDH for 64 minutes from 13:58. BANKNIFTY broke its PDH at 09:32 and held above it on every bar after 09:45 (329 of 329). It is not scanned (user decision D-A). | MEDIUM | §1.2 |
| F9 | The observed-signals board recorded **no outcome for any of today's 20 observed signals** (`tracking_reason: SESSION_OVER_NO_SAMPLES`), so observe mode builds no evidence. A bar re-check of the 22 engine signals gives a mean of **-0.42 R** gross: 5 targets and 14 stops at 1 R. | MEDIUM | §1.3 |

Corrections to `t538-fno-diagnosis.md`, which was written at 12:18 before the afternoon leg:
- The session high was **22,580.75 at 14:18**, not 22,531.
- The Kite 1-minute PDL is **22,179.90**. The figure 22,187.05 was the recorder's.
- INDEX_PLAN's bearish level (22,295) is the **opening-range low**: `staged.index_levels` uses `min(opening.low)`. So the plan is PDH on the bull side and ORB on the bear side, which is asymmetric.

---

## 1. NIFTY on 9 Oct

### 1.1 Session reconstruction

Source: signal-engine 1-minute bars (`market_minds/bars_1m/symbol=NIFTY_50/date=2026-10-09`, 359 bars from 09:15 to
15:13; the index's continuous session ends at 15:15 per `session_schedule.yaml`). The previous day comes from
`minute_history/day/NIFTY_50.json` (KITE_HISTORICAL). Daily ATR14 is Wilder's, through 8 Oct.

| Item | NIFTY 50 | NIFTY BANK |
|---|---|---|
| 8 Oct O / H / L / C | 22,599.05 / 22,599.05 / 22,179.90 / 22,231.80 | 55,042.90 / 55,043.00 / 54,383.15 / 54,515.05 |
| Daily ATR14 (Wilder) | 238.0 (1.07 %) | 679.9 |
| 9 Oct open (gap vs PDC) | 22,314.95 (+0.37 %) | 54,746.25 (+0.42 %) |
| 9 Oct high / low | 22,580.75 (14:18) / 22,294.75 (09:25) | 55,419.30 (14:18) / 54,617.20 (09:15) |
| Range / ATR | 286.0 / **1.20** | 802.1 / 1.18 |
| Last bar 15:13 | 22,527.50 | 55,237.50 |
| Inside day? | **Yes** (H < PDH by 18.3, L > PDL by 114.9) | No: broke PDH 55,043 at 09:32 and held above |
| OR15 (09:15-09:29) | H 22,383.45 / L 22,294.75; first 1m close above at **09:33** (22,388.20); never traded back below the OR15 low | H 54,981.50; first close above at 09:31 |
| OR30 (09:15-09:44) | H 22,433.35; first close above at **09:46** (22,441.20) | H 55,191.60; first close above at 09:56 |

Half-hour path for NIFTY (O / H / L / C):

| Window | O | H | L | C |
|---|---|---|---|---|
| 09:15-09:44 | 22,314.95 | 22,433.35 | 22,294.75 | 22,428.75 |
| 09:45-10:14 | 22,429.05 | 22,502.75 | 22,426.85 | 22,480.70 |
| 10:15-10:44 | 22,480.75 | 22,515.95 | 22,461.20 | 22,499.10 |
| 10:45-11:14 | 22,498.90 | 22,514.15 | 22,480.20 | 22,496.40 |
| 11:15-11:44 | 22,496.50 | 22,534.40 | 22,472.05 | 22,486.70 |
| 11:45-12:14 | 22,486.40 | 22,497.20 | 22,446.10 | 22,470.05 |
| 12:15-12:44 | 22,470.00 | 22,488.20 | 22,460.20 | 22,477.35 |
| 12:45-13:14 | 22,477.20 | 22,515.30 | 22,475.10 | 22,503.35 |
| 13:15-13:44 | 22,503.10 | 22,530.30 | 22,495.25 | 22,526.15 |
| 13:45-14:14 | 22,526.25 | 22,560.65 | 22,515.05 | 22,544.40 |
| 14:15-14:44 | 22,544.40 | 22,580.75 | 22,539.25 | 22,562.25 |
| 14:45-15:13 | 22,562.45 | 22,571.00 | 22,523.45 | 22,527.50 |

The day had three parts: a trend leg from 09:25 to 10:15 (+208 points, 0.87 ATR); a range with a 0.37 ATR pullback from
10:15 to 13:00 (22,534 down to 22,446); then a second leg to 22,580.75 at 14:18 and a fade into the close. The
client's "it went sideways later" matches the 10:15-13:00 range.

NIFTY weekly 13 Oct CE premiums (Insight `/api/option-chart/candles/NIFTY`, Kite 5-minute):

| Contract | 09:30 close | 09:35 | 09:45 | 11:15 | 12:00 | 14:15 | Day high (time) | 15:25 |
|---|---|---|---|---|---|---|---|---|
| NIFTY26O1322400CE | 140.55 | 153.60 | 174.70 | 217.00 | 171.70 | 242.80 | 255.55 (14:15) | 210.35 |
| NIFTY26O1322500CE | 90.80 | 101.20 | 117.95 | 150.30 | 114.40 | 169.10 | 180.00 (14:15) | 137.75 |

### 1.2 Existing rules that came close, and why none fired

| Rule (code) | Condition | Today | Why no idea |
|---|---|---|---|
| STAGED_BREAKOUT CE (`staged.find_watch`) | 1m close > PDH 22,599.05, held 15 min, 09:45-14:30 | Best close 22,57x; high 22,580.75 at 14:18 | 18.3 points (0.08 ATR) short. Inside day. |
| STAGED_BREAKDOWN PE | 1m close < PDL 22,179.90 | Low 22,294.75 | 115 points short |
| INDEX_PLAN 09:30 (`index_levels`) | Posts levels only | "bullish above 22,599; bearish below 22,295" | It is a plan, not an option idea. Its bear level is the OR15 low; its bull level is PDH, not the OR high. |
| APPROACHING (`staged.find_approaching`, on since 9 Oct) | Close within 0.25 ATR of PDH (≥ 22,539.5) and volume ratio ≥ 1.5 | 64 closes ≥ 22,539.5 from 13:58 | **Can never fire on an index.** `average` volume is 0 for Kite index bars, so `average and ...` is False (F8). |
| Slow intraday-option family | Needs `tokens[symbol]` and `daily_bars(symbol)` | Not applicable to NIFTY | By design (T-538) |
| Signal engine CE (44/200 pullback) | Macro + PDC + pre-filter + EMA44 touch + RSI zone/cross + big candle + volume + ATR | See §1.3 | Macro filter failed on every bar |
| BANKNIFTY | Not a staged target (D-A) | PDH breakout at 09:32, held all day | Not scanned |

How rare this day was (`minute_history/day`, 19 May 2025 to 9 Oct 2026, 348 sessions):

| | NIFTY 50 | NIFTY BANK |
|---|---|---|
| Inside days (H ≤ PDH and L ≥ PDL) | 35 (10.1 %) | 36 |
| Inside days with range ≥ 1 × ATR14 | **4 (1.1 %)** | 8 |
| Up-break only / down-break only / both | 138 / 146 / 29 | 136 / 139 / 37 |

"Break" here means any trade beyond the level. The staged rule is stricter: a 15-minute hold of 1-minute closes after
09:45.

### 1.3 What the signal engine observed, and why there was no NIFTY CE

**Live engine.** `/state` at 15:40 shows NIFTY 50 in WATCH with 0 signals, `pdc 22,603.05`, `atr14 17.9`, `ema44
22,515`. `/signals?date=2026-10-09` shows 22 triggers (18 OBSERVED, 2 FAILED, 2 DUPLICATE), **none on NIFTY 50 or NIFTY
BANK**, 19 PE and 3 CE.

**F1: stale PDC.** Evidence:
- `/state` PDC equals 7 Oct's close for both indices: NIFTY 22,603.05 and NIFTY BANK 55,055.55. The day file shows 8 Oct
  closes of 22,231.80 and 54,515.05.
- For stocks, 144 of 215 PDCs match the 7 Oct last bar within 0.3 %, 52 match neither day closely, and 19 match 8 Oct.
  The scanner's own rows are inconsistent: JUBLFOOD has PDC 460.6 with PDH 456.7 and PDL 426.2, a previous close above
  the previous high, which is impossible.
- Journal: `pdc_mismatch` first appears at **08:46:04 IST** (NIFTY `tick_pdc 22603.05` vs `stored_close 22215.8`,
  1.74 %). It repeats for **203 symbols at every rebuild** until the close (03:16, 03:21, 03:22, 03:38, 04:30 … 09:18
  UTC). It is logged at INFO level only.
- Mechanism (`signal_engine/service.py` ~l.646): the first tick with `prev_close > 0` sets `rt.pdc` and
  `pdc_from_tick = True` for the session. `bars.check_pdc` lets the tick win over the stored close, whatever the size of
  the deviation. The design is right in intent: since the closing auction began on 3 Aug, the official close often differs
  from the last 1-minute close (the `check_pdc` docstring records deviations above 0.3 % on a material share of days). But a tick received **before the session opens** still describes
  the previous session. Kite's WebSocket documentation lists the field only as "Close price" ("Close of the day" for
  indices) and does not say when it rolls over (https://kite.trade/docs/connect/v3/websocket/, opened 9 Oct 2026). So
  the engine should not trust a pre-open value.
- Effect on NIFTY CE in the live engine: with PDC 22,603, `price > PDC` was false on every bar, because the high was
  22,580. The pre-filter needs ≥ +0.5 % vs PDC (about 22,716) and was also false. The same stale PDC made every stock
  that fell on 8 Oct look "Falling" today, which **enabled PE and blocked CE** across the universe. Today's 19 PE vs 3 CE
  on a rally day fits that.
- Re-check of the 22 signals with the correct PDC (8 Oct last 1-minute close; the official CAS close can differ from it, and
  several signals are marginal, e.g. INDIGO -0.01 %, OFSS +0.03 %, so treat the count as approximate): **15 of 22 fail** the pdc or pre-filter condition, all of them PE (OFSS ×2, INDIGO, TORNTPHARM,
  OBEROIRLTY, DMART, UJJIVANSFB, IREDA, PIDILITIND, CROMPTON, DIXON, GVT&D, PIIND, BOSCHLTD, NBCC). Their bar outcomes
  were no worse than those of the 7 that pass (both groups average about -0.47 R at 1 R). This is a correctness bug,
  not proof that fixing it improves P&L today.

**F3: with the correct PDC.** I replayed the engine's own rules (`signal_engine.replay_report.run_symbol`, live config
hash `6b0d39d57dd998af`) on `minute_history` plus the 6-9 Oct Parquet bars, which carry FUT volume. The replay takes
PDC from the stored last close: 22,205.15 for 8 Oct (Parquet ends 15:14). Result for 6-9 Oct: **NIFTY 0 signals, 0
armed. BANKNIFTY armed CE once (6 Oct) and PE once (8 Oct), 0 signals.**

Conditions on the CE side for NIFTY on 9 Oct (selected 5m closes):

| 5m close | 15m EMA200 (close must be above) | 1H RSI (> 50) | PDC 22,205 | Pre-filter vs PDC | Volume ratio (≥ 1.5) | 5m ATR vs floor | Failing |
|---|---|---|---|---|---|---|---|
| 09:30 | 22,375 < 22,658 ✗ | 27.9 ✗ | ✓ | +0.77 % ✓ | 2.09 ✓ | 39.9 ≥ 22.4 ✓ | macro ×2, touch, zone, cross |
| 10:00 | 22,460 < 22,653 ✗ | 27.9 ✗ | ✓ | +1.15 % ✓ | 0.98 ✗ | ✓ | + big candle, volume |
| 11:20 | 22,528 < 22,646 ✗ | 48.6 ✗ | ✓ | ✓ | 1.26 ✗ | ✓ | |
| 12:05 | 22,464 < 22,641 ✗ | 48.6 ✗ | ✓ | ✓ | 2.34 ✓ | 24.7 ≥ 22.5 ✓ | macro ×2, EMA44 touch, big candle |
| 13:00 | 22,512 < 22,635 ✗ | 47.2 ✗ | ✓ | ✓ | 1.08 ✗ | 20.6 < 22.5 ✗ | ATR floor from 12:40 |
| 14:15 | 22,544 < 22,629 ✗ | **51.7 ✓** | ✓ | ✓ | 0.97 ✗ | 19.3 < 22.5 ✗ | macro EMA200, touch, zone, cross, ATR |

The 12:05 bar was the nearest to a CE trigger. That was the end of the mid-session pullback: RSI zone, RSI cross, volume
and ATR all passed. It still failed the macro filter, the EMA44 touch and the big candle. **So no, the engine would not
have produced a CE buy on NIFTY at any time today.** The rule set is built for pullbacks inside an established
multi-session trend (15m EMA200 ≈ 8 sessions), and today was a rebound against that trend.

**F9: observed-signal outcomes.** `/api/orchestrator/observed-signals` lists 20 signals, all `EXPIRED` with
`tracking: null, SESSION_OVER_NO_SAMPLES`. A bar re-check with `replay_report.measure_outcome` (1R / 1.5R, stop at
invalidation, ambiguous bar = stop, exit 14:30) gives: at 1 R, 5 targets, 14 stops and 3 time exits, mean **-0.42 R**;
at 1.5 R, mean -0.39 R. Gross, before costs, n = 22 from one session, so this is not evidence of anything except that
observe mode is not collecting its own evidence.

---

## 2. Quality of today's ideas

Data: `/api/orchestrator/ideas?limit=500&session=2026-10-09&events=full` returned 127 ideas. Of these, **64 activated**:
52 OPTION (staged) and 12 EQUITY. Bars: `/api/orchestrator/ideas/{id}/chart?timeframe=5m`, contract and underlying
(Kite 5-minute). Method:
- Path from the first 5-minute bar starting at or after activation, to 15:30. The partial activation bar is left out.
- Stop = the activation's initial stop, static, with no trailing. A bar touching both the stop and a target counts as
  the stop (repo rule T-053).
- R = entry - initial stop. MFE and MAE are in R up to the stop or the close. MAE can exceed 1 R when a 5-minute bar
  gaps through the stop.
- Daily ATR is recovered as |IDEA spot - underlying_invalidation| / `stop_atr` 0.44, the same ATR `staged_levels` used.
- Underlying "needed" = distance from the activation spot to the IDEA-time T1 / T3 underlying levels (IDEA spot ±
  0.28 / 0.76 ATR). "Available" = the best favourable underlying move after activation, to the close.
- All figures are gross, before costs.

### 2.1 Summary (52 option ideas)

| Metric | Value |
|---|---|
| T1 before the static stop | **17 (33 %)**: 11 T1 only, 3 T1 then stop, 2 T2, 1 T3 |
| Stop first | 11 (21 %) |
| Neither by the close | 24 (46 %); median close value -0.18 R |
| Median initial risk | 21.8 % of premium |
| Median T1 / T3 distance | **0.73 R / 2.11 R** |
| Median MFE / MAE | 0.41 R / 0.65 R |
| Median minutes to T1 (17 hits) | 51 (range 7-175) |
| Policy "exit all at T1, static stop, else exit at close" | mean **-0.10 R** per idea (sum -5.3 R) |
| Policy "hold for T3, static stop, else exit at close" | mean **-0.26 R** (sum -13.7 R) |
| CE ideas / PE ideas | 33 (T1 14, stop 6) / 19 (T1 3, stop 5) |
| By activation time 09:15-10:30 / 10:30-12:30 / 12:30-15:30 | T1 6 of 17 / 9 of 24 / 2 of 11; stops 7 / 4 / 0 |
| Engine-recorded closes (25) | 11 stops (-14.6 to -26.3 %), 2 wins (+15.4, +21.8 %), 9 at 0.0 % after T1 or trailing, 3 at -3.8 to -5.4 % |

### 2.2 Are the targets realistic for the time left?

| Measure (daily ATR units) | Median |
|---|---|
| Underlying move still needed for T1 from the activation spot | 0.22 |
| … for T3 | **0.70** |
| Favourable move available from activation to the close | **0.16** |
| The underlying's full-day range today | 1.00 |
| Ideas whose underlying reached the T1 level / T3 level after activation | 21 / **2** of 52 |
| Underlying reached the T1 level but the premium did not reach T1 | 5: HDFCLIFE, ADANIPORTS, HINDPETRO, FORTIS, KOTAKBANK |
| Premium reached T1 without the underlying reaching it | 1: ANANDRATHI |

Reading:
1. The ideas fire after a PDH or PDL break has already used part of the day's range. Asking for another 0.76 ATR (T3) in
   the same direction asks for about three quarters of a whole day's typical range after the breakout. Only 2 of 52
   underlyings delivered it today.
2. Targets are priced at IDEA time with the IDEA's IV and the IDEA's time to expiry (`staged_levels(…, posted_at, …)`),
   and are never re-priced. For late activations the theta between IDEA and target, plus any IV change, makes the
   premium target need more underlying movement than the label implies. HDFCLIFE is the extreme case: IDEA at 09:45,
   activation at 14:46 with 44 minutes left, and the spot already 0.31 ATR past the IDEA spot (beyond T1's 0.28), while
   the premium was only at entry.
3. T1 at 0.73 R combined with trailing `lock_r` 0.75 means a T1 touch moves the stop to about entry (F5). The client
   sees "target hit" and a ₹0 result.

### 2.3 Per-idea evidence (all 52 activated option ideas)

Columns: "Bars result" uses the static initial stop on 5-minute bars ("T1>STOP" = T1 hit, then the stop). "Close R" is
the premium at the 15:25 bar close vs entry, in R. "Engine record" is the Orchestrator's own 1-minute lifecycle,
including trailing; it can differ from the static bar check.

| # | Underlying | Side | Idea / active (IST) | Min left | Entry | Stop (risk %) | T1 / T2 / T3 | T1 in R | Bars result (static stop) | Min to T1 | MFE R | MAE R | Close R | Und. move needed T1 / T3 (ATR) | Und. move available (ATR) | Und. target levels reached | Engine record |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | SONACOMS | PE | 09:45 / 09:46 | 344 | 21.6 | 17.5 (19.0) | 24.5 / 27.5 / 30.5 | 0.71 | STOP | - | 0.04 | 1.16 | -0.95 | 0.3 / 0.78 | 0.06 | 0 of 3 | stop -18.98% |
| 2 | COLPAL | CE | 09:46 / 09:47 | 343 | 44.1 | 36.0 (18.4) | 50.0 / 55.0 / 61.0 | 0.73 | T1>STOP | 8 | 1.22 | 1.0 | -2.05 | 0.13 / 0.61 | 0.52 | 2 of 3 | T1 then trail stop 0.0% |
| 3 | TCS | CE | 09:45 / 09:49 | 341 | 48.1 | 36.5 (24.1) | 57.0 / 65.0 / 73.0 | 0.77 | T1>STOP | 36 | 1.11 | 1.16 | -0.96 | -0.03 / 0.45 | 0.28 | 2 of 3 | T1 then trail stop 0.0% |
| 4 | MOTHERSON | PE | 09:50 / 09:50 | 340 | 2.98 | 2.25 (24.5) | 3.5 / 4.0 / 4.55 | 0.71 | STOP | - | 0.38 | 1.03 | -0.82 | 0.28 / 0.76 | 0.15 | 0 of 3 | stop -25.17% |
| 5 | KOTAKBANK | CE | 09:45 / 09:50 | 340 | 8.0 | 6.1 (23.8) | 9.4 / 10.5 / 12.0 | 0.74 | OPEN_EOD | - | 0.42 | 0.39 | -0.39 | 0.14 / 0.62 | 0.18 | 1 of 3 | open |
| 6 | FORTIS | CE | 09:49 / 09:51 | 339 | 20.1 | 15.5 (22.9) | 23.5 / 26.5 / 29.5 | 0.74 | STOP | - | 0.41 | 1.22 | -1.09 | 0.12 / 0.6 | 0.18 | 1 of 3 | stop -22.89% |
| 7 | AMBER | PE | 09:45 / 09:54 | 336 | 164.0 | 129.0 (21.3) | 190.0 / 215.0 / 240.0 | 0.74 | OPEN_EOD | - | 0.14 | 0.98 | -0.83 | 0.22 / 0.7 | 0.12 | 0 of 3 | open |
| 8 | PAYTM | CE | 09:49 / 09:54 | 336 | 56.5 | 42.5 (24.8) | 67.0 / 76.0 / 87.0 | 0.75 | STOP | - | 0.13 | 1.03 | -1.11 | 0.23 / 0.71 | 0.08 | 0 of 3 | stop -24.78% |
| 9 | KEI | PE | 09:45 / 09:54 | 336 | 108.0 | 85.0 (21.3) | 125.0 / 141.0 / 158.0 | 0.74 | STOP | - | 0.0 | 1.17 | -0.87 | 0.3 / 0.78 | 0.06 | 0 of 3 | stop -21.3% |
| 10 | ABCAPITAL | CE | 09:53 / 09:58 | 332 | 8.7 | 7.0 (19.5) | 9.9 / 11.0 / 12.0 | 0.71 | T3 | 17 | 2.5 | 0.18 | 1.29 | 0.1 / 0.58 | 0.92 | 3 of 3 | T1,T2 then trail stop 21.84% |
| 11 | MANAPPURAM | CE | 09:52 / 10:03 | 327 | 8.1 | 6.25 (22.8) | 9.45 / 10.5 / 12.0 | 0.73 | T1>STOP | 7 | 0.86 | 1.05 | 0.22 | 0.11 / 0.59 | 0.24 | 1 of 3 | T1 then trail stop 0.0% |
| 12 | ICICIPRULI | CE | 09:47 / 10:04 | 326 | 13.2 | 10.5 (20.5) | 15.0 / 16.5 / 18.5 | 0.67 | OPEN_EOD | - | 0.26 | 0.61 | -0.3 | 0.12 / 0.6 | 0.03 | 0 of 3 | open |
| 13 | LTF | CE | 10:05 / 10:05 | 325 | 7.1 | 5.45 (23.2) | 8.3 / 9.4 / 10.5 | 0.73 | OPEN_EOD | - | 0.18 | 0.76 | -0.55 | 0.28 / 0.76 | 0.14 | 0 of 3 | open |
| 14 | EICHERMOT | CE | 10:05 / 10:08 | 322 | 150.0 | 122.0 (18.7) | 170.0 / 187.0 / 205.0 | 0.71 | T2 | 42 | 1.39 | 0.27 | 0.27 | 0.17 / 0.65 | 0.69 | 3 of 3 | T1 then trail stop 0.0% |
| 15 | SAGILITY | CE | 10:15 / 10:15 | 315 | 1.14 | 0.9 (21.1) | 1.3 / 1.45 / 1.6 | 0.67 | T1 | 10 | 0.92 | 0.67 | -0.37 | 0.28 / 0.76 | 0.3 | 1 of 3 | T1 then trail stop 0.0% |
| 16 | ANANDRATHI | PE | 09:50 / 10:17 | 313 | 69.1 | 59.0 (14.6) | 76.0 / 83.0 / 90.0 | 0.68 | STOP | - | 0.0 | 1.03 | 0.18 | 0.22 / 0.7 | 0.13 | 0 of 3 | stop -14.62% |
| 17 | PNBHOUSING | CE | 10:21 / 10:24 | 306 | 29.6 | 23.0 (22.3) | 34.5 / 39.0 / 43.5 | 0.74 | STOP | - | 0.06 | 1.0 | -0.99 | 0.25 / 0.73 | 0.02 | 0 of 3 | stop -22.3% |
| 18 | APOLLOHOSP | CE | 10:29 / 10:30 | 300 | 154.0 | 117.0 (24.0) | 181.0 / 205.0 / 235.0 | 0.73 | T1 | 90 | 1.14 | 0.34 | 1.0 | 0.32 / 0.8 | 0.51 | 1 of 3 | T1 then trail stop 0.0% |
| 19 | LODHA | PE | 10:29 / 10:30 | 300 | 24.9 | 19.0 (23.7) | 29.5 / 33.5 / 38.5 | 0.78 | OPEN_EOD | - | 0.69 | 0.63 | -0.41 | 0.34 / 0.82 | 0.24 | 0 of 3 | trail stop -3.82% |
| 20 | TECHM | CE | 10:24 / 10:32 | 298 | 35.4 | 27.5 (22.3) | 41.0 / 46.5 / 52.0 | 0.71 | STOP | - | 0.0 | 1.02 | -0.75 | 0.2 / 0.68 | -0.04 | 0 of 3 | stop -22.32% |
| 21 | JSWENERGY | PE | 09:51 / 10:40 | 290 | 11.3 | 9.0 (20.4) | 13.0 / 14.5 / 16.0 | 0.74 | OPEN_EOD | - | 0.15 | 0.72 | -0.39 | 0.22 / 0.7 | 0.11 | 0 of 3 | open |
| 22 | SUPREMEIND | PE | 10:44 / 10:45 | 285 | 76.2 | 57.0 (25.2) | 91.0 / 104.0 / 119.0 | 0.77 | T1 | 85 | 1.19 | 0.61 | -0.23 | 0.31 / 0.79 | 0.41 | 1 of 3 | T1 then trail stop 0.0% |
| 23 | UNOMINDA | CE | 10:40 / 10:46 | 284 | 24.4 | 18.0 (26.2) | 29.0 / 33.5 / 38.5 | 0.72 | OPEN_EOD | - | 0.48 | 0.44 | -0.12 | 0.36 / 0.84 | 0.3 | 0 of 3 | open |
| 24 | INFY | CE | 09:45 / 10:50 | 280 | 30.6 | 25.5 (16.7) | 34.0 / 37.5 / 41.0 | 0.67 | STOP | - | 0.18 | 1.16 | -0.8 | 0.13 / 0.61 | 0.04 | 0 of 3 | stop -16.67% |
| 25 | PAGEIND | PE | 10:54 / 11:01 | 269 | 612.0 | 445.0 (27.3) | 735.0 / 855.0 / 985.0 | 0.74 | OPEN_EOD | - | 0.49 | 0.54 | -0.13 | 0.35 / 0.83 | 0.08 | 0 of 3 | open |
| 26 | FEDERALBNK | CE | 10:00 / 11:01 | 269 | 8.2 | 6.7 (18.3) | 9.25 / 10.5 / 11.5 | 0.7 | T1 | 139 | 1.07 | 0.43 | 0.5 | 0.23 / 0.71 | 0.5 | 2 of 3 | T1 then open |
| 27 | RBLBANK | CE | 11:15 / 11:15 | 255 | 12.85 | 10.5 (18.3) | 14.5 / 16.0 / 17.5 | 0.7 | T1 | 160 | 1.0 | 0.09 | 0.79 | 0.28 / 0.76 | 0.43 | 1 of 3 | T1 then open |
| 28 | SBICARD | CE | 11:10 / 11:16 | 254 | 14.6 | 11.5 (21.2) | 17.0 / 19.0 / 21.0 | 0.77 | OPEN_EOD | - | 0.19 | 0.84 | -0.53 | 0.22 / 0.7 | 0.09 | 0 of 3 | open |
| 29 | M&M | CE | 11:12 / 11:20 | 250 | 46.8 | 36.0 (23.1) | 54.0 / 62.0 / 69.0 | 0.67 | OPEN_EOD | - | 0.07 | 0.89 | -0.66 | 0.13 / 0.61 | 0.0 | 0 of 3 | open |
| 30 | JUBLFOOD | PE | 11:23 / 11:35 | 235 | 9.2 | 6.75 (26.6) | 11.0 / 13.0 / 15.0 | 0.73 | OPEN_EOD | - | 0.41 | 0.41 | 0.02 | 0.17 / 0.65 | 0.15 | 0 of 3 | open |
| 31 | TIINDIA | PE | 11:25 / 11:36 | 234 | 50.0 | 37.0 (26.0) | 60.0 / 70.0 / 80.0 | 0.77 | OPEN_EOD | - | 0.27 | 0.82 | 0.27 | 0.21 / 0.69 | 0.07 | 0 of 3 | open |
| 32 | SHREECEM | CE | 10:16 / 11:36 | 234 | 521.0 | 420.0 (19.4) | 595.0 / 660.0 / 730.0 | 0.73 | T1 | 134 | 1.09 | 0.24 | 1.08 | -0.01 / 0.47 | 0.45 | 2 of 3 | T1 then open |
| 33 | BAJAJ-AUTO | CE | 11:11 / 11:37 | 233 | 171.0 | 126.0 (26.3) | 205.0 / 235.0 / 270.0 | 0.76 | STOP | - | 0.38 | 1.02 | -1.24 | 0.14 / 0.62 | 0.07 | 0 of 3 | stop -26.32% |
| 34 | JSWSTEEL | PE | 11:41 / 11:42 | 228 | 21.5 | 16.5 (23.3) | 25.0 / 28.5 / 32.5 | 0.7 | OPEN_EOD | - | 0.53 | 0.72 | -0.16 | 0.26 / 0.74 | 0.14 | 0 of 3 | trail stop -5.12% |
| 35 | HINDPETRO | PE | 11:23 / 11:44 | 226 | 8.4 | 6.75 (19.6) | 9.6 / 10.5 / 12.0 | 0.73 | OPEN_EOD | - | 0.64 | 0.36 | -0.21 | 0.08 / 0.56 | 0.19 | 1 of 3 | trail stop -5.36% |
| 36 | 360ONE | PE | 11:00 / 11:58 | 212 | 27.2 | 22.5 (17.3) | 30.5 / 33.5 / 37.0 | 0.7 | OPEN_EOD | - | 0.27 | 0.74 | -0.54 | 0.2 / 0.68 | 0.08 | 0 of 3 | open |
| 37 | LICI | CE | 10:40 / 12:05 | 205 | 6.7 | 5.1 (23.9) | 7.9 / 9.0 / 10.0 | 0.75 | T1 | 125 | 1.06 | 0.31 | 0.22 | 0.05 / 0.53 | 0.31 | 2 of 3 | T1 then open |
| 38 | SBIN | CE | 11:30 / 12:11 | 199 | 15.6 | 12.5 (19.9) | 18.0 / 20.0 / 22.5 | 0.77 | T1 | 129 | 0.87 | 0.32 | 0.31 | 0.27 / 0.75 | 0.34 | 1 of 3 | T1 then open |
| 39 | BSE | PE | 12:10 / 12:14 | 196 | 104.0 | 83.0 (20.2) | 119.0 / 134.0 / 149.0 | 0.71 | T1 | 51 | 0.85 | 0.22 | -0.03 | 0.21 / 0.69 | 0.3 | 1 of 3 | T1 then trail stop 0.0% |
| 40 | DMART | PE | 12:20 / 12:20 | 190 | 88.5 | 72.0 (18.6) | 100.0 / 111.0 / 123.0 | 0.7 | STOP | - | 0.14 | 1.17 | -0.08 | 0.28 / 0.76 | 0.05 | 0 of 3 | stop -18.64% |
| 41 | ANANDRATHI | PE | 12:24 / 12:25 | 185 | 65.0 | 55.0 (15.4) | 72.0 / 79.0 / 86.0 | 0.7 | T1 | 175 | 1.11 | 0.5 | 0.6 | 0.28 / 0.76 | 0.18 | 0 of 3 | open |
| 42 | ITC | CE | 12:35 / 12:35 | 175 | 4.65 | 3.4 (26.9) | 5.55 / 6.4 / 7.35 | 0.72 | T1 | 10 | 1.36 | 0.04 | 0.48 | 0.28 / 0.76 | 0.57 | 2 of 3 | T1 then trail stop 0.0% |
| 43 | BLUESTARCO | CE | 10:09 / 12:46 | 164 | 46.8 | 36.5 (22.0) | 54.0 / 61.0 / 68.0 | 0.7 | T2 | 14 | 1.38 | 0.0 | 0.32 | 0.07 / 0.55 | 0.44 | 2 of 3 | T1,T2 then trail stop 15.38% |
| 44 | UNITDSPR | CE | 12:47 / 12:55 | 155 | 34.5 | 27.5 (20.3) | 39.5 / 44.0 / 48.5 | 0.71 | OPEN_EOD | - | 0.28 | 0.49 | -0.03 | 0.26 / 0.74 | 0.2 | 0 of 3 | open |
| 45 | AUROPHARMA | CE | 13:00 / 13:00 | 150 | 37.35 | 30.0 (19.7) | 42.5 / 47.5 / 52.0 | 0.7 | OPEN_EOD | - | 0.56 | 0.18 | 0.05 | 0.28 / 0.76 | 0.23 | 0 of 3 | open |
| 46 | OIL | PE | 12:33 / 13:04 | 146 | 7.6 | 5.7 (25.0) | 9.05 / 10.5 / 12.0 | 0.76 | OPEN_EOD | - | 0.08 | 0.32 | -0.03 | 0.23 / 0.71 | 0.05 | 0 of 3 | open |
| 47 | ADANIPORTS | CE | 10:33 / 13:12 | 138 | 41.1 | 31.5 (23.4) | 48.0 / 55.0 / 62.0 | 0.72 | OPEN_EOD | - | 0.22 | 0.75 | -0.22 | 0.09 / 0.57 | 0.12 | 1 of 3 | open |
| 48 | CONCOR | CE | 14:05 / 14:05 | 85 | 10.4 | 8.15 (21.6) | 12.0 / 13.5 / 15.0 | 0.71 | OPEN_EOD | - | 0.27 | 0.8 | -0.67 | 0.28 / 0.76 | 0.13 | 0 of 3 | open |
| 49 | MFSL | PE | 13:47 / 14:14 | 76 | 24.8 | 17.0 (31.5) | 31.0 / 36.5 / 43.0 | 0.79 | OPEN_EOD | - | 0.19 | 0.29 | -0.02 | 0.2 / 0.68 | 0.06 | 0 of 3 | open |
| 50 | HDFCBANK | CE | 13:57 / 14:17 | 73 | 13.8 | 11.0 (20.3) | 16.0 / 18.0 / 20.0 | 0.79 | OPEN_EOD | - | 0.45 | 0.05 | 0.11 | 0.21 / 0.69 | 0.18 | 0 of 3 | open |
| 51 | VEDL | CE | 14:11 / 14:18 | 72 | 5.1 | 3.65 (28.4) | 6.2 / 7.2 / 8.3 | 0.76 | OPEN_EOD | - | 0.41 | 0.31 | -0.14 | 0.25 / 0.73 | 0.17 | 0 of 3 | open |
| 52 | HDFCLIFE | CE | 09:45 / 14:46 | 44 | 15.4 | 12.5 (18.8) | 17.5 / 19.5 / 21.5 | 0.72 | OPEN_EOD | - | 0.0 | 0.84 | -0.72 | -0.03 / 0.45 | -0.01 | 1 of 3 | open |

**Equity ideas (12).** All 12 are SELL: 10 BREAKOUT and 2 PULLBACK, 9 of them activated at 09:30, on a day NIFTY rose 1.3
% from its low. They are positional (D-001) with wide stops. None reached its target or stop by the close (median T1 =
0.5 R, MFE 0.13 R, MAE 0.2 R). One session says nothing about a positional family. The fact that all 12 were shorts is
recorded for the next review, not acted on here.

---

## 3. Method critique against primary or recognised sources

All URLs were opened 9 Oct 2026. Any number below that is not quoted from a source is marked **to calibrate by
backtest**.

### 3.1 Targets and stops for long options

| Topic | Source | What it says | Gap in MarketMind |
|---|---|---|---|
| Reward to risk | Zerodha Varsity, Technical Analysis, "The Dow Theory (Part 2)", section on RRR and the checklist, https://zerodha.com/varsity/chapter/dow-theory-part-2/ | The expected return per ₹1 risked should be at least ₹1.3; the author prefers 1.5. Stops go at S&R, targets at the next resistance. | T1 = 0.73 R (median), below 1.3. T2 ≈ 1.4 R meets it. The risk gate's own `risk_reward` check already fails on every staged idea (`risk_gate_at_entry.failed: ["risk_reward"]`). Targets are ATR multiples, not structure (S&R) levels. |
| Theta | Varsity, Options Theory, "Theta", https://zerodha.com/varsity/chapter/theta/ | "A long option (option buyer) will always have a negative theta". Decay accelerates near expiry. | `staged_levels` prices the targets with `years` fixed at IDEA time, so no decay to target time is modelled. |
| Vega / IV | Varsity, "Vega", https://zerodha.com/varsity/chapter/vega/ | Premium moves with volatility as well as direction; a buyer can be right on direction and still lose if IV falls. The effect is larger for OTM options. | Entry IV is assumed constant to target time. There is no IV-change check before or after activation. |
| Volatility stop and range by √time | Varsity, "Volatility Applications: Option Writing & Volatility Stoploss", https://zerodha.com/varsity/chapter/volatility-applications/ | Scale daily SD by √(days) to get the expected range for a period; set stops from volatility. | Targets use the **daily** ATR at any time of day. A move that is realistic at 09:45 is not realistic at 14:46. The remaining-session expected range (√ of the time left) is not used. The scaling method is published; the multiple is **to calibrate by backtest**. |
| Premium vs underlying mapping | The same Varsity chapters (delta, theta, vega) | Premium change ≈ delta × spot move + theta × time + vega × ΔIV | The mapping is right in form (Black-Scholes at entry IV) but static in time and IV (F6). |

### 3.2 Intraday index setups for trend days inside the previous range

| Method | Source | Relevance to 9 Oct |
|---|---|---|
| Opening-range breakout (ORB) | T. Crabel, *Day Trading with Short Term Price Patterns and Opening Range Breakout*, Traders Press, 1990, ISBN 978-0934380171 (bibliographic record: https://www.goodreads.com/book/show/2306346). C. Zarattini & A. Aziz, "Can Day Trading Really Be Profitable?", SSRN 4416622 (2023, rev. 2025), https://papers.ssrn.com/abstract=4416622 | An ORB uses **today's** opening range, so it can fire on an inside day. NIFTY OR15 broke at 09:33 and never revisited the OR15 low; OR30 broke at 09:46. One day is an anecdote (audit A-012 warns against fitting to a few sessions). Note the independent replication of the 2023 paper on five indices: "gross reproduced, net zero" (https://www.mql5.com/en/blogs/post/776235, a practitioner blog, not peer-reviewed). Costs decide this. |
| Intraday momentum from the open ("noise area" breakout, trailing stop) | C. Zarattini, A. Aziz & A. Barbon, "Beat the Market: An Effective Intraday Momentum Strategy for S&P500 ETF (SPY)", Swiss Finance Institute RP 24-97 (2024), https://ideas.repec.org/p/chf/rpseri/rp2497.html | Enter when price leaves a time-of-day noise band built from past sessions' moves from the open, and trail the stop. The authors use VWAP and band trailing stops. For the index, VWAP is unavailable by user decision D-002, so a FUT-VWAP variant needs that decision revisited. All band and lookback values are from SPY and **to calibrate by backtest** for NIFTY. |
| Market intraday momentum (first half hour predicts last half hour) | L. Gao, Y. Han, S. Z. Li & G. Zhou, "Market intraday momentum", *Journal of Financial Economics* 129 (2018) 394-414, https://profiles.wustl.edu/en/publications/market-intraday-momentum/ | Today, PDC to 09:45 was +0.89 % but the last half hour was -0.15 %, so it did not work today. It is listed because it is the main peer-reviewed result on intraday trend continuation in an index, and because it measures from the **previous close**, which needs a correct PDC (F1). |
| Pullback continuation (EMA / VWAP) | Already implemented (signal engine, user spec R-084) | Its macro filter is multi-session. A same-day trend filter (for example, price above today's opening range or above a session EMA) is a separate variant, **to calibrate by backtest**. |

### 3.3 Why a pure PDH/PDL rule misses inside-range trend days

1. By definition it needs H > PDH or L < PDL. Inside days are 10 % of sessions (35 of 348). Inside days with a range of
   at least 1 ATR are only 1.1 %, but those are exactly the days the client notices ("market went so much up").
2. A wide previous day pushes the trigger far away. 8 Oct had a 419-point range (1.76 ATR), so the PDH sat 284 points
   above today's open (1.2 ATR). Any day after a wide-range day starts far from both triggers.
3. Crabel's work (above) treats contraction and expansion relative to the **current** session's open and range, which
   is why the ORB family exists alongside previous-day levels.

---

## 4. Proposals, ranked by expected impact

Every proposal stays inside the safety rules: observe and SHADOW first, no gate loosened without a backtest, UNPROVEN
labels kept. Replay and backtest tooling found in the repo:
- `signal_engine/replay_report.py` (`--prefilter-compare`, `--filter-compare`, `--sessions`, `--signals-csv`)
- `signal_engine/variants.py` + `config/signal_variants.yaml`
- `replay_lab/staged_replay.py` (staged engine at 1-minute resolution)
- `replay_lab/tools/exit_experiments.py` (exit and entry variants; `--budget`, `--json`)
- `replay_lab/tools/early_exit_study.py`
- `replay_lab/backtest/` (`cli.py`, `engine.py`, `stats.py`, `certify.py`, backtest gate)
- `replay_lab/splits.py` and `config/validation.yaml` (development / hold-out split, calibration sessions excluded)

Data limits: NIFTY minute history covers 20 Aug-9 Oct 2026 (about 35 sessions). Index option minutes cover only 2
cached contracts plus 5 recorder sessions, so an index-option backtest must use the MODELLED premium layer, labelled as
such.

| Rank | Proposal | What changes | Evidence | Replay / backtest before live | Risk | Size |
|---|---|---|---|---|---|---|
| **1** | **Fix the stale PDC in the signal engine** [CODEX-OK] | `signal_engine/service.py` (tick handler ~l.646): do not latch `t.prev_close` from a tick received before the session's continuous start (`session_schedule.yaml`, 09:15); before that, use the stored previous-session close. Raise `pdc_mismatch` to WARNING and add a `pdc_mismatch` count to `/health`. | F1. JUBLFOOD PDC above its PDH; 203 mismatches per rebuild; desk scanner 133 falling / 53 rising on a rally day; NIFTY tagged GAP_DOWN after a +0.37 % gap. | Unit test: an 08:46 tick with a two-sessions-old `prev_close` is not latched; the first tick at or after 09:15 is. The test must fail on the current code. Next session: `/state` PDC vs the Kite daily close for all 215 symbols, 0 deviations above `pdc.mismatch_warn_pct` after 09:16. Primary-source check: compare with the NSE bhavcopy close for 3 symbols (D-004). | Low. It only changes which close is used. Wrong-side PE bias goes away. | S |
| **2** | **Re-design the staged targets and exits against expectancy, not imitation** | (a) Re-price stop and targets **at activation** (current spot, IV and time). (b) Price the targets with time decay to an expected target time. (c) Size target distance by the remaining-session range (Varsity √time). (d) A minimum reward:risk floor for T1 or T2, with Varsity's 1.3 as the starting candidate. (e) Book a partial at T1, or stop trailing to cost at T1, so a T1 touch is not recorded as ₹0. (f) Expire or re-price ideas whose activation comes too late. | F4-F7. Break-even T1 rate 57.8 % vs 33 % today and about 52 % in the development backtest. 5 underlying-T1 / premium-miss cases. 9 "T1 then 0.0 %" records. A-012: `target_atr` fitted to another service. | `exit_experiments.py` variants on ≥ 20 development sessions; hold-out per `validation.yaml` (calibration sessions excluded, embargo ≥ label horizon per audit F-009). Report net ₹/lot after `config/costs.yaml` with intervals (D-009). Adopt only if the hold-out net is better than baseline. Every multiple and the cut-off time: **to calibrate by backtest**. | Medium. Fewer and later T1s, more honest ₹. Must not be tuned on the hold-out. | M |
| **3** | **Research an inside-range trend-day setup for NIFTY (ORB family), SHADOW only** | New staged-family variant in `replay_lab` first. Today's OR high/low, entry on a held break, stop at the opposite OR side or the noise band, trailing exit. OR length, hold and stop rule: **to calibrate by backtest**. Optionally unify INDEX_PLAN, which already uses the OR low on the bear side. | F2. 9 Oct OR15 broke at 09:33 and never returned. Crabel 1990; Zarattini & Aziz 2023; Zarattini, Aziz & Barbon 2024. A replication reports net ≈ 0 on indices, so costs decide. | Fetch more NIFTY minute history (`replay_lab/tools/fetch_minute_history.py`, outside market hours). Replay on all sessions; development / hold-out split; MODELLED premium (BS at the recorded IV) clearly labelled; compare with the PDH/PDL family on the same days; costs included. Then ≥ 20 sessions of SHADOW before any user decision. | Medium-high. A new family is UNPROVEN by default. Overfitting risk on about 35 sessions. | L |
| **4** | **APPROACHING notice for indices** [CODEX-OK] | `orchestrator/ideas/staged.py` `find_approaching`: for an index (`is_index_symbol`), skip the volume-ratio clause (as D-002 does for VWAP) or use FUT volume, and say so in the notice text. The distance rule (0.25 ATR) is unchanged. | F8. NIFTY was within 0.25 ATR of PDH for 64 minutes from 13:58 and the client saw nothing. | pytest: an index bar series with zero volume within 0.25 ATR yields a notice (fails on the current code); a stock with low volume still yields none. Replay `staged_replay.py` 6-9 Oct: count the notices per day so the volume of notices is known before the user decides. | Low. A notice only, never approvable. | S |
| **5** | **Make observe mode collect outcomes** | Find out why all 20 observed signals end `SESSION_OVER_NO_SAMPLES` (`orchestrator/observed_signals.py`, tracking / LTP sampling), then record bar-based outcomes after the session with `replay_report.measure_outcome` on the engine's own Parquet bars. | F9. 0 of 20 tracked today; this review's bar check gives -0.42 R at 1 R (n = 22). Measured hit rates with n are the D-009 path to any promotion. | pytest: a closed session with stored 1-minute bars yields an outcome per signal. Cross-check 9 Oct against §1.3. | Low | S-M |
| 6 | Signal-engine index variants (observe-only) | Replay variants via `--filter-compare` / `signal_variants.yaml`: (a) a per-index `atr.min_abs_by_symbol` instead of the 0.10 % placeholder, which blocked both indices after 12:40; (b) a same-day trend alternative to the 15m EMA200 / 1H RSI macro filter. Values: **to calibrate by backtest**. | F3 | `python -m signal_engine.replay_report --filter-compare --symbols "NIFTY_50" "NIFTY_BANK"` on all minute history; judge only on the hold-out. | Medium. More signals, more false alarms ("no alert is better than a false alarm", R-084). | M |
| 7 | Put BANKNIFTY coverage back to the user (D-A) with evidence | No code until the user decides. Show that BANKNIFTY gave a held PDH breakout today (09:32, 329 of 329 bars above). Lot size and expiry must come from NSE circulars (D-004). | §1.1 | `staged_replay.py --symbols "NIFTY BANK"` on cached sessions, MODELLED premium | Low | M |
| 8 | Show premium and underlying target paths on the card | Display the underlying level for each premium target, and flag when activation comes long after the IDEA ("priced at 09:45, spot now +0.31 ATR"). Text only. | F6 | node / e2e only | Low | S [CODEX-OK] |

### Notes on scope

- Per the ticket-first workflow, each proposal must become a `docs/BOARD.md` ticket (lead's job). Proposals 1 and 4 are
  bugs found in passing, recorded here and not fixed.
- No threshold in this review comes from the user's statements. Varsity's RRR 1.3 is the only quoted numeric threshold,
  and it is offered as a starting candidate, not as a value to adopt.
- n = 1 session. Nothing in §2 is a hit-rate estimate. It explains why the targets felt poor today and shows the
  structural reasons (F4-F7) that hold whatever the sample.

## Sources (opened 9 Oct 2026)
- Zerodha Varsity, Theta: https://zerodha.com/varsity/chapter/theta/
- Zerodha Varsity, Vega: https://zerodha.com/varsity/chapter/vega/
- Zerodha Varsity, Volatility Applications (√time scaling, volatility stoploss): https://zerodha.com/varsity/chapter/volatility-applications/
- Zerodha Varsity, The Dow Theory (Part 2), RRR and checklist: https://zerodha.com/varsity/chapter/dow-theory-part-2/
- Zerodha Varsity, Support and Resistance: https://zerodha.com/varsity/chapter/support-resistance/
- Kite Connect v3 WebSocket packet structure: https://kite.trade/docs/connect/v3/websocket/
- Crabel (1990), Traders Press, ISBN 978-0934380171: https://www.goodreads.com/book/show/2306346
- Zarattini & Aziz (2023), SSRN 4416622: https://papers.ssrn.com/abstract=4416622
- Zarattini, Aziz & Barbon (2024), SFI RP 24-97: https://ideas.repec.org/p/chf/rpseri/rp2497.html
- Gao, Han, Li & Zhou (2018), JFE 129: https://profiles.wustl.edu/en/publications/market-intraday-momentum/
- ORB replication on indices (practitioner blog, not peer-reviewed): https://www.mql5.com/en/blogs/post/776235
