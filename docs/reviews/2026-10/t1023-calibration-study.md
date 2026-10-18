# T-1023 calibration study (18 Oct 2026)

Pre-registration (written before any result): `docs/reviews/2026-10/t1023-preregistration.md`.
Script: `scripts/t1023_calibration_study.py` (read-only, run on a copy of `snapshots.db` and on the 10-year NIFTY
5-minute files; seed 1023). Nothing here changes a trading value; `alerts.yaml` and every other config file are untouched.

## Plain-language summary

The Rules page listed 71 settings as "uncalibrated". Sorting them honestly:

* **26 are not market thresholds at all** (alert lifetimes, cool-downs, visible row counts, flush seconds, retention,
  timeouts, on/off switches). No market data can be fitted to them. 25 are now marked "n/a" (the existing
  "Operations setting: validation does not apply") and 1 build-up rule is marked "chosen, not tested" because it is a
  published table, not a fitted number.
* **45 are real claims about the market.** 44 stay uncalibrated; two were tested this session (one of them moved to "unvalidated"):
  * **NIFTY bias (Desk header: 3 confirm bars, 1.0 ATR band).** Tested on 10 years of 5-minute bars with a price-only
    stand-in for the direction (the real direction series was never stored). On data the study never used to choose
    anything (Feb 2023 to Oct 2026, 914 sessions) the shown side is followed by a small move in its direction: +0.8 basis
    points (about 1.8 NIFTY points) over the next hour, 95 % interval 0.2 to 1.4. That is a real but tiny edge; it would not
    pay costs and the bias is context, not a signal. Changing the 3 bars or the 1.0 ATR band does nothing useful: the
    whole grid of 25 combinations gives 0.6 to 1.0 bp, no combination beats the current one, and the confirmation rule
    cuts side flips from about 14 a day (no confirmation) to 3 a day. So the values stay, status moves to "unvalidated"
    (tested on a proxy, not calibrated).
  * **PCR band (1.2 bullish / 0.8 bearish).** NOT TESTABLE yet. The only recorded option-chain minutes are two sessions
    (15 and 16 Oct 2026), which hold about 4 to 10 independent windows, and PCR never went below 0.8 after 09:30, so the
    bearish band never fired. No verdict either way; it stays uncalibrated. The archive adds one session a day; the
    script re-runs unchanged when 20 sessions exist.
* **What was not fitted:** agreement-index weights and bands, OI wall distance, build-up thresholds, ATM signal
  thresholds, buyer and seller card percentages, picks and selection weights, early-exit causes, slippage fallback,
  backtest gate thresholds. They need outcome history that does not exist on this machine, or a separate study
  (see Next steps).

## Classification of the 71 entries

| Class | Count | What happens |
|---|---|---|
| (a) Design / operations value, nothing to fit | 25 | status UNCALIBRATED -> NOT_APPLICABLE, note with the reason |
| (b) Published prior | 1 | `data.insight_buildup_materiality` -> VALIDATED ("chosen, not tested"), note with source URL and date |
| (c) Market threshold, tested | 2 | `alerts.desk_watch` -> UNVALIDATED (proxy replay, holds, values unchanged); `data.insight_signals_votes` stays UNCALIBRATED, note "insufficient data" |
| (c) Market threshold, not yet testable | 38 | unchanged |
| (d) Statistical-protocol choices | 5 | unchanged (see below) |

(d) are `ops.validation_minimum`, `ops.validation_promotion`, `ops.validation_labelling`,
`ops.validation_backtest_gate`, `ops.backtest_stats`: significance levels, minimum samples and bootstrap settings of
the validation and backtest protocol. They cannot honestly be "fitted to outcomes" (that would defeat their purpose) and
they ARE enforced, so hiding the status as "n/a" would understate them. They stay UNCALIBRATED; the registry has no
"protocol choice" status, and adding one needs the Rules page (Codex lane) to know it. Total still UNCALIBRATED after
this ticket: 44 (1 tested with insufficient data + 38 not yet testable + 5 protocol choices).

Important: there is no `PUBLISHED_PRIOR` status. The registry schema (`orchestrator/settings_overview.py`
`registry_problems`) allows exactly VALIDATED, UNVALIDATED, UNCALIBRATED, DECISION_PENDING, NOT_APPLICABLE, and the Rules page
(`client/lib/settings-overview.js`) has labels for exactly those. A published prior is therefore shown as VALIDATED
("chosen, not tested") with the source in the note. A real PUBLISHED_PRIOR status needs a client change.

## Study A: PCR band against the next 30 / 60 minutes of NIFTY

Data: `chain_snapshots`, NIFTY, nearest expiry (19 Oct), 15 and 16 Oct 2026, every 5th minute from 09:30. Development =
15 Oct, holdout = 16 Oct.

* Samples: 45 / 42 development, 62 / 57 holdout (30 / 60 minutes). Independent windows on the holdout: 10 (30 min) and
  4 (60 min). The pre-registered minimum was 20 holdout sessions and 100 independent windows: **not met, so no band is
  changed or called supported.**
* Bearish side: no sample had PCR below any grid value (0.5 to 0.9) after 09:30, on either day. Nothing to test.
* Bullish side, current 1.2: only 3 (30 min) and 2 (60 min) holdout samples were above it, hit rate 2 of 3 and 2 of 2.
  The bootstrap "Holm pass" printed for these in the script output is a degenerate artefact of n = 2 to 3 and is
  ignored. The development pick (1.0) had hit rates 59 % (30 min) and 80 % (60 min) on 15 Oct but 58 % and 52 % on
  16 Oct (p 0.11 and 0.28, not significant): the development edge did not repeat.
* Result: **insufficient data; the 1.2 / 0.8 band stays an uncalibrated starting value.**

## Study B: NIFTY bias hysteresis (price-only proxy)

Proxy direction: side = sign of tanh((close - EMA21) / ATR14) when above 0.2 in size (the Insight trend component), reset
each session. Hysteresis: the production `stable_bias` rule, re-implemented incrementally; the script asserts that it
equals `orchestrator.desk_watch.stable_bias` on 450 bar checks over three constant pairs before using it.

Sessions: 2,466 (18 Oct 2016 to 16 Oct 2026). Development 1,531 sessions (to 31 Dec 2022); embargo 21 (Jan 2023);
holdout 914 (Feb 2023 to 16 Oct 2026).

Development (25 cells): mean signed 60-minute move 0.76 to 1.62 bp. The pick was confirm 1 / band 2.0 (1.62 bp),
the edge of the grid and the noisiest cell (4.9 flips a day, side shown on 49 % of bars).

Holdout (session-block bootstrap, 10,000 resamples; unconditional 60-minute drift in the holdout -0.07 bp):

| Cell | 30 min mean (bp) [95 %] | 60 min mean (bp) [95 %] | Holm | flips / session | bars with a side |
|---|---|---|---|---|---|
| Current 3 bars / 1.0 ATR | 0.51 [0.20, 0.83] | 0.80 [0.18, 1.43] | pass (both) | 2.98 | 83 % |
| Dev pick 1 bar / 2.0 ATR | 0.59 [0.16, 1.02] | 1.01 [0.20, 1.82] | pass (both) | 4.68 | 49 % |
| Pick minus current (paired) | +0.08 [-0.20, 0.35] | +0.20 [-0.26, 0.66] | not better | | |

Decision rule: the pick does not beat the current cell (interval includes 0) and flips more, so it does not replace
it. The current cell passes, so the values are kept. All 25 cells on the holdout (descriptive only, not used) lie at
0.62 to 1.01 bp at 60 minutes: the grid is flat. Confirmation 1 flips 4 to 15 times a day, confirmation 3 about 3,
confirmation 6 under 2, with no loss of the edge, which is the real value of the hysteresis.

Caveats: (1) the input is a proxy, not the T-409 context direction; (2) the edge is about 2 index points per hour before
costs; (3) the 10-year window contains an up-trending NIFTY; the holdout unconditional drift is flat (-0.07 bp), so the
edge is not drift, but the test says nothing about options.

## Result per registry entry

| Entry | Old | New | Why |
|---|---|---|---|
| 25 design/operations entries (list in the registry notes) | UNCALIBRATED | NOT_APPLICABLE | nothing to fit |
| `data.insight_buildup_materiality` | UNCALIBRATED | VALIDATED | published sign rule, Zerodha Varsity, opened 6 Oct 2026 |
| `alerts.desk_watch` | UNCALIBRATED | UNVALIDATED | Study B: holds on the proxy, values unchanged |
| `data.insight_signals_votes` | UNCALIBRATED | UNCALIBRATED (note added) | Study A: insufficient data |

## Next steps (class c groups not fitted)

1. Re-run Study A on the archive when 20+ sessions exist (script unchanged), then widen it to OI wall distance
   (`wall_near`, `weak_margin_pct`) and the agreement-index weights and bands, which need the same chain minutes plus
   the production signal code.
2. Repeat Study B on the real context series once the decision cycle has recorded it for 60+ sessions (store the
   per-bucket NIFTY context direction).
3. Slippage fallback (`costs_slippage`, 0.5 % of premium): measure the half spread from archived bid/ask; it cannot be
   edited here (costs file is frozen for the backtest cache).
4. Early-exit causes: repeat `14-early-exit-study.md` on more sessions.
5. Picks / selection score weights and `min_equity_score`: need the T-869 replay score buckets.
6. Decide whether to add a "protocol choice" and a "published prior" status (needs the Rules page).
