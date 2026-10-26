# NIFTY-only option ideas at measured costs: does any rule set make money on data it was not tuned on? (REPLAY ONLY)

**No live change from this report alone.** Research only (ticket R-112). Nothing places, modifies or cancels an order;
Kite is never contacted; the replay data volume is mounted read-only in a throwaway `--network none` container.
Stock options stay off (owner, 26 Oct 2026). Follows R-111 (`docs/research/2026-10-26-option-rebuild.md`).

## 1. Pre-registration (written 26 Oct 2026 13:00 IST, before any NIFTY variant was scored)

Owner request (26 Oct, in session): test NIFTY-only option ideas with MEASURED costs. Every threshold below is
**UNCALIBRATED ("to calibrate")**; none comes from an exchange rule.

### Candidates, layers and split

- Candidates: `replay_lab/tools/target_exit_study.py extract --symbols NIFTY` (the live staged engine and
  `config/ideas.yaml` as committed in this branch; NIFTY is a live `staged.index_targets` root) over the backtest
  cache, one row per ACTIVATED idea. REAL_OPTION (real Kite 1-minute premiums, all cached sessions) and MODELLED
  (Black-Scholes premiums, sessions from 1 Jan 2026: the same window as R-111). Layers are never mixed.
- Split: `target_exit_study.split_for` (validation.yaml `holdout_fraction` 0.25, the latest 25 % of sessions). With
  the same session windows as R-111 the held-out sessions are the same as R-111's. **Development sessions only** for
  every variant; the holdout is scored **once**, at the end, for the **single** variant chosen below.
  Known limit: R-111 scored its V1 (liquidity first + live exits, all names, NIFTY included) once on those held-out
  sessions; no NIFTY-only number and none of the variants below was seen there.
- Secondary row (not part of selection or Holm): BANKNIFTY and FINNIFTY, extracted the same way when the cache has
  them, pooled, every variant on development; the selected variant also on their holdout.

### Costs (the same for every variant)

- Statutory and broker charges: `config/costs.yaml` via `replay_lab.outcomes.costs_for`, 1 lot.
- Slippage: the measured half-spread per side from the recorded Kite option quotes
  (`option_rebuild_study spreads`, index kind, per premium bucket; R-111: 0.12-0.24 % of the mid), on entry and exit.
- "Liquidity is a given": NIFTY options are not filtered by the R-111 OI / spread class (no L lever).

### Levers (definitions fixed here; the exit policy is R-111's G)

- **G, one exit policy.** Static IDEA premium stop (no trailing, no stop-to-cost), one target T1 at k R
  (k = 1.0 or 1.5), every open trade closes at the last 1-minute close by 15:15. Stop first on a bar touching both;
  a bar opening through a level fills at its open.
- **C, confirmation entry** (R-111's C): the first 5-minute (or 15-minute) underlying candle, anchored at the F&O
  open, ending after the activation and closing beyond the broken level; entry = the premium close at that candle's
  end; skipped when more than 5 % above the IDEA entry or when the level is unknown. Stop unchanged, T1 = k R.
- **W, time-of-day window.** Entry (activation, or the confirmation time) only from F&O open + 15 minutes (09:30 on a
  normal day) and strictly before 14:30; otherwise no trade.
- **O1, one bet.** At most 1 NIFTY idea open at a time (any side); an idea is open from its entry to its own exit;
  later ideas while one is open are skipped.
- **E, expiry split.** An expiry day is a session that is a NIFTY weekly expiry date per
  `replay_lab.backtest.engine.modelled_expiries` (one definition for both layers). Variant N9 skips expiry days.
  Every variant also gets a descriptive expiry-day / non-expiry-day split (not tested).

### Variants (10, fixed)

| Code | Rule set |
|---|---|
| N0 | Live NIFTY rules (live staged entry, live exits with trailing), measured slippage |
| N1 | G, T1 1.0 R |
| N2 | G, T1 1.5 R |
| N3 | N2 + C 5-minute |
| N4 | N2 + C 15-minute |
| N5 | N2 + O1 |
| N6 | N2 + W |
| N7 | N2 + O1 + W |
| N8 | N0 + O1 + W (live exits) |
| N9 | N7 on non-expiry days only |

### Statistics and the decision rule

- Per variant on development: n, sessions, expectancy net Rs per lot with a session-bootstrap 95 % interval, hit rate
  (net > 0), worst day (sum of the session's trades per lot), total, mean cost.
- Significance of "expectancy > 0": one-sided session-bootstrap p per variant, **Holm across N0-N9** per layer.
- **Selection (one variant):** the highest MODELLED development expectancy per trade among variants with >= 100
  MODELLED development trades and a REAL development expectancy not below N0's (a variant with no REAL trade passes
  this check only when N0 has none either). Ties: REAL expectancy. If no variant has 100 trades: the highest MODELLED
  development expectancy with >= 30 trades. Nothing qualifies with fewer.
- **Holdout (once):** the selected variant only, both layers' held-out sessions. **It qualifies for code** only when
  its holdout expectancy 95 % lower bound is > 0 on the primary layer (REAL_OPTION when its holdout has >= 100 trades,
  else MODELLED). If it qualifies: implement it in `mia/orchestrator/ideas` behind a flag default OFF (paper only; the
  owner approves going live), with tests. Otherwise nothing is implemented.
- Trials: every variant x layer is a STUDY_VARIANT row in `mia/replay_lab/research_trials.jsonl`, ticket R-112.

## 2. Results

Pending (filled after the run; this section is written only after the pre-registration commit).
