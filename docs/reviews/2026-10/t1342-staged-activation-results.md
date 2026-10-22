# T-1342 results: stricter activation rules for staged option ideas (PROVISIONAL)

Pre-registration: `t1342-staged-activation-prereg.md` (written before scoring; nothing changed after). REPLAY DATA,
research only: every candidate ships OFF (`mia/config/ideas.yaml staged.activation_filters`); the owner decides any
change. Tool: `mia/replay_lab/tools/staged_activation_study.py`. Engine = working tree including the T-1350
PREMIUM_BELOW_STOP cancel. One lot per idea, candle fills at the entry price, costs from `config/costs.yaml`, no idea
budget. n below 30 is flagged "small".

## Development: 16, 19, 21 Oct (written before the holdout was scored)

| Variant | Activated | T1 before stop | T1 rate (Wilson 95 %) | Net after costs (sum) | Net per trade |
|---|---:|---:|---|---:|---:|
| CURRENT | 100 | 57 | 57.0 % (47.2-66.3) | -10,501 | -105 |
| A close beyond range (6 bars) | 63 | 39 | 61.9 % (49.6-72.9) | +3,146 | +50 |
| B compression (0.10 / 0.25) | 43 | 27 | 62.8 % (47.9-75.6) | +2,608 | +61 |
| D underlying confirmation | 66 | 43 | 65.2 % (53.1-75.5) | +16,793 | +254 |
| E trigger volume >= 5 lots | 82 | 45 | 54.9 % (44.1-65.2) | -28,764 | -351 |
| ALL (A+B+D+E) | 29 (small) | 19 | 65.5 % (47.4-80.1) | +5,563 | +192 |

Per session (labelled, T1, net rupees):

| Variant | 16 Oct | 19 Oct | 21 Oct |
|---|---|---|---|
| CURRENT | 58, 29, -18,789 | 29, 19, -6,025 | 13, 9, +14,313 |
| A | 34, 19, -2,497 | 19, 12, -11,419 | 10, 8, +17,062 |
| B | 29, 16, -2,790 | 8, 6, -2,042 | 6, 5, +7,440 |
| D | 35, 20, +2,758 | 23, 16, -2,312 | 8, 7, +16,348 |
| E | 52, 25, -23,297 | 26, 16, -12,033 | 4, 4, +6,566 |
| ALL | 19, 11, +3,814 | 6, 4, -4,817 | 4, 4, +6,566 |

Idea by idea (vs CURRENT): no candidate creates activations CURRENT did not have; they drop or defer them.

| Variant | Dropped | Dropped: their CURRENT net | Dropped that had reached T1 | Deferred (later entry) |
|---|---:|---:|---:|---:|
| A | 37 | -20,419 | 17 | 28 (net 2,477 -> -4,296) |
| B | 57 | -26,057 | 28 | 13 (net 19,202 -> 6,253) |
| D | 34 | -27,294 | 14 | 27 (net unchanged 4,830) |
| E | 18 | +12,087 | 11 | 17 (net -10,409 -> -16,584) |
| ALL | 71 | -16,064 | 38 | 4 |

Reading (development only): D is the only candidate better than CURRENT on every development session, and it keeps
two thirds of the activations. A and B also lift net, B by dropping most activations (keeps 43 %, below the
pre-registered "at least half"). E is worse: a 5-lot trigger floor drops winners more than losers on these sessions.
Every number is from three sessions and the candle fill model.

## Holdout: 22 Oct (scored once, after the section above was written)

Run note: the first holdout run's output was lost unread when `/dev/shm` was cleared (18:28); the data copy was
rebuilt from the same sources and the holdout run again. Its numbers were seen once, here. After the development run
the T-1350 cancel became a default-off config key (`staged.cancel_premium_below_stop`); the study pins it ON for
every variant so the engine matches the pre-registration (and the development run).

| Variant | Activated | T1 before stop | T1 rate (Wilson 95 %) | Net after costs (sum) | Net per trade |
|---|---:|---:|---|---:|---:|
| CURRENT | 61 | 24 | 39.3 % (28.1-51.9) | -48,427 | -794 |
| A close beyond range | 28 (small) | 13 | 46.4 % (29.5-64.2) | -9,594 | -343 |
| B compression | 23 (small) | 10 | 43.5 % (25.6-63.2) | -18,958 | -824 |
| D underlying confirmation | 22 (small) | 13 | 59.1 % (38.7-76.7) | -9,418 | -428 |
| E trigger volume >= 5 lots | 23 (small) | 7 | 30.4 % (15.6-50.9) | -29,180 | -1,269 |
| ALL | 7 (small) | 3 | 42.9 % (15.8-75.0) | -9,377 | -1,340 |

Dropped vs CURRENT on 22 Oct: A 33 (their net -39,981, 10 had reached T1), B 38 (-36,794, 13), D 39 (-46,335, 10),
E 38 (-26,572, 16), ALL 54 (-39,050, 21). No candidate adds an activation.

Live cases in the replay: TMPV NOV 270 PE is reproduced (activation 13:25, NEITHER, -734): every candidate blocks it.
HDFCBANK: the replay's breakdown idea activates at 10:04 (STOP_FIRST, -1,848), not the live 12:53 idea; A and D
defer it to 10:07 (same loss), B and ALL block it. OBEROIRLTY: the replay posts no idea for it on 22 Oct (not
reproduced), so (e) cannot be judged on that case.

## Verdict against the pre-registered rule (PROVISIONAL)

The rule for "worth a forward paper test" was: development net per trade better than CURRENT, development T1 rate not
lower, holdout net per trade better, and at least half of CURRENT's development activations kept.

| Variant | Dev net/trade better | Dev T1 not lower | Holdout net/trade better | Keeps >= half | Result |
|---|---|---|---|---|---|
| A | yes (+50 vs -105) | yes | yes (-343 vs -794) | yes (63 %) | worth a forward paper test |
| B | yes | yes | **no** (-824) | **no** (43 %) | keep off |
| D | yes (+254 vs -105) | yes | yes (-428 vs -794) | yes (66 %) | worth a forward paper test |
| E | **no** | **no** | **no** | yes | reject as specified (5 lots) |
| ALL | yes | yes | **no** | **no** (29 %) | keep off |

Limits, stated plainly:

- Three development sessions and one holdout session. Every interval is wide (D's holdout T1 interval is 39-77 %).
  Nothing here is a statistical edge.
- 22 Oct is contaminated: the candidates were designed from 22 Oct live cases. Even so, every variant is still
  **net negative** on 22 Oct; the candidates mainly lose less by trading less.
- Candle fills at the entry price, no bid/ask tape, no idea budget; the T-1350 cancel is on in every variant.
- Some deferred activations change outcome (e.g. KEI 22 Oct: T1 under CURRENT, stop under A/B/D/E): a stricter
  activation also makes the entry later.

## Recommendation for the owner

Keep everything OFF. (a) close-beyond-range and (d) underlying confirmation are the two candidates worth a forward
paper test: log what they would have done next to the live engine (shadow, still off) and re-score them under a new
pre-registration after at least 10 more recorded sessions. (b) and ALL are kept off; (e) at 5 lots is rejected as
specified (a 1-lot print rule, if wanted, needs a different, smaller threshold and its own pre-registration). No
change to the live rule is recommended on this evidence.
