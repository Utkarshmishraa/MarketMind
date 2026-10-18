# T-1023 pre-registration: calibrating the market-threshold settings

Written 18 Oct 2026, BEFORE any outcome was computed. What had been looked at before this file was written: the
registry text, the config files, the table schema, row counts and date ranges of the data. No forward return, no
hit rate and no band result had been computed. The analysis script is `scripts/t1023_calibration_study.py`; it reads
copies of the data, read-only, and the frozen choices below are in its header.

## Why only two groups

71 registry entries were UNCALIBRATED. Most are presentation, bookkeeping or operations values that no market data
can be fitted to (see the classification in the study document). The entries that claim something about the market
need outcome data. Only two groups have data behind them on this machine:

| Group | Registry entries | Data available |
|---|---|---|
| A. PCR bands (Insight votes, also the Desk market-context band) | `data.insight_signals_votes` (`pcr_bullish_above` 1.2, `pcr_bearish_below` 0.8) | Option-chain minute snapshots (`snapshots.db`): NIFTY, **2 sessions only** (15 and 16 Oct 2026), per-minute PCR and spot |
| B. NIFTY bias hysteresis (confirm bars, band in ATR) | `alerts.desk_watch` (`confirm_bars` 3, `band_atr` 1.0) | NIFTY 5-minute bars, 10 years (Oct 2016 to 16 Oct 2026). The real input (the T-409 context direction) was never stored historically, so only a price-only PROXY can be replayed |

Not studied (no outcome data, listed as next steps): agreement-index weights and direction bands, OI wall distance
(`wall_near`, `weak_margin_pct`), build-up materiality, ATM signal thresholds, buyer/seller card percentages,
picks/selection weights, early-exit causes (a replay study already exists: `14-early-exit-study.md`).

## Study A: PCR bands

**Hypothesis (direction fixed in advance, from the way the band is used in the product).** When PCR is above the bullish
band the NIFTY spot is higher after 30 / 60 minutes; when PCR is below the bearish band it is lower. The null is that
PCR carries no directional information (hit rate 50 %, mean signed move 0). The contrarian reading (a high PCR is
bearish) is NOT tested as a rescue: if the sign is wrong on the holdout, the result is "no support".

**Data.** NIFTY rows of `chain_snapshots`, nearest expiry, stored `pcr` (total put OI / total call OI of the stored
chain), sampled at every 5th minute from 09:30 to the last minute that has a full forward window. Spot = stored `spot`.

**Outcome.** Signed move of spot over the next 30 and 60 minutes (points and basis points). Windows must end on the
same day (no overnight).

**Split.** Development = 15 Oct 2026. Holdout = 16 Oct 2026. Embargo: the last 60 minutes of the development day have
no outcome and the first 15 minutes of each day are not used, so no window straddles the split.

**Candidate grid (development only).** Bullish band in {1.0, 1.1, 1.2, 1.3, 1.5}; bearish band in {0.5, 0.6, 0.7, 0.8,
0.9}. The development step picks, for each side, the band with the highest development hit rate among bands that keep
at least 20 decisive samples. The CURRENT bands (1.2 / 0.8) are always reported next to the pick.

**Tests on the holdout.** Four one-sided tests (bullish side and bearish side, 30 and 60 minutes): proportion of
correct direction against 0.5, using a moving-block bootstrap with 30-minute blocks (minute samples overlap, so the
naive n overstates the evidence). Holm correction over the four tests at 0.05.

**Minimum evidence rule (this is what decides, and it is fixed now).** A band is changed or called supported only if
the holdout contains **at least 20 sessions** and at least 100 decisive non-overlapping 60-minute windows. A holdout of
one session has about six independent 60-minute windows and cannot support a number, whatever the point estimate.
With the data on this machine (1 holdout session) the registered outcome is therefore already known: **no change, status
stays "starting value", result = "insufficient data"**. The study is still run and reported so that the same script can
be re-run on the archive when more sessions exist (the Kite subscription ends about 4 Nov 2026; the archive keeps
every completed session).

## Study B: NIFTY bias hysteresis (price-only proxy)

**Proxy for the context direction.** Per 5-minute bar: strength = tanh((close - EMA21) / ATR14) (the Insight trend
component, `insight_signals.yaml` `trend`); side = CALLS if strength > 0.2, PUTS if strength < -0.2, else NONE. EMA and
ATR (Wilder) are computed within the whole series; the side is reset to NONE at each session start. The hysteresis
function is the production `orchestrator.desk_watch.stable_bias` logic (re-implemented incrementally with the same
rules; a test in the script compares the two on the same input).

**Hypothesis.** While the displayed side is CALLS, NIFTY is higher 60 minutes later; while PUTS, lower. Null: the mean
signed 60-minute move (side x forward return) is 0 or negative. Secondary question: does a longer confirmation or a
wider band reduce flips (stability) without losing that edge?

**Outcome.** Mean signed forward move in basis points over the next 12 bars (60 minutes) and over 6 bars (30 minutes),
per bar with a displayed side other than NONE, within the same session. Stability = side changes per session.

**Split.** Development = 17 Oct 2016 to 31 Dec 2022. Embargo = January 2023 (about 20 sessions, dropped). Holdout =
1 Feb 2023 to 16 Oct 2026 (about 900 sessions).

**Grid (development only).** confirm_bars in {1, 2, 3, 4, 6} x band_atr in {0, 0.5, 1.0, 1.5, 2.0} = 25 cells. The
development pick = the cell with the highest mean signed 60-minute move among cells with at least 30 % of the bars
carrying a side. The current cell (3, 1.0) is always reported.

**Tests on the holdout.** For the development pick and for the current cell: mean signed move > 0, one-sided, session
block bootstrap (10,000 resamples of whole sessions, fixed seed 1023). Holm over {pick, current} x {30, 60 minutes}
= 4 tests. Paired comparison pick minus current (session blocks): lower 95 % bound must exceed 0 for the pick to be
preferred.

**Decision rule.**
1. The pick replaces the current constants only if (a) its Holm-adjusted holdout test passes, (b) it beats the current
   cell in the paired comparison, and (c) its flips per session are not higher than the current cell's.
2. Even then, because the input is a PROXY, the registry status can move at most to UNVALIDATED ("tested on a price-only
   proxy, holdout supports") and `mia/config/alerts.yaml` is NOT changed in this ticket; the value changes only after the
   same test is repeated on the real context series once it has been recorded for enough sessions.
3. If the current cell passes and the pick does not beat it: keep the values, record "tested on proxy, holds".
4. If nothing passes: keep the values and record "tested, no edge on the proxy".
5. "Tested, no edge" is never written as "calibrated".

## Not allowed after seeing results

Changing the sides, horizons, splits, grids, the minimum evidence rule or the decision rule. Anything found
afterwards is reported as exploratory and not used for a registry change.
