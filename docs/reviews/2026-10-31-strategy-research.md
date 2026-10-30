# Strategy research 2: the system as built, data readiness, the backtest engine audit and an experiment plan (31 Oct 2026)

RESEARCH ONLY. Nothing in this study changed code, config, data, a schema, a risk limit, the board or a container.
No backtest was run. Evidence comes from reading the code on `develop` (`f3d34011d`), plus small read-only queries.
Each query ran in a throwaway `marketmind/jobs:prod` container (`--network none`, volumes mounted `:ro`, `nice -n 19`,
1 CPU) against the live volumes `marketmind-prod-replay-data`, `-insight-data-state` and `-jobs-state`. No secret
file was opened and no Kite call was made. The query scripts sit outside the repository (session scratchpad).

This builds on `docs/reviews/2026-10-30-strategy-research.md`, called "study 1" below. Its claims were re-checked
against the code (section 1.9). The retrieval and RAG questions are covered in `docs/reviews/2026-10-31-rag-research.md`
and are not repeated here.

The citations in sections 3, 9 and 10 were gathered on 30-31 Oct 2026. Each one is marked:

* **[V]**: the source was seen in search results with its identity confirmed (title, venue, number, date). The full
  text was not always read.
* **[S]**: secondary only (a broker or news page).
* **[NV]**: not verified.

Nothing marked [S] or [NV] may become a VALIDATED value (CLAUDE.md, D-004).

## Plain summary for the owner

1. **What works today.**
   * A ten-year NIFTY / BANKNIFTY price history at daily and 5-minute bars, clean (no duplicates, no broken candles).
   * A backtest engine that never peeks at the future in its decisions, prices every trade with dated NSE costs, and
     judges strategies with sound statistics (session-clustered bootstrap, false-discovery control, overfitting checks).
   * The managed exit from study 1, now scored by the backtest.
2. **What the data cannot do yet.**
   * **No real option prices before August 2026.** Every option result before then uses a model price: Black-Scholes
     on the index, with realised volatility standing in for implied volatility.
   * **The index history has no volume.** The 10-year NIFTY bars carry volume 0. Every VWAP or "volume surge" rule
     therefore gives no answer on the index in the backtest. Live, the collector takes volume from NIFTY futures, so
     backtest and live see different inputs.
   * **The model uses the wrong strike interval for the index.** It assumes strikes 1 % of spot apart (about 200-250
     NIFTY points) instead of the real 50. Its "first out-of-the-money strike" is therefore further out than any real
     trade.
3. **The INTRADAY families never trade NIFTY or BANKNIFTY in the backtest.** Because of the missing volume, their
   VWAP and volume conditions never pass, so every INTRADAY result is stock options only. All index evidence comes from
   the STAGED families. On the index those lose before costs: gross -0.06 R per trade.
4. **What can be tested safely now, at index level, from the price data alone:** opening-range breakouts,
   previous-day-high/low breaks, gap rules, trend filters (EMA 20/50, Supertrend), regime labels, time-of-day and
   expiry-week effects.
   * These tests answer "does the index move in our favour after the signal, after a realistic option cost?"
   * They do not answer "what would the option have paid": that needs real option prices, which we only collect from
     now on.
5. **Study 1's holdout has already been looked at.** The holdout window (Apr 2024 - Oct 2026) was opened for the
   STAGED and INTRADAY families on 30 Oct. It is no longer clean for any idea derived from them. A new idea needs either
   a different family on the same window, judged once, or forward paper sessions.

---

## Deliverable 1: the actual system architecture

### 1.1 Repository structure (what is actually there)

| Area | Path | Language | Notes |
|---|---|---|---|
| Market-data service (Kite REST, option chain, snapshots) | `mia/insight_data/` | Python (FastAPI) | `kite.py`, `chain.py`, `snapshots.py`, `history_api.py`, `instrument_master.py` |
| Collector (one Kite WebSocket, ticks, 1-minute bars, observe-only signals) | `mia/signal_engine/` | Python | `collector.py` (index volume from the nearest FUT, `FUT_SUFFIX`), `scanner.py`, `bars.py` |
| Decisions: ideas, gates, regime, Desk | `mia/orchestrator/`, `mia/orchestrator/ideas/` | Python | `staged.py`, `options.py`, `equity.py`, `regime.py`, `intraday_regime.py`, `backtest_gate.py`, `desk_action.py`, `liquidity.py`, `loss_filters.py`, `index_plan.py`, `chase.py`, `lifecycle.py` |
| Backtest / replay / certification | `mia/replay_lab/` (`backtest/`, `selection/`, `tools/`, `studies/`, `sandbox/`) | Python | engine 1,422 lines, data 1,181, certify 620, stats 439, outcomes 268, splits 167 |
| Research strategies S01-S03 | `mia/strategy_lab/` | Python | underlying-only R replay, SHADOW |
| Trades (fills, P&L) | `mia/trade_tracker/` | Python | read-only evidence |
| Server (Kite session, news rollback, charts) | `mia/server/` | Python (FastAPI; no NestJS anywhere) | |
| Web (every screen) | `mia/web/` | Next.js / React | |
| Local AI | `aiad/` | Python | news, knowledge library, Qwen via Ollama |
| Settings | `mia/config/*.yaml`, `settings_registry.yaml` | YAML | `ideas`, `strategies`, `risk`, `validation`, `backtest`, `costs`, `early_exit`, `instruments`, `selection`, `research_strategies` |
| Time | `mia/market_schedule.py` + `config/session_schedule.yaml`, `market_calendar.json` | | holidays verified for **2026 only** (`market_calendar.json` `year: 2026`) |

There are **no NestJS services**. Every backend is Python (FastAPI) and the only JavaScript runtime is the Next.js
web app.

### 1.2 Service matrix (status)

| Capability | Status | Where |
|---|---|---|
| Live ticks, 1-minute bars, index volume from FUT | IMPLEMENTED | `signal_engine/collector.py` (`volume_token`, nearest NFO-FUT) |
| Kite history fetch (day / 5-minute / 1-minute / options) with blackout and pacing | IMPLEMENTED | `replay_lab/backtest/data.py` `plan`, `Pacer`, `in_blackout` |
| Option chain snapshots (bid, ask, OI, IV per strike per minute) | IMPLEMENTED, kept 11 sessions (15-30 Oct 2026) | `insight_data/snapshots.py`; archive `jobs-state/archive/<date>/` |
| Point-in-time NFO catalogue | IMPLEMENTED, snapshots only since 27 Oct 2026 | `data.snapshot_path_as_of` |
| Staged option ideas (prior-day break, then pullback entry on the premium) | IMPLEMENTED (live and backtest share the code) | `orchestrator/ideas/staged.py` |
| Intraday ORB option signal (30-minute OR + PDH/PDL + VWAP + relative volume ≥ 3x) | IMPLEMENTED; **never fires on the index in the backtest** (index volume 0) | `orchestrator/ideas/options.py` `find_intraday_signal` |
| Equity BREAKOUT / PULLBACK (cash) | IMPLEMENTED; backtest rows only 15-30 Oct 2026 | `orchestrator/ideas/equity.py`, engine `equity_trades` |
| NIFTY 09:30 index plan | IMPLEMENTED, info only (`risk.yaml backtest_gate.index_plan: info_only`); `PLAN_AT = time(9, 30)` is a code literal, not a schedule anchor | `orchestrator/ideas/index_plan.py` |
| Daily regime (previous close: NIFTY ADX + EMA slope, VIX percentile, own-trend alignment) | IMPLEMENTED, point-in-time | `replay_lab/selection/regime.py`, engine `RegimeContext` |
| Intraday regime (NIFTY 5-minute: EMA 20/50/200, Supertrend, RSI, VWAP, ATR%) | IMPLEMENTED as a label. Replay: VWAP missing (no volume), breadth INSUFFICIENT | `orchestrator/ideas/regime.py`, `staged_replay.intraday_regimes` |
| Research strategies S01 ORB / S02 trend pullback / S03 volatility compression | IMPLEMENTED, SHADOW, underlying R only, no costs | `strategy_lab/strategies.py`, `strategy_lab/replay.py` |
| Selection model (P(T1) calibrated, walk-forward) | IMPLEMENTED, SHADOW research | `replay_lab/selection/` |
| Backtest gate | IMPLEMENTED, `risk.yaml backtest_gate.mode: advisory` (ARCHITECTURE.md section 9 still says `enforce_negative`: doc drift) | `orchestrator/ideas/backtest_gate.py`, `replay_lab/backtest/gate_store.py` |
| Certification (BH-FDR q 0.10, PBO, Deflated Sharpe, t ≥ 3, regime consistency, owner approval) | IMPLEMENTED; no cell certified (`certifications.jsonl` is 0 bytes) | `replay_lab/backtest/certify.py` |
| Managed exit (half at T1, stop to cost, runner to 2x, flat at the plan exit) | IMPLEMENTED in labelling; certification judges it (`validation.yaml labelling.certify_exit: managed_exit`) | `replay_lab/outcomes.py` `label_managed_exit` |
| Forward paper trial runner | IMPLEMENTED (tool) | `replay_lab/tools/forward_paper_trial.py` |
| Option-selling strategies, spreads, futures strategies | MISSING (option buying and cash only) | |
| Point-in-time historical option prices before Aug 2026 | MISSING (Kite does not serve expired contracts) | |
| Historical index futures volume | MISSING (not fetched) | |
| Historical bid/ask spread | MISSING before 15 Oct 2026 | |
| Order placement | Deliberately absent (no order code) | |

### 1.3 Market-data flow

```
Kite WS ─> live-signals collector ─> ticks + 1m bars (Parquet, market_minds/; index volume = nearest FUT)
Kite REST ─> market-data (limiter lanes) ─> quotes, chain snapshots (snapshots.db), instrument master
Kite historical ─> jobs night fetch ─> replay-data/backtest/{day,5minute,minute,options_minute} (gzip yearly)
                                     + universe/*, minute_history/* (older replay caches, merged by Cache)
after close ─> jobs archive (chain rows, snapshots, minute bars per day, jobs-state/archive/<date>)
```

`Cache.candles` merges the older caches with the backtest's own files: the newest copy of a timestamp wins, and
re-adjusted series (corporate actions, T-820) replace unadjusted ones.

### 1.4 Signal flow (live)

1. Staged lane, per 1-minute bar close:
   1. The underlying breaks its previous-day high (CE) or low (PE) and holds: WATCHLIST.
   2. After a premium pullback an IDEA quotes "BUY above X" (`entry_rule`).
   3. ACTIVATED when the premium trades through X.
   4. The loss filters (`loss_filters.verdicts`, cost-share cap 15 %, market-agrees) are checked at activation.
2. Intraday ORB lane: the first closed 5-minute bar after the 30-minute OR, beyond OR and PDH/PDL and VWAP, with
   time-of-day relative volume ≥ 3. The contract is the first OTM strike of the nearest expiry with ≥ 3 sessions left.
3. Every idea is stamped with the daily regime cell and the intraday regime label (WITH / AGAINST).
4. Gates run before the Desk:
   * backtest (advisory)
   * liquidity (strike liquidity, quote spread)
   * risk
   * time window
5. `desk_action` stamps TAKE (all checks pass) or WATCH with one reason. No order is ever placed.

### 1.5 Trade evaluation flow

* **Live.** The Tracker reads Kite fills and positions (read-only) and computes the day net (DAY_NET_V2).
  `personal_rules.py` gives advisory limits and the stop in force; personal limits are never gates (D-006).
* **Paper.** `paper_ledger` plus nightly alert review (flaw tags per alert with paper outcomes).
* **Replay.** `outcomes.label_option_trade`:
  * first touch of T1 or the stop on the premium bars;
  * stop first on an ambiguous bar, resolved with finer bars when present;
  * a gap through the stop fills at the open;
  * horizon of 2 sessions;
  * costs from the dated schedule.
* `label_managed_exit` adds the shown exit.

### 1.6 Backtesting workflow

1. **Night fetch** (`data.plan`, `fetch_*`), outside the market blackout `CM_CAS.open-30m` to `FO.close+5m`.
2. **Engine run** (`engine.run`). Incremental per symbol, up to 4 workers. Three layers:
   * MODELLED: underlying 5-minute or 1-minute bars, then a Black-Scholes premium on a synthetic strike grid.
   * REAL_OPTION: real 1-minute premiums of captured contracts, on a point-in-time catalogue.
   * EQUITY.
3. **Stats.** `stats.build` and `gate_cells` produce cells keyed `market_trend|market_vol|alignment`:
   * session-clustered bootstrap, 2,000 samples, 90 %;
   * cost stress at 2x slippage;
   * monthly walk-forward folds;
   * shrinkage toward peers.
4. **Split.** `splits.embargoed_split`, owner option A of 30 Oct (rule S2):
   * the last 25 % of sessions are holdout;
   * an embargo as long as the labelling horizon sits before the holdout;
   * the calibration sessions are dropped from both sets.
5. **Certification** (`certify.run`). A cell becomes a candidate only if it passes all of:
   * BH-FDR at q 0.10;
   * PBO (monthly CSCV, up to 8 groups);
   * Deflated Sharpe, with trial counts from the trial ledger;
   * min 200 trades / 40 sessions;
   * t ≥ 3;
   * stressed expectancy > 0;
   * regime consistency.
   
   Then the owner's approval decides.
6. **Gate store** (`gate.sqlite3`): the live backtest gate reads its verdicts.

### 1.7 Strategy inventory (as configured in `strategies.yaml`, `research_strategies.yaml`)

| Family | Vehicle | Class / mapping | Status | Backtest rows (MODELLED 5-minute, all symbols) | Index rows |
|---|---|---|---|---|---|
| STAGED_BREAKOUT (CE) | option buy | UNPROVEN (nearest S5 ORB) | UNPROVEN | 40,323 (2016-10-18 to 2026-10-30) | NIFTY 744, BANKNIFTY 728, FINNIFTY 704, MIDCP 349, NXT50 511 |
| STAGED_BREAKDOWN (PE) | option buy | UNPROVEN | UNPROVEN | 36,449 | NIFTY 606, BANKNIFTY 622, ... |
| INTRADAY_BREAKOUT (CE) | option buy | S5_ORB variant | UNPROVEN | 3,488 (**2026-01-01 to 2026-10-30 only**) | **0** |
| INTRADAY_BREAKDOWN (PE) | option buy | S5_ORB variant | UNPROVEN | 4,117 (2026 only) | **0** |
| BREAKOUT (cash) | cash | S3 channel | UNPROVEN | 235 (15-30 Oct 2026) | - |
| PULLBACK (cash) | cash | S4 approx. | UNPROVEN | 111 (15-30 Oct 2026) | - |
| INDEX_LEVELS (09:30 plan) | info | UNPROVEN | info only | not backtested | - |
| S01_ORB / S02_TREND_PULLBACK / S03_VOL_COMPRESSION | research | - | SHADOW | strategy_lab replay, underlying R, no costs | yes (index allowed) |

The REAL_OPTION layer holds 739 trades (28 Sep - 30 Oct 2026); only 18 of them are index trades.

Why the INTRADAY history starts on 2026-01-01 is **UNKNOWN**: the 5-minute stock bars go back to 2016, and the
engine's own rules do not explain the start date. It needs a ticket (section 11, R6).

### 1.8 Risk architecture

* **No order path.**
  * Kite runs on a read-only allowlist.
  * Alert-quality gates fail closed.
  * The backtest gate is advisory; a held card can be approved with a reason.
  * Certification needs owner approval.
  * Personal limits are advisory (D-006).
* **Risk per trade.**
  * Premium stop at least `min_risk_pct` 17.5 % below entry.
  * Targets at `targets_r` [1.0, 1.5, 2.33].
  * Expiry-week exit from E-4 (`same_day_exit_due`).
  * Flat by the plan exit by default (D-001 revised, T-2348).
* **Sizing.**
  * Backtests use 1 lot (`engine.lots`), at **today's lot size**: `lot_size_basis CURRENT_CATALOGUE`, labelled.
  * No capital model, margin model or portfolio-level exposure in the backtest (one trade per symbol at a time:
    `busy_until`).

### 1.9 Study 1's claims checked against the code

| Claim (study 1) | Verified? | Evidence |
|---|---|---|
| Gate split left a 12-15 session holdout | Was true; **fixed**: `splits.embargoed_split` now drops the calibration sessions instead (owner option A, 30 Oct) | `mia/replay_lab/splits.py` lines 85-123 |
| Managed exit P1 proposed | **Implemented** (T-2346) and certification judges it (`certify_exit: managed_exit`, T-2421) | `outcomes.label_managed_exit`, `validation.yaml labelling` |
| No STAGED / INTRADAY entry before 09:45 | Consistent: index STAGED rows at hour 09 exist only from 09:45 onward (30-minute OR) | `ideas.yaml options.opening_range_minutes: 30` |
| Gross edge about 0, costs about 0.08 R | Consistent for stocks. **Worse on the index**: NIFTY+BANKNIFTY STAGED_BREAKOUT gross -0.072 R (BANKNIFTY) / -0.062 R (NIFTY) | section 2.6 |
| INTRADAY families have no development rows | True, and stronger than stated: zero index rows ever (VWAP / relative volume need volume) | `options.find_intraday_signal` lines 119-129 |
| MODELLED premiums are Black-Scholes at a constant IV | True: realised 20-session vol x 1.15 (UNCALIBRATED), floor 10 %, cap 120 %, one risk-free rate for all years | `engine.realised_vol`, `backtest.yaml engine.modelled` |

### 1.10 Missing functionality (for the owner's research programme)

1. A historical index volume source: NIFTY near-month futures, continuous, at 1 and 5 minutes. Kite `continuous=1`
   for intraday intervals needs checking in Kite's docs ([NV]).
2. A historical option-premium source before Aug 2026. Options:
   * NSE F&O bhavcopy, end of day, free, from NSE archives. `replay_lab/tools/fo_bhavcopy_iv.py` already exists.
   * Paid vendor minute data.
3. A correct strike grid in MODELLED: NIFTY 50 points, BANKNIFTY 100, ... with dated steps from NSE circulars.
4. A historical holiday and expiry calendar for 2016-2025: today only 2026 is verified; expiries in older years move
   off weekends only.
5. A per-underlying weekly expiry weekday (BANKNIFTY, FINNIFTY, MIDCPNIFTY had their own days before Nov 2024, [NV]
   from memory). Today a single `expiry_weekday` rule is applied to every underlying.
6. A regime-conditioned experiment harness at index level, with costs in R from a premium proxy (section 7).
7. Strategy-family breadth: no mean-reversion, gap-fade or VWAP-reversion family exists.

---

## Deliverable 2: historical data readiness

### 2.1 Method

* All series were read through the engine's own `Cache` (the exact merged view the backtest uses).
* Checks:
  * first and last session;
  * session count against weekday sessions;
  * bars per session;
  * duplicate timestamps;
  * OHLC validity (high ≥ max(open, close), low ≤ min(open, close), low > 0);
  * timezone suffix;
  * zero-volume bars;
  * special sessions;
  * a 1-minute to 5-minute resample check against Kite's own 5-minute bars.
* Holidays are verified only for 2026, so a weekday with no bars before 2026 is "absent". Absences average 12.7 per
  year, which matches NSE's usual weekday-holiday count. Every absence spot-checked was a known holiday: 26 Jan,
  15 Aug, 2 Oct, 25 Dec, Diwali, 20 Nov 2024 (Maharashtra election), 26 Feb 2025 (Mahashivratri). Absences were
  **not** cross-checked against NSE's yearly lists, so completeness before 2026 is "very likely, unproven".

### 2.2 Per dataset

| Dataset | Source | First / last | Interval | Records | Completeness | Dup / OHLC bad | TZ | Volume | Adjustment | Verdict | Score |
|---|---|---|---|---|---|---|---|---|---|---|---|
| NIFTY 50 index daily | Kite historical | 2016-05-20 / 2026-10-30 | day | 2,590 | absences = holidays (likely) | 0 / 0 | +05:30 | none (index) | n/a | READY | 90 |
| NIFTY 50 index 5-minute | Kite historical (+1-minute archive resampled) | 2016-10-18 / 2026-10-30 | 5m | 185,860 | 2,474 of 2,489 sessions have 75 bars; 13 short = 9 special sessions + Muhurat + 2021-02-24 NSE halt | 0 / 0 | +05:30 | **all 0** | n/a | USABLE WITH LIMITATIONS (price READY; VWAP / RVOL UNAVAILABLE) | 80 |
| NIFTY 50 index 1-minute | Kite historical | 2024-10-22 / 2026-10-30 | 1m | 187,575 | 497 of 502 sessions full (375 bars); 3 at 360; 2 Muhurat at 60 | 0 / 0 | +05:30 | all 0 | n/a | USABLE WITH LIMITATIONS (2 years only) | 75 |
| 1m to 5m consistency | own check | last 120 shared sessions | | 8,991 bars | identical (max difference 0.0 points) | | | | | PASS | |
| NIFTY 3 / 15 / 30-minute | resampled | as source | 15m and 30m from 5m (aligned at 09:15, exact); 3m only from 1m (2 years) | | derived, not stored | | | | | 15 / 30m READY (from 5m); 3m USABLE (2 years) | 80 / 70 |
| NIFTY BANK index (5m / day / 1m) | Kite | same as NIFTY | | 185,851 (5m) | same pattern; 14 short sessions | 0 / 0 | +05:30 | 0 | n/a | as NIFTY | 80 |
| FINNIFTY, NIFTY NEXT 50 (5m) | Kite | 2016 → | 5m | | coverage file: no gaps, at newest | | | 0 | | USABLE WITH LIMITATIONS | 75 |
| NIFTY MID SELECT (5m) | Kite | **2022** → | 5m | | | | | 0 | | USABLE WITH LIMITATIONS (4 years) | 65 |
| INDIA VIX daily | Kite | 2016-05-20 / 2026-10-30 | day | 2,589 (one fewer than NIFTY) | | 0 / 0 | +05:30 | n/a | n/a | READY | 88 |
| INDIA VIX intraday | evening CSV fill only | recent | 5m | not in the merged cache | | | | | | UNAVAILABLE for history | 10 |
| NIFTY futures (volume) | live collector only | 2026-10-15 / 2026-10-30 | 1m (Parquet `market_minds/bars_1m/symbol=NIFTY_50`) | 11 sessions | | | | yes | | INSUFFICIENT | 15 |
| Stocks daily / 5m / 15m | Kite | 2016 → | day / 5m / 15m | 741 of 755 series | 14 missing are delisted, REITs or dummies (e.g. HFCL, STLTECH, EMBASSY) | | +05:30 | yes | Kite-adjusted; re-adjusted series replace old copies (T-820) | USABLE WITH LIMITATIONS (**current universe: survivorship**) | 65 |
| Stocks 1m | Kite | 2024-10-22 → | 1m | 225 symbols | | | | | | USABLE (2 years, F&O names) | 65 |
| NIFTY option premiums (real) | Kite (live contracts only) | **2026-08-04 / 2026-10-30** | 1m | 147 contracts; median 2 sessions per contract; 385 bars per session (to 15:40 since 3 Aug 2026) | ±3 strikes, 2 expiries, captured when live | 0 OHLC bad | +05:30 | 16 % of minutes have zero volume | n/a | **INSUFFICIENT** | 20 |
| All option premiums | Kite | 2026-07-29 → | 1m | 3,055 contracts | same capture rule | | | | | INSUFFICIENT | 20 |
| Option chain snapshots (bid / ask / OI / IV) | market-data `snapshots.db` + jobs archive | 2026-10-15 / 2026-10-30 | ~1 per minute | NIFTY 7,950 snapshots, 82 rows each; all rows with bid / ask; IV `MODELLED_FROM_QUOTE` | 11 sessions | | +05:30 | | | INSUFFICIENT for backtests; USABLE to calibrate spread | 30 |
| Point-in-time NFO catalogue | catalogue snapshots | 2026-10-27 → | daily | 13 snapshots | | | | | | UNAVAILABLE for history | 5 |
| MODELLED premiums (Black-Scholes proxy) | derived | 2016 → | 5m / 1m | 117,486 scored backtest trades | synthetic | | | | | **UNRELIABLE as option P&L**; usable only for relative comparisons, labelled | 35 |

**Data quality score.** Out of 100:

* 30 coverage and length;
* 25 completeness (missing sessions and bars);
* 15 validity (duplicates, OHLC);
* 15 point-in-time correctness;
* 15 fitness for the intended features (volume, bid/ask, real premium).

The scores are this study's judgement on that rubric, not a computed statistic.

### 2.3 Timezone, special sessions, symbol changes

* **Timezone.** Every stamp is +05:30. No naive or UTC stamps were found.
* **Special sessions in the series.**
  * Muhurat: 2016-10-30, 2017-10-19, 2018-11-07, 2019-10-27, 2020-11-14, 2021-11-04, 2022-10-24, 2023-11-12,
    2024-11-01, 2025-10-21.
  * Budget Saturdays: 2020-02-01, 2025-02-01.
  * NSE disaster-recovery test Saturdays: 2024-01-20, 2024-03-02, 2024-05-18.
  * The halt day 2021-02-24.
  
  The engine treats a Muhurat session as a normal "previous day". The next session's PDH / PDL and ATR then come
  from a one-hour range. That affects about 10 sessions per symbol over 10 years. Severity LOW-MEDIUM (section 6).
* **Symbol changes.**
  * Index names are stable through Kite tokens.
  * Stock renames are handled by `replay_lab/tools/renames.py`. Its coverage was not audited here (UNKNOWN).
  * F&O exits are not handled: the MODELLED layer needs a **current** NFO catalogue entry (`engine.modelled_trades`
    raises otherwise), so stocks that left F&O drop out of the whole history: survivorship.

### 2.4 Option premium and strike-level history: can historical strike selection be reproduced without future information?

* **MODELLED.** Yes, mechanically. It uses only the previous close (strike step), the session open (ATM centre) and
  the previous 20 daily closes (vol). But:
  1. The strike step is `nice_step(1 % of spot)`: about 200 for NIFTY at 23,000 and about 500 for BANKNIFTY. The real
     steps are 50 and 100. "First OTM" therefore sits about 4x further out-of-the-money than a real trade.
  2. IV is realised vol x 1.15: no smile, no skew, no event premium, no expiry-day IV crush.
  3. The rupee scale uses today's lot.
  
  Reproducible, but not faithful.
* **REAL_OPTION.** Only from 4 Aug 2026 (NIFTY). Before the first catalogue snapshot (27 Oct 2026), the catalogue is
  inferred from captured contracts (`traded_catalogue`), padded with UNCAPTURED placeholders, and a pick that lands
  on a placeholder is NOT_EVALUATED. This is point-in-time safe, but the captured set (±3 strikes around the
  then-last close, 2 expiries) is too thin for most sessions.
* **End-of-day path.** The NSE F&O bhavcopy (daily settle, OI, every listed strike) would give a point-in-time strike
  grid and daily premiums for 2016-2026. That is enough for strike and expiry selection and for daily IV, but not
  for intraday premium paths. `replay_lab/tools/fo_bhavcopy_iv.py` exists; how much bhavcopy history is held was not
  checked (UNKNOWN).

### 2.5 Verdicts

| Use | Verdict |
|---|---|
| Index-level intraday price strategies (ORB, PDH / PDL, gaps, EMA / Supertrend, ATR, efficiency ratio, regimes) 2016-2026 on 5-minute bars | **READY** |
| Same on 1-minute bars | USABLE WITH LIMITATIONS (2 years) |
| Anything needing index volume (session VWAP, RVOL, volume surges) historically | **UNAVAILABLE** (fix: fetch NIFTY futures history) |
| Option P&L of index signals 2016-2026 | **UNRELIABLE** (model only; wrong strike step) |
| Option P&L on real premiums | INSUFFICIENT (3 months, sparse) |
| Spread / slippage calibration | INSUFFICIENT (11 sessions) |
| Stock-option families | USABLE WITH LIMITATIONS (survivorship, model premiums) |

### 2.6 Descriptive look at index STAGED trades (exploratory, NOT evidence)

This read the stored backtest rows for NIFTY and BANKNIFTY (MODELLED 5-minute, horizon closed, all sessions). It
**includes the S2 holdout**, so it is hypothesis-generating only. Anything suggested here must be confirmed on data
not used here: forward sessions, or another index family.

* Net R per trade: NIFTY STAGED_BREAKOUT -0.138 (gross -0.062), NIFTY STAGED_BREAKDOWN -0.041 (gross +0.036),
  BANKNIFTY -0.13 to -0.14.
* Pattern 1: STAGED_BREAKDOWN with DTE 2-3 calendar days, net +0.028 R (managed +0.159), n = 198.
* Pattern 2: alignment NEUTRAL was better than ALIGNED in both families.
* Pattern 3: HIGH_VOL (VIX ≥ 80th percentile) was worse.
* Pattern 4: year-to-year swings ran from -0.26 to +0.21 R.

No confidence intervals were computed, and with dozens of cuts several "good" cells are expected by chance alone.

---

## 3. Phase 3: the 50 intraday strategy candidates

The **Data** column says what our data supports:

* R = ready on 10 years of 5-minute index price data;
* V = needs index volume (UNAVAILABLE historically);
* O = needs real option premiums;
* B = needs bid / ask.

**Cost sensitivity** is the trades per day and the target size relative to the option round trip. At-the-money NIFTY
round-trip cost is about 0.08 R at today's charges and fallback slippage (study 1). The 11-session snapshot shows a
NIFTY ATM half-spread of about 0.17 % of premium, below the 0.5 % fallback (one snapshot, not a calibration).

**Evidence tier:**

* P = peer-reviewed;
* W = working paper;
* X = exchange / regulator;
* Q = reproducible quant;
* Pr = practitioner;
* none = no published test found.

The rest of the column: India = any Indian evidence found; [V] / [S] / [NV] = verification status.

Sources (retrieved 30-31 Oct 2026):

| Key | Source |
|---|---|
| **GHLZ** | Gao, Han, Li, Zhou (2018), "Market intraday momentum", *J. Financial Economics* 129(2):394-414. https://econpapers.repec.org/RePEc:eee:jfinec:v:129:y:2018:i:2:p:394-414 [V]. SPY 1993-2013: the first half-hour return predicts the last half-hour (R² 1.6 %). No NIFTY replication found. |
| **HLL** | Holmberg, Lönnbark, Lundström (2013), "Assessing the profitability of intraday opening range breakout strategies", *Finance Research Letters* 10(1):27-33. https://econpapers.repec.org/RePEc:eee:finlet:v:10:y:2013:i:1:p:27-33 [V]. Crude oil futures: ORB returns significantly above zero. |
| **ZA-ORB** | Zarattini & Aziz (2023), "Can Day Trading Really Be Profitable?", SSRN 4416622. https://papers.ssrn.com/abstract=4416622 [V]. 5-minute ORB on QQQ. |
| **ZA-VWAP** | Zarattini & Aziz (2023), "VWAP: the Holy Grail for Day Trading Systems". Author page https://concretumgroup.com/volume-weighted-average-price-vwap-the-holy-grail-for-day-trading-systems/ [S]. Author-published only. |
| **ZBA** | Zarattini, Barbon, Aziz (2024), "Beat the Market: An Effective Intraday Momentum Strategy for S&P500 ETF (SPY)", SFI RP 24-97 / SSRN 4824172. https://www.sfi.ch/de/publications/n-24-97-beat-the-market-an-effective-intraday-momentum-strategy-for-s-p500-etf-spy [V]. Noise-area breakout plus VWAP trailing stop, flat at the close. |
| **FML** | Fung, Mok, Lam (2000), *J. Banking & Finance*: intraday reversals after large opening moves in S&P 500 / HSI futures, marginal after costs. https://scholars.hkbu.edu.hk/en/publications/intraday-price-reversals-for-index-futures-in-the-us-and-hong-kon/ [V]. |
| **GWY** | Grant, Wolf, Yu (2005), *J. Banking & Finance*, "Intraday price reversals in the US stock index futures market: a 15-year study". https://researchwith.montclair.edu/en/publications/intraday-price-reversals-in-the-us-stock-index-futures-market-a-1/ [V]. Significant gross, sharply reduced after costs. |
| **STW** | Sullivan, Timmermann, White (1999), *J. Finance* 54(5):1647-1691. https://ideas.repec.org/p/cpr/ceprdp/1976.html [V]. The best rules fail out of sample after the Reality Check. |
| **PI** | Park & Irwin (2007), *J. Economic Surveys* 21(4):786-826 [V]. Survey: many reported profits, most affected by data snooping. |
| **BS12** | Bajgrowicz & Scaillet (2012), *JFE* 106(3):473-491. https://econpapers.repec.org/RePEc:eee:jfinec:v:106:y:2012:i:3:p:473-491 [V]. False discoveries; low costs wipe out in-sample profits. |
| **SEBI24** | SEBI press release, 23 Sep 2024: 93 % of individual F&O traders lost money FY22-FY24, ₹1.81 lakh crore in total. https://www.sebi.gov.in/media-and-notifications/press-releases/sep-2024/updated-sebi-study-reveals-93-of-individual-traders-incurred-losses-in-equity-fando-between-fy22-and-fy24-aggregate-losses-exceed-1-8-lakh-crores-over-three-years_86906.html [V] |
| **SEBI-cash** | SEBI intraday cash study, Jul 2024: 71 % of intraday traders lost in FY23. Business Standard https://www.business-standard.com/markets/news/7-in-10-intraday-traders-in-equity-cash-suffered-losses-in-fy23-sebi-study-124072400975_1.html [S]. |
| **Pr-ST** | Supertrend / EMA intraday on NSE: practitioner blogs only, e.g. https://www.marketcalls.in/amibroker/supertrend-intraday-trading-strategy-high-volatile-scrips.html [V-as-practitioner]. No cost modelling, no out-of-sample test. |

| # | Group | Candidate (hypothesis; entry / exit / stop / target) | TF | Data | Cost sens. | Main failure condition / statistical weakness | Evidence | India |
|---|---|---|---|---|---|---|---|---|
| 1 | Trend | EMA 20/50 cross on 5m, long above / short below, exit on the opposite cross or the plan exit; stop at the swing extreme | 5m | R | high (many whipsaws) | ranges; parameter mining | Pr; STW / PI warn | none |
| 2 | Trend | Price above EMA20 > EMA50 with both rising (alignment filter only) | 5m | R | n/a (filter) | lag at turns | Pr | none |
| 3 | Trend | Supertrend (7,4) flip entries; exit on the opposite flip; stop at the ST line | 5m | R | high | ranges; ATR-multiple mining | Pr-ST | Pr only |
| 4 | Trend | Supertrend (7,5) flip (slower) | 5m | R | medium | as 3 | Pr-ST | Pr only |
| 5 | Trend | Supertrend 15m direction as a filter for 5m entries | 15m / 5m | R | n/a | as 3 | Pr | none |
| 6 | Trend | ADX(14) > 25 and DI+ > DI- with EMA20 pullback entry | 5m | R | medium | ADX lag | Pr (Wilder 1978 book [NV]) | none |
| 7 | Trend | Intraday time-series momentum: sign of the 09:15-09:45 return (from the previous close) → trade 15:00-15:30 in that direction | 30m | R | low (1 trade / day, small target, though option theta at 15:00 is low) | the US effect may not transfer; tiny R² | **P (GHLZ)** | no NIFTY test found; China differs [S] |
| 8 | Trend | GHLZ plus the 12th half-hour (14:30-15:00) | 30m | R | low | as 7 | P (GHLZ) | none |
| 9 | Trend | Noise-area breakout (ZBA): the band = average absolute move from the open at that time of day over 14 days; enter on a close outside the band, trail at max(band, VWAP); flat at the close | 1-5m | R (band); V for the VWAP trail; a substitute is needed | medium | needs the VWAP or a price-only trail substitute | **W (ZBA)** | none |
| 10 | Trend | Efficiency-ratio (Kaufman) trend day: ER(12) over the first 60 minutes above a threshold → trend-follow the rest of the day | 5m | R | low | threshold mining | Pr (Kaufman book [NV]) | none |
| 11 | Breakout | ORB 5-minute: break of the first 5-minute high / low, stop at the opposite side or the midpoint, target 1-2 R or the close | 1-5m | R | high (often 2 signals a day) | many false breaks; costs | **W (ZA-ORB)**, P (HLL, crude oil) | none |
| 12 | Breakout | ORB 15-minute | 5m | R | medium | as 11 | W / P | none |
| 13 | Breakout | ORB 30-minute (today's INTRADAY uses 30 minutes plus filters) | 5m | R | medium | late entries, smaller remaining move | W / P | none |
| 14 | Breakout | ORB with a range-width filter (OR / ATR14 below its median, i.e. compression) | 5m | R | medium | filter mining | Pr | none |
| 15 | Breakout | ORB in the gap direction only | 5m | R | medium | gap and ORB interact | Pr | none |
| 16 | Breakout | PDH / PDL break and hold (two 5-minute closes beyond) → continuation; stop back inside | 5m | R | medium | false breaks near the open | Pr (STAGED is a variant) | none |
| 17 | Breakout | PDH / PDL break after 10:15 only | 5m | R | medium | as 16 | Pr | none |
| 18 | Breakout | Initial balance (first 60 minutes) breakout; target = IB width | 5m | R | low-medium | IB width varies by regime | Pr (market profile) | none |
| 19 | Breakout | Previous-week high / low break | 15m | R | low | rare signals | Pr | none |
| 20 | Breakout | Donchian 20-bar intraday channel break | 5m | R | high | whipsaw | Pr; STW tested the daily version | none |
| 21 | Mean reversion | Failed PDH / PDL break (break then close back inside within 2 bars) → fade to the mid / VWAP | 5m | R | medium | strong trend days | Pr | none |
| 22 | Mean reversion | Opening-shock reversal: a large first 15-minute move (> k x ATR) reverses by the close | 15m | R | low | trend days; costs | **P (FML, GWY)**: small after costs | none |
| 23 | Mean reversion | Gap fade: gap > g % that does not extend in the first 15 minutes → fade toward the previous close | 5m | R | medium | news gaps keep running | P (GWY-type); gap papers [NV] | none |
| 24 | Mean reversion | VWAP reversion: price > 2σ from session VWAP → fade to VWAP | 5m | **V** | medium | trend days; **no index volume** | Pr | none |
| 25 | Mean reversion | RSI(2) < 5 on 5m in an up-trend day (15m EMA rising) → long to the mean | 5m | R | high | regime shift | Pr | none |
| 26 | Mean reversion | Bollinger(20,2) touch reversal inside a RANGE regime | 5m | R | high | breakouts | Pr | none |
| 27 | Mean reversion | Lunch-hour range reversion (12:00-13:30 low-volatility window) | 5m | R | high (small moves vs option costs) | option costs dominate | none | none |
| 28 | Mean reversion | Expiry-day pin to the max-pain / max-OI strike (afternoon) | 1-5m | **O** / OI | medium | OI data only for 11 sessions | Pr; own OI study `2026-10-30-oi-wall-study.md` | own study |
| 29 | Momentum | Last-hour momentum: the day's direction at 14:30 continues to 15:20 | 5m | R | low | end-of-day flows | P (GHLZ-related) | none |
| 30 | Momentum | Relative strength: NIFTY vs BANKNIFTY intraday spread momentum (trade the stronger) | 5m | R | medium | correlation regimes | none | none |
| 31 | Momentum | Breadth thrust (advancers share among NIFTY 50 at 10:15) → direction for the day | 5m | R (stock 5m for 50 names, current constituents: survivorship) | low | constituent survivorship | Pr | none |
| 32 | Momentum | Sector leadership (bank vs IT) confirming the index direction | 5m | R | low | | none | none |
| 33 | Momentum | 3-bar momentum burst with range expansion > 1.5 ATR (S03-like) | 5m | R | high | false expansions | Pr | none |
| 34 | Price action | Inside-bar breakout on 15m | 15m | R | medium | | Pr | none |
| 35 | Price action | Higher-high / higher-low structure (swing pivots) continuation | 5m | R | medium | pivot definition mining | Pr | none |
| 36 | Price action | Double top / bottom at PDH / PDL | 5m | R | medium | subjective patterns | Pr | none |
| 37 | Price action | Engulfing bar at VWAP / EMA20 retest (EMA variant R; VWAP variant V) | 5m | R / V | high | | Pr | none |
| 38 | Price action | First pullback to EMA20 after an ORB (S02-like) | 5m | R | medium | | Pr | none |
| 39 | Volatility | Volatility compression to expansion (NR7 / ATR percentile < 20 % on 15m), then the break | 15m | R | medium | | Pr | none |
| 40 | Volatility | VIX regime switch: VIX percentile ≥ 80 → only mean-reversion; ≤ 50 → only breakout | day | R | n/a | VIX is daily only | none | none |
| 41 | Volatility | ATR-percentile day filter (trade only above the 40th percentile) | day | R | n/a | | Pr | none |
| 42 | Volatility | Realised-vs-implied vol spread (bought option cheap when RV > IV) | day | **O** (IV history) | n/a | no IV history | P-literature (variance premium) [NV] | none |
| 43 | Market context | Gap-and-go: gap > g % and first 15m in the gap direction → continuation | 5m | R | medium | | Pr | none |
| 44 | Market context | Gap fill on small gaps (< 0.3 %) | 5m | R | high (small target) | | Pr | none |
| 45 | Market context | Initial balance width regime: narrow IB → trend day expected | 5m | R | n/a (filter) | | Pr (market profile) | none |
| 46 | Market context | Expiry-day vs non-expiry (E0, E-1..E-3) conditioning of any family | any | R (expiry calendar) | n/a | calendar errors before 2026 (section 6) | X (expiry rules) | Indian-specific |
| 47 | Market context | Event days (RBI policy, Budget, election results) excluded or separate | any | R + event calendar | n/a | small n | X | Indian-specific |
| 48 | Market context | Global cue: GIFT NIFTY / SGX overnight move → open direction | pre-open | **missing** (no GIFT history) | | | none | Indian-specific |
| 49 | Market context | FII / DII previous-day flow sign as a direction filter | day | missing (no stored flow history) | | | none | Indian-specific |
| 50 | Market context | Day-of-week / pre-holiday effects | day | R | n/a | multiple-testing magnet | P-literature (calendar anomalies) [NV] | none |

**What the literature says overall.** Technical intraday rules that look profitable in-sample mostly fail
out-of-sample once data snooping and costs are accounted for (STW, PI, BS12). The two best-documented intraday
effects with peer-reviewed support are:

* intraday momentum (GHLZ, US);
* opening-shock reversal (FML, GWY: marginal after costs).

ORB and VWAP-trend have working-paper support on US ETFs (ZA-ORB, ZBA, ZA-VWAP). **No peer-reviewed NIFTY test of
any of these was found.** For India specifically, the regulator's evidence (SEBI24, SEBI-cash) is that most retail
intraday and option traders lose money after costs. The prior must therefore be "no edge" until a pre-registered test
shows one.

---

## 4. Phase 4: regime classification

### 4.1 Twelve regimes (proposed, point-in-time)

Two daily dimensions (as of the previous close) and two intraday dimensions (re-evaluated on each closed 5-minute
bar):

| Dimension | Values | Features (all strictly from closed bars before the decision) |
|---|---|---|
| Daily trend | UP / DOWN / RANGE | NIFTY ADX(14) ≥ 20 with EMA slope in ATR ≥ threshold (today's `selection.regime.trend`) |
| Daily volatility | HIGH / NORMAL | VIX percentile over the lookback ≥ 0.8 (today) |
| Intraday state | TREND_DAY / ROTATION | efficiency ratio over the session so far; IB width vs 20-day median; distance from EMA20 in ATR |
| Opening context | GAP_UP / GAP_DOWN / FLAT | open vs previous close in ATR units |

The full cross is 3 x 2 x 2 x 3 = 36 cells, too many for the sample. The proposed **12 working regimes** collapse
it to:

* {TREND_UP, TREND_DOWN, RANGE} x {HIGH, NORMAL} = 6 daily cells;
* x {TREND_DAY, ROTATION} intraday = 12.

Gap context is used as a separate conditioning variable, not a regime. With about 2,480 sessions that gives about
200 sessions per cell on average. HIGH_VOL cells (20 % of days) get about 80-100 sessions, enough for a session-level
estimate but not for trade-level subcuts.

### 4.2 Feature availability on our data

| Feature | Available historically? |
|---|---|
| ADX, ATR and ATR percentile, EMA 20/50 alignment and slope, Supertrend, opening range, swing structure, rolling volatility, efficiency ratio, PDH / PDL distance, gaps | YES (5-minute price, 2016 →) |
| Session VWAP position and slope, distance from VWAP, relative volume | **NO** for the index (volume 0). A price-only substitute (TWAP / session mean of typical price) is possible but is **not** VWAP and must be labelled. A true fix needs NIFTY futures history. |
| VIX | daily only |

### 4.3 Deterministic vs statistical vs ML

| Criterion | Deterministic rules (today's approach) | Statistical (HMM / Markov-switching, Hamilton 1989 *Econometrica* 57(2):357-384 [V]; k-means on features) | ML (gradient boosting / random forest on features → next-hour return sign) |
|---|---|---|---|
| Usefulness | proven usable as labels; known lags | captures persistence; smooth probabilities | potentially highest fit |
| Complexity | low | medium (estimation, state labelling) | high |
| Interpretability | high | medium (states need naming) | low |
| Data need | low | medium (2,000+ sessions fine) | high (overfits easily on about 2,500 sessions) |
| Stability | stable by construction | states can swap / drift on re-fit; must be fitted point-in-time (expanding window) | unstable across re-fits |
| Runtime | trivial | small | small-medium |
| Overfitting risk | low (few thresholds) | medium | **high** |
| Point-in-time | easy | needs filtered (not smoothed) probabilities: smoothed HMM states use future data | needs walk-forward |

**Recommendation.** Stay deterministic for the regime labels. If anything is added, it is a filtered-probability
2-state Markov-switching model on daily NIFTY returns as a *comparison*, never smoothed probabilities. Intraday
reclassification on each closed 5-minute bar, as `intraday_regimes` already does, with the rule that a regime used
by a decision at time t uses only bars closed by t.

---

## 5. Phase 5: strategy-regime matching and comparison design

### 5.1 Hypotheses (pre-registered form)

| ID | Hypothesis |
|---|---|
| M1 | Breakout / ORB families (11-18) do better on TREND_DAY (intraday ER high) than on ROTATION, at the same daily regime. |
| M2 | Mean-reversion families (21-26) do better on RANGE + ROTATION and worse on TREND_DAY. |
| M3 | Intraday momentum (7) is stronger on HIGH_VOL days (GHLZ found it stronger on high-volatility and high-volume days). |
| M4 | Bought-option families do better from E-3 to E-1 than with DTE ≥ 8 (gamma vs theta; section 2.6 hint, contaminated). On E0, theta and IV crush dominate. |
| M5 | Gap-and-go (43) beats gap-fade (23) when the daily trend agrees with the gap; fade beats go on RANGE days. |

### 5.2 Design (A, B, C, D)

* **A (individual).** Each family alone, with fixed baseline parameters (section 7.3).
* **B (individual + regime filter).** A, restricted to its hypothesised regimes (M1-M5), with the filter fixed
  before the test.
* **C (regime-aware selection).** At each decision time, choose the family mapped to the current regime (one family
  per regime, the mapping fixed before the test).
* **D (combined confirmation).** Enter only when two independent families agree (e.g. ORB break and GHLZ sign), in a
  regime where both are eligible.

**Incremental benefit.** Every comparison is B − A, C − best single A, and D − best single A, measured as the
per-session net R difference after costs on the *same sessions*. The interval is a paired, session-clustered
bootstrap. A filter only "helps" when the lower 90 % bound of the paired difference is above 0 on the final
out-of-sample window. Dropping trades alone is not a benefit: report coverage (share of sessions traded) beside it.

---

## 6. Phase 6: backtest engine audit

| # | Finding | Severity | Code reference |
|---|---|---|---|
| E1 | **Index volume is 0 in all historical bars.** VWAP and relative volume are None, so the INTRADAY families never fire on the index. Live, the collector uses FUT volume. **Live-backtest parity broken** for every volume or VWAP rule on the index, and the intraday regime replay runs without VWAP. | **CRITICAL** (for index research) | `options.find_intraday_signal` lines 119-129; `market_contracts.indicators.session_vwap` returns None at 0 volume; `signal_engine/collector.py` `volume_token` |
| E2 | **MODELLED strike step 1 % of spot** (`fallback_strike_step_pct: 1.0` → `nice_step`): NIFTY step about 200 instead of 50, BANKNIFTY 500 instead of 100 (trade sample: BANKNIFTY 2016 strikes 19,200 / 19,600). "First OTM" is too far out, with lower delta and different theta / premium dynamics. Every MODELLED index option result is biased, direction unknown. | **HIGH** | `engine.modelled_trades` (`base_step`, `nice_step`), `backtest.yaml engine.modelled` |
| E3 | **IV = realised 20-day vol x 1.15, constant through the trade**: no skew, no intraday IV change, no expiry-day crush, no event premium. Premium paths are deterministic functions of the underlying. | **HIGH** | `engine.realised_vol`, `engine.premium_bars` |
| E4 | **Survivorship**: the MODELLED layer needs a current NFO catalogue entry, so underlyings that left F&O are excluded from all history. Stock 5-minute and day series are today's universe (741 of 755). The index is not affected. | **HIGH** (stock families), n/a (index) | `engine.modelled_trades` ("No current NFO catalogue entry ... cannot scale"), `data_coverage.json` |
| E5 | **The S2 holdout (Apr 2024 - Oct 2026) has been looked at** by study 1 (44 looks) and by this study's descriptive cut (2.6). It is no longer a clean final test for STAGED / INTRADAY families or anything derived from them. | **HIGH** (selection / contamination) | study 1 section 4; this study 2.6 |
| E6 | **Entry fill at the trigger even when the premium gaps through it.** The activation bar's own path after the trigger is not labelled (labelling starts at bars with `ts + interval > entry_at`). On 5-minute MODELLED bars a T1 or stop touch inside the activation bar is invisible. Optimistic on gaps, unknown on the rest. | **MEDIUM** | `staged.py` lines 836-889 (`first_activation`, entry = `plan.price`); `outcomes.label_option_trade` window filter |
| E7 | **Intrabar ambiguity**: stop-first on bars touching both levels (conservative). Finer bars are used only when given (`fine_bars`). MODELLED 5-minute rows are not refined with the 1-minute data available since 2024. | MEDIUM (bias conservative) | `outcomes._resolve`, `validation.yaml ambiguous_bar_rule: stop_first` |
| E8 | **Historical fees.** Trades before 1 Mar 2026 are priced at **current** rates (labelled `SCENARIO_CURRENT_FEES`): STT 0.15 % of sell premium vs 0.0625 % (to Sep 2024) and 0.1 % (Oct 2024 - Mar 2026). Biased against history (pessimistic), small per trade. | MEDIUM | `costs.yaml schedules`, `option_charges.schedule_for` |
| E9 | **Fallback slippage 0.5 % of premium per side**, UNCALIBRATED. One NIFTY ATM snapshot showed a 0.33 % spread (half 0.17 %), so it is probably pessimistic for NIFTY ATM and optimistic for illiquid stock options. No volume or impact model. | MEDIUM | `costs.yaml slippage` |
| E10 | **Lot size = today's lot for all history** (labelled). Fixed brokerage (₹40 per round trip) therefore has the wrong weight in older years (NIFTY lot 75 / 50 / 25 / 75 / 65 at different times, [S]). It changes net R in older years. | MEDIUM | `_trade` `lot_size_basis CURRENT_CATALOGUE` |
| E11 | **Holidays and expiries before 2026 are not verified.** Expiries on a holiday move off weekends only. One `expiry_weekday` rule is used for every underlying (BANKNIFTY / FINNIFTY / MIDCPNIFTY weeklies had their own weekdays before Nov 2024: [NV], to verify from NSE circulars). DTE and expiry-day labels are wrong in some weeks. | MEDIUM | `engine.expiry_weekday`, `weekly_active`, `previous_trading_day`; `market_calendar.json` year 2026 |
| E12 | **Special sessions** (Muhurat, budget Saturdays, DR drills) are treated as normal previous days, so PDH / PDL / ATR on the next session come from a 1-hour range. | LOW-MEDIUM | `engine.modelled_trades` (`daily_contexts`); data 2.3 |
| E13 | **Overnight horizon of 2 sessions** in the in-force labelling (`horizon_sessions: 2`). The managed exit is flat by the plan exit and is what certification judges. The two labellings must not be mixed in one cell. | LOW (handled) | `validation.yaml labelling` |
| E14 | **No capital, margin, rejected-order or liquidity-limit model.** One lot, no partial fills, no freeze-quantity limits. Fine for 1-lot index research, not for sizing claims. | LOW (scope) | engine `_trade` |
| E15 | **One risk-free rate for all years** (5.52 %, while rates were 4-6.8 % over the decade). Negligible for intraday premium. | LOW | `backtest.yaml modelled.risk_free_rate` |
| E16 | **Signal timing.** Signals act on the close of a completed bar (`as_last_minute` maps coarse bars to their last minute; the intraday signal uses `bar.close`; entry is at that bar's close, not the next bar's open). Close-of-signal-bar entry is slightly optimistic vs a real order placed after the close. strategy_lab uses the next bar's open (better). | LOW-MEDIUM | `engine.as_last_minute`; `options.find_intraday_signal`; `strategy_lab/replay.py` docstring |
| E17 | **Look-ahead in features: none found.** Daily context, ATR, realised vol, regime, VIX percentile and alignment all use bars strictly before the session (`selection.regime.before`, `bisect_left` on `daily_days`); the strike centre uses the session open. | (pass) | `engine.modelled_trades` lines 534-551; `selection/regime.py` |
| E18 | **Statistics are sound**: session-clustered bootstrap, BH-FDR, PBO, DSR with a trial ledger, t ≥ 3 (in line with HLZ / Bailey-López de Prado). No time-series block bootstrap across sessions (day-to-day dependence is ignored). | LOW | `stats.bootstrap`, `certify.py` |
| E19 | INTRADAY MODELLED history starts 2026-01-01 although 2016 → stock bars exist. Cause UNKNOWN. | MEDIUM (coverage) | `trades.jsonl` ranges |
| E20 | Doc drift: ARCHITECTURE.md section 9 says the gate is `enforce_negative`; `risk.yaml` says `advisory`. | LOW | `risk.yaml` line 135 |

---

## 7. Phase 7: reproducible experiment framework (index level, read-only data)

### 7.1 Data and windows (fixed now)

* **Universe:** NIFTY 50 (primary), NIFTY BANK (replication). 5-minute bars 2016-10-18 → 2026-10-30, excluding the
  special sessions listed in 2.3 and their next-day context.
* **Windows.**
  * Development: 2016-10-18 → 2022-12-30.
  * Validation (walk-forward, monthly folds, expanding train): 2023-01-02 → 2024-04-22.
  * **Final out-of-sample: the S2 holdout 2024-04-25 → 2026-10-28 for NEW families only.** It was already opened for
    STAGED / INTRADAY (E5).
  * For any rule derived from STAGED / INTRADAY, or from section 2.6, the final test is **forward**: paper sessions
    from 2 Nov 2026, at least 40.
* **Embargo:** 2 sessions between windows.
* **Splits recorded:** expiry vs non-expiry (E0, E-1..E-3, other), gap days (|gap| ≥ 0.5 ATR), time-of-day
  (09:15-10:15, 10:15-12:00, 12:00-13:30, 13:30-15:15), regime (section 4).

### 7.2 Trade model at index level

* **Signal** on the close of a completed 5-minute bar. **Entry at the next bar's open** (fixes E16 for the study).
* **Exit** on the stop, the target or the plan exit (`market_schedule.resolve_time("INDEX.close")` anchors, never
  literals). Stop-first on ambiguous bars, refined with 1-minute bars where present (2024 →).
* **Outcome in underlying R** (points / initial stop distance).
* **Option cost translated into R** with a fixed, documented proxy: ATM premium about 0.4 x σ x S x √T (Brenner-
  Subrahmanyam approximation, [NV] as a citation), round-trip charges from `costs.yaml` at the dated schedule, plus
  slippage at the fallback 0.5 % per side **and** a 0.17 % per-side scenario. Reported both ways.
* **Delta translation** for a slightly-ITM / ATM / slightly-OTM option: delta 0.6 / 0.5 / 0.4, as a sensitivity band,
  not a premium path.
* This answers "is there an index-level edge large enough to pay an option round trip?" It does not claim option P&L.

### 7.3 Baselines (not optima)

* EMA 20/50 cross;
* Supertrend (7,4) and (7,5);
* session VWAP: **cannot be run on the index historically** (E1), so it is replaced by a labelled price-only session
  mean, or deferred until futures history exists;
* ORB 5 / 15 / 30 minutes;
* PDH / PDL break;
* GHLZ 30-minute momentum.

Parameters are fixed in the pre-registration. No tuning on validation or final.

### 7.4 Rules

1. Pre-register each family, its parameters, its regime mapping and its pass rule, and commit before computing.
2. One look at the final window per family.
3. Every look goes into the trial ledger (`replay_lab/trial_ledger.py`).
4. Report every family run, including failures.

---

## 8. Phase 8: execution gate (which experiments may run)

| Experiment | Reads | Writes | Load | Can run read-only? | Approval needed |
|---|---|---|---|---|---|
| X1 Data audit extensions (NSE holiday cross-check from the series, special-session list, bars-per-session report) | 5m / day cache | report only | seconds | yes | none (research) |
| X2 Index-level baselines A (section 7.3) on 5m 2016-2022 dev + 2023-24 validation, in a `--network none` container, nice 19, 1-2 CPU, off-market | 5m cache | report JSON outside the repo | minutes, about 1 CPU | yes in principle, but it **is a backtest run** | **owner: approve "index-level research runs off-market"** |
| X3 B / C / D comparisons of X2 | as X2 | report | minutes | as X2 | same approval |
| X4 Final out-of-sample look for new families (S2 holdout) | 5m cache | report | minutes | as X2 | owner: approve the one-look rule per family |
| X5 Spread calibration from the 11 snapshot sessions (median half-spread by moneyness / time / DTE) | snapshots.db (ro) + archive | report | seconds | yes | none, but the result stays UNCALIBRATED until ≥ 20 sessions (`costs.yaml` comment) |
| X6 Fetch NIFTY / BANKNIFTY futures history (continuous) | Kite historical | new cache files | network, Kite budget | **no** (writes, Kite) | owner + lead ticket; off-market; check the Kite continuous intraday docs |
| X7 Fix the MODELLED strike step / expiry weekday / holiday history, then rebuild the backtest | engine | backtest cache rebuild | hours, heavy | **no** | ticket for the lead; owner-approved rebuild off-market |
| X8 NSE F&O bhavcopy history (EOD option grid, OI, settle) | NSE archives | new cache | network | **no** | owner (new data source; D-004 citation of the source) |
| X9 Forward paper trial of the study 1 PE candidate and any section-5 winner | live paper ledger | paper rows | light | n/a (live) | owner (paper only, no live change) |

None were run in this study.

---

## 9. Phase 9: metrics and statistical method

### 9.1 Per family x regime x window

* Trades;
* sessions;
* coverage (share of sessions traded);
* hit rate vs the cost-adjusted break-even rate;
* mean net R per trade, and **mean net R per session** (the unit of independence);
* median R;
* profit factor;
* max drawdown in R (session sequence);
* longest losing streak;
* tail (5 % worst session);
* MFE / MAE in R;
* time in trade;
* cost per trade in R;
* expectancy at the 2x cost-stress;
* share of ambiguous bars.

### 9.2 Uncertainty

* **Session-clustered stationary block bootstrap**: blocks of sessions with geometric length (mean 5 sessions),
  Politis and Romano 1994 ([NV] for the citation details). This keeps day-to-day dependence, which today's
  session-clustered iid bootstrap (E18) drops. 2,000 resamples, 90 % two-sided. Report the lower bound.
* **Multiple testing.** Within each pre-registered batch, BH-FDR (q 0.10, already in `certify.py`).
* **Overfitting.** Across parameter variants: White's Reality Check / Hansen SPA (White 2000, *Econometrica*
  68(5):1097-1126,
  https://www.econometricsociety.org/publications/econometrica/2000/09/01/reality-check-data-snooping [V];
  Hansen 2005 [NV]), and PBO / Deflated Sharpe (Bailey, Borwein, López de Prado, Zhu, *J. Computational Finance*
  2017, https://papers.ssrn.com/abstract=2326253 [V]; Bailey & López de Prado 2014, *JPM* 40(5),
  https://papers.ssrn.com/abstract=2460551 [V]; both already in `certify.py`).
* **Bar for a new claim:** t ≥ 3 (Harvey, Liu, Zhu 2016, *RFS* 29(1):5-68, https://nber.org/papers/w20592 [V]).

### 9.3 Regime-level sample sizes

* Minimum 40 sessions and 200 trades per judged cell (`risk.yaml`).
* Precision, with session-level SD of net R about 0.5-1.0 R for a one-trade-a-day family: at 100 sessions the 90 %
  half-width is about 0.08-0.16 R. **That is as large as the effects we are looking for (0.05-0.1 R).**
* So regime cells below about 250 sessions can only show large effects. Report the interval, not just the point.
* Pool across NIFTY + BANKNIFTY only as a replication check, never as independent evidence: they are highly
  correlated.

---

## 10. Phase 10: NIFTY options

### 10.1 Expiry schedule history (to be closed from NSE / SEBI primary PDFs before marking VALIDATED)

| Date | Change | Source | Status |
|---|---|---|---|
| 11 Feb 2019 | NIFTY weekly options launched (Thursday expiry); monthly last Thursday | NSE press release PR_1_110219, https://nsearchives.nseindia.com//web/sites/default/files/2019-11/PR_1_110219.pdf (seen) | [V] listing / [S] content |
| 1 Oct 2024 | SEBI circular SEBI/HO/MRD/TPD/P/CIR/2024/132: one weekly benchmark per exchange, contract size ≥ ₹15 lakh, upfront premium, extra 2 % ELM on short options on expiry day, no calendar-spread benefit on expiry day, intraday position-limit monitoring. Effective 20 Nov 2024 / 1 Feb 2025 / 1 Apr 2025. | https://www.sebi.gov.in/legal/circulars/oct-2024/measures-to-strengthen-equity-index-derivatives-framework-for-increased-investor-protection-and-market-stability_87208.html | circular [V]; dates [S] (Zerodha Z-Connect) |
| Nov 2024 | BANKNIFTY / FINNIFTY / MIDCPNIFTY weeklies end (last 13 / 19 / 18 Nov 2024); only NIFTY weekly remains on NSE | NSE/FAOP/64314 via Zerodha bulletin | [S]; matches `backtest.yaml weekly_expiries` `to: 2024-11-19` |
| 26 May 2025 | SEBI limits each exchange's expiry day to Tuesday or Thursday | taxmann summary | [S] |
| 1 Sep 2025 | NSE expiries move to **Tuesday** (weekly and monthly); first Tuesday weekly 2 Sep 2025 | NSE circular NSE/FAOP/68747 (25 Jun 2025), cited in the code (`engine.previous_trading_day` docstring, "verified 7 Oct 2026"); secondary sources also cite 68589 / 103/2025 | code [V per T-377]; conflicting circular numbers [S] |
| Holiday rule | An expiry on a holiday moves to the previous trading day | NSE contract specifications / NSE/FAOP/68747 (code docstring) | [V per T-377] |
| Lot size | 75 → 50 (about 2021) → 25 (2024) → 75 (NSE/FAOP/64625, from 26 Dec 2024 contracts) → 65 (from 30 Dec 2025 / first weekly 6 Jan 2026) | broker summaries (5paisa, Kotak) | [S]; read the lot from the instrument master, never a constant |
| STT on option sale | 0.0625 % → 0.1 % (1 Oct 2024, Finance (No. 2) Act 2024; MSEI circular 16075) → 0.15 % (1 Apr 2026, NSE/FATAX/73524) | `costs.yaml` cites FATAX73524 (retrieved 25 Oct 2026) | 2026 [V in costs.yaml]; 2024 [V via MSEI circular listing] |
| NSE transaction charge | 0.03503 % of premium from 1 Oct 2024 ([S]; one secondary source says 0.0418 %, conflict) → 0.03553 % from 1 Mar 2026 (NSE/FA/73061, `costs.yaml`) | | 2026 [V]; 2024 conflict, NV |
| Session | Pre-open 09:00-09:08, normal 09:15-15:30 (NSE CMTR41180, seen); derivatives to 15:40 from 3 Aug 2026 (NSE CMTR/74466, FAOP/74467, in ARCHITECTURE.md section 3) | | [V] (schedule file) |

### 10.2 How an index signal becomes an executable option trade (proposed rule set, UNCALIBRATED)

1. **Direction** from the index signal (CE for long, PE for short). Buying only, per today's scope.
2. **Expiry.**
   * The nearest weekly with ≥ 2 sessions left (E-2 or earlier) for intraday trades.
   * On E-1 and E0 use the next weekly unless the family is an expiry-day family pre-registered as such.
   * Today's `options.min_sessions_to_expiry: 3` is the same idea, set for stock monthlies.
   * Monthly contracts only when no weekly exists (other indices after Nov 2024).
3. **Strike.**
   * ATM (nearest 50) by default.
   * Slightly ITM (one strike, delta about 0.55-0.65) when the stop distance in index points is small relative to the
     premium, which lowers theta share.
   * Slightly OTM only with ≥ 3 sessions to expiry and a target ≥ 1.5 R in index terms.
   * Compare the three in research by the delta-translated R (section 7.2) and, from now on, by real premiums.
4. **Levels on the premium** from the index levels through delta, plus a theta allowance to the plan exit. The
   premium stop is never tighter than the noise floor (`min_risk_pct`).
5. **Liquidity / spread gate.**
   * Quote spread ≤ X % of premium (from the snapshot calibration X5).
   * OI and volume at the strike above the floor (`strike_liquidity`).
   * Fail closed on a stale quote.
6. **Expiry-day and E-1..E-3 handling.**
   * Separate cells (M4).
   * On E0, gamma and theta are both extreme and IV crushes into the close. MODELLED cannot represent that (E3), so
     E0 option claims need real premiums only.
7. **High / low volatility.** VIX percentile ≥ 0.8 means expensive premium, which needs a larger index move per R.
   The breakeven move rises with IV, so the regime cell decides eligibility, not a fixed rule.
8. **Weekly vs monthly.** Weekly ATM is cheaper with higher gamma and theta per day. Monthly ATM has lower theta per
   day and is less sensitive to timing. For intraday holding, the weekly with 2-5 sessions left is the natural
   vehicle; the expiry week and E0 are separate cells.

### 10.3 Greeks, IV and data

* Live chain snapshots carry IV `MODELLED_FROM_QUOTE` (implied from the quote) per strike per minute since
  15 Oct 2026. Greeks can be computed from them.
* Historical IV: none intraday. Daily IV could come from the bhavcopy settle prices (X8).

---

## 11. Prioritised recommendations

| # | Recommendation | Why | Who / how |
|---|---|---|---|
| R1 | Run the index-level baseline study X2 / X3 (sections 7 and 5) off-market, read-only container, pre-registered | the only research that our data supports today across 10 years; tells us whether any index signal clears an option round trip | lead, after owner approval A1 |
| R2 | Fetch NIFTY / BANKNIFTY near-month futures history (1m and 5m) for volume | restores VWAP / RVOL parity (E1, CRITICAL); unblocks the INTRADAY families and the VWAP baselines on the index | lead ticket, off-market (A2) |
| R3 | Fix the MODELLED strike step (dated NSE steps), the per-underlying weekly weekday and the pre-2026 holiday list (derived from the bar calendar and verified against NSE yearly lists), then one rebuild | E2, E11 (HIGH / MEDIUM): every index option number depends on them | lead ticket, data correctness (A3) |
| R4 | Keep collecting real option premiums and chain snapshots; extend chain retention; calibrate spread at ≥ 20 sessions (X5) | the only path to real option P&L | already running; retention change = ticket |
| R5 | Add an NSE F&O bhavcopy history (EOD grid, settle, OI) | point-in-time strike grid and daily IV for 2016-2026 | owner decision (A4) |
| R6 | Investigate why the INTRADAY MODELLED history starts 2026-01-01 (E19), why special sessions act as previous days (E12), and the ARCHITECTURE.md gate-mode drift (E20) | coverage and correctness | tickets for the lead |
| R7 | Treat the S2 holdout as used for STAGED / INTRADAY; judge their derivatives only on forward paper sessions | E5 | process rule (A5) |
| R8 | Do not add ML regimes; keep deterministic labels; optionally compare a filtered-probability 2-state Markov-switching model | section 4 | research later |

### The 5 most promising hypotheses given OUR data (to test, not to trade)

1. **GHLZ intraday momentum on NIFTY.** Is the 09:15-09:45 return from the previous close a predictor of the
   15:00-15:30 return? Peer-reviewed in the US, untested on NIFTY, testable on 10 years of 5-minute price, one trade
   a day (low cost share).
2. **ORB 15 / 30 conditioned on an intraday TREND_DAY state** (efficiency ratio after the OR), B vs A. ORB has
   working-paper support. Today's families already show near-zero gross edge, so the regime filter must create the
   edge, which is plausible only on trend days.
3. **Opening-shock reversal on NIFTY** (large first 15-minute move in ATR units fades by the close), conditioned on
   RANGE days. Peer-reviewed in US / HK futures, marginal after costs.
4. **Expiry-distance conditioning (E-3..E-1 vs DTE ≥ 8) for bought index options.** The section 2.6 hint is
   contaminated and the model premium cannot price expiry effects, so test at index level with delta-translated R
   now, and on real premiums forward.
5. **Gap-and-go vs gap-fade by daily trend agreement** (M5): price-only, many sessions, clear mechanism.

### Validated now vs needs data or approval

* **Now, read-only and light.** X1 data-audit extensions and X5 spread description. These were partly done in this
  study.
* **Needs an approved off-market research run, no new data.** X2-X4 (hypotheses 1-5 at index level).
* **Needs new data or a rebuild.** Anything with index VWAP / volume (X6), honest index option P&L history (X7, X8),
  and expiry-day option behaviour (forward real premiums).

## 12. Owner approvals needed (multiple choice, recommendation first)

**A1. Index-level research runs (X2-X4).**
- (a) **Approve**: off-market only, read-only container, 1-2 CPUs, pre-registered, results as reports (recommended).
- (b) Approve, but only after the futures-volume fetch, so the VWAP baselines are included.
- (c) Not now.

**A2. Fetch NIFTY / BANKNIFTY futures history for volume.**
- (a) **Approve as a lead ticket, off-market, inside the Kite history budget** (recommended).
- (b) Only 1-minute for the last 2 years.
- (c) No: label VWAP rules on the index as live-only.

**A3. Fix the MODELLED strike grid, expiry weekday and holiday history, then rebuild the backtest.**
- (a) **Approve one ticket and one off-market rebuild** (recommended).
- (b) Fix but do not rebuild until the next scheduled run.
- (c) Leave it and label MODELLED index results as indicative only.

**A4. Add NSE F&O bhavcopy (end-of-day) history as a data source.**
- (a) **Approve a research ticket first (coverage, size, licence check), then decide** (recommended).
- (b) Approve the fetch now.
- (c) No.

**A5. Treat the 2024-2026 holdout as used for the STAGED / INTRADAY families.**
- (a) **Yes: their changes are judged on 40+ forward paper sessions** (recommended).
- (b) Reserve a new final window (e.g. the next 6 months) for everything.
- (c) No: keep using the S2 holdout.

Nothing in this report was applied. No code, config, data, board row or container was changed.
