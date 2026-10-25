# Selection model pipeline (T-184, with T-188 regime and T-014 news)

Status: **SHADOW research pipeline, proven end to end on 6 replay sessions. Not validated and not in use.**
It writes a report and a ranking file. It never changes alerts, never approves a trade, never promotes itself
and never calls Kite or a remote model. Design context: `docs/LIQUIDE_PLAN.md`.

## What it does

1. **Dataset** (`replay_lab/selection/dataset.py`). It reads replay or live ideas through `IdeaStore`'s read API
   for the families in `config/selection.yaml` (staged and intraday option families). For each idea it builds
   as-of features at the **signal time** (the IDEA / NEW_IDEA event, when the idea is published). It then labels
   the idea with the shared labeller `replay_lab.outcomes.label_option_trade` (T-182), using costs from
   `config/costs.yaml` and rules from `config/validation.yaml` `labelling`. The horizon is the entry session's
   close for every session.
   - Label = 1 for `T1_BEFORE_STOP` and 0 for `STOP_FIRST` or `NEITHER`. `net_rupees` (1 lot, after costs) is
     kept with every label.
   - Ideas that never activated, or that have no premium bars, keep their features but get no label
     (`label_status`). They are never used for training.
   - Output goes to `mia/replay_lab/reports/selection/`, which git ignores: `selection_dataset.jsonl` (the
     canonical copy), `.csv` and `.meta.json` (config version, data root, label source, news coverage, counts).
     Parquet is skipped because `pyarrow` is not installed.
2. **Model** (`model.py`). L2 logistic regression on standardised features, written in numpy because sklearn is
   not in the deployed venv. It fits by Newton/IRLS and leaves the intercept unpenalised. The training fold
   alone sets the means, scales and missing-value fills. A feature that is constant or missing throughout
   training is dropped and reported. The model gives the calibrated probability `p` of T1 before the stop, and
   **EV = p × avg_win − (1 − p) × avg_loss** in rupees after costs. Both averages come from the training fold:
   `avg_win` is the mean net of label-1 rows and `avg_loss` is minus the mean net of label-0 rows. Coefficients
   are reported per standard deviation. There is no gradient boosting until sklearn is available and its use is
   justified.
3. **Validation** (`walkforward.py`). See the protocol below.
4. **Ranking file** (`ranking_<latest session>.json`). The latest session's ideas, ranked by EV, with
   `would_publish` set only when EV ≥ `publish.min_expected_value_rupees` **and** p ≥
   `publish.min_probability`. The file is for review only and carries no outcomes.

## Features (all as of the signal time; direction-signed so that "+" favours the idea)

| Group | Features |
|---|---|
| Price/volume | `breakout_strength_atr` (close beyond the WATCHLIST level, or else the previous-day high/low, in daily ATR), `volume_pace` (session volume ÷ the 20-day average pro-rated to elapsed time), `recent_volume_ratio`, `vwap_distance_atr`, `gap_atr` |
| Relative strength | `rs_vs_nifty_pct`, `rs_vs_sector_pct` (vs the median of peers in the same catalogue `industry`, at least `sector_min_peers`) |
| Breadth | `breadth_above_vwap` and `breadth_above_prev_close` (share of the minute-data universe at that minute; fall back to daily breadth when fewer than `breadth_min_symbols` symbols have data), `daily_breadth_above_ema` (previous close) |
| Option | `option_iv` (IV of the last completed premium bar, via `orchestrator.ideas.options.implied_vol`), `days_to_expiry`, `moneyness_pct`, `reward_risk_t1`, `risk_rupees` |
| Time | `minutes_since_open` |
| Regime (T-188, `regime.py`) | `nifty_trend_aligned` / `own_trend_aligned` (+1 aligned, −1 against, 0 range), `nifty_adx`, `vix_level`, `vix_percentile`; session label such as `TREND_DOWN\|NORMAL_VOL` |
| News (T-014, `news_features.py`) | `news_count_short` / `news_count_long` (stories tagged with the symbol in the last 2 h / 24 h) |

`features.model_inputs` in `config/selection.yaml` chooses the model inputs. Every threshold and window is
set there too.

## Leakage rules (enforced by tests in `mia/orchestrator/tests/test_selection_pipeline.py`)

- An intraday bar opening at `ts` counts only once it is complete (`ts + bar_minutes ≤ signal`). This applies
  to the underlying, the option premium, the NIFTY benchmark, universe breadth and sector peers. Features use
  1-minute bars only. The 5-minute option cache is used **only for labelling** when 1-minute premiums are
  missing.
- Daily context and regime come from sessions **strictly before** the signal session, because the signal
  day's daily bar contains the rest of that day.
- News counts a story at its **first capture time** (`captured_at`), not its `publishedAt`. MIA could not read
  a story before capturing it. Before the store's first capture the status is `NO_COVERAGE` (None, not 0).
  A window that starts before coverage is None (incomplete, not zero).
- Tests rewrite every future bar (minute bars after the signal; daily bars from the signal session on) and
  check that every feature is unchanged. A control test checks that changing a past bar does change features.
- Standardisation and EV averages are fitted on the training fold only.

## Validation protocol (T-052 holdout)

- `replay_lab.splits.chronological_split` keeps the most recent `holdout_fraction` (0.25, `config/validation.yaml`)
  of labelled sessions as the holdout. Holdout sessions are never used for fitting, walk-forward or the
  development regime tables.
- Walk-forward uses an expanding window over development sessions only (`walk_forward_min_train` and
  `walk_forward_step` in validation.yaml). Each fold reports:
  - the model's top-k by EV against the **rule baseline's** top-k, where k = `compare_top_k` and the baseline is
    first-come within the session with ties broken by breakout strength (the ordering key of the staged
    notification budget);
  - all labelled ideas;
  - Brier score, log loss, AUC and a reliability table.
- The holdout is scored **once** by a model fitted on all development rows. Each evaluation is appended to
  `holdout_evaluations.jsonl`. A second evaluation of the same holdout sessions is refused unless
  `--allow-holdout-repeat` is given, and is then marked as a repeat ("no longer an untouched test").
- A report is flagged `INSUFFICIENT_SAMPLE` below 20 labelled sessions and `INSUFFICIENT_TRADES` below 30
  development trades. It is flagged `DIAGNOSTIC` when `--min-train` is below the validated value.

## How to run (WSL, deployed venv; no Kite calls)

```bash
cd /mnt/c/DONOTDELETE/MarketMind/mia
/opt/marketmind/mia/.venv/bin/python -m replay_lab.selection.cli build --ideas-db <run>/sandbox/orchestrator.sqlite3   # a Test-a-day run's ideas
/opt/marketmind/mia/.venv/bin/python -m replay_lab.selection.cli build --sessions 2026-09-30 2026-10-01
/opt/marketmind/mia/.venv/bin/python -m replay_lab.selection.cli train                 # validated settings
/opt/marketmind/mia/.venv/bin/python -m replay_lab.selection.cli train --min-train 2   # DIAGNOSTIC on tiny samples
/opt/marketmind/mia/.venv/bin/python -m replay_lab.selection.cli report
```

The data root is the first existing entry in `data.roots`: `mia/replay_lab/data`, then
`/opt/marketmind/mia/replay_lab/data`. The news store is opened read-only. If this user cannot create the
store's `-shm` file, the store is read as an immutable snapshot, and `meta.news.detail` records that.

## First run (5 Oct 2026, replay 24 Sep – 1 Oct): pipeline proof only

- **Dataset:** 431 ideas.
  - 359 labelled across 6 sessions: 188 T1-before-stop, 61 stop-first, 110 neither.
  - 65 never activated; 7 have no premium data.
  - Staged families exist only on 30 Sep and 1 Oct.
- **Missing inputs:**
  - India VIX is not cached, so its features are missing.
  - The news store starts on 2 Oct 2026 (first capture), so every replay session is `NO_COVERAGE`.
  - The NIFTY trend label is TREND_DOWN on every session, so the regime label does not vary.
- **Split:**
  - Development: 24, 25, 28 and 29 Sep. These are 36 rows, all intraday families.
  - Holdout: 30 Sep and 1 Oct (323 rows).
  - Walk-forward with `--min-train 2` (DIAGNOSTIC) gave one usable fold. The model's top-4 lost less than the
    baseline's top-4 on 29 Sep: −₹1,803 per trade against −₹2,360, with n = 4 each. This is noise.
- **Holdout:**
  - The model was trained on 36 intraday rows and badly miscalibrated on staged ideas. Brier was 0.38 and AUC
    0.51; 225 rows were predicted at p ≈ 0.98 and 60 % of them hit T1.
  - The model's top-4 per session lost (−₹4,098 per trade). The baseline's top-4 made +₹680 per trade.
  - **The model is not better than the rule baseline.** No setting was tuned after seeing this.
  - The holdout ledger shows two evaluations. The second added the regime tables and is marked as a repeat.
- **Regime (holdout, descriptive, T-188):**
  - Staged ideas against the NIFTY daily trend (CE in a TREND_DOWN market): n = 52, T1 rate 19 %, mean
    −₹2,311 per trade.
  - Staged ideas aligned with the trend (PE): n = 188, T1 rate 70 %, mean +₹540.
  - This matches the 30 Sep observation that Liquide's calls went against the trend. It covers only two
    sessions with many correlated rows (several cycles per underlying), so it is a hypothesis for T-188, not a
    rule.

## Needed before any use

1. ≥ 20 labelled sessions (`minimum_sample.sessions`) and ≥ 30 development trades. The T-183 archive and daily
   replays must keep running until the Kite subscription ends (about 4 Nov).
2. Walk-forward at the validated `walk_forward_min_train` (10) that beats the rule baseline on out-of-sample
   net expectancy without a worse max drawdown (T-187 promotion gate). Then a single, untouched holdout
   evaluation and user approval.
3. India VIX daily history cached (instrument token 264969) before 09:00 IST, and news coverage for the
   sessions used. The news ticker tags are keyword-mapped (for example "Fed" maps to FEDERALBNK), so they need
   cleaning before news counts can mean anything.
4. Handle correlated rows: several cycles or contracts per underlying per session. Options are a per-underlying
   cap or session-clustered metrics. Also handle families with different label distributions: per-family
   models or a family feature, decided on development data only.
5. Even after promotion, the model only ranks and annotates. Orchestrator approval and the risk gate (T-181)
   still decide; nothing is auto-promoted.
