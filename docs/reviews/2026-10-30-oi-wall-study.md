# T-2323: do OI walls hold? (pre-registration, then results)

RECORDED DATA, research only, report only. No rule, config, screen or code path that decides anything is changed by
this study. No order is placed, modified or cancelled; no Kite call is made. The market-data snapshot store is read in
a throwaway container (`--network none`, the volume mounted read-only, SQLite `mode=ro`), never written.

## Part 1: pre-registration

Written 2026-10-29 19:34 IST, BEFORE any outcome of this study was computed. Nothing in Part 1 may be changed after
the first scoring run; a changed measure, split or rule is a new pre-registration with a new timestamp (T-831 / T-496
pattern).

### Question

The chart and the Desk show the "put wall" (largest put open interest below spot) and the "call wall" (largest call
open interest above spot) as support and resistance. Does price stop at these strikes more often than at any other
strike the same distance away, on our own recorded option chains?

Market fact (D-004, primary source): open interest is the number of contracts not yet offset, closed or fulfilled, one
side counted (NSE F&O Trading Regulations 1.3.37 "Open Interest",
https://archives.nseindia.com/global/content/regulations/NSEFOregulations.pdf, retrieved 2026-10-25, the same citation
as `replay_lab/tools/oi_levels_study.py`). OI says how many contracts are open at a strike; it does not say who wrote
them or whether anyone will defend the strike. "Writers defend the wall" is a market story, not a fact in the data.

- **H0 (expected):** after price comes near a wall, it reverses no more often than after it comes near a placebo
  strike (same side, similar distance). Walls are context, not levels.
- **H1:** walls hold more often than placebo strikes.

### What was looked at before writing this (honest in-sample statement)

Only the data layout and availability: table schemas of the snapshot store, the number of chain snapshots per index,
day and expiry, the `source` labels (KITE_LIVE / KITE_STALE / KITE_CLOSED), the strike range of one NIFTY snapshot
(41 strikes, 50 apart), ten `index_snapshots` rows of NIFTY on 27 Oct 10:00-10:09, and the keys of one archived
minute-bar record. No wall, touch, hold or break was computed. The earlier T-1226 study (`oi_levels_study.py`) used
daily NSE bhavcopy and next-day ranges; it is a different data set and a different question (intraday here).

### Data (fixed)

- Store: market-data's snapshot store (volume `marketmind-prod-insight-data-state`), tables `chain_snapshots`,
  `chain_rows`, `index_snapshots`.
- Sessions: every IST date with chain snapshots of all four indices. Seen at layout time: **10 sessions**, 15, 16,
  19, 21, 22, 23, 26, 27, 28, 29 Oct 2026 (20 Oct has no snapshots). This is short; the study can describe, it
  cannot prove.
- Indices: NIFTY, BANKNIFTY, FINNIFTY, MIDCPNIFTY.
- Chain: at each mark, the snapshot of the **nearest expiry** (smallest `expiry` >= the session date) with
  `source = KITE_LIVE`. A mark whose nearest-expiry snapshot is missing or not KITE_LIVE is skipped and counted.
  Expiry-day sessions stay in (nearest expiry = that day) and are reported as a split.
- Price path: `index_snapshots.last` once per minute (KITE_LIVE rows), 09:15-15:29 IST. This is a one-minute sample,
  not a high/low, so a quick poke at a level between samples is missed (stated as a limit). Robustness check only: on
  the sessions that have archived index minute bars (`archive/<day>/minute_bars.jsonl.gz`, symbol
  `market_contracts.kite_names.INDEX_SPOT_NAMES`), touches are re-detected from the bar high/low and outcomes from
  the bar close; reported beside the primary, never replacing it.

### Walls (fixed)

At each 5-minute mark t (minute % 5 == 0, 09:15 to 15:25) with a usable chain and a price S_t (index last at t):

- put wall P = the strike below S_t with the largest put OI (ties: the strike nearer spot);
- call wall C = the strike above S_t with the largest call OI (ties: nearer spot);
- OI lead = wall OI / the second-largest OI on the same side (other strikes below / above S_t). Buckets: **< 1.25**,
  **1.25-2**, **>= 2**.
- Strikes with no OI value are ignored. A side with fewer than 3 strikes with OI is skipped and counted.

### Placebo (fixed)

For each mark and side, a placebo strike Q drawn uniformly (seeded `random.Random`) from the listed strikes on the
same side of S_t, excluding the wall, whose distance from S_t is within 0.5x-1.5x the wall's distance; if none, the
other strike whose distance is nearest the wall's. It is a listed strike, so round-number effects are the same as for
walls. **20 draws** (seeds 2323..2342); the placebo is scored through exactly the same touch and outcome rules, and
its counts are pooled over the 20 draws (rates are per draw-averaged event).

### Touch and outcome (fixed)

- X = 0.1 % of S_t (the touch distance, set at the mark).
- A level fixed at mark t is watched in the minutes m in [t, t+5). A **touch** is the first minute where price is
  within X of the level on the near side: put / support `S_m <= P + X`; call / resistance `S_m >= C - X`. (The level
  is strictly beyond spot at t, so price approaches from the near side; if price is already past the level at m, it is
  still a touch at m.)
- Cooldown: one event per (index, session, side, strike) per 30 minutes (a new touch of the same strike within 30 min
  of the previous event is not a new event). Applied separately to walls and to each placebo draw.
- Outcome over horizon H in **{30, 60} minutes** (minutes m+1 .. m+H, never past 15:29):
  - **HELD**: price moves away from the level by >= 0.2 % of the touch price, measured from the touch price
    (support: `S >= S_m x 1.002`; resistance: `S <= S_m x 0.998`), before any break;
  - **BROKE**: a minute price beyond the level by >= 0.1 % of the level (support `S <= P x 0.999`; resistance
    `S >= C x 1.001`), before any hold;
  - both in the same minute cannot happen with one price per minute; **NEITHER**: neither within H;
  - **CENSORED**: unresolved and the horizon was cut by 15:29 (counted, not scored).
- Note on the thresholds: a hold needs a 0.2 % move, a break needs only about 0.1-0.2 %, so the raw hold rate is
  biased low by design; only the wall-vs-placebo difference answers the question.

### Metrics (fixed)

Per index and pooled, per side (put / call / both), per horizon:

- events (touches), HELD, BROKE, NEITHER, CENSORED;
- **hold rate = HELD / (HELD + BROKE)** (resolved events) with the Wilson 95 % interval
  (`replay_lab.baseline.wilson_interval`); also HELD / events;
- the same for the placebo;
- **difference** wall hold rate - placebo hold rate, with a 95 % interval from a session bootstrap (2000 resamples,
  seed 2323; each resample draws whole sessions, wall and placebo sums of the drawn sessions, ratio of sums).

Splits (descriptive): session phase of the touch minute (**open hour** 09:15-10:14, **mid** 10:15-14:29, **last
hour** 14:30-15:29), OI-lead bucket, expiry day vs not, and the minute-bar robustness check.

### Pass rule (fixed)

Primary: pooled over the four indices, both sides, H = 30 min.

- **"Walls hold more than other strikes" (PASS)** only if all hold: at least 100 resolved wall events; the wall hold
  rate exceeds the placebo by **>= 10 percentage points**; the session-bootstrap 95 % interval of the difference is
  above 0; and the difference has the same sign at H = 60.
- Otherwise **NOT SHOWN**: walls are shown as context (where the open contracts are), never as a level the screen
  says will hold.
- Per-index, per-side, phase and OI-lead cells are descriptive only (no claim from any one cell; 10 sessions).
- Even a PASS here is "worth collecting more", not a rule: any use of walls in a rule needs a fresh pre-registration
  on sessions after 29 Oct 2026 (out of sample), at least 40 sessions.

## Part 2: results

Not computed yet.
