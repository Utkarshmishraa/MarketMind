# T-1224: booking part at T1 (with the stop moved to cost) vs the current trailing exit (REPLAY ONLY)

**No live change.** This is a research report. No rule, threshold, config value, idea or database was changed, and
none may change from this study without a separate ticket and the owner's approval.

**Sample.** REAL_OPTION premiums: 404 activated staged ideas over 29 sessions (21 Aug to 23 Oct 2026). Development is
88 ideas over 21 sessions; the 8 most recent sessions (316 ideas) are held out. MODELLED premiums: 19,302 ideas over 200
sessions (1 Jan to 23 Oct 2026). Development is 15,040 ideas over 154 sessions; 46 sessions (4,262 ideas) are held out.
**The holdout was not touched:** held-out ideas were counted, and no variant was run on them.

Run 25 Oct 2026 by Claude, offline, in a throwaway container from the decisions image (`--network none`, the replay
data volume mounted read-only); Kite was never contacted. Candidates come from `replay_lab/tools/target_exit_study.py
extract` (the live staged engine and `config/ideas.yaml` as committed, config 761f1767fe3d). Scoring is
`replay_lab/tools/partial_booking_study.py` with `replay_lab/tools/study_common.py`. Costs are `config/costs.yaml`
(c777bedbd527), 1 lot, and every figure is net of costs in rupees per lot.

## Question and variants (fixed before the run)

An outside service describes its exits as: book part at T1, move the stop to cost, trail to T1 at T2. That method is
unverified; its own tally of 106 trades and a 58.5 % win rate is self-reported. Our live exits already move the stop to
cost at T1 and to T1 at T2, and they trail (`exits.trailing` apply). So the open questions are partial booking and the
dormant `exits.stop_to_cost` variant.

- B0: the live rules.
- P1: half booked at T1, the rest on the live rules. This is the outside method.
- P2: half booked at T1, the rest without trailing.
- P3: stop moved to cost after +0.5 R, before T1 (the committed `after_r`).
- P4: P1 and P3 together.
- R1: the live rules without trailing (a reference for what trailing adds).

"Half" means 2 lots, one sold at T1, reported per lot.

## What it shows (development only)

1. **Booking half at T1 lowers the result.** On MODELLED it loses 65 rupees per lot per trade against the live rules
   (95 % interval -101 to -31). It is worse in all 4 walk-forward windows, and the finding holds after the Holm
   correction. P2 and P4 show the same. On REAL_OPTION it is -43 (interval -302 to +162, 88 trades): not
   conclusive, but the same sign.
2. **The win rate rises while the money falls.** With half booked the win rate goes from 40 % to 50 %, and expectancy
   drops. A high win rate, like the outside tally's 58.5 %, therefore says nothing about expectancy.
3. **Stop to cost at +0.5 R before T1 (P3) changes nothing measurable:** +1.6 rupees per trade on MODELLED (interval
   -11 to +15). The worst losses are the same in every variant (-7,288 REAL, -14,371 MODELLED). They come from stops
   hit before T1, often through a gap, where no exit rule after entry can help.
4. **Trailing against no trailing (R1):** no measurable difference on either layer (MODELLED -5.9, interval -31 to
   +17).
5. No variant makes the staged entries profitable. B0 is about zero (MODELLED -5 rupees per lot, interval -181 to
   +180), as T-858 found: there is no entry edge for an exit rule to manage.

Recommendation (owner decision, not applied): keep the live exits. Do not adopt partial booking at T1.
`exits.stop_to_cost` stays off.

Limits: the MODELLED premiums use a constant IV (Black-Scholes at a realised-volatility proxy), so they cannot show IV
moves. REAL_OPTION development is only 88 trades. The development window includes the three looked-at calibration
sessions (29 Sep to 1 Oct). The walk-forward windows are test windows only, because no variant is fitted.

## Tables

### REAL_OPTION: development 2026-08-21..2026-10-12 (21 sessions, 88 candidates); held-out 8 sessions (316 candidates, not run)

| Variant | n | Sessions | Skipped | Skipped trades' baseline Rs/lot | Net Rs/lot [session 95 %] | Net R | Win rate | Worst Rs | Total Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 live rules | 88 | 21 | 0 | - | -158 [-1,171 to 681] | -0.009 | 39.8 % | -7,288 | -13,930 | -42,340 |
| P1 half at T1, rest live | 88 | 21 | 0 | - | -201 [-1,086 to 424] | -0.033 | 50.0 % | -7,288 | -17,716 | -43,570 |
| P2 half at T1, rest no trailing | 88 | 21 | 0 | - | -164 [-1,131 to 528] | -0.020 | 54.5 % | -7,288 | -14,469 | -44,010 |
| P3 stop to cost after +0.5R | 88 | 21 | 0 | - | -158 [-1,177 to 729] | -0.008 | 36.4 % | -7,288 | -13,950 | -39,995 |
| P4 P1 + P3 | 88 | 21 | 0 | - | -202 [-1,089 to 454] | -0.033 | 46.6 % | -7,288 | -17,748 | -41,413 |
| R1 live without trailing | 88 | 21 | 0 | - | -78 [-1,200 to 746] | +0.018 | 43.2 % | -7,288 | -6,837 | -44,817 |

Paired against **B0 live rules** per baseline idea (net Rs per lot; an idea the variant skips counts as no trade, 0). Walk-forward test windows: 2026-09-29..2026-10-01 (3), 2026-10-05..2026-10-07 (3), 2026-10-08..2026-10-12 (3).

| Variant | Ideas | Difference Rs/idea [session 95 %] | p | p (Holm) | Per fold | Folds better | On trades both made (n) |
|---|---|---|---|---|---|---|---|
| P1 half at T1, rest live | 88 | -43.0 [-302 to 162] | 0.872 | 1.000 | -415, -1, +237 | 1 / 3 | -43.0 (88) |
| P2 half at T1, rest no trailing | 88 | -6.1 [-379 to 410] | 0.972 | 1.000 | -467, +195, +371 | 2 / 3 | -6.1 (88) |
| P3 stop to cost after +0.5R | 88 | -0.2 [-90 to 99] | 0.954 | 1.000 | +37, -102, -62 | 1 / 3 | -0.2 (88) |
| P4 P1 + P3 | 88 | -43.4 [-281 to 198] | 0.845 | 1.000 | -377, -103, +175 | 1 / 3 | -43.4 (88) |
| R1 live without trailing | 88 | +80.6 [-174 to 345] | 0.579 | 1.000 | -53, +392, +153 | 2 / 3 | +80.6 (88) |

### MODELLED: development 2026-01-01..2026-10-09 (154 sessions, 15040 candidates); held-out 46 sessions (4262 candidates, not run)

| Variant | n | Sessions | Skipped | Skipped trades' baseline Rs/lot | Net Rs/lot [session 95 %] | Net R | Win rate | Worst Rs | Total Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 live rules | 15040 | 154 | 0 | - | -5 [-181 to 180] | +0.004 | 39.6 % | -14,371 | -72,080 | -981,358 |
| P1 half at T1, rest live | 15040 | 154 | 0 | - | -70 [-221 to 86] | -0.014 | 50.4 % | -14,371 | -1,048,143 | -1,380,627 |
| P2 half at T1, rest no trailing | 15040 | 154 | 0 | - | -78 [-244 to 90] | -0.016 | 53.5 % | -14,371 | -1,173,123 | -1,440,080 |
| P3 stop to cost after +0.5R | 15040 | 154 | 0 | - | -3 [-171 to 174] | +0.004 | 37.0 % | -14,371 | -48,067 | -938,256 |
| P4 P1 + P3 | 15040 | 154 | 0 | - | -67 [-213 to 83] | -0.014 | 47.4 % | -14,371 | -1,004,317 | -1,309,207 |
| R1 live without trailing | 15040 | 154 | 0 | - | -11 [-203 to 187] | +0.003 | 40.7 % | -14,371 | -160,983 | -1,023,256 |

Paired against **B0 live rules** per baseline idea (net Rs per lot; an idea the variant skips counts as no trade, 0). Walk-forward test windows: 2026-01-20..2026-03-11 (36), 2026-03-12..2026-05-07 (36), 2026-05-08..2026-06-30 (36), 2026-07-01..2026-10-09 (34).

| Variant | Ideas | Difference Rs/idea [session 95 %] | p | p (Holm) | Per fold | Folds better | On trades both made (n) |
|---|---|---|---|---|---|---|---|
| P1 half at T1, rest live | 15040 | -64.9 [-101 to -31] | < 0.0005 | < 0.0005 | -77, -59, -94, -40 | 0 / 4 | -64.9 (15040) |
| P2 half at T1, rest no trailing | 15040 | -73.2 [-110 to -39] | < 0.0005 | < 0.0005 | -89, -84, -94, -44 | 0 / 4 | -73.2 (15040) |
| P3 stop to cost after +0.5R | 15040 | +1.6 [-11 to 15] | 0.773 | 1.000 | +3, -2, +10, +1 | 3 / 4 | +1.6 (15040) |
| P4 P1 + P3 | 15040 | -62.0 [-104 to -21] | < 0.0005 | < 0.0005 | -71, -65, -80, -37 | 0 / 4 | -62.0 (15040) |
| R1 live without trailing | 15040 | -5.9 [-31 to 17] | 0.646 | 1.000 | -12, -27, +8, -1 | 1 / 4 | -5.9 (15040) |
