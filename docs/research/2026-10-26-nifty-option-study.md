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
  else MODELLED). If it qualifies: implement it in `core/orchestrator/ideas` behind a flag default OFF (paper only; the
  owner approves going live), with tests. Otherwise nothing is implemented.
- Trials: every variant x layer is a STUDY_VARIANT row in `core/replay_lab/research_trials.jsonl`, ticket R-112.

## 2. Results (run 26 Oct 2026 after the pre-registration commit 93a7ef0c; tool commit e84962a9)

Run offline in throwaway `--network none` containers from the decisions image (nice 19, 1-2 CPUs, at most 4 GB), the
replay data volume and this branch's `core/` mounted read-only; Kite never contacted. Candidates
(`target_exit_study extract`, config 99b4472f5cb5): NIFTY REAL_OPTION **3** activated ideas over 3 sessions (the
staged engine activated a NIFTY idea on only 3 of the cached real-premium sessions, 21-23 Oct); NIFTY MODELLED **121** over 119 sessions (from 1 Jan 2026);
secondary BANKNIFTY + FINNIFTY REAL 2 (1 session), MODELLED 213 (133 sessions). Costs `config/costs.yaml`
(aedff726567a) plus the measured index half-spread (14 recorded index contracts: 0.119 % per side for 100-250 Rs,
0.241 % for >= 250 Rs; a cheaper premium uses the nearest measured bucket). Mean cost per NIFTY trade: about 160 Rs per
lot (stock options in R-111: 450-530 Rs). Scoring: `core/replay_lab/tools/nifty_option_study.py`; the 18 trials
(N1-N9 x 2 layers) are in `core/replay_lab/research_trials.jsonl`, ticket R-112.

Correction to section 1: `split_for` splits the sessions that HAVE a candidate, so the NIFTY held-out sessions are the
latest 25 % of NIFTY idea sessions (MODELLED 2026-07-31..2026-10-23, 27 sessions; REAL 2026-10-23), not exactly R-111's
held-out set; the rule itself was applied unchanged. The calibration sessions (29 Sep-1 Oct) and 9 Oct stay in
development by the validation rule.

### 2a. Development (no holdout touched)

#### NIFTY REAL_OPTION: development 2026-10-21..2026-10-22 (2 sessions; 1 held out, not run)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N0 live NIFTY rules | 2 | -1,066 [-4,020 to 1,889] | 50.0 % | 107 | -4,020 (2026-10-22) | 1.000 | - (0) | -1,066 (2) |
| N1 T1 1.0R / stop / 15:15 | 2 | -149 [-4,020 to 3,722] | 50.0 % | 110 | -4,020 (2026-10-22) | 1.000 | - (0) | -149 (2) |
| N2 T1 1.5R / stop / 15:15 | 2 | 810 [-4,020 to 5,641] | 50.0 % | 113 | -4,020 (2026-10-22) | 1.000 | - (0) | 810 (2) |
| N3 N2 + 5m confirmation | 2 | 750 [-4,082 to 5,582] | 50.0 % | 113 | -4,082 (2026-10-22) | 1.000 | - (0) | 750 (2) |
| N4 N2 + 15m confirmation | 2 | 906 [-3,770 to 5,582] | 50.0 % | 112 | -3,769 (2026-10-22) | 1.000 | - (0) | 906 (2) |
| N5 N2 + one open | 2 | 810 [-4,020 to 5,641] | 50.0 % | 113 | -4,020 (2026-10-22) | 1.000 | - (0) | 810 (2) |
| N6 N2 + 09:30-14:30 window | 2 | 810 [-4,020 to 5,641] | 50.0 % | 113 | -4,020 (2026-10-22) | 1.000 | - (0) | 810 (2) |
| N7 N2 + one open + window | 2 | 810 [-4,020 to 5,641] | 50.0 % | 113 | -4,020 (2026-10-22) | 1.000 | - (0) | 810 (2) |
| N8 live exits + one open + window | 2 | -1,066 [-4,020 to 1,889] | 50.0 % | 107 | -4,020 (2026-10-22) | 1.000 | - (0) | -1,066 (2) |
| N9 N7 non-expiry days | 2 | 810 [-4,020 to 5,641] | 50.0 % | 113 | -4,020 (2026-10-22) | 1.000 | - (0) | 810 (2) |

#### NIFTY MODELLED: development 2026-01-02..2026-10-01 (92 sessions; 27 held out, not run)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N0 live NIFTY rules | 94 | 3 [-772 to 822] | 45.7 % | 164 | -8,504 (2026-04-16) | 1.000 | 177 (20) | -44 (74) |
| N1 T1 1.0R / stop / 15:15 | 94 | -479 [-1,167 to 218] | 50.0 % | 162 | -8,504 (2026-04-16) | 1.000 | -663 (20) | -429 (74) |
| N2 T1 1.5R / stop / 15:15 | 94 | -356 [-1,090 to 395] | 47.9 % | 162 | -8,504 (2026-04-16) | 1.000 | -423 (20) | -338 (74) |
| N3 N2 + 5m confirmation | 84 | -497 [-1,333 to 324] | 44.0 % | 161 | -7,440 (2026-04-01) | 1.000 | -931 (17) | -387 (67) |
| N4 N2 + 15m confirmation | 88 | -378 [-1,145 to 403] | 47.7 % | 162 | -7,265 (2026-04-01) | 1.000 | 76 (20) | -511 (68) |
| N5 N2 + one open | 94 | -356 [-1,090 to 395] | 47.9 % | 162 | -8,504 (2026-04-16) | 1.000 | -423 (20) | -338 (74) |
| N6 N2 + 09:30-14:30 window | 90 | -356 [-1,127 to 446] | 48.9 % | 161 | -8,504 (2026-04-16) | 1.000 | -513 (19) | -314 (71) |
| N7 N2 + one open + window | 90 | -356 [-1,127 to 446] | 48.9 % | 161 | -8,504 (2026-04-16) | 1.000 | -513 (19) | -314 (71) |
| N8 live exits + one open + window | 90 | 20 [-804 to 849] | 46.7 % | 162 | -8,504 (2026-04-16) | 1.000 | 118 (19) | -7 (71) |
| N9 N7 non-expiry days | 71 | -314 [-1,213 to 605] | 52.1 % | 162 | -8,504 (2026-04-16) | 1.000 | - (0) | -314 (71) |

#### BANKNIFTY / FINNIFTY (secondary) REAL_OPTION: development 2026-10-19..2026-10-19 (1 sessions; 0 held out, not run)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N0 live NIFTY rules | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N1 T1 1.0R / stop / 15:15 | 2 | 1,564 [n/a] | 50.0 % | 161 | 3,128 (2026-10-19) | - | - (0) | 1,564 (2) |
| N2 T1 1.5R / stop / 15:15 | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N3 N2 + 5m confirmation | 1 | -1,375 [n/a] | 0.0 % | 144 | -1,375 (2026-10-19) | - | - (0) | -1,375 (1) |
| N4 N2 + 15m confirmation | 2 | 564 [n/a] | 50.0 % | 157 | 1,127 (2026-10-19) | - | - (0) | 564 (2) |
| N5 N2 + one open | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N6 N2 + 09:30-14:30 window | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N7 N2 + one open + window | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N8 live exits + one open + window | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |
| N9 N7 non-expiry days | 2 | 683 [n/a] | 50.0 % | 157 | 1,366 (2026-10-19) | - | - (0) | 683 (2) |

#### BANKNIFTY / FINNIFTY (secondary) MODELLED: development 2026-01-05..2026-10-09 (103 sessions; 30 held out, not run)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0) Holm | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N0 live NIFTY rules | 165 | 408 [-444 to 1,256] | 45.5 % | 277 | -15,864 (2026-04-02) | 1.000 | 716 (8) | 392 (157) |
| N1 T1 1.0R / stop / 15:15 | 165 | 126 [-659 to 889] | 51.5 % | 276 | -15,864 (2026-04-02) | 1.000 | -952 (8) | 181 (157) |
| N2 T1 1.5R / stop / 15:15 | 165 | 161 [-666 to 1,014] | 48.5 % | 276 | -15,864 (2026-04-02) | 1.000 | -75 (8) | 173 (157) |
| N3 N2 + 5m confirmation | 159 | 223 [-624 to 1,055] | 50.3 % | 278 | -14,479 (2026-04-02) | 1.000 | 1,270 (7) | 175 (152) |
| N4 N2 + 15m confirmation | 154 | 361 [-466 to 1,176] | 51.3 % | 276 | -13,324 (2026-04-02) | 1.000 | 1,376 (7) | 313 (147) |
| N5 N2 + one open | 165 | 161 [-666 to 1,014] | 48.5 % | 276 | -15,864 (2026-04-02) | 1.000 | -75 (8) | 173 (157) |
| N6 N2 + 09:30-14:30 window | 154 | 243 [-639 to 1,162] | 50.6 % | 273 | -15,864 (2026-04-02) | 1.000 | 163 (7) | 247 (147) |
| N7 N2 + one open + window | 154 | 243 [-639 to 1,162] | 50.6 % | 273 | -15,864 (2026-04-02) | 1.000 | 163 (7) | 247 (147) |
| N8 live exits + one open + window | 154 | 508 [-394 to 1,433] | 47.4 % | 274 | -15,864 (2026-04-02) | 1.000 | 1,066 (7) | 482 (147) |
| N9 N7 non-expiry days | 147 | 247 [-647 to 1,062] | 51.0 % | 269 | -15,864 (2026-04-02) | 1.000 | - (0) | 247 (147) |

Selected by the pre-registered rule: **N8 live exits + one open + window**

No variant is significantly positive on either layer (every Holm p = 1.000). Fewer than 100 MODELLED development
trades for every variant, so the pre-registered fallback (>= 30 trades) applied. The one-open cap never bound (NIFTY
rarely has two ideas at once), so N5 = N2 and N7 = N6; the window removed 4 of 94 MODELLED ideas.

### 2b. Holdout, scored once, N8 only

#### HOLDOUT NIFTY REAL_OPTION 2026-10-23..2026-10-23 (1 sessions)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0)  | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N8 live exits + one open + window | 1 | -4,163 [n/a] | 0.0 % | 172 | -4,163 (2026-10-23) | - | - (0) | -4,163 (1) |

#### HOLDOUT NIFTY MODELLED 2026-07-31..2026-10-23 (27 sessions)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0)  | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N8 live exits + one open + window | 26 | 266 [-509 to 1,164] | 46.2 % | 120 | -4,059 (2026-10-22) | 0.269 | 838 (5) | 130 (21) |

#### HOLDOUT BANKNIFTY / FINNIFTY (secondary) REAL_OPTION: no held-out sessions

#### HOLDOUT BANKNIFTY / FINNIFTY (secondary) MODELLED 2026-08-12..2026-10-23 (30 sessions)

| Variant | n | Net Rs/lot [session 95 %] | Hit | Cost Rs | Worst day Rs | p(exp>0)  | Expiry day Rs (n) | Other days Rs (n) |
|---|---|---|---|---|---|---|---|---|
| N8 live exits + one open + window | 47 | -1,135 [-1,829 to -470] | 23.4 % | 173 | -8,737 (2026-10-22) | 1.000 | - (0) | -1,135 (47) |

(Reproduction note: after the guard review the entry window was re-expressed as `market_schedule` anchors, FO.open+15m
and FO.open+315m, with no rule change; development and holdout were re-run once to confirm byte-identical tables.)

The primary layer is MODELLED (REAL holdout: 1 trade). **N8 does not qualify**: holdout expectancy +266 Rs per lot,
95 % interval -509 to +1,164 (p = 0.269), on 26 trades: "positive but not proven". The secondary BANKNIFTY / FINNIFTY
holdout of the same rule loses clearly (-1,135, interval -1,829 to -470).

## 3. Verdict

**No NIFTY rule set has a holdout lower bound above 0. Nothing was implemented** in `core/orchestrator/ideas`.

In plain words:

1. Measured index costs are small (about 160 Rs per lot, a third of stock options), so costs no longer decide the
   sign; the idea's own edge does, and it is about zero: the live NIFTY rules make +3 Rs per lot on 94 development
   trades (interval -772 to +822).
2. Fixed targets with a static stop (1.0 R / 1.5 R) are worse than the live trailing exits on NIFTY (-479 / -356 vs +3).
3. Confirmation entries, the entry window and skipping expiry days do not change the picture; expiry days were not
   worse than other days on NIFTY development (live rules +177 vs -44 Rs).
4. The selected rule (live exits + one open + 09:30-14:30) was +266 on the holdout, but 26 trades cannot prove it.
5. The sample is the real limit: the live engine produces about one NIFTY idea per session, and real NIFTY premiums
   exist for 3 ideas only. A proof at this effect size needs several hundred trades (years of MODELLED data, or a
   longer recorded REAL history).

Recommendation (owner decision, not applied): keep NIFTY option ideas "measured, not recommended"; let the recorded
REAL NIFTY history grow and re-score N8 then as a new pre-registered study (its holdout here is now spent).

Limits: MODELLED premiums use a constant IV (no IV crush on expiry days); the index half-spread comes from 14
recorded contracts over 6 sessions and is applied to all of 2026; REAL NIFTY has 3 ideas.
