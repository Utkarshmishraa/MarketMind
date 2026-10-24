# T-1228: confirmed-break entries (hourly close beyond the level, EMA100/200 confluence, no chasing) (REPLAY ONLY)

**No live change.** This is a research report. No rule, threshold, config value, idea or database was changed, and
none may change from this study without a separate ticket and the owner's approval.

**Sample.** These are the same candidates as T-1224, extracted again with each idea's broken level and the session's
hourly closes. REAL_OPTION premiums: 404 activated staged ideas over 29 sessions. Development is 88 ideas over 21
sessions (21 Aug to 12 Oct 2026); 8 sessions (316 ideas) are held out. MODELLED premiums: 19,302 ideas over 200
sessions (from 1 Jan 2026). Development is 15,040 ideas over 154 sessions; 46 sessions (4,262 ideas) are held out.
**The holdout was not touched:** held-out ideas were counted, and no variant was run on them. 1 REAL and 133 MODELLED
development ideas have no WATCHLIST level, so every variant skips them, the baseline included.

Run 25 Oct 2026 by Claude, offline, in a throwaway container from the decisions image (`--network none`, the replay
data volume mounted read-only); Kite was never contacted. Candidates come from `replay_lab/tools/target_exit_study.py
extract`, which now also stores the level and the hourly closes. Scoring is `replay_lab/tools/confirmed_break_study.py`
with `replay_lab/tools/study_common.py`. Costs are `config/costs.yaml`, 1 lot, and every figure is net of costs in
rupees per lot. The live exits are used throughout.

## Question and variants (fixed before the run)

An outside service waits for a level to "break and sustain" (an hourly close beyond it). It prefers levels where the
daily 100 / 200 EMA sit, and it tells users not to chase a premium above the suggested entry. This practice is
unverified. The owner's fills raise the same question: PREMIERENE was bought at 17.55 against a 14.8 entry.

- B0: the live entry, taken when the premium trades through the IDEA entry.
- H1: hourly-close confirmation. Hourly candles start at the F&O open (09:15 to 10:15, and so on). If an hour had
  already closed beyond the level by the activation, the trade is the live trade. Otherwise the entry is the premium
  close of the first later hour that closes beyond the level, before 15:15. The stop and targets do not change. An
  idea that is never confirmed is not traded.
- H2, H3 and H4: H1, but the idea is skipped when the confirmation premium is more than 5 %, 10 % or 20 % above the
  IDEA entry (no chasing).
- E1: B0, but only ideas whose daily EMA100 or EMA200 lies within 0.5 ATR of the level. The EMAs use closes up to the
  previous session. The 0.5 ATR is "to calibrate".
- E2: B0, but only the ideas E1 leaves out.

Each variant is compared with B0 **per idea**. An idea a variant skips counts as no trade (0), so a filter or a cap is
judged on what it gives up as well as on what it keeps.

## What it shows (development only)

1. **Waiting for an hourly close costs money.** On MODELLED, H1 loses 59 rupees per idea against the live entry
   (95 % interval -124 to -8). It is worse in 3 of 4 walk-forward windows. After the Holm correction across the six
   variants it is not significant (p 0.14). REAL_OPTION points the same way: -192 per idea (-452 to +49, 87 ideas).
   The ideas that never confirm, or confirm too late, were the live entry's best trades: on MODELLED the 570 ideas H1
   skips averaged **+1,204 rupees per lot** under B0. The fastest breakouts never wait for an hourly close.
2. **A chase cap does not rescue the confirmed entry.** H2, H3 and H4 come out the same as H1 per idea (-58 to -60 on
   MODELLED). On the trades a cap keeps, the result improves (H2 +104 per trade against B0), but the trades it drops
   were winners (B0 +1,438 per lot for H2's 1,589 skips). "Do not buy far above the entry" mostly skips trades that
   were already working. On these data it neither helps nor hurts a confirmed entry. The owner's late fills are a
   different question (a late fill against the published entry), which this replay cannot price.
3. **EMA100 / 200 confluence is not shown to help.** E1 keeps 18 % of the ideas (2,669) at +66 rupees per lot
   against -21 for the rest (E2). Per idea against B0 it is +18 (interval -135 to +162), with 3 of 4 windows better:
   not significant. On REAL_OPTION it keeps only 12 trades. It could be a lead for a pre-registered follow-up on the
   holdout, not a rule.
4. As in T-858 and T-1224, B0 itself is about zero on MODELLED (-6 rupees per lot, interval -182 to +184). No entry
   variant here creates an edge.

Recommendation (owner decision, not applied): no hourly-close confirmation and no chase cap. `entry_timing.retest`
stays off. EMA confluence is worth one pre-registered holdout check only if the owner wants it, as a new ticket.

Limits: the MODELLED premiums use a constant IV, so they cannot show a premium rising faster than the underlying
(chasing in a volatility spike). REAL_OPTION development is only 88 ideas. The hourly candles use the replay's 1-minute
underlying bars, not the exchange's own hourly candles. The window includes the three looked-at calibration sessions.

## Tables

### REAL_OPTION: development 2026-08-21..2026-10-12 (21 sessions, 88 candidates); held-out 8 sessions (316 candidates, not run)

| Variant | n | Sessions | Skipped | Skipped trades' baseline Rs/lot | Net Rs/lot [session 95 %] | Net R | Win rate | Worst Rs | Total Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 live entry | 87 | 21 | 1 | - | -196 [-1,210 to 662] | -0.022 | 39.1 % | -7,288 | -17,091 | -42,340 |
| H1 hourly-close confirmation | 84 | 21 | 4 | 3,284 (3) | -402 [-1,532 to 521] | -0.092 | 36.9 % | -7,288 | -33,749 | -43,312 |
| H2 H1 + skip if > 5 % above entry | 78 | 20 | 10 | 1,965 (9) | -414 [-1,524 to 448] | -0.100 | 35.9 % | -7,288 | -32,329 | -45,199 |
| H3 H1 + skip if > 10 % above entry | 81 | 20 | 7 | 3,433 (6) | -491 [-1,580 to 402] | -0.118 | 34.6 % | -7,288 | -39,769 | -45,199 |
| H4 H1 + skip if > 20 % above entry | 84 | 21 | 4 | 3,284 (3) | -402 [-1,532 to 521] | -0.092 | 36.9 % | -7,288 | -33,749 | -43,312 |
| E1 EMA100/200 within 0.5 ATR of the level | 12 | 8 | 76 | -166 (75) | -384 [-2,147 to 1,413] | +0.031 | 33.3 % | -7,282 | -4,609 | -13,725 |
| E2 no EMA100/200 near the level | 75 | 20 | 13 | -384 (12) | -166 [-1,382 to 1,018] | -0.030 | 40.0 % | -7,288 | -12,482 | -39,680 |

Paired against **B0 live entry** per baseline idea (net Rs per lot; an idea the variant skips counts as no trade, 0). Walk-forward test windows: 2026-09-29..2026-10-01 (3), 2026-10-05..2026-10-07 (3), 2026-10-08..2026-10-12 (3).

| Variant | Ideas | Difference Rs/idea [session 95 %] | p | p (Holm) | Per fold | Folds better | On trades both made (n) |
|---|---|---|---|---|---|---|---|
| H1 hourly-close confirmation | 87 | -191.5 [-452 to 49] | 0.114 | 0.570 | -128, -366, -235 | 0 / 3 | -81.0 (84) |
| H2 H1 + skip if > 5 % above entry | 87 | -175.1 [-432 to 69] | 0.182 | 0.570 | -246, -366, +7 | 1 / 3 | +31.4 (78) |
| H3 H1 + skip if > 10 % above entry | 87 | -260.7 [-540 to 12] | 0.062 | 0.372 | -246, -366, -259 | 0 / 3 | -25.7 (81) |
| H4 H1 + skip if > 20 % above entry | 87 | -191.5 [-452 to 49] | 0.114 | 0.570 | -128, -366, -235 | 0 / 3 | -81.0 (84) |
| E1 EMA100/200 within 0.5 ATR of the level | 87 | +143.5 [-870 to 1,212] | 0.708 | 1.000 | -231, +180, +324 | 2 / 3 | +0.0 (12) |
| E2 no EMA100/200 near the level | 87 | +53.0 [-216 to 284] | 0.786 | 1.000 | +497, -252, +7 | 2 / 3 | +0.0 (75) |

### MODELLED: development 2026-01-01..2026-10-09 (154 sessions, 15040 candidates); held-out 46 sessions (4262 candidates, not run)

| Variant | n | Sessions | Skipped | Skipped trades' baseline Rs/lot | Net Rs/lot [session 95 %] | Net R | Win rate | Worst Rs | Total Rs | Max DD Rs |
|---|---|---|---|---|---|---|---|---|---|---|
| B0 live entry | 14907 | 154 | 133 | - | -6 [-182 to 184] | +0.004 | 39.6 % | -14,371 | -91,432 | -984,172 |
| H1 hourly-close confirmation | 14337 | 154 | 703 | 1,204 (570) | -68 [-245 to 99] | -0.019 | 38.9 % | -14,371 | -972,340 | -1,407,442 |
| H2 H1 + skip if > 5 % above entry | 13318 | 154 | 1722 | 1,438 (1589) | -74 [-247 to 100] | -0.021 | 39.5 % | -14,371 | -991,140 | -1,303,398 |
| H3 H1 + skip if > 10 % above entry | 13942 | 154 | 1098 | 1,480 (965) | -69 [-244 to 109] | -0.020 | 39.3 % | -14,371 | -959,908 | -1,371,587 |
| H4 H1 + skip if > 20 % above entry | 14290 | 154 | 750 | 1,300 (617) | -69 [-247 to 98] | -0.020 | 38.9 % | -14,371 | -985,777 | -1,407,445 |
| E1 EMA100/200 within 0.5 ATR of the level | 2669 | 154 | 12371 | -22 (12238) | 66 [-162 to 302] | +0.031 | 40.4 % | -10,108 | 176,658 | -228,136 |
| E2 no EMA100/200 near the level | 12191 | 154 | 2849 | 62 (2716) | -21 [-202 to 150] | -0.002 | 39.5 % | -14,371 | -259,457 | -954,665 |

Paired against **B0 live entry** per baseline idea (net Rs per lot; an idea the variant skips counts as no trade, 0). Walk-forward test windows: 2026-01-20..2026-03-11 (36), 2026-03-12..2026-05-07 (36), 2026-05-08..2026-06-30 (36), 2026-07-01..2026-10-09 (34).

| Variant | Ideas | Difference Rs/idea [session 95 %] | p | p (Holm) | Per fold | Folds better | On trades both made (n) |
|---|---|---|---|---|---|---|---|
| H1 hourly-close confirmation | 14907 | -59.1 [-124 to -8] | 0.025 | 0.144 | +27, -175, -63, -29 | 1 / 4 | -13.6 (14337) |
| H2 H1 + skip if > 5 % above entry | 14907 | -60.4 [-140 to -2] | 0.042 | 0.144 | +34, -200, -47, -17 | 1 / 4 | +104.0 (13318) |
| H3 H1 + skip if > 10 % above entry | 14907 | -58.3 [-127 to -5] | 0.032 | 0.144 | +28, -181, -51, -30 | 1 / 4 | +40.1 (13942) |
| H4 H1 + skip if > 20 % above entry | 14907 | -60.0 [-126 to -8] | 0.024 | 0.144 | +25, -178, -62, -29 | 1 / 4 | -6.5 (14290) |
| E1 EMA100/200 within 0.5 ATR of the level | 14907 | +18.0 [-135 to 162] | 0.793 | 1.000 | +12, -67, +45, +93 | 3 / 4 | +0.0 (2669) |
| E2 no EMA100/200 near the level | 14907 | -11.3 [-55 to 29] | 0.634 | 1.000 | -30, -21, -48, +41 | 1 / 4 | +0.0 (12191) |
