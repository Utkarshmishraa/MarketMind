# T-1590: stop distance, first-target distance and holding time of staged option ideas (REPLAY ONLY)

**No live change.** This is a research report. No rule, threshold, config value, idea or database was changed, and none
may change from this study without a separate ticket and the owner's approval.

**Question.** The quant review of 24 Oct 2026 found that the staged ideas risk 1 to make about 0.7 at T1, so they need
more wins than they get. Is the shape of the trade (where the stop and T1 sit, how long it is held) the main loser?
target_exit_study (T-557) already tested target re-pricing, T1 at 1.3 R and the T1 handling. This study adds stop
distance and holding time, and keeps T1 at 1.0 R as the link to T-557's V2.

**Sample.** REAL_OPTION premiums: 404 activated staged ideas over 29 sessions (21 Aug to 23 Oct 2026). Development is
88 ideas over 21 sessions; the 8 most recent sessions (316 ideas) are held out. MODELLED premiums: 45,359 ideas over 496
sessions (22 Oct 2024 to 23 Oct 2026). Development is 34,297 ideas over 376 sessions; 120 sessions (11,062 ideas) are
held out. **The holdout was not touched:** held-out ideas were counted, and no variant was run on them.

Run 25 Oct 2026 by Claude, offline, in a throwaway container from the decisions image (`--network none`, the replay
data volume mounted read-only, the worktree code of 2cd34e37 mounted read-only); Kite was never contacted. Candidates
come from `replay_lab/tools/target_exit_study.py extract` (the live staged engine and `config/ideas.yaml` as committed,
config 0e14fcb20360). Scoring is `replay_lab/tools/payoff_shape_study.py` with `replay_lab/tools/study_common.py`.
Costs are `config/costs.yaml` (fb23242e94e0), 1 lot, and every figure is net of costs in rupees per lot. The 14 trials
(7 variants x 2 layers) are in the trial register (`core/replay_lab/research_trials.jsonl`, T-1585).

## Variants (fixed before the run; every multiple is "to calibrate")

- B0: the live rules.
- S1 / S2: stop at 0.75 x / 1.25 x the idea's risk, targets unchanged.
- R1 / R2: T1 raised to 1.0 R / 1.5 R (the ladder stretched, same ratios).
- H1: one target, T2, with a static stop.
- H2: no target; the static stop or the 15:15 exit.
- H3: the live rules with a 60-minute time stop.

Break-even win rate = mean loss / (mean win + mean loss) of the variant's own trades, net of costs.

## Results (development only; paired against B0 per idea, session-bootstrap interval, Holm across the 7 variants)

| Variant | REAL: net Rs/lot | REAL: wins / break-even | REAL: vs B0 Rs/idea (Holm p, folds better) | MODELLED: net Rs/lot | MODELLED: wins / break-even | MODELLED: vs B0 Rs/idea (Holm p, folds better) |
|---|---|---|---|---|---|---|
| B0 live rules | -158 | 39.8 % / 43.4 % | - | 2 | 39.0 % / 39.0 % | - |
| S1 stop 0.75x | -237 | 35.2 % / 41.1 % | -79 (1.00, 0/3) | -34 | 35.5 % / 36.3 % | -36 [-70 to -8] (0.054, 1/4) |
| S2 stop 1.25x | -84 | 43.2 % / 44.9 % | +74 (1.00, 2/3) | 9 | 40.7 % / 40.5 % | +6 (1.00, 3/4) |
| R1 T1 to 1.0R | 208 | 40.9 % / 37.0 % | +367 (1.00, 2/3) | 19 | 38.7 % / 38.3 % | +17 [0 to 35] (0.21, 3/4) |
| R2 T1 to 1.5R | 259 | 43.2 % / 38.3 % | +417 (0.88, 3/3) | 15 | 41.4 % / 41.1 % | +13 (0.81, 3/4) |
| H1 one target T2 | 197 | 52.3 % / 48.5 % | +355 (1.00, 2/3) | -11 | 45.6 % / 45.8 % | -13 (1.00, 1/4) |
| H2 stop or 15:15 | 370 | 50.0 % / 43.5 % | +528 (1.00, 3/3) | 26 | 43.6 % / 43.1 % | +24 (1.00, 3/4) |
| H3 60-minute stop | -143 | 46.6 % / 51.2 % | +15 (1.00, 1/3) | -131 | 40.5 % / 44.8 % | -134 [-218 to -61] (< 0.0005, 0/4) |

Full tables (intervals, worst trade, drawdown, per-fold differences): `payoff_shape_study --markdown`.

## What it says

1. **A 60-minute time stop is clearly worse** (MODELLED: -134 Rs per idea, every fold worse, Holm p < 0.0005). Cutting
   trades short gives up the winners and leaves the costs.
2. **A tighter stop is worse, not better** (MODELLED -36 Rs per idea, 3 of 4 folds worse, Holm p 0.054; REAL also
   worse). It wins less often by more than it saves per loss.
3. **More room to the upside points the right way but is not proven.** T1 at 1.0 R (+17 Rs per idea MODELLED, 3 of 4
   folds, unadjusted p 0.042, Holm 0.21) repeats T-557's V2 direction. On REAL premiums, T1 at 1.0-1.5 R and holding to
   15:15 lift the win rate above its own break-even (R2: 43.2 % vs 38.3 %), but 88 ideas over 21 sessions cannot tell
   any variant from B0 (every Holm p >= 0.88).
4. The live rules sit almost exactly at break-even on MODELLED premiums (39.0 % wins vs 39.0 % needed) and below it on
   REAL premiums (39.8 % vs 43.4 %), so the payoff shape, not only the entry, decides the sign, as the review said.

**Next step (needs a ticket and the owner's approval; nothing changes from this report):** carry T1 >= 1.0 R and the
hold-to-15:15 exit as the two candidates to a forward paper track or a single later holdout check. Do not pursue
tighter stops or time stops.
