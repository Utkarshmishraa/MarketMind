# T-1342 pre-registration: would stricter activation rules make staged option ideas better?

Written 2026-10-22 evening IST, BEFORE any candidate outcome of this study was computed. Nothing below may be changed
after the first scoring run; a changed measure, value, split or rule is a new pre-registration with a new timestamp
(T-496 / T-1336 pattern).

REPLAY DATA, research only. The candidates ship OFF (`mia/config/ideas.yaml staged.activation_filters`, all 0 /
false = the current rule). No rule that decides anything is switched on by this study; the owner decides. No order is
placed, modified or cancelled; no Kite call is made; no database is written (the study reads file caches copied into
`/dev/shm`).

## Question

22 Oct 2026, three live STAGED_BREAKDOWN ideas activated badly: HDFCBANK NOV 690 PE (a one-bar wick out of a tight
afternoon range, then a failed breakdown), TMPV NOV 270 PE (premium-only trigger, the stock made no new low) and
OBEROIRLTY NOV 1600 PE (a single 1-lot print in a nearly untraded contract). Would any of these activation rules have
kept the good activations and dropped the bad ones?

- (a) **close beyond range**: the last completed 5-minute underlying close is beyond the low (PE) / high (CE) of the
  previous 6 completed 5-minute bars (not a wick). Value: `close_beyond_range_bars: 6`.
- (b) **compression filter**: wait while the mean 5-minute true range of the last 14 bars / daily ATR < 0.10, or the
  last six 5-minute bars' high-low width / daily ATR < 0.25. Values: `compression_atr_ratio: 0.10`,
  `compression_range_atr: 0.25`.
- (d) **underlying confirmation**: the last completed 5-minute bar made a new session low (PE) / high (CE), or closed
  through the setup level from the other side. Value: `underlying_confirm: true`.
- (e) **minimum trigger volume**: the 1-minute premium trigger bar traded at least 5 lots. Value:
  `min_trigger_volume_lots: 5`.
- **ALL**: (a) + (b) + (d) + (e) together.

Candidate (c) of the ticket (map BREAKDOWN_FORMING in the regime vocabulary) changes a backtest label, not an
activation, and is out of scope here.

Values were chosen before scoring, from the live cases and simple scale reasoning only: 6 bars = 30 minutes; for a
random walk a 5-minute range is roughly 1/sqrt(75) ~ 0.12 of a daily range, so 0.10 marks a quieter than usual tape
(the three live cases measured 0.09-0.10); 0.25 ATR is about the HDFCBANK range width (3.9 / 15.24); 5 lots excludes
a single-lot print. They are house hypotheses (UNCALIBRATED), not market rules; no exchange or broker document sets an
activation rule, so no primary source applies.

With any filter on, the activating 1-minute premium bar must also have traded the entry (bar low <= entry), so a
deferred activation never books a fill the market had already moved away from. This is part of every candidate.

## What was already looked at (honest in-sample statement)

- The **current rule's** outcomes on all four sessions (16, 19, 21, 22 Oct) were computed by the T-1350 replay just
  before this file was written (labelled trades, T1 counts, net per session, and which ideas the new
  PREMIUM_BELOW_STOP cancel removes). No candidate has been run.
- 16 Oct was scored by T-496 and T-1336 (in-sample, development).
- **22 Oct is NOT a clean holdout for these candidates**: the candidates were designed from three 22 Oct live cases.
  It is still scored once, last, and reported separately, and a candidate that only looks good on 22 Oct is treated as
  fitted to the cases that motivated it.

## Data (fixed)

- Sessions: 2026-10-16, 2026-10-19, 2026-10-21 (development) and 2026-10-22 (holdout: most recent 25 % of the four,
  `config/validation.yaml split.holdout_fraction`). 15 Oct and 20 Oct are excluded (no usable recording, as T-1336).
- Underlying 1-minute bars: `local-data/docker/replay-data/minute_history/minute/<SYMBOL>.json` (NIFTY 50 included);
  daily bars: `replay-data/universe/day`, NIFTY `minute_history/day/NIFTY_50.json`.
- Option 1-minute bars: `replay-data/backtest/options_minute` merged with `replay-data/universe/options_minute`
  (union by minute, those four sessions only). An idea whose contract has no cached bars cannot be posted and is
  simply absent (coverage is reported, never imputed).
- Option catalogue: `replay-data/catalogue` snapshots, the newest fetched before 09:15 of each session
  (`catalogue.load_contracts(as_of=...)`, no look-ahead).
- Engine: `orchestrator/ideas/staged.simulate_staged` via `replay_lab.staged_replay.run` with `staged_defaults()`
  (the working tree, including the T-1350 PREMIUM_BELOW_STOP cancel) as **CURRENT**, and the same with one candidate's
  `activation_filters` overridden. No idea budget (`apply_staged_budget` not applied): every idea counts.

## Labels and costs (fixed)

- `replay_lab.tools.scoreboard.mia_trades` + `label_trades` (config/validation.yaml labelling, `ambiguous_bar_rule`
  stop_first, horizon 1 session; costs `config/costs.yaml` through `outcomes.load_costs`). Unit: one idea, one lot,
  entry at the idea's entry price at activation (the candle model; no bid/ask tape in this study).
- Labelled = outcome in {T1_BEFORE_STOP, STOP_FIRST, NEITHER}.

## Metrics (fixed)

Per candidate vs CURRENT, development (pooled 16/19/21) and holdout (22) separately:

1. n activated and labelled.
2. T1-before-stop rate = T1_BEFORE_STOP / labelled, Wilson 95 % interval (`replay_lab.baseline.wilson_interval`).
3. Net rupees after costs (sum, 1 lot) and mean per labelled trade.
4. Paired view: ideas activated under CURRENT but not the candidate (dropped) with their CURRENT outcomes and net;
   ideas whose activation moved later (deferred) with both outcomes; activations the candidate creates that CURRENT
   did not have.
5. The three live cases (HDFCBANK, TMPV, OBEROIRLTY, 22 Oct): does each candidate block or defer their activation
   in replay (only if the replay reproduces the idea).

## Decision rule (fixed before looking)

1. Every result is **PROVISIONAL** (3 development sessions; `config/validation.yaml` asks for far more). Cells with n
   < 30 (`reporting.min_n`) are flagged. No significance test is claimed.
2. The strongest possible recommendation is: "worth a forward paper test (shadow-logged, still off)". That needs ALL
   of: development net per trade better than CURRENT, development T1 rate not lower, holdout net per trade better
   than CURRENT, and the candidate keeps at least half of CURRENT's development activations. Anything else is "keep
   off, keep collecting" or "reject".
3. No candidate is switched on by this study; the owner decides any change.
4. Re-score when at least 10 more recorded sessions exist, under a new pre-registration.

## Tool

`mia/replay_lab/tools/staged_activation_study.py` (written for this study; reads only the copied caches). Command
(WSL, nice 19, market closed):

    python -m replay_lab.tools.staged_activation_study --data-dir /dev/shm/t1342data \
        --sessions 2026-10-16 2026-10-19 2026-10-21 --holdout 2026-10-22
