# Option idea rebuild: does any rebuilt rule set make money after real costs, on data it was not tuned on? (REPLAY ONLY)

**No live change from this report alone.** Research only. Nothing places, modifies or cancels an order; Kite is never
contacted; the replay data volume is mounted read-only in a throwaway `--network none` container.

## 1. Pre-registration (written 26 Oct 2026 12:25 IST, before any variant was scored)

Owner request (26 Oct, in session): rebuild the option idea logic so users stop losing money. Levers come from the
independent logic review of the same day (`docs/reviews/2026-10-26-logic-expert-review.md`, section 4) and from
T-1590 / T-1224 / T-1228. Every threshold below is **UNCALIBRATED ("to calibrate")**; none comes from an exchange rule.

### Candidates and layers

- Candidates: `replay_lab/tools/target_exit_study.py extract` (the live staged engine and `config/ideas.yaml` as
  committed in this branch) over the backtest cache, one row per ACTIVATED idea. REAL_OPTION (real Kite 1-minute
  premiums, all sessions) and MODELLED (Black-Scholes premiums, sessions from 1 Jan 2026). Layers are never mixed.
- Split: `target_exit_study.split_for` (validation.yaml `holdout_fraction` 0.25, the latest 25 % of sessions; looked-at
  sessions are never held out). **Development sessions only** for every variant. The holdout is scored **once**, at
  the end, for the **single** variant chosen by the selection rule below.

### Costs (the same for every variant, B0 included)

- Statutory and broker charges: `config/costs.yaml` via `replay_lab.outcomes.costs_for`, 1 lot.
- Slippage: **measured, not the 0.5 % fallback.** The recorded live option quotes (`live_sessions/*/option_quotes.ndjson`,
  every session recorded, bid and ask from Kite) give the median half-spread per side, as % of the mid, per premium
  bucket (< 5, 5-20, 20-50, 50-100, 100-250, >= 250 Rs) and per kind (index / stock): the median over contracts of each
  contract's median. Each trade pays its bucket's half-spread on entry and on exit (never below one tick). B0 is also
  shown at the old 0.5 % for the link to T-1590.

### Levers (definitions fixed here)

- **L, liquidity first.** An underlying is tradable only when its recorded option contracts have median OI >= 500
  lots and median quoted spread <= 1.5 % of the mid (measured from the same quote recordings; the replay has no
  point-in-time quotes, so liquidity is a per-underlying class from the recorded sessions: a stated limitation), and
  the entry premium is >= 5 Rs (one 0.05 tick <= 1 % of the premium). Otherwise no idea.
- **Expiry.** The live chooser already skips stock expiries with fewer than 3 sessions left. A candidate whose contract
  has <= 2 sessions to expiry (index weeklies) gets the near-expiry stop of lever X (variant V10) or no change.
- **G, geometry and the one exit policy.** One target T1 at k R (k = 1.0 or 1.5), the stop is the IDEA's premium stop,
  static (no trailing, no stop-to-cost), and every open trade closes at the last 1-minute close by 15:15. Stop first on
  a bar touching both; a bar opening through the stop fills at its open. The same policy is the live one if adopted.
- **X, near-expiry.** <= 2 sessions to expiry: the stop is capped at 25 % below the entry premium (the tighter of the
  IDEA stop and entry x 0.75); T1 re-set to k R of the capped risk.
- **O, one bet.** At most 3 same-side (CE or PE) ideas open at once across all names in a session (an idea is open
  from its entry to its own exit under the variant); later ideas are skipped. Direction filter: CE only when NIFTY 50
  trades above its session open at the entry minute, PE only below (no NIFTY bar: skipped).
- **C, confirmation entry.** Instead of the spike entry: the first 5-minute (or 15-minute) underlying candle, anchored
  at 09:15, that ends after the activation and closes beyond the idea's broken level; entry = the premium close at
  that candle's end; skipped when that premium is more than 5 % above the IDEA entry (no chase) or when the level is
  unknown. Stop unchanged, T1 = k R from the new entry.

### Variants (12, fixed)

| Code | Rule set |
|---|---|
| B0 | Live rules (live staged entry, live exits with trailing), measured slippage |
| V1 | L + live exits |
| V2 | L + G (T1 1.0 R, stop / T1 / 15:15) |
| V3 | L + G (T1 1.5 R) |
| V4 | L + stop or 15:15 only (no target) |
| V5 | V3 + O |
| V6 | V2 + O |
| V7 | V4 + O |
| V8 | V5 + C (5-minute confirmation, cap 5 %) |
| V9 | V5 + C (15-minute confirmation, cap 5 %) |
| V10 | V5 + X (near-expiry 25 % premium stop) |
| V11 | G (T1 1.5 R) + O without L (does liquidity matter?) |

### Statistics and the decision rule

- Per variant on development: n, sessions, expectancy net Rs per lot with a session-bootstrap 95 % interval, hit rate
  (net > 0), worst day (sum of the session's trades per lot), paired difference against B0 (`study_common`).
- Significance of "expectancy > 0": one-sided session-bootstrap p per variant, **Holm across V1-V11**.
- **Selection (one variant):** the variant with the highest MODELLED development expectancy per trade among those with
  >= 300 MODELLED development trades and a REAL development expectancy that is not below B0's. Ties: REAL expectancy.
- **Holdout (once):** the selected variant only, on both layers' held-out sessions. **It qualifies for code** only when
  its holdout expectancy 95 % lower bound is > 0 on the primary layer (REAL_OPTION when its holdout has >= 100 trades,
  else MODELLED); expectancy > 0 with the lower bound <= 0 is reported as "positive but not proven". If it does not
  qualify, nothing is implemented.
