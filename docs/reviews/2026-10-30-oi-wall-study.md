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

## Part 1a: amendment 1 (session window from market_schedule)

Written 2026-10-29 19:42 IST, AFTER the first scoring run (Part 2, first table set). Part 1 is unchanged and its
result stays the registered result; this amendment adds a second, time-aware scoring beside it, nothing replaces it.

Why: the architecture guard (`test_t492_session_time_literals`) refused the script's hard-coded clock times, and the
one session owner `mia/market_schedule.py` says what Part 1 missed: in the current era (NSE-CAS, from 3 Aug 2026,
`config/session_schedule.yaml` INDEX segment, citing NSE/CMTR/73362 sec. 6.5,
https://nsearchives.nseindia.com/content/circulars/CMTR73362.pdf, re-read 24 Oct 2026) NIFTY, BANKNIFTY, FINNIFTY and
MIDCPNIFTY are made only of closing-auction stocks, so the published index is **frozen from 15:15**. Part 1's window
to 15:29 therefore scored 15 minutes of a price that cannot move (a touch there can neither hold nor break).

Change (the only one): every clock time is read per session from market_schedule anchors.

- Registered window (reproduces Part 1 exactly, now as anchors): first minute `INDEX.open` (09:15), open hour ends
  `INDEX.open+60m` (10:15), last hour starts `CM_NONCAS.close-60m` (14:30), last mark `CM_NONCAS.close-5m` (15:25),
  last minute `CM_NONCAS.close-1m` (15:29).
- **Amended window** (time-aware): first minute `INDEX.open` (09:15), open hour ends `INDEX.open+60m` (10:15), last
  hour starts `INDEX.close-60m` (14:15), last mark `INDEX.close-5m` (15:10), last minute `INDEX.close-1m` (15:14).
  Everything else (walls, placebo, touch, outcome, cooldown, metrics, pass rule) is Part 1 unchanged.
- Reporting: both windows are shown; the pass rule is applied to both; if they disagree, the verdict is the weaker
  (NOT SHOWN).

## Part 2: results

Run 2026-10-29 ~19:38 IST, once, on the pre-registered method unchanged (commit 0331b248f holds Part 1).
Command (throwaway container, no network, volume and source read-only, `nice -n 19`):

    docker run --rm --network none -w /src -e PYTHONPATH=/src -v marketmind-prod-insight-data-state:/data:ro       -v <worktree>/mia:/src:ro marketmind/market-data:prod nice -n 19       python -m replay_lab.tools.oi_wall_study --db /data/snapshots.db --archive /data/archive --format json

The store opened in SQLite `mode=ro` (not the immutable fallback). Runs: (1) the registered method, 19:38 IST; (2)
after the guards asked for the shared read-only opener (`replay_lab.selection.news_features.open_read_only`): result
identical; (3) after amendment 1 (19:42, Part 1a): the registered window is again identical to run 1, and the amended
window is added below. Each run takes about 5 seconds; host memory stayed near 62 %.

### Coverage (honest)

- **10 sessions**: 15, 16, 19, 21, 22, 23, 26, 27, 28, 29 Oct 2026 (two weeks; 20 Oct has no snapshots).
- 3,000 planned 5-minute marks (10 sessions x 4 indices x 75); **2,885 usable** (NIFTY 725, MIDCPNIFTY 724, BANKNIFTY
  723, FINNIFTY 713). Skipped: 103 with no nearest-expiry snapshot at the mark, 12 not KITE_LIVE, 2 with no index
  price. No side had fewer than 3 strikes with OI.
- Price touched a wall only **88 times** (after the 30-minute cooldown); 60 of them resolved (held or broke) at 30
  minutes. The pre-registered floor was 100 resolved events, so the sample is **below the floor**: the verdict could
  not have been PASS on size alone.
- Robustness (archived minute bars with high/low) exists for 5 sessions only (15-22 Oct) and has no MIDCPNIFTY bars
  in the archive.

### Verdict: NOT SHOWN

Pooled, both sides, 30 minutes: walls held **41.7 %** of resolved touches (25 held / 35 broke; Wilson 95 % 30.1 to
54.3 %). Placebo strikes at a similar distance held **46.1 %** (29.6 to 63.7 %). Difference **-4.4 points** (session
bootstrap 95 % -29.3 to +27.9). At 60 minutes: walls 43.1 %, placebo 54.4 %, difference -11.4 points (-34.6 to
+24.8). Every pass condition fails: too few events, the difference is not +10 points, its interval includes 0, and it
is negative at both horizons. On the minute-bar robustness check (5 sessions) walls did worse than placebo (30 min:
39.3 % vs 64.5 %, -25.2 points, -50.0 to +1.1; 60 min: -29.1 points, -53.7 to -1.6).

Columns: wall touches; held / broke / neither / censored; wall hold rate = held / (held + broke) with Wilson 95 %;
placebo touches per draw (20 draws pooled); placebo hold rate; difference with session-bootstrap 95 %; sessions with a
wall touch.


**30 minutes**

| cell | wall touches | held / broke / neither / censored | wall hold rate (95 %) | placebo touches (per draw) | placebo hold rate (95 %) | wall - placebo (session bootstrap 95 %) | sessions |
|---|---|---|---|---|---|---|---|
| all | 88 | 25 / 35 / 24 / 4 | 41.7% (30.1 to 54.3) | 42.6 | 46.1% (29.6 to 63.7) | -4.4% (-29.3 to 27.9) | 10 |
| index: BANKNIFTY | 17 | 4 / 5 / 7 / 1 | 44.4% (18.9 to 73.3) | 11.6 | 66.8% (35.9 to 88.3) | -22.4% (-57.5 to 13.4) | 7 |
| index: FINNIFTY | 27 | 8 / 10 / 7 / 2 | 44.4% (24.6 to 66.3) | 5.3 | 54.0% (19.7 to 89.2) | -9.6% (-72.2 to 70.0) | 7 |
| index: MIDCPNIFTY | 10 | 3 / 6 / 1 / 0 | 33.3% (12.1 to 64.6) | 7.4 | 27.0% (8.2 to 64.1) | 6.3% (-19.3 to 30.8) | 5 |
| index: NIFTY | 34 | 10 / 14 / 9 / 1 | 41.7% (24.5 to 61.2) | 18.3 | 36.1% (13.7 to 69.4) | 5.5% (-45.5 to 63.0) | 10 |
| side: call | 21 | 3 / 10 / 7 / 1 | 23.1% (8.2 to 50.3) | 37.9 | 53.6% (35.3 to 72.3) | -30.5% (-48.4 to -7.8) | 7 |
| side: put | 67 | 22 / 25 / 17 / 3 | 46.8% (33.3 to 60.8) | 4.8 | 7.4% (0.5 to 50.8) | 39.4% (18.8 to 59.5) | 9 |
| phase: last hour | 16 | 4 / 4 / 4 / 4 | 50.0% (21.5 to 78.5) | 5.6 | 44.4% (10.3 to 79.5) | 5.6% (-55.6 to 60.0) | 7 |
| phase: mid | 56 | 13 / 23 / 20 / 0 | 36.1% (22.5 to 52.4) | 26.9 | 50.8% (29.0 to 74.2) | -14.7% (-42.2 to 23.1) | 10 |
| phase: open hour | 16 | 8 / 8 / 0 / 0 | 50.0% (28.0 to 72.0) | 10.2 | 39.4% (16.8 to 68.7) | 10.6% (-31.4 to 49.5) | 7 |
| oi_lead: 1.25-2 | 20 | 4 / 12 / 3 / 1 | 25.0% (10.2 to 49.5) | 13.8 | 54.5% (29.1 to 76.8) | -29.5% (-52.3 to 8.3) | 8 |
| oi_lead: <1.25 | 61 | 19 / 22 / 18 / 2 | 46.3% (32.1 to 61.3) | 27.8 | 42.0% (21.8 to 66.5) | 4.4% (-29.0 to 45.3) | 10 |
| oi_lead: >=2 | 7 | 2 / 1 / 3 / 1 | 66.7% (20.8 to 93.8) | 1.0 | 0.0% (0.0 to 79.3) | 66.7% (50.0 to 75.0) | 3 |
| expiry_day: expiry day | 23 | 5 / 7 / 9 / 2 | 41.7% (19.3 to 68.0) | 14.9 | 86.9% (55.2 to 96.8) | -45.2% (-90.9 to -34.8) | 2 |
| expiry_day: other day | 65 | 20 / 28 / 15 / 2 | 41.7% (28.8 to 55.7) | 27.8 | 25.0% (11.1 to 47.7) | 16.7% (-6.2 to 40.9) | 9 |

**60 minutes**

| cell | wall touches | held / broke / neither / censored | wall hold rate (95 %) | placebo touches (per draw) | placebo hold rate (95 %) | wall - placebo (session bootstrap 95 %) | sessions |
|---|---|---|---|---|---|---|---|
| all | 88 | 31 / 41 / 9 / 7 | 43.1% (32.3 to 54.6) | 42.6 | 54.4% (38.3 to 68.8) | -11.4% (-34.6 to 24.8) | 10 |
| index: BANKNIFTY | 17 | 6 / 6 / 4 / 1 | 50.0% (25.4 to 74.6) | 11.6 | 65.5% (36.1 to 84.0) | -15.5% (-47.9 to 20.0) | 7 |
| index: FINNIFTY | 27 | 8 / 12 / 3 / 4 | 40.0% (21.9 to 61.3) | 5.3 | 62.6% (27.8 to 91.5) | -22.6% (-76.5 to 66.7) | 7 |
| index: MIDCPNIFTY | 10 | 3 / 7 / 0 / 0 | 30.0% (10.8 to 60.3) | 7.4 | 27.0% (8.2 to 64.1) | 3.0% (-25.5 to 27.3) | 5 |
| index: NIFTY | 34 | 14 / 16 / 2 / 2 | 46.7% (30.2 to 63.9) | 18.3 | 56.9% (31.9 to 80.7) | -10.2% (-45.6 to 43.5) | 10 |
| side: call | 21 | 5 / 11 / 3 / 2 | 31.2% (14.2 to 55.6) | 37.9 | 61.4% (44.0 to 76.0) | -30.2% (-53.2 to -8.6) | 7 |
| side: put | 67 | 26 / 30 / 6 / 5 | 46.4% (34.0 to 59.3) | 4.8 | 7.4% (0.5 to 50.8) | 39.1% (18.9 to 58.5) | 9 |
| phase: last hour | 16 | 5 / 4 / 0 / 7 | 55.6% (26.7 to 81.1) | 5.6 | 34.8% (8.1 to 71.5) | 20.8% (-17.1 to 71.4) | 7 |
| phase: mid | 56 | 18 / 29 / 9 / 0 | 38.3% (25.8 to 52.6) | 26.9 | 65.5% (44.5 to 81.5) | -27.2% (-55.5 to 18.5) | 10 |
| phase: open hour | 16 | 8 / 8 / 0 / 0 | 50.0% (28.0 to 72.0) | 10.2 | 39.4% (16.8 to 68.7) | 10.6% (-31.4 to 49.5) | 7 |
| oi_lead: 1.25-2 | 20 | 4 / 14 / 1 / 1 | 22.2% (9.0 to 45.2) | 13.8 | 57.8% (32.6 to 78.6) | -35.5% (-56.7 to 2.6) | 8 |
| oi_lead: <1.25 | 61 | 25 / 25 / 7 / 4 | 50.0% (36.6 to 63.4) | 27.8 | 54.8% (34.5 to 72.9) | -4.8% (-35.7 to 36.9) | 10 |
| oi_lead: >=2 | 7 | 2 / 2 / 1 / 2 | 50.0% (15.0 to 85.0) | 1.0 | 0.0% (0.0 to 79.3) | 50.0% (25.0 to 75.0) | 3 |
| expiry_day: expiry day | 23 | 6 / 9 / 4 / 4 | 40.0% (19.8 to 64.2) | 14.9 | 83.5% (56.9 to 94.7) | -43.5% (-93.0 to -33.0) | 2 |
| expiry_day: other day | 65 | 25 / 32 / 5 / 3 | 43.9% (31.8 to 56.7) | 27.8 | 36.7% (20.0 to 56.6) | 7.2% (-21.3 to 41.8) | 9 |

### Amendment 1: time-aware window (index frozen from 15:15): verdict NOT SHOWN

Same method, scored only to 15:14 (market_schedule `INDEX.close-1m`; last mark 15:10; last hour from 14:15). 2,766
usable marks; 85 wall touches, 57 resolved at 30 minutes (still below the floor of 100). Pooled 30 minutes: walls held
**42.1 %** (30.2 to 55.0), placebo **46.6 %** (28.9 to 63.5), difference **-4.4 points** (-29.5 to +27.6); 60
minutes: 43.5 % vs 55.2 %, -11.7 points (-35.0 to +24.1). The registered and amended windows agree: **NOT SHOWN** in
both. The pooled minute-bar robustness rows are the same as in the registered window (41 touches; 30 min -25.2 points,
60 min -29.1 points); only the phase split moves (one touch more in the earlier last hour). Main rows (full tables: run the script with `--format md`):


**30 minutes**

| cell | wall touches | held / broke / neither / censored | wall hold rate (95 %) | placebo touches (per draw) | placebo hold rate (95 %) | wall - placebo (session bootstrap 95 %) | sessions |
|---|---|---|---|---|---|---|---|
| all | 85 | 24 / 33 / 24 / 4 | 42.1% (30.2 to 55.0) | 42.6 | 46.6% (28.9 to 63.5) | -4.4% (-29.5 to 27.6) | 10 |
| index: BANKNIFTY | 16 | 4 / 5 / 7 / 0 | 44.4% (18.9 to 73.3) | 11.6 | 64.5% (35.1 to 89.4) | -20.1% (-57.1 to 16.4) | 7 |
| index: FINNIFTY | 26 | 8 / 10 / 7 / 1 | 44.4% (24.6 to 66.3) | 5.3 | 54.0% (19.7 to 89.2) | -9.6% (-72.2 to 70.0) | 7 |
| index: MIDCPNIFTY | 10 | 3 / 5 / 1 / 1 | 37.5% (13.7 to 69.4) | 7.4 | 27.0% (8.2 to 64.1) | 10.5% (-17.1 to 40.0) | 5 |
| index: NIFTY | 33 | 9 / 13 / 9 / 2 | 40.9% (23.3 to 61.3) | 18.3 | 41.1% (15.8 to 75.0) | -0.2% (-51.9 to 64.3) | 10 |
| side: call | 20 | 3 / 8 / 7 / 2 | 27.3% (9.8 to 56.6) | 37.9 | 54.7% (34.7 to 72.4) | -27.5% (-44.0 to -5.3) | 7 |
| side: put | 65 | 21 / 25 / 17 / 2 | 45.6% (32.1 to 59.8) | 4.8 | 7.4% (0.5 to 50.8) | 38.3% (17.8 to 59.3) | 9 |
| phase: last hour | 16 | 4 / 3 / 5 / 4 | 57.1% (25.1 to 84.2) | 6.6 | 33.3% (6.2 to 79.2) | 23.8% (0.0 to 50.0) | 7 |
| phase: mid | 53 | 12 / 22 / 19 / 0 | 35.3% (21.5 to 52.1) | 25.9 | 54.4% (31.4 to 77.6) | -19.1% (-53.3 to 24.3) | 10 |
| phase: open hour | 16 | 8 / 8 / 0 / 0 | 50.0% (28.0 to 72.0) | 10.2 | 39.4% (16.8 to 68.7) | 10.6% (-31.4 to 49.5) | 7 |
| oi_lead: 1.25-2 | 19 | 4 / 12 / 3 / 0 | 25.0% (10.2 to 49.5) | 13.8 | 54.5% (29.1 to 76.8) | -29.5% (-52.3 to 8.3) | 8 |
| oi_lead: <1.25 | 60 | 18 / 20 / 18 / 4 | 47.4% (32.5 to 62.7) | 27.8 | 42.5% (20.3 to 66.2) | 4.9% (-30.0 to 46.2) | 10 |
| oi_lead: >=2 | 6 | 2 / 1 / 3 / 0 | 66.7% (20.8 to 93.8) | 1.0 | 0.0% (0.0 to 79.3) | 66.7% (50.0 to 75.0) | 3 |
| expiry_day: expiry day | 21 | 5 / 7 / 9 / 0 | 41.7% (19.3 to 68.0) | 14.9 | 86.0% (56.5 to 98.0) | -44.4% (-90.9 to -33.3) | 2 |
| expiry_day: other day | 64 | 19 / 26 / 15 / 4 | 42.2% (29.0 to 56.7) | 27.8 | 26.4% (11.8 to 49.8) | 15.8% (-7.6 to 40.9) | 9 |

**60 minutes**

| cell | wall touches | held / broke / neither / censored | wall hold rate (95 %) | placebo touches (per draw) | placebo hold rate (95 %) | wall - placebo (session bootstrap 95 %) | sessions |
|---|---|---|---|---|---|---|---|
| all | 85 | 30 / 39 / 8 / 8 | 43.5% (32.4 to 55.2) | 42.6 | 55.2% (39.1 to 70.4) | -11.7% (-35.0 to 24.1) | 10 |
| index: BANKNIFTY | 16 | 6 / 6 / 4 / 0 | 50.0% (25.4 to 74.6) | 11.6 | 63.6% (35.4 to 84.8) | -13.6% (-47.8 to 25.1) | 7 |
| index: FINNIFTY | 26 | 8 / 12 / 3 / 3 | 40.0% (21.9 to 61.3) | 5.3 | 62.6% (27.8 to 91.5) | -22.6% (-76.5 to 66.7) | 7 |
| index: MIDCPNIFTY | 10 | 3 / 6 / 0 / 1 | 33.3% (12.1 to 64.6) | 7.4 | 27.0% (8.2 to 64.1) | 6.3% (-19.3 to 30.8) | 5 |
| index: NIFTY | 33 | 13 / 15 / 1 / 4 | 46.4% (29.5 to 64.2) | 18.3 | 62.0% (35.4 to 84.8) | -15.5% (-50.3 to 37.5) | 10 |
| side: call | 20 | 5 / 9 / 2 / 4 | 35.7% (16.3 to 61.2) | 37.9 | 62.7% (45.5 to 78.1) | -27.0% (-48.2 to -6.7) | 7 |
| side: put | 65 | 25 / 30 / 6 / 4 | 45.5% (33.0 to 58.5) | 4.8 | 7.4% (0.5 to 50.8) | 38.1% (18.2 to 58.0) | 9 |
| phase: last hour | 16 | 5 / 3 / 0 / 8 | 62.5% (30.6 to 86.3) | 6.6 | 25.0% (4.6 to 69.9) | 37.5% (9.5 to 66.7) | 7 |
| phase: mid | 53 | 17 / 28 / 8 / 0 | 37.8% (25.1 to 52.4) | 25.9 | 68.7% (47.0 to 84.0) | -30.9% (-60.0 to 19.5) | 10 |
| phase: open hour | 16 | 8 / 8 / 0 / 0 | 50.0% (28.0 to 72.0) | 10.2 | 39.4% (16.8 to 68.7) | 10.6% (-31.4 to 49.5) | 7 |
| oi_lead: 1.25-2 | 19 | 4 / 14 / 1 / 0 | 22.2% (9.0 to 45.2) | 13.8 | 57.8% (32.6 to 78.6) | -35.5% (-56.7 to 2.6) | 8 |
| oi_lead: <1.25 | 60 | 24 / 23 / 6 / 7 | 51.1% (37.2 to 64.7) | 27.8 | 56.2% (35.8 to 75.6) | -5.1% (-36.5 to 36.7) | 10 |
| oi_lead: >=2 | 6 | 2 / 2 / 1 / 1 | 50.0% (15.0 to 85.0) | 1.0 | 0.0% (0.0 to 79.3) | 50.0% (25.0 to 75.0) | 3 |
| expiry_day: expiry day | 21 | 6 / 9 / 4 / 2 | 40.0% (19.8 to 64.2) | 14.9 | 82.7% (57.8 to 95.7) | -42.7% (-93.0 to -31.6) | 2 |
| expiry_day: other day | 64 | 24 / 30 / 4 / 6 | 44.4% (32.0 to 57.6) | 27.8 | 38.4% (20.9 to 58.5) | 6.0% (-21.6 to 41.6) | 9 |

### What the splits say (descriptive only; 10 sessions, no claim from one cell)

- **Put vs call:** put walls (below spot) held 46.8 % against a placebo 7.4 %, call walls held 23.1 % against 53.6 %.
  The two sides point in opposite directions and the placebo touch counts are lopsided (put placebo 4.8 touches per
  draw, call placebo 37.9): this is the two-week price trend showing through (levels on the side price moved towards
  get touched and broken), not evidence that put walls are special. It is the first thing to re-check on new data.
- **Session phase:** open hour 50 % (16 touches), mid-session 36 % (56), last hour 50 % (16, a quarter censored at
  the close). In the amended window the last hour (14:15-15:14) held 57 % (30 min) / 62.5 % (60 min) of 7 / 8
  resolved touches against a placebo of 33 % / 25 %; 16 touches in 7 sessions, the lower interval end at 0 for 30
  minutes: a thing to re-check on new data, not a finding. Mid-session walls did worse than placebo.
- **OI lead:** a wall whose OI is at least twice the next strike held 2 of 3 resolved touches (7 touches in 3
  sessions); 1.25-2x held 25 %; under 1.25x 46 %. Seven touches is an anecdote, not a finding.
- **Expiry day:** on expiry days (wall touches in 2 sessions) walls held 41.7 %, placebo 86.9 % (2 sessions only).
- **Index:** NIFTY 41.7 % (34 touches), BANKNIFTY 44.4 % (17), FINNIFTY 44.4 % (27), MIDCPNIFTY 33.3 % (10); every
  index interval overlaps its placebo.

### Limits

- Ten sessions in one market stretch; trend days dominate what gets touched.
- The registered window ran to 15:29 although these indices are frozen from 15:15 (Part 1a); the amended window
  fixes that and gives the same answer.
- One price per minute: quick pokes between samples are missed (the minute-bar check, which sees them, was worse for
  walls, not better).
- The chain covers the strikes the store records around spot (about +/- 20 strikes on NIFTY), so a far wall outside
  that window is not seen; the wall here is the largest OI inside it.
- OI is from the nearest expiry only; walls of the next expiry are not combined.

### Plain-language conclusion

On our own two weeks of recorded option chains, the "put wall" and "call wall" did not stop price any more often than
an ordinary strike the same distance away. When price reached a wall and then clearly moved, it bounced about 4 times in 10 and
pushed through about 6 times in 10 (about a quarter of touches did neither within 30 minutes), and plain strikes
did about the same or better. The sample is small (88 touches over 10
sessions), so this does not prove walls are useless, but nothing here supports calling them support or resistance
with confidence. Recommendation: keep showing walls as **context** ("most open puts / calls are at this strike"),
never as a level the screen says will hold, and never as an input to a rule. Re-run this same script, unchanged, when
the store holds at least 40 sessions after 29 Oct (a new pre-registration for any change of method); only a PASS on
that fresh data could justify stronger wording.

Wording follow-up (not done here; for the lead to ticket): wherever the chart or Desk labels walls "support" or
"resistance", the label should say what the data is (largest put / call OI) and link this result.

### KT-5 lesson draft: "OI walls: what they are, how often they held, why they are context"

**What an OI wall is.** Open interest (OI) is the number of option contracts that are still open at a strike (NSE
F&O Regulations 1.3.37). The put wall is the strike below the price with the most open puts; the call wall is the
strike above the price with the most open calls. Many traders read them as a floor and a ceiling, on the story that
the sellers of those options will defend them.

**What the data can and cannot tell you.** OI tells you how many contracts are open. It does not tell you who sold
them, whether they are hedged, or whether anyone will defend the strike. "Writers defend the wall" is a story, not
something the exchange publishes.

**How often walls held on our data.** We checked every 5 minutes over 10 trading sessions (15-29 Oct 2026) on NIFTY,
BANKNIFTY, FINNIFTY and MIDCPNIFTY. Price came within 0.1 % of a wall 88 times. Within 30 minutes, of the touches where
price clearly moved (60 of 88), it bounced back 0.2 % about 42 % of the time and broke through about 58 % of the
time. Ordinary strikes at a similar distance did
about the same (46 % bounced). So on our data a wall was no better a floor or ceiling than any other strike.

**How to use them.** Treat walls as context: they show where a lot of positions sit, which can matter for how option
prices and the market's mood move near expiry. Do not place a stop, a target or an entry just because a wall is
there, and do not expect the price to stop at it. Use the price levels and rules the system has tested; when the
system has more sessions it will re-test walls the same way and tell you if the answer changes.
