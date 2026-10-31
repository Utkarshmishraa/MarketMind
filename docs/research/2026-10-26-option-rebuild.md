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

## 2. Results (run 26 Oct 2026 after the pre-registration commit 8db9bbb5)

Run offline in throwaway `--network none` containers from the decisions image (nice 19, 1-2 CPUs, under 1 GB each),
the replay data volume mounted read-only and this branch's `core/` mounted read-only; Kite never contacted. Candidates:
`target_exit_study extract` (config 0e14fcb20360): REAL_OPTION 404 activated ideas over 29 sessions; MODELLED 19,302
over 200 sessions (from 1 Jan 2026), the same counts as T-1224. Costs `config/costs.yaml` (aedff726567a) plus the
measured slippage. Scoring: `core/replay_lab/tools/option_rebuild_study.py`. The 22 trials (11 variants x 2 layers) are
in `core/replay_lab/research_trials.jsonl`.

### 2a. Measured slippage (6 recorded sessions, 16-26 Oct, 595 contracts, bid / ask from Kite)

Median half-spread per side, % of the mid: stock options 0.87-1.35 % in every premium bucket (< 5 Rs 1.26 %, 5-20 Rs
1.04 %, 20-50 Rs 0.99 %, 50-100 Rs 1.13 %, 100-250 Rs 0.87 %, >= 250 Rs 1.35 %); index options 0.12-0.24 %. The 0.5 %
fallback is **about half** the real stock-option cost. Only 27 of 210 recorded underlyings pass OI >= 500 lots and
spread <= 1.5 % (median underlying: spread 2.3 %, OI 140 lots). With measured slippage the live rules go from -4 to
**-182 Rs per lot** on MODELLED (cost per trade 352 -> 530 Rs).

### 2b. Development (no holdout touched)

**REAL_OPTION, development 2026-08-21..2026-10-12 (21 sessions; 8 held out, not run)**

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | vs B0 Rs/idea |
|---|---|---|---|---|---|---|---|
| B0 live rules | 88 | -323 [-1,328 to 531] | 35.2 % | 634 | -22,573 (2026-09-30) | - | - |
| V1 L + live exits | 12 | 160 [-507 to 1,000] | 50.0 % | 495 | -1,156 (2026-10-05) | 1.000 | +345 |
| V2 L + T1 1.0R / stop / 15:15 | 12 | 623 [-314 to 1,563] | 58.3 % | 500 | -1,156 (2026-10-05) | 1.000 | +408 |
| V3 L + T1 1.5R / stop / 15:15 | 12 | 1,227 [-115 to 2,496] | 58.3 % | 508 | -1,156 (2026-10-05) | 0.396 | +490 |
| V4 L + stop or 15:15 | 12 | 990 [-881 to 3,297] | 58.3 % | 506 | -2,808 (2026-10-07) | 1.000 | +458 |
| V5 V3 + one bet | 6 | 998 [-1,184 to 2,898] | 50.0 % | 596 | -1,828 (2026-10-05) | 1.000 | +391 |
| V6 V2 + one bet | 6 | 576 [-1,184 to 1,949] | 50.0 % | 590 | -1,828 (2026-10-05) | 1.000 | +362 |
| V7 V4 + one bet | 6 | 1,884 [-1,184 to 4,893] | 50.0 % | 607 | -1,828 (2026-10-05) | 1.000 | +452 |
| V8 V5 + 5m confirmation | 5 | 641 [-1,286 to 1,925] | 60.0 % | 504 | -1,588 (2026-10-05) | 1.000 | +360 |
| V9 V5 + 15m confirmation | 3 | -732 [-1,588 to 376] | 33.3 % | 445 | -1,588 (2026-10-05) | 1.000 | +298 |
| V10 V5 + near-expiry 25% stop | 6 | 998 [-1,184 to 2,898] | 50.0 % | 596 | -1,828 (2026-10-05) | 1.000 | +391 |
| V11 T1 1.5R + one bet, no L | 44 | 4 [-1,305 to 1,283] | 45.5 % | 683 | -12,592 (2026-09-30) | 1.000 | +325 |
| B0 at the old flat 0.5 % slippage | 88 | -158 [-1,163 to 709] | 39.8 % | 469 | -21,579 (2026-09-30) | - | - |

**MODELLED, development 2026-01-01..2026-10-09 (154 sessions; 46 held out, not run)**

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | vs B0 Rs/idea |
|---|---|---|---|---|---|---|---|
| B0 live rules | 15039 | -182 [-363 to 7] | 38.0 % | 530 | -396,627 (2026-04-02) | - | - |
| V1 L + live exits | 1923 | -77 [-286 to 134] | 39.2 % | 452 | -51,178 (2026-04-02) | 1.000 | +172 |
| V2 L + T1 1.0R / stop / 15:15 | 1923 | -249 [-445 to -48] | 46.7 % | 450 | -61,427 (2026-04-02) | 1.000 | +150 |
| V3 L + T1 1.5R / stop / 15:15 | 1923 | -181 [-401 to 39] | 43.8 % | 451 | -61,427 (2026-04-02) | 1.000 | +159 |
| V4 L + stop or 15:15 | 1923 | -180 [-445 to 91] | 42.2 % | 451 | -61,427 (2026-04-02) | 1.000 | +159 |
| V5 V3 + one bet | 654 | -179 [-438 to 91] | 43.4 % | 435 | -17,428 (2026-01-05) | 1.000 | +174 |
| V6 V2 + one bet | 710 | -280 [-505 to -51] | 46.2 % | 435 | -17,428 (2026-01-05) | 1.000 | +169 |
| V7 V4 + one bet | 581 | -147 [-476 to 216] | 41.8 % | 441 | -17,428 (2026-01-05) | 1.000 | +176 |
| V8 V5 + 5m confirmation | 610 | -355 [-597 to -96] | 41.6 % | 437 | -17,305 (2026-05-18) | 1.000 | +168 |
| V9 V5 + 15m confirmation | 594 | -358 [-610 to -104] | 40.7 % | 445 | -19,869 (2026-04-29) | 1.000 | +168 |
| V10 V5 + near-expiry 25% stop | 654 | -179 [-438 to 91] | 43.4 % | 435 | -17,428 (2026-01-05) | 1.000 | +174 |
| V11 T1 1.5R + one bet, no L | 1058 | -280 [-531 to -31] | 42.5 % | 498 | -31,698 (2026-08-03) | 1.000 | +162 |
| B0 at the old flat 0.5 % slippage | 15039 | -4 [-184 to 184] | 39.6 % | 352 | -368,465 (2026-04-02) | - | - |

"p(exp>0) Holm" is the one-sided session-bootstrap p that the expectancy is above 0, Holm-adjusted across V1-V11 per
layer: **no variant is significantly positive on either layer** (the best is V3 on REAL, 0.396, on 12 trades). "vs B0"
is per baseline idea with a skipped idea counted as 0, so most of that "improvement" is simply not trading.

Selection rule result: **V1 (liquidity first, live exits)**: MODELLED -77 Rs per lot on 1,923 trades, the highest of
the variants with >= 300 trades; REAL +160 on 12, not below B0's -323.

### 2c. Holdout, scored once, V1 only

| Layer | Held-out sessions | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) |
|---|---|---|---|---|---|---|---|
| REAL_OPTION | 2026-10-13..2026-10-23 (8) | 42 | -102 [-761 to 702] | 35.7 % | 407 | -8,143 (2026-10-23) | 0.626 |
| MODELLED | 2026-08-12..2026-10-23 (46) | 509 | -127 [-434 to 166] | 38.3 % | 389 | -20,586 (2026-09-02) | 0.833 |

The primary layer is MODELLED (the REAL holdout has 42 trades, fewer than 100). **V1 does not qualify**: holdout
expectancy -127 Rs per lot (95 % interval -434 to +166); on REAL -102 (-761 to +702).

## 3. Verdict

**No rebuilt rule set has a positive expectancy after realistic costs on data it was not tuned on. Nothing was
implemented** in `core/orchestrator/ideas`: the pre-registered rule allowed code only for a qualifying variant.

In plain words:

1. Real trading costs decide the sign. Stock-option spreads are about 2 % wide, so a round trip costs about 2 % of the
   premium in slippage alone, plus charges: about 450-530 Rs per lot per trade. The idea's typical move does not pay
   for that.
2. Liquidity first is the only lever that consistently reduced the loss (MODELLED development: B0 -182 -> V1 -77),
   mostly by skipping 87 % of the ideas. It still loses on the holdout.
3. Wider targets (1.0-1.5 R) and stop-or-15:15 raise the hit rate but not the expectancy on MODELLED. The REAL
   positives (V2-V8) rest on 3-12 trades and are not significant after Holm.
4. Confirmation entries (5- and 15-minute closes, no chase) are clearly worse on MODELLED (-355 / -358 Rs, intervals
   below 0), as T-1228 found for hourly closes.
5. The one-bet cap with the NIFTY direction filter cuts the worst day sharply (MODELLED -61,427 -> -17,428 Rs) but
   does not change the sign.
6. The near-expiry stop (V10) never applied: the live chooser already skips contracts with fewer than 3 sessions to
   expiry, so V10 equals V5. The owner's NIFTY near-expiry losses were personal trades, not replayed ideas.

Recommendation (owner decision, not applied): treat every staged option idea family as "measured, not recommended"
(review section 4 #1), and replace the 0.5 % slippage fallback with the measured half-spread table (review #8) so the
gate shows these losses honestly.

Limits: liquidity is a per-underlying class from 6 recent recorded sessions applied to all of 2026 (no point-in-time
quotes exist earlier); slippage uses the entry premium's bucket on both sides; MODELLED premiums use a constant IV;
REAL development has only 88 ideas; the candidates come from the live staged trigger and contract choice, so a
different trigger or contract (ATM / ITM, next expiry) needs a new extraction and is not tested here.
