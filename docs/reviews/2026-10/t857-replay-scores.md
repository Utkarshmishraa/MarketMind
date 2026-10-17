# T-857 REPLAY scores: same-direction burst variants vs the current rules

REPLAY / SIMULATED, report only. Run 2026-10-17 after the pre-registration
(`docs/reviews/2026-10/t857-preregistration.md`, written 16:39 IST, before any run). No live rule changed, no live
config key added, no order placed, modified or cancelled. The owner decides; nothing here is a verdict.

Command (on copies of the live trading database and the 16 Oct quote tape in `/dev/shm`, never the live files):

    python -m orchestrator.paper_replay --rule-version current --rule-version t857-cap2-15m \
        --rule-version t857-cap4-15m --rule-version t857-nifty-agrees --sessions 2026-10-15..2026-10-16 \
        --db <copy>/orchestrator.sqlite3 --tapes <copy>/tapes

Two runs gave byte-identical scores (deterministic). Sessions replayed: 15 Oct (70 entered LIVE ideas, no quote tape
recorded, so every fill is CANDLE) and 16 Oct (84 entered LIVE ideas, tape OK). Source rule version of every idea:
`pre-T-828` (the ideas were stamped before rule versions existed).

## Plain-language result

- On these two days, a cap on same-direction new ideas would have lost less than the current rules. Capping at 4 per
  15 minutes turned -9.3 R into +5.4 R (option ideas, after costs). Capping at 2 cut the loss to -0.7 R.
- Requiring the NIFTY card to agree let through only 15 of 154 ideas. Most were blocked because the card itself was
  unusable (no clear direction 58, data integrity FAIL 65, stale 10), not because it disagreed (6).
- **This is not evidence to change a rule.** Only two sessions, and 16 Oct is the day that suggested these variants
  (looked at, in-sample). Most cells are below the 30-decided minimum. The p-values below rest on a bootstrap over
  just 2 sessions, so they cannot be read as significance, even where Holm "rejects".

## Per variant, both sessions (DESCRIPTIVE totals, families together; net R and rupees = option BUY ideas with costs)

| Variant (REPLAY) | Entered | Not entered | Decided | T1 before stop | Stop first | Net R | Net Rs (1 lot) | vs current R | vs current Rs |
|---|---|---|---|---|---|---|---|---|---|
| current | 154 | 0 | 119 | 51 | 40 | -9.34 | -29,067 | - | - |
| t857-cap2-15m | 77 | 77 | 57 | 24 | 17 | -0.75 | -4,649 | +8.59 | +24,418 |
| t857-cap4-15m | 105 | 49 | 78 | 35 | 21 | +5.39 | +15,317 | +14.73 | +44,384 |
| t857-nifty-agrees | 15 | 139 | 6 | 4 | 2 | +1.95 | +8,112 | +11.30 | +37,179 |

Per session (net R of closed priced rows / net Rs):

| Session | current | cap2 | cap4 | nifty-agrees |
|---|---|---|---|---|
| 15 Oct | +1.91 R / +7,776 | -0.12 R / -3,194 | +4.97 R / +13,354 | +3.24 R / +13,006 |
| 16 Oct | -11.25 R / -36,842 | -0.62 R / -1,455 | +0.42 R / +1,963 | -1.28 R / -4,894 |

On 15 Oct (not the burst day) the cap of 2 did worse than the current rules; the gain comes mostly from 16 Oct.

Fills: current 18 TAPE / 136 CANDLE entries, 8 TAPE / 100 CANDLE exits (tape within 60 s, else the candle).

## Cells (family x source rule version x gate verdict x split; all HOLD, split = embargo: 2 sessions only)

| Variant | Family | n decided | T1 / stop | Status | Net expectancy R | p (<= 0) | Holm p |
|---|---|---|---|---|---|---|---|
| current | STAGED_BREAKOUT | 51 | 31 / 20 | OK | +0.175 | 0.0005 | (comparison) |
| current | STAGED_BREAKDOWN | 33 | 15 / 18 | OK | -0.588 | 1.0 | (comparison) |
| current | BREAKOUT / PULLBACK | 26 / 9 | 5/1, 0/1 | INSUFFICIENT | - | - | - |
| t857-cap4-15m | STAGED_BREAKOUT | 36 | 22 / 14 | OK | +0.331 | 0.0005 | 0.0005 (m = 1) |
| t857-cap4-15m | STAGED_BREAKDOWN | 15 | 9 / 6 | INSUFFICIENT | - | - | - |
| t857-cap2-15m | STAGED_BREAKOUT / BREAKDOWN | 26 / 11 | 14/12, 7/4 | INSUFFICIENT | - | - | - |
| t857-nifty-agrees | STAGED_BREAKOUT | 5 | 3 / 2 | INSUFFICIENT | - | - | - |

(The p of 0.0005 is the bootstrap floor with 2 resampled sessions: both days positive gives p at the floor. It is not
a meaningful test; only one candidate cell reached min_n, so Holm had m = 1.)

## What would be needed for a verdict

The pre-registered decision rule: a variant goes to the owner only if it beats `current` in net R AND is Holm-rejected
on sessions that were not looked at, with min_n met. Re-run the same command on future sessions (the variants are fixed;
16 Oct should be appended to `validation.yaml split.calibration_sessions` by the lead, as a looked-at session).

## Found along the way (new tickets, not fixed here)

- The NIFTY context card's integrity check failed for 65 of 154 entries (mostly OPTION_QUOTE_FRESH, some
  CANDLE_CONTINUITY): the card was unusable for a large part of both sessions.
- Session outcomes for 15 Oct have no quote tape on this machine; every 15 Oct fill is a candle fill.
